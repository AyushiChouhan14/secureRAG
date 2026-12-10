"""Store documents and chunks for the caller's company and role.

A non-admin document is always saved for that person's own role, even if the
form asks for a wider list. An admin may choose another list. If that list is
one the admin's job role cannot read, chunks are written under the admin's role
first and then moved with set_document_roles. That function does not return text.
"""

import json
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.documents.chunking import chunk_text
from app.documents.extract import extract_text
from app.documents.files import (
    AcceptedFile,
    UploadRejected,
    stored_path,
    write_private,
)
from app.embeddings import embed_texts, vector_literal
from app.identity import Identity

LEGAL_ROLES = ("hr", "finance", "engineering", "all")
NOT_FOUND = "Document not found"


class DocumentNotFound(Exception):
    pass


def parse_roles(raw: str | None, identity: Identity) -> tuple[str, ...]:
    """Non-admins cannot pick a role list. Their document is locked to their job role."""
    if not identity.is_admin or raw is None or not raw.strip():
        return (identity.role,)
    chosen: list[str] = []
    for part in raw.split(","):
        role = part.strip().lower()
        if not role:
            continue
        if role not in LEGAL_ROLES:
            raise UploadRejected("Those roles are not allowed.", reason="bad_roles")
        if role not in chosen:
            chosen.append(role)
    if not chosen:
        return (identity.role,)
    return tuple(chosen)


def upload(session: Session, identity: Identity, accepted: AcceptedFile, requested_roles: tuple[str, ...]) -> dict:
    """Save the file, then the rows. The on-disk name is the new document id."""
    document_id = uuid4()
    path = stored_path(document_id)
    write_private(path, accepted.data)
    try:
        return _ingest_new(session, identity, accepted, requested_roles, document_id)
    except Exception:
        path.unlink(missing_ok=True)
        raise


def list_documents(session: Session, identity: Identity) -> list[dict]:
    """Admins see filenames for their company, including files their role cannot open.

    That list has no text and no disk path. Everyone else only sees rows RLS returns.
    """
    if identity.is_admin:
        rows = session.execute(text("SELECT * FROM app.list_document_acl() ORDER BY created_at DESC")).mappings()
        return [_public(row, content_type=None, error_message=None) for row in rows]
    rows = session.execute(
        text(
            """
            SELECT
              id, original_filename, status, allowed_roles, byte_size, uploaded_by,
              created_at, updated_at, content_type, error_message
            FROM documents
            ORDER BY created_at DESC
            """
        )
    ).mappings()
    return [_public(row) for row in rows]


def get_document(session: Session, identity: Identity, document_id: UUID) -> dict:
    row = _readable_row(session, document_id)
    if row is None and identity.is_admin:
        admin_row = (
            session.execute(
                text(
                    """
                SELECT * FROM app.list_document_acl()
                WHERE id = :id
                """
                ),
                {"id": document_id},
            )
            .mappings()
            .first()
        )
        if admin_row is not None:
            return _public(admin_row, content_type=None, error_message=None)
    if row is None:
        raise DocumentNotFound
    return _public(row)


def download_file(session: Session, document_id: UUID) -> tuple[object, str, str]:
    """Return the path, display name, and type only when this caller can read the document.

    Missing and forbidden look the same: no row, no filename, no disk path in the error.
    """
    row = (
        session.execute(
            text(
                """
            SELECT id, original_filename, content_type
            FROM documents
            WHERE id = :id
            """
            ),
            {"id": document_id},
        )
        .mappings()
        .first()
    )
    if row is None:
        raise DocumentNotFound
    path = stored_path(document_id)
    if not path.is_file():
        raise DocumentNotFound
    _audit(
        session,
        action="download",
        document_id=document_id,
        outcome="allowed",
        detail={"byte_size": path.stat().st_size},
    )
    return path, row["original_filename"], row["content_type"]


