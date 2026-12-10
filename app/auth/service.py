"""Check a password, open a session, and load who is calling from the database.

Role and tenant are read from the users table after the token is verified.
Anything the browser sent about role or tenant is not an input to this module.
"""

import ipaddress
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import jwt
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth.tokens import decode_session_token, encode_session_token
from app.config import get_settings
from app.db import set_rls_context
from app.identity import Identity
from app.passwords import dummy_hash, verify_password


@dataclass(frozen=True)
class LoginSuccess:
    token: str
    csrf_token: str
    identity: Identity


def _inet_or_none(value: str | None) -> str | None:
    """Store a real IP address. Hostnames such as the test client's are left empty."""
    if not value:
        return None
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return None
    return value


def _write_audit(session: Session, *, action: str, outcome: str, user_id: UUID, ip: str | None) -> None:
    """Audit rows store the action, never a password, hash, or document body."""
    session.execute(
        text(
            """
            INSERT INTO audit_events (tenant_id, actor_user_id, action, outcome, ip, detail)
            VALUES (app.current_tenant_id(), :actor, :action, :outcome, CAST(:ip AS inet), '{}'::jsonb)
            """
        ),
        {"actor": user_id, "action": action, "outcome": outcome, "ip": _inet_or_none(ip)},
    )


def _load_identity(session: Session, user_id: UUID) -> Identity | None:
    row = (
        session.execute(
            text(
                """
            SELECT
              u.id, u.tenant_id, u.email, u.display_name, u.role, u.is_admin, u.is_active,
              t.name AS tenant_name
            FROM users AS u
            JOIN tenants AS t ON t.id = u.tenant_id
            WHERE u.id = :user_id
              AND u.tenant_id = app.current_tenant_id()
            """
            ),
            {"user_id": user_id},
        )
        .mappings()
        .one_or_none()
    )
    if row is None or not row["is_active"]:
        return None
    return Identity(
        id=row["id"],
        tenant_id=row["tenant_id"],
        email=row["email"],
        display_name=row["display_name"],
        role=row["role"],
        is_admin=row["is_admin"],
        tenant_name=row["tenant_name"],
    )


def authenticate(
    session: Session,
    *,
    email: str,
    password: str,
    ip: str | None,
    user_agent: str | None,
) -> LoginSuccess | None:
    """Return a session when the email and password match an active user.

    Unknown email, bad password, and inactive user all look the same to the caller.
    The password is never written to the audit row.
    """
    looked_up = (
        session.execute(
            text(
                """
            SELECT user_id, tenant_id, password_hash, is_active
            FROM app.lookup_login(:email)
            """
            ),
            {"email": email.strip().lower()},
        )
        .mappings()
        .one_or_none()
    )

    if looked_up is None:
        verify_password(password, dummy_hash().decode("ascii"))
        return None

    password_ok = verify_password(password, looked_up["password_hash"])
    # Identity for the rest of this transaction comes from the lookup, not the client.
    set_rls_context(
        session,
        user_id=looked_up["user_id"],
        tenant_id=looked_up["tenant_id"],
        is_admin=False,
    )
    if not password_ok or not looked_up["is_active"]:
        _write_audit(session, action="login_failure", outcome="denied", user_id=looked_up["user_id"], ip=ip)
        return None

    identity = _load_identity(session, looked_up["user_id"])
    if identity is None:
        _write_audit(session, action="login_failure", outcome="denied", user_id=looked_up["user_id"], ip=ip)
        return None

    # The role we just loaded is what RLS will use. Set it before inserting the session.
    set_rls_context(session, role=identity.role, is_admin=identity.is_admin)
    session_id = uuid4()
    csrf_token = secrets.token_urlsafe(32)
    settings = get_settings()
    expires_at = datetime.now(UTC) + timedelta(minutes=settings.jwt_ttl_minutes)
    session.execute(
        text(
            """
            INSERT INTO sessions (id, user_id, tenant_id, csrf_token, expires_at, ip, user_agent)
            VALUES (
              :id, :user_id, :tenant_id, :csrf_token, :expires_at,
              CAST(:ip AS inet), :user_agent
            )
            """
        ),
        {
            "id": session_id,
            "user_id": identity.id,
            "tenant_id": identity.tenant_id,
            "csrf_token": csrf_token,
            "expires_at": expires_at,
            "ip": _inet_or_none(ip),
            "user_agent": (user_agent or "")[:300],
        },
    )
    _write_audit(session, action="login_success", outcome="allowed", user_id=identity.id, ip=ip)
    token = encode_session_token(user_id=identity.id, session_id=session_id)
    return LoginSuccess(token=token, csrf_token=csrf_token, identity=identity)


def load_session_identity(session: Session, token: str) -> tuple[Identity, str] | None:
    """Verify the token, then load the user from the database.

    Returns the identity and the session's CSRF token. The role in the result
    is the role column, not a claim from the token.
    """
    try:
        user_id, session_id = decode_session_token(token)
    except (KeyError, ValueError, jwt.PyJWTError):
        return None

    # Tenant is not in the token. The session row tells us, after the signature check.
    set_rls_context(session, user_id=user_id, session_id=session_id)
    stored = (
        session.execute(
            text(
                """
            SELECT id, user_id, tenant_id, csrf_token
            FROM sessions
            WHERE id = :session_id
              AND user_id = :user_id
              AND revoked_at IS NULL
              AND expires_at > now()
            """
            ),
            {"session_id": session_id, "user_id": user_id},
        )
        .mappings()
        .one_or_none()
    )
    if stored is None:
        return None

    set_rls_context(session, tenant_id=stored["tenant_id"], user_id=user_id, session_id=session_id)
    identity = _load_identity(session, user_id)
    if identity is None:
        session.execute(
            text(
                """
                UPDATE sessions
                SET revoked_at = now()
                WHERE id = :session_id AND user_id = :user_id
                """
            ),
            {"session_id": session_id, "user_id": user_id},
        )
        return None
    set_rls_context(session, role=identity.role, is_admin=identity.is_admin)
    return identity, stored["csrf_token"]


def revoke_current_session(session: Session, *, user_id: UUID, session_id: UUID) -> None:
    session.execute(
        text(
            """
            UPDATE sessions
            SET revoked_at = now()
            WHERE id = :session_id
              AND user_id = :user_id
              AND revoked_at IS NULL
            """
        ),
        {"session_id": session_id, "user_id": user_id},
    )
