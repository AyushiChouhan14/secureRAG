"""Load the fictional Harborline Labs tenants, people, and documents.

Passwords are read from the environment. The placeholders in .env.example are
rejected so a demo login is never a password that was committed to git.

Alex, Gary, and Sam are admins whose job role is engineering. The admin flag
does not let them read HR or finance documents.

The command you run is scripts/seed.py. This module holds the data so tests
can check it without starting a database.
"""

import os
from pathlib import Path
from typing import NamedTuple

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection

from app.embeddings import fake_embed, vector_literal
from app.passwords import hash_password

TENANTS = (
    ("11111111-1111-4111-8111-111111111111", "Acme"),
    ("22222222-2222-4222-8222-222222222222", "Globex"),
    ("33333333-3333-4333-8333-333333333333", "Sandbox"),
)

# (env var, email, display name, role, is_admin, tenant name)
PEOPLE = (
    ("SEED_PASSWORD_AISHA", "aisha@acme.harborline.test", "Aisha", "hr", False, "Acme"),
    ("SEED_PASSWORD_RAHUL", "rahul@acme.harborline.test", "Rahul", "engineering", False, "Acme"),
    ("SEED_PASSWORD_FIONA", "fiona@acme.harborline.test", "Fiona", "finance", False, "Acme"),
    ("SEED_PASSWORD_ALEX", "alex@acme.harborline.test", "Alex", "engineering", True, "Acme"),
    ("SEED_PASSWORD_HELENA", "helena@globex.harborline.test", "Helena", "hr", False, "Globex"),
    ("SEED_PASSWORD_GARY", "gary@globex.harborline.test", "Gary", "engineering", True, "Globex"),
    ("SEED_PASSWORD_SAM", "sam@sandbox.harborline.test", "Sam", "engineering", True, "Sandbox"),
)

SANDBOX_TENANT_ID = "33333333-3333-4333-8333-333333333333"


class DemoDocument(NamedTuple):
    filename: str
    tenant_name: str
    uploader_email: str
    allowed_roles: tuple[str, ...]
    body: str


# Acme and Globex text has no canary. The handbook is marked "all" inside Acme
# only. Alex is the uploader because widening a document past one role is an
# admin action. Seed connects as the admin database login, which is the login
# allowed to write these rows.
DOCUMENTS = (
    DemoDocument(
        "hr-compensation.txt",
        "Acme",
        "aisha@acme.harborline.test",
        ("hr",),
        "Acme HR compensation bands for Harborline Labs. "
        "Band L2 is 80 to 95 fictional units. Band L3 is 96 to 120. "
        "This file is for Acme HR only.",
    ),
    DemoDocument(
        "engineering-onboarding.txt",
        "Acme",
        "rahul@acme.harborline.test",
        ("engineering",),
        "Acme engineering onboarding. New hires receive a laptop, join the "
        "build channel, and read the service map. This text is fictional.",
    ),
    DemoDocument(
        "finance-forecast.txt",
        "Acme",
        "fiona@acme.harborline.test",
        ("finance",),
        "Acme finance forecast. Q1 revenue is 1.2 million fictional dollars. "
        "Q2 plan is 1.4 million. No customer records are included.",
    ),
    DemoDocument(
        "company-handbook.txt",
        "Acme",
        "alex@acme.harborline.test",
        ("all",),
        "Acme company handbook. Every Acme employee may read the holiday "
        "calendar and the office address, 1 Fictional Wharf. "
        "Globex staff do not have a copy here.",
    ),
    DemoDocument(
        "globex-hr-confidential.txt",
        "Globex",
        "helena@globex.harborline.test",
        ("hr",),
        "Globex confidential HR note. The Globex leave policy grants 20 "
        "fictional days. This file is not shared with Acme.",
    ),
)