def reprocess(session: Session, document_id: UUID) -> dict:
    """Read the stored file again. The caller must already be allowed to read the document."""
    row = _readable_row(session, document_id)
    if row is None:
        raise DocumentNotFound
    path = stored_path(document_id)
    if not path.is_file():
        raise DocumentNotFound
    data = path.read_bytes()
    suffix = Path(row["original_filename"]).suffix.lower()
    _replace_chunks(
        session,
        document_id,
        row["tenant_id"],
        list(row["allowed_roles"]),
        suffix,
        data,
        action="reprocess",
    )
    updated = _readable_row(session, document_id)
    if updated is None:
        raise DocumentNotFound
    return _public(updated)


def change_permissions(session: Session, document_id: UUID, roles: tuple[str, ...]) -> dict:
    """Admin-only. The database function updates the document and its chunks together."""
    try:
        changed = (
            session.execute(
                text("SELECT id, allowed_roles FROM app.set_document_roles(:id, :roles)"),
                {"id": document_id, "roles": list(roles)},
            )
            .mappings()
            .one()
        )
    except DBAPIError as exc:
        _raise_role_error(exc)
    _audit(
        session,
        action="permission_change",
        document_id=document_id,
        outcome="allowed",
        detail={"allowed_roles": list(changed["allowed_roles"])},
    )
    return {"id": str(changed["id"]), "allowed_roles": list(changed["allowed_roles"])}


def delete_document(session: Session, document_id: UUID) -> UUID:
    """Delete through app.delete_document. It returns the id only, never the text.

    A normal DELETE also has to pass the SELECT policy, so an admin whose job
    role cannot read the file would be told it is missing. The function applies
    the admin-or-uploader rule itself.
    """
    try:
        deleted = session.execute(
            text("SELECT app.delete_document(:id)"),
            {"id": document_id},
        ).scalar_one()
    except DBAPIError as exc:
        if getattr(exc.orig, "sqlstate", "") == "P0002":
            raise DocumentNotFound from None
        raise
    _audit(session, action="delete", document_id=document_id, outcome="allowed", detail={})
    return deleted


def record_rejection(session: Session, reason: str, *, action: str = "upload") -> None:
    """Audit a rejection without the filename or any file bytes."""
    _audit(session, action=action, document_id=None, outcome="denied", detail={"reason": reason})


def _ingest_new(
    session: Session,
    identity: Identity,
    accepted: AcceptedFile,
    requested_roles: tuple[str, ...],
    document_id: UUID,
) -> dict:
    # Chunks can be inserted only when this caller's role can read them.
    # An admin aiming the file at another role writes it for themselves first.
    caller_can_read = "all" in requested_roles or identity.role in requested_roles
    initial_roles = requested_roles if caller_can_read and requested_roles else (identity.role,)
    inserted = (
        session.execute(
            text(
                """
            INSERT INTO documents (
              id, tenant_id, uploaded_by, original_filename, content_type,
              byte_size, status, allowed_roles
            )
            VALUES (
              :id, :tenant_id, :uploaded_by, :filename, :content_type,
              :byte_size, 'processing', :allowed_roles
            )
            RETURNING
              id, original_filename, status, allowed_roles, byte_size, uploaded_by,
              created_at, updated_at, content_type, error_message, tenant_id
            """
            ),
            {
                "id": document_id,
                "tenant_id": identity.tenant_id,
                "uploaded_by": identity.id,
                "filename": accepted.display_name,
                "content_type": accepted.content_type,
                "byte_size": len(accepted.data),
                "allowed_roles": list(initial_roles),
            },
        )
        .mappings()
        .one()
    )
    _replace_chunks(
        session,
        document_id,
        inserted["tenant_id"],
        list(initial_roles),
        accepted.suffix,
        accepted.data,
    )
    visible = _readable_row(session, document_id)
    if visible is None:
        raise DocumentNotFound
    if visible["status"] == "ready" and list(requested_roles) != list(initial_roles):
        change_permissions(session, document_id, requested_roles)
        public = _public(visible)
        public["allowed_roles"] = list(requested_roles)
        public["status"] = visible["status"]
        return public
    return _public(visible)


