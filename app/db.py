"""Database connections and the per-request row-level-security context.

The third argument to set_config is true, so the setting lasts for this
transaction only. When the transaction ends, the connection can go back in the
pool without still wearing the previous user's company.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import get_settings

settings = get_settings()
engine = create_engine(settings.database_url, pool_pre_ping=True)


def assert_safe_runtime_role(db: Engine) -> None:
    """Refuse to run if this login could skip row level security.

    A superuser skips RLS even when FORCE ROW LEVEL SECURITY is set.
    The table owner skips it unless FORCE is set. We require both: not a
    superuser, and not the owner of the chunks table.
    """
    with db.connect() as connection:
        row = connection.execute(
            text(
                """
                SELECT
                  r.rolsuper,
                  r.rolbypassrls,
                  EXISTS (
                    SELECT 1
                    FROM pg_class AS c
                    JOIN pg_namespace AS n ON n.oid = c.relnamespace
                    WHERE n.nspname = 'public'
                      AND c.relname = 'chunks'
                      AND c.relowner = r.oid
                  ) AS owns_chunks
                FROM pg_roles AS r
                WHERE r.rolname = current_user
                """
            )
        ).one()
    if row.rolsuper or row.rolbypassrls or row.owns_chunks:
        raise SystemExit(
            "DATABASE_URL must be securerag_app: not a superuser, not BYPASSRLS, and not the owner of the tables."
        )


def assert_provider_allowed(provider: str) -> None:
    """mock_gullible is only called by the sandbox red-team runner, never from here."""
    if provider == "mock_gullible":
        raise SystemExit(
            "LLM_PROVIDER=mock_gullible is not allowed. Secure chat cannot be switched into the gullible model."
        )
    if provider not in {"mock_safe", "ollama"}:
        raise SystemExit("LLM_PROVIDER must be mock_safe or ollama.")


def assert_secret(secret: str) -> None:
    if len(secret) < 32 or secret.startswith("change_me"):
        raise SystemExit("Set APP_SECRET_KEY to a random string of at least 32 characters.")


def set_rls_context(
    session: Session,
    *,
    user_id: UUID | None = None,
    tenant_id: UUID | None = None,
    role: str | None = None,
    is_admin: bool | None = None,
    session_id: UUID | None = None,
) -> None:
    """Set the caller's identity for this transaction. Values come from the database."""
    pairs: list[tuple[str, str]] = []
    if user_id is not None:
        pairs.append(("app.user_id", str(user_id)))
    if tenant_id is not None:
        pairs.append(("app.tenant_id", str(tenant_id)))
    if role is not None:
        pairs.append(("app.role", role))
    if is_admin is not None:
        pairs.append(("app.is_admin", "true" if is_admin else "false"))
    if session_id is not None:
        pairs.append(("app.session_id", str(session_id)))
    for key, value in pairs:
        session.execute(text("SELECT set_config(:key, :value, true)"), {"key": key, "value": value})


@contextmanager
def transaction() -> Iterator[Session]:
    """One transaction. Commit on success, roll back on any error."""
    session = Session(engine)
    try:
        session.begin()
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
