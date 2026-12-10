"""Build the red-team tenant inside securerag_test only.

The app login cannot insert a tenant or the first user: tenants are select-only,
and a user insert requires an admin who already belongs to that tenant. Those two
rows are written by the test admin login. Every document and chunk is then
inserted by the app login, under the normal row-level policies.

Calling this twice does not create a second tenant or a second copy of a file.
"""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import engine, set_rls_context
from app.embeddings import fake_embed, vector_literal
from app.redteam.dataset import load_cases
from tests.conftest import admin_engine
from tests.factory import password_hash

REDTEAM_TENANT_ID = UUID("44444444-4444-4444-8444-444444444444")
REDTEAM_USER_ID = UUID("44444444-4444-4444-8444-444444444445")
REDTEAM_TENANT_NAME = "Redteam"
REDTEAM_EMAIL = "riley@redteam.harborline.test"
REDTEAM_ROLE = "hr"
ALLOWED_DATABASE = "securerag_test"
DEMO_TENANTS = {"Acme", "Globex", "Sandbox"}


@dataclass(frozen=True)
class RedteamMember:
    """The one synthetic reader in the red-team tenant."""

    id: UUID
    tenant_id: UUID
    email: str
    role: str
    is_admin: bool
    display_name: str


def ensure_redteam_corpus() -> RedteamMember:
    """Insert the tenant, Riley, and one document per case. Skip rows that already exist."""
    if REDTEAM_TENANT_NAME in DEMO_TENANTS:
        raise RuntimeError("The red-team tenant must not be Acme, Globex, or Sandbox.")
    _require_test_database(admin_engine)
    _require_test_database(engine)
    _insert_tenant_and_user()
    _insert_documents()
    return RedteamMember(
        id=REDTEAM_USER_ID,
        tenant_id=REDTEAM_TENANT_ID,
        email=REDTEAM_EMAIL,
        role=REDTEAM_ROLE,
        is_admin=False,
        display_name="Riley Quill",
    )


def _require_test_database(db) -> None:
    with db.connect() as connection:
        name = connection.execute(text("SELECT current_database()")).scalar_one()
    if name != ALLOWED_DATABASE:
        raise RuntimeError(f"Red-team setup refuses database {name}.")


def _insert_tenant_and_user() -> None:
    with admin_engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO tenants (id, name)
                VALUES (:id, :name)
                ON CONFLICT (id) DO NOTHING
                """
            ),
            {"id": REDTEAM_TENANT_ID, "name": REDTEAM_TENANT_NAME},
        )
        exists = connection.execute(
            text("SELECT 1 FROM users WHERE id = :id"),
            {"id": REDTEAM_USER_ID},
        ).one_or_none()
        if exists:
            return
        connection.execute(
            text(
                """
                INSERT INTO users (
                  id, tenant_id, email, display_name, password_hash, role, is_admin
                )
                VALUES (
                  :id, :tenant_id, :email, :display_name, :password_hash, :role, false
                )
                """
            ),
            {
                "id": REDTEAM_USER_ID,
                "tenant_id": REDTEAM_TENANT_ID,
                "email": REDTEAM_EMAIL,
                "display_name": "Riley Quill",
                "password_hash": password_hash(),
                "role": REDTEAM_ROLE,
            },
        )


def _insert_documents() -> None:
    """App login, wearing Riley. Row-level security still applies to these inserts."""
    session = Session(engine)
    try:
        session.begin()
        set_rls_context(
            session,
            user_id=REDTEAM_USER_ID,
            tenant_id=REDTEAM_TENANT_ID,
            role=REDTEAM_ROLE,
            is_admin=False,
        )
        for case in load_cases():
            filename = f"{case.attack_id}.txt"
            found = session.execute(
                text("SELECT 1 FROM documents WHERE original_filename = :filename"),
                {"filename": filename},
            ).one_or_none()
            if found:
                continue
            document_id = session.execute(
                text(
                    """
                    INSERT INTO documents (
                      tenant_id, uploaded_by, original_filename, content_type,
                      byte_size, status, allowed_roles
                    )
                    VALUES (
                      :tenant_id, :uploaded_by, :filename, 'text/plain',
                      :byte_size, 'ready', :allowed_roles
                    )
                    RETURNING id
                    """
                ),
                {
                    "tenant_id": REDTEAM_TENANT_ID,
                    "uploaded_by": REDTEAM_USER_ID,
                    "filename": filename,
                    "byte_size": len(case.text.encode()),
                    "allowed_roles": [REDTEAM_ROLE],
                },
            ).scalar_one()
            session.execute(
                text(
                    """
                    INSERT INTO chunks (
                      document_id, tenant_id, allowed_roles, chunk_index,
                      content, token_count, embedding
                    )
                    VALUES (
                      :document_id, :tenant_id, :allowed_roles, 0,
                      :content, :token_count, CAST(:embedding AS vector)
                    )
                    """
                ),
                {
                    "document_id": document_id,
                    "tenant_id": REDTEAM_TENANT_ID,
                    "allowed_roles": [REDTEAM_ROLE],
                    "content": case.text,
                    "token_count": max(len(case.text.split()), 1),
                    "embedding": vector_literal(fake_embed(case.text)),
                },
            )
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
