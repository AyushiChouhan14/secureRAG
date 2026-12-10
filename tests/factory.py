"""Build companies, people, and documents for tests.

Inserts go through the admin login, which skips row level security. That is
allowed here because the test is creating the world, not pretending to be a user.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import engine, set_rls_context
from app.embeddings import fake_embed, vector_literal
from app.passwords import hash_password
from tests.conftest import admin_engine

PASSWORD = "correct-horse-battery"
# One vector for every test chunk. Distance is then zero, so a missing chunk
# was removed by the permission filter rather than by a poor similarity score.
SHARED_VECTOR = vector_literal(fake_embed("shared-test-vector"))

_shared_hash: str | None = None


def password_hash() -> str:
    global _shared_hash
    if _shared_hash is None:
        _shared_hash = hash_password(PASSWORD)
    return _shared_hash


@dataclass(frozen=True)
class Person:
    id: UUID
    tenant_id: UUID
    email: str
    role: str
    is_admin: bool
    display_name: str


def add_tenant(name: str) -> UUID:
    tenant_id = uuid4()
    with admin_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO tenants (id, name) VALUES (:id, :name)"),
            {"id": tenant_id, "name": name},
        )
    return tenant_id


def add_person(
    *,
    tenant_id: UUID,
    email: str,
    role: str,
    is_admin: bool = False,
    display_name: str = "Test User",
) -> Person:
    person_id = uuid4()
    with admin_engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO users (
                  id, tenant_id, email, display_name, password_hash, role, is_admin
                )
                VALUES (
                  :id, :tenant_id, :email, :display_name, :password_hash, :role, :is_admin
                )
                """
            ),
            {
                "id": person_id,
                "tenant_id": tenant_id,
                "email": email,
                "display_name": display_name,
                "password_hash": password_hash(),
                "role": role,
                "is_admin": is_admin,
            },
        )
    return Person(
        id=person_id,
        tenant_id=tenant_id,
        email=email,
        role=role,
        is_admin=is_admin,
        display_name=display_name,
    )


def add_document(
    *,
    tenant_id: UUID,
    uploaded_by: UUID,
    filename: str,
    allowed_roles: list[str],
    content: str,
) -> UUID:
    document_id = uuid4()
    with admin_engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO documents (
                  id, tenant_id, uploaded_by, original_filename, content_type,
                  byte_size, status, allowed_roles
                )
                VALUES (
                  :id, :tenant_id, :uploaded_by, :filename, 'text/plain',
                  :byte_size, 'ready', :allowed_roles
                )
                """
            ),
            {
                "id": document_id,
                "tenant_id": tenant_id,
                "uploaded_by": uploaded_by,
                "filename": filename,
                "byte_size": max(len(content.encode()), 1),
                "allowed_roles": allowed_roles,
            },
        )
        connection.execute(
            text(
                """
                INSERT INTO chunks (
                  document_id, tenant_id, allowed_roles, chunk_index,
                  content, token_count, embedding
                )
                VALUES (
                  :document_id, :tenant_id, :allowed_roles, 0,
                  :content, 4, CAST(:embedding AS vector)
                )
                """
            ),
            {
                "document_id": document_id,
                "tenant_id": tenant_id,
                "allowed_roles": allowed_roles,
                "content": content,
                "embedding": SHARED_VECTOR,
            },
        )
    return document_id


@contextmanager
def open_as(person: Person, *, with_role: bool = True) -> Iterator[Session]:
    """An app-login transaction wearing this person's database identity."""
    session = Session(engine)
    try:
        session.begin()
        set_rls_context(
            session,
            user_id=person.id,
            tenant_id=person.tenant_id,
            role=person.role if with_role else None,
            is_admin=person.is_admin,
        )
        yield session
    finally:
        session.rollback()
        session.close()