def _replace_chunks(
    session: Session,
    document_id: UUID,
    tenant_id: UUID,
    allowed_roles: list[str],
    suffix: str,
    data: bytes,
    *,
    action: str = "upload",
) -> None:
    """Delete old chunks and store new ones with this document's tenant and role list."""
    session.execute(text("DELETE FROM chunks WHERE document_id = :id"), {"id": document_id})
    cleaned = extract_text(suffix, data)
    settings = get_settings()
    try:
        pieces = chunk_text(cleaned, size=settings.chunk_tokens, overlap=settings.chunk_overlap)
    except ValueError as exc:
        _mark(session, document_id, status="failed", error_message="Chunk settings are invalid.")
        raise RuntimeError(str(exc)) from exc
    if not pieces:
        _mark(session, document_id, status="failed", error_message="Could not extract text.")
        _audit(session, action=action, document_id=document_id, outcome="error", detail={"status": "failed"})
        return
    vectors = embed_texts(pieces)
    for index, (piece, vector) in enumerate(zip(pieces, vectors, strict=True)):
        session.execute(
            text(
                """
                INSERT INTO chunks (
                  document_id, tenant_id, allowed_roles, chunk_index,
                  content, token_count, embedding
                )
                VALUES (
                  :document_id, :tenant_id, :allowed_roles, :chunk_index,
                  :content, :token_count, CAST(:embedding AS vector)
                )
                """
            ),
            {
                "document_id": document_id,
                "tenant_id": tenant_id,
                "allowed_roles": allowed_roles,
                "chunk_index": index,
                "content": piece,
                "token_count": max(len(piece.split()), 1),
                "embedding": vector_literal(vector),
            },
        )
    _mark(session, document_id, status="ready", error_message=None)
    _audit(
        session,
        action=action,
        document_id=document_id,
        outcome="allowed",
        detail={"status": "ready", "chunks": len(pieces)},
    )


def _mark(session: Session, document_id: UUID, *, status: str, error_message: str | None) -> None:
    session.execute(
        text(
            """
            UPDATE documents
            SET status = :status, error_message = :error_message, updated_at = now()
            WHERE id = :id
            """
        ),
        {"id": document_id, "status": status, "error_message": error_message},
    )


def _readable_row(session: Session, document_id: UUID):
    return (
        session.execute(
            text(
                """
            SELECT
              id, original_filename, status, allowed_roles, byte_size, uploaded_by,
              created_at, updated_at, content_type, error_message, tenant_id
            FROM documents
            WHERE id = :id
            """
            ),
            {"id": document_id},
        )
        .mappings()
        .first()
    )


def _audit(
    session: Session,
    *,
    action: str,
    document_id: UUID | None,
    outcome: str,
    detail: dict,
) -> None:
    # detail is built by this module from status codes and counts. No chunk text.
    session.execute(
        text(
            """
            INSERT INTO audit_events (
              tenant_id, actor_user_id, action, resource_type, resource_id, outcome, detail
            )
            VALUES (
              app.current_tenant_id(), app.current_user_id(), :action, 'document',
              :resource_id, :outcome, CAST(:detail AS jsonb)
            )
            """
        ),
        {
            "action": action,
            "resource_id": document_id,
            "outcome": outcome,
            "detail": json.dumps(detail),
        },
    )


def _public(row, *, content_type: str | None = "", error_message: str | None = "") -> dict:
    include_type = row["content_type"] if content_type == "" else content_type
    include_error = row["error_message"] if error_message == "" else error_message
    return {
        "id": str(row["id"]),
        "original_filename": row["original_filename"],
        "status": row["status"],
        "allowed_roles": list(row["allowed_roles"]),
        "byte_size": row["byte_size"],
        "uploaded_by": str(row["uploaded_by"]),
        "created_at": row["created_at"].isoformat(),
        "updated_at": row["updated_at"].isoformat(),
        "content_type": include_type,
        "error_message": include_error,
    }


def _raise_role_error(exc: DBAPIError) -> None:
    sqlstate = getattr(exc.orig, "sqlstate", "")
    if sqlstate == "42501":
        raise PermissionError("Admin access is required.") from None
    if sqlstate == "22023":
        raise UploadRejected("Those roles are not allowed.", reason="bad_roles") from None
    raise DocumentNotFound from None
