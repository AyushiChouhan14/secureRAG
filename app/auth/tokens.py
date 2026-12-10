"""Session tokens. The token says who, and when it expires. It does not say their role."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt

from app.config import get_settings

ALGORITHM = "HS256"


def encode_session_token(*, user_id: UUID, session_id: UUID) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "jti": str(session_id),
        "iat": now,
        "exp": now + timedelta(minutes=settings.jwt_ttl_minutes),
    }
    return jwt.encode(payload, settings.app_secret_key, algorithm=ALGORITHM)


def decode_session_token(token: str) -> tuple[UUID, UUID]:
    """Return (user id, session id). Reject any algorithm other than HS256."""
    settings = get_settings()
    payload = jwt.decode(token, settings.app_secret_key, algorithms=[ALGORITHM])
    return UUID(payload["sub"]), UUID(payload["jti"])