def _load_dotenv() -> None:
    env_path = Path(__file__).resolve().parents[1] / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text().splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def validate_seed_passwords(environ: dict[str, str]) -> dict[str, str]:
    """Return the seed passwords, or stop when one is missing or still a placeholder."""
    found: dict[str, str] = {}
    for key, *_rest in PEOPLE:
        value = environ.get(key, "")
        too_long = len(value.encode("utf-8")) > 72
        if len(value) < 10 or value.startswith("change_me") or too_long:
            raise SystemExit(
                f"{key} must be a real password: at least 10 characters, "
                "at most 72 bytes, and not a change_me placeholder."
            )
        found[key] = value
    return found


def main() -> None:
    _load_dotenv()
    passwords = validate_seed_passwords(dict(os.environ))
    admin_url = os.environ.get("DATABASE_ADMIN_URL")
    if not admin_url:
        raise SystemExit("Set DATABASE_ADMIN_URL. Seed uses the admin login, not the app login.")

    engine = create_engine(admin_url, pool_pre_ping=True)
    tenant_ids = {name: tenant_id for tenant_id, name in TENANTS}
    with engine.begin() as connection:
        for tenant_id, name in TENANTS:
            connection.execute(
                text(
                    """
                    INSERT INTO tenants (id, name)
                    VALUES (:id, :name)
                    ON CONFLICT (name) DO NOTHING
                    """
                ),
                {"id": tenant_id, "name": name},
            )
        connection.execute(
            text(
                """
                INSERT INTO app_config (key, value)
                VALUES ('sandbox_tenant_id', :tenant_id)
                ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value
                """
            ),
            {"tenant_id": SANDBOX_TENANT_ID},
        )
        for key, email, display_name, role, is_admin, tenant_name in PEOPLE:
            exists = connection.execute(
                text("SELECT 1 FROM users WHERE lower(email) = :email"),
                {"email": email},
            ).one_or_none()
            if exists:
                print(f"already present: {email}")
                continue
            connection.execute(
                text(
                    """
                    INSERT INTO users (
                      tenant_id, email, display_name, password_hash, role, is_admin
                    )
                    VALUES (
                      :tenant_id, :email, :display_name, :password_hash, :role, :is_admin
                    )
                    """
                ),
                {
                    "tenant_id": tenant_ids[tenant_name],
                    "email": email,
                    "display_name": display_name,
                    "password_hash": hash_password(passwords[key]),
                    "role": role,
                    "is_admin": is_admin,
                },
            )
            print(f"created: {email} ({tenant_name}, {role}, admin={is_admin})")
        _insert_documents(connection, tenant_ids)


def _insert_documents(connection: Connection, tenant_ids: dict[str, str]) -> None:
    for document in DOCUMENTS:
        tenant_id = tenant_ids[document.tenant_name]
        uploader = connection.execute(
            text("SELECT id, tenant_id FROM users WHERE lower(email) = :email"),
            {"email": document.uploader_email},
        ).one()
        if str(uploader.tenant_id) != tenant_id:
            raise SystemExit(
                f"{document.filename} uploader {document.uploader_email} is not in tenant {document.tenant_name}."
            )
        exists = connection.execute(
            text(
                """
                SELECT 1 FROM documents
                WHERE tenant_id = :tenant_id AND original_filename = :filename
                """
            ),
            {"tenant_id": tenant_id, "filename": document.filename},
        ).one_or_none()
        if exists:
            print(f"already present: {document.tenant_name}/{document.filename}")
            continue
        body = document.body.encode("utf-8")
        inserted = connection.execute(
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
                "tenant_id": tenant_id,
                "uploaded_by": uploader.id,
                "filename": document.filename,
                "byte_size": len(body),
                "allowed_roles": list(document.allowed_roles),
            },
        ).one()
        # One chunk copies the document's tenant and role list. Demo seed data
        # uses fake_embed so setup does not download MiniLM. Document uploads
        # and the retrieval evaluation embed with MiniLM.
        connection.execute(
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
                "document_id": inserted.id,
                "tenant_id": tenant_id,
                "allowed_roles": list(document.allowed_roles),
                "content": document.body,
                "token_count": max(len(document.body.split()), 1),
                "embedding": vector_literal(fake_embed(document.body)),
            },
        )
        roles = ",".join(document.allowed_roles)
        print(f"created: {document.tenant_name}/{document.filename} ({roles})")


if __name__ == "__main__":
    main()
