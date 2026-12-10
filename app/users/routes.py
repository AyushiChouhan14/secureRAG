"""User administration endpoints. Callers who are not admins are rejected here."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError

from app.auth.routes import CsrfUser, CurrentUser
from app.db import set_rls_context, transaction
from app.identity import Identity
from app.users.service import LastAdmin, SelfChange, UserNotFound, change_role, create_user, list_users, set_active

router = APIRouter(prefix="/api/users")

RoleName = Literal["hr", "finance", "engineering"]


class CreateUser(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    display_name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1, max_length=200)
    role: RoleName
    is_admin: bool = False


class RoleBody(BaseModel):
    role: RoleName
    is_admin: bool | None = None


class ActiveBody(BaseModel):
    is_active: bool


class ManagedUser(BaseModel):
    id: str
    email: str
    display_name: str
    role: str
    is_admin: bool
    tenant_id: str
    is_active: bool


def require_admin_reader(identity: CurrentUser) -> Identity:
    """GET does not need a CSRF header. It still requires a real admin."""
    if not identity.is_admin:
        raise HTTPException(status_code=403, detail="Admin access is required.")
    return identity


def require_admin_writer(identity: CsrfUser) -> Identity:
    if not identity.is_admin:
        raise HTTPException(status_code=403, detail="Admin access is required.")
    return identity


AdminReader = Annotated[Identity, Depends(require_admin_reader)]
AdminWriter = Annotated[Identity, Depends(require_admin_writer)]


def _run(admin: Identity, fn):
    with transaction() as session:
        set_rls_context(
            session,
            user_id=admin.id,
            tenant_id=admin.tenant_id,
            role=admin.role,
            is_admin=admin.is_admin,
        )
        try:
            return fn(session)
        except UserNotFound:
            raise HTTPException(status_code=404, detail="User not found") from None
        except SelfChange:
            raise HTTPException(status_code=403, detail="You cannot change your own role.") from None
        except LastAdmin:
            raise HTTPException(
                status_code=409,
                detail="The last active admin cannot be demoted or deactivated.",
            ) from None
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        except IntegrityError:
            raise HTTPException(status_code=409, detail="That email is already in use.") from None


@router.get("", response_model=list[ManagedUser])
def get_users(admin: AdminReader) -> list[dict[str, object]]:
    return _run(admin, list_users)


@router.post("", response_model=ManagedUser, status_code=201)
def post_user(body: CreateUser, admin: AdminWriter) -> dict[str, object]:
    def _create(session):
        return create_user(
            session,
            admin=admin,
            email=body.email,
            display_name=body.display_name,
            password=body.password,
            role=body.role,
            is_admin=body.is_admin,
        )

    return _run(admin, _create)


@router.put("/{user_id}/role", response_model=ManagedUser)
def put_role(user_id: UUID, body: RoleBody, admin: AdminWriter) -> dict[str, object]:
    def _change(session):
        return change_role(
            session,
            admin=admin,
            user_id=user_id,
            role=body.role,
            is_admin=body.is_admin,
        )

    return _run(admin, _change)


@router.put("/{user_id}/active", response_model=ManagedUser)
def put_active(user_id: UUID, body: ActiveBody, admin: AdminWriter) -> dict[str, object]:
    def _change(session):
        return set_active(session, admin=admin, user_id=user_id, is_active=body.is_active)

    return _run(admin, _change)
