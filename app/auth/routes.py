"""HTTP login, logout, and /me."""

import secrets
from typing import Annotated

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.auth.service import authenticate, load_session_identity, revoke_current_session
from app.auth.tokens import decode_session_token
from app.config import get_settings
from app.db import set_rls_context, transaction
from app.identity import Identity
from app.rate_limit import login_is_limited

router = APIRouter(prefix="/api")

SESSION_COOKIE = "securerag_session"
CSRF_COOKIE = "csrf_token"
CSRF_HEADER = "x-csrf-token"


class LoginBody(BaseModel):
    """Email and password. Extra fields, including role and tenant_id, are ignored."""

    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=1000)


class UserOut(BaseModel):
    id: str
    email: str
    display_name: str
    role: str
    is_admin: bool
    tenant_id: str
    tenant_name: str


class LoginOut(BaseModel):
    user: UserOut
    csrf_token: str


def _client_ip(request: Request) -> str:
    if request.client is None:
        return "unknown"
    return request.client.host


def _public(identity: Identity) -> UserOut:
    return UserOut(
        id=str(identity.id),
        email=identity.email,
        display_name=identity.display_name,
        role=identity.role,
        is_admin=identity.is_admin,
        tenant_id=str(identity.tenant_id),
        tenant_name=identity.tenant_name,
    )


def _set_cookies(response: Response, *, token: str, csrf_token: str) -> None:
    settings = get_settings()
    max_age = settings.jwt_ttl_minutes * 60
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        max_age=max_age,
        path="/",
    )
    # Not httpOnly: the browser script copies this into the CSRF header.
    # The value that matters is the one stored on the session row.
    response.set_cookie(
        key=CSRF_COOKIE,
        value=csrf_token,
        httponly=False,
        samesite="lax",
        secure=settings.cookie_secure,
        max_age=max_age,
        path="/",
    )


def _clear_cookies(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


def get_current_identity(request: Request) -> Identity:
    """Load the caller. Raises 401 when the cookie is missing, forged, or revoked."""
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    with transaction() as session:
        loaded = load_session_identity(session, token)
        if loaded is None:
            raise HTTPException(status_code=401, detail="Not authenticated")
        identity, csrf_token = loaded
        request.state.identity = identity
        request.state.csrf_token = csrf_token
        request.state.session_token = token
        return identity


CurrentUser = Annotated[Identity, Depends(get_current_identity)]


def require_csrf(request: Request, identity: CurrentUser) -> Identity:
    """POST, PUT, and DELETE must send the session's CSRF token in a header.

    A foreign site can cause the browser to send the cookie. It cannot read the
    token, so it cannot set this header.
    """
    header = request.headers.get(CSRF_HEADER, "")
    expected = getattr(request.state, "csrf_token", "")
    # compare_digest leaks the length when the strings differ in length, and
    # raises in some versions. Match the length first, then compare the bytes.
    matches = len(header) == len(expected) and secrets.compare_digest(header, expected)
    if not matches:
        raise HTTPException(status_code=403, detail="CSRF check failed")
    return identity


CsrfUser = Annotated[Identity, Depends(require_csrf)]


@router.post("/login", response_model=LoginOut)
def login(body: LoginBody, request: Request, response: Response) -> LoginOut:
    settings = get_settings()
    if login_is_limited(
        _client_ip(request),
        body.email,
        limit=settings.login_rate_limit,
        window_seconds=settings.login_rate_window_seconds,
    ):
        raise HTTPException(status_code=429, detail="Too many login attempts. Try again later.")

    with transaction() as session:
        result = authenticate(
            session,
            email=body.email,
            password=body.password,
            ip=_client_ip(request),
            user_agent=request.headers.get("user-agent"),
        )
    if result is None:
        raise HTTPException(status_code=401, detail="Invalid email or password")

    _set_cookies(response, token=result.token, csrf_token=result.csrf_token)
    return LoginOut(user=_public(result.identity), csrf_token=result.csrf_token)


@router.post("/logout")
def logout(identity: CsrfUser, request: Request, response: Response) -> dict[str, bool]:
    token = request.cookies.get(SESSION_COOKIE, "")
    try:
        user_id, session_id = decode_session_token(token)
    except (KeyError, ValueError, jwt.PyJWTError):
        _clear_cookies(response)
        raise HTTPException(status_code=401, detail="Not authenticated") from None
    if user_id != identity.id:
        raise HTTPException(status_code=401, detail="Not authenticated")
    with transaction() as session:
        set_rls_context(
            session,
            user_id=identity.id,
            tenant_id=identity.tenant_id,
            role=identity.role,
            is_admin=identity.is_admin,
            session_id=session_id,
        )
        revoke_current_session(session, user_id=identity.id, session_id=session_id)
    _clear_cookies(response)
    return {"ok": True}


@router.get("/me", response_model=UserOut)
def me(identity: CurrentUser) -> UserOut:
    return _public(identity)
