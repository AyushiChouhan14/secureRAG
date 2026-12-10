"""Password hashing. bcrypt silently ignores bytes after the first 72, so we reject those."""

import bcrypt

MIN_LENGTH = 10
MAX_BYTES = 72
_dummy: bytes | None = None


def password_bytes(password: str) -> bytes | None:
    """Return the encoded password, or None when it is outside the rules."""
    raw = password.encode("utf-8")
    if len(password) < MIN_LENGTH or len(raw) > MAX_BYTES:
        return None
    return raw


def hash_password(password: str) -> str:
    raw = password_bytes(password)
    if raw is None:
        raise ValueError("Password must be 10 to 72 bytes.")
    hashed = bcrypt.hashpw(raw, bcrypt.gensalt(rounds=12))
    return hashed.decode("ascii")


def dummy_hash() -> bytes:
    """A real bcrypt hash used when the email does not exist, so the check still takes time."""
    global _dummy
    if _dummy is None:
        _dummy = bcrypt.hashpw(b"not-a-real-password", bcrypt.gensalt(rounds=12))
    return _dummy


def verify_password(password: str, stored_hash: str) -> bool:
    raw = password_bytes(password)
    if raw is None:
        # Still spend a bcrypt check so a too-long password is not a fast signal.
        bcrypt.checkpw(b"not-a-real-password", dummy_hash())
        return False
    try:
        return bcrypt.checkpw(raw, stored_hash.encode("ascii"))
    except ValueError:
        return False
