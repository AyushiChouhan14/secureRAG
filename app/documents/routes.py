"""Document HTTP API. Identity comes from the session, never from the form."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.auth.routes import CsrfUser, CurrentUser
from app.config import get_settings
from app.db import set_rls_context, transaction
from app.documents.files import UploadRejected, accept_upload, read_limited, stored_path
from app.documents.service import (
    NOT_FOUND,
    DocumentNotFound,
    change_permissions,
    delete_document,
    download_file,
    get_document,
    list_documents,
    parse_roles,
    record_rejection,
    reprocess,
    upload,
)
from app.identity import Identity

router = APIRouter(prefix="/api/documents")

RoleName = Literal["hr", "finance", "engineering", "all"]


class DocumentOut(BaseModel):
    id: str
    original_filename: str
    status: str
    allowed_roles: list[str]
    byte_size: int
    uploaded_by: str
    created_at: str
    updated_at: str
    content_type: str | None = None
    error_message: str | None = None


class PermissionsBody(BaseModel):
    """Role list only. A tenant id sent by the client is ignored."""

    allowed_roles: list[RoleName] = Field(min_length=1)


class PermissionsOut(BaseModel):
    id: str
    allowed_roles: list[str]


def _context(session, identity: Identity) -> None:
    set_rls_context(
        session,
        user_id=identity.id,
        tenant_id=identity.tenant_id,
        role=identity.role,
        is_admin=identity.is_admin,
    )


def _reject(identity: Identity, exc: UploadRejected) -> None:
    with transaction() as session:
        _context(session, identity)
        record_rejection(session, exc.reason)
    raise HTTPException(status_code=exc.status_code, detail=exc.message) from None


@router.get("", response_model=list[DocumentOut])
def list_route(identity: CurrentUser) -> list[dict]:
    with transaction() as session:
        _context(session, identity)
        return list_documents(session, identity)


@router.post("", response_model=DocumentOut, status_code=201)
def upload_route(
    identity: CsrfUser,
    file: Annotated[UploadFile, File()],
    allowed_roles: Annotated[str | None, Form()] = None,
) -> dict:
    settings = get_settings()
    try:
        data = read_limited(file.file, settings.max_upload_bytes)
        accepted = accept_upload(file.filename, data)
        roles = parse_roles(allowed_roles, identity)
    except UploadRejected as exc:
        _reject(identity, exc)
    with transaction() as session:
        _context(session, identity)
        try:
            return upload(session, identity, accepted, roles)
        except UploadRejected as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from None


@router.get("/{document_id}", response_model=DocumentOut)
def get_route(document_id: UUID, identity: CurrentUser) -> dict:
    with transaction() as session:
        _context(session, identity)
        try:
            return get_document(session, identity, document_id)
        except DocumentNotFound:
            raise HTTPException(status_code=404, detail=NOT_FOUND) from None


@router.get("/{document_id}/download", response_model=None)
def download_route(document_id: UUID, identity: CurrentUser) -> FileResponse:
    with transaction() as session:
        _context(session, identity)
        try:
            path, filename, content_type = download_file(session, document_id)
        except DocumentNotFound:
            path = None
            record_rejection(session, "not_found", action="download")
    if path is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return FileResponse(path, media_type=content_type, filename=filename)


@router.post("/{document_id}/reprocess", response_model=DocumentOut)
def reprocess_route(document_id: UUID, identity: CsrfUser) -> dict:
    with transaction() as session:
        _context(session, identity)
        try:
            return reprocess(session, document_id)
        except DocumentNotFound:
            raise HTTPException(status_code=404, detail=NOT_FOUND) from None


@router.put("/{document_id}/permissions", response_model=PermissionsOut)
def permissions_route(document_id: UUID, body: PermissionsBody, identity: CsrfUser) -> dict:
    if not identity.is_admin:
        raise HTTPException(status_code=403, detail="Admin access is required.")
    roles = tuple(dict.fromkeys(body.allowed_roles))
    with transaction() as session:
        _context(session, identity)
        try:
            return change_permissions(session, document_id, roles)
        except DocumentNotFound:
            raise HTTPException(status_code=404, detail=NOT_FOUND) from None
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from None
        except UploadRejected as exc:
            raise HTTPException(status_code=400, detail=exc.message) from None


@router.delete("/{document_id}")
def delete_route(document_id: UUID, identity: CsrfUser) -> dict[str, bool]:
    with transaction() as session:
        _context(session, identity)
        try:
            deleted_id = delete_document(session, document_id)
        except DocumentNotFound:
            raise HTTPException(status_code=404, detail=NOT_FOUND) from None
    stored_path(deleted_id).unlink(missing_ok=True)
    return {"ok": True}
