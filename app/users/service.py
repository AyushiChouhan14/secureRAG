"""Create people and change their role or active flag.

tenant_id always comes from the signed-in admin. A tenant id in the request is not read.
The last-active-admin rule is one SQL statement so two overlapping requests cannot
remove both admins.
"""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.identity import Identity
from app.passwords import hash_password


class UserNotFound(Exception):
    pass


class LastAdmin(Exception):
    pass


class SelfChange(Exception):
    pass


def _row_to_dict(row: object) -> dict[str, object]:
    mapping = row._mapping  # type: ignore[attr-defined]
    return {
        "id": str(mapping["id"]),
        "email": mapping["email"],
        "display_name": mapping["display_name"],
        "role": mapping["role"],
        "is_admin": mapping["is_admin"],
        "tenant_id": str(mapping["tenant_id"]),
        "is_active": mapping["is_active"],
    }


_PUBLIC_COLUMNS = """
  id, email, display_name, role, is_admin, tenant_id, is_active
"""


def list_users(session: Session) -> list[dict[str, object]]:
    rows = session.execute(
        text(
            f"""
            SELECT {_PUBLIC_COLUMNS}
            FROM users
            WHERE tenant_id = app.current_tenant_id()
            ORDER BY email
            """
        )
    )
    return [_row_to_dict(row) for row in rows]


def create_user(
    session: Session,
    *,
    admin: Identity,
    email: str,
    display_name: str,
    password: str,
    role: str,
    is_admin: bool,
) -> dict[str, object]:
    password_hash = hash_password(password)
    cleaned_name = display_name.strip()
    if not cleaned_name:
        raise ValueError("Display name is required.")
    row = session.execute(
        text(
            f"""
            INSERT INTO users (tenant_id, email, display_name, password_hash, role, is_admin)
            VALUES (:tenant_id, :email, :display_name, :password_hash, :role, :is_admin)
            RETURNING {_PUBLIC_COLUMNS}
            """
        ),
        {
            "tenant_id": admin.tenant_id,
            "email": email.strip().lower(),
            "display_name": cleaned_name,
            "password_hash": password_hash,
            "role": role,
            "is_admin": is_admin,
        },
    ).one()
    return _row_to_dict(row)


def _require_visible(session: Session, user_id: UUID) -> None:
    found = session.execute(
        text("SELECT id FROM users WHERE id = :user_id"),
        {"user_id": user_id},
    ).one_or_none()
    if found is None:
        raise UserNotFound


def change_role(
    session: Session,
    *,
    admin: Identity,
    user_id: UUID,
    role: str,
    is_admin: bool | None,
) -> dict[str, object]:
    if user_id == admin.id:
        raise SelfChange
    _require_visible(session, user_id)
    updated = session.execute(
        text(
            f"""
            UPDATE users AS target
            SET role = :role, updated_at = now()
            WHERE target.id = :user_id
              AND target.tenant_id = app.current_tenant_id()
              AND target.id <> app.current_user_id()
            RETURNING {_PUBLIC_COLUMNS}
            """
        ),
        {"user_id": user_id, "role": role},
    ).one_or_none()
    if updated is None:
        raise UserNotFound
    if is_admin is None:
        return _row_to_dict(updated)
    return set_admin_flag(session, admin=admin, user_id=user_id, is_admin=is_admin)


def set_admin_flag(session: Session, *, admin: Identity, user_id: UUID, is_admin: bool) -> dict[str, object]:
    """Grant or remove the admin flag. Removing it from the last admin changes nothing."""
    if user_id == admin.id:
        raise SelfChange
    _require_visible(session, user_id)
    if is_admin:
        updated = session.execute(
            text(
                f"""
                UPDATE users
                SET is_admin = true, updated_at = now()
                WHERE id = :user_id
                  AND tenant_id = app.current_tenant_id()
                  AND id <> app.current_user_id()
                RETURNING {_PUBLIC_COLUMNS}
                """
            ),
            {"user_id": user_id},
        ).one_or_none()
    else:
        # The count is inside the UPDATE, so two parallel demotions cannot both succeed.
        updated = session.execute(
            text(
                f"""
                UPDATE users AS target
                SET is_admin = false, updated_at = now()
                WHERE target.id = :user_id
                  AND target.tenant_id = app.current_tenant_id()
                  AND target.id <> app.current_user_id()
                  AND (
                    NOT target.is_admin
                    OR (
                      SELECT count(*) FROM users AS other
                      WHERE other.tenant_id = target.tenant_id
                        AND other.is_admin
                        AND other.is_active
                    ) > 1
                  )
                RETURNING {_PUBLIC_COLUMNS}
                """
            ),
            {"user_id": user_id},
        ).one_or_none()
    if updated is None:
        if is_admin:
            raise UserNotFound
        raise LastAdmin
    return _row_to_dict(updated)


def set_active(session: Session, *, admin: Identity, user_id: UUID, is_active: bool) -> dict[str, object]:
    _require_visible(session, user_id)
    if is_active:
        updated = session.execute(
            text(
                f"""
                UPDATE users
                SET is_active = true, updated_at = now()
                WHERE id = :user_id AND tenant_id = app.current_tenant_id()
                RETURNING {_PUBLIC_COLUMNS}
                """
            ),
            {"user_id": user_id},
        ).one_or_none()
    else:
        updated = session.execute(
            text(
                f"""
                UPDATE users AS target
                SET is_active = false, updated_at = now()
                WHERE target.id = :user_id
                  AND target.tenant_id = app.current_tenant_id()
                  AND (
                    NOT (target.is_admin AND target.is_active)
                    OR (
                      SELECT count(*) FROM users AS other
                      WHERE other.tenant_id = target.tenant_id
                        AND other.is_admin
                        AND other.is_active
                    ) > 1
                  )
                RETURNING {_PUBLIC_COLUMNS}
                """
            ),
            {"user_id": user_id},
        ).one_or_none()
        if updated is not None:
            session.execute(
                text("SELECT app.revoke_user_sessions(:user_id)"),
                {"user_id": user_id},
            )
    if updated is None:
        raise LastAdmin
    return _row_to_dict(updated)
