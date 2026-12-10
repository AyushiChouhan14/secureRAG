"""In-memory login limiter.

Counts live in this process only. They disappear on restart and are not shared
if more than one worker is running. v1 runs a single worker for that reason.
The client address is the socket peer. X-Forwarded-For is ignored, because a
caller can put any address they like in that header.
"""

import time
from collections import defaultdict

_hits: dict[str, list[float]] = defaultdict(list)


def reset_login_rates() -> None:
    _hits.clear()


def login_is_limited(ip: str, email: str, *, limit: int, window_seconds: int) -> bool:
    """Record this attempt and report whether the caller is over the limit."""
    now = time.monotonic()
    limited = False
    for key in (f"ip:{ip}", f"email:{email.lower()}"):
        recent = [stamp for stamp in _hits[key] if now - stamp < window_seconds]
        if len(recent) >= limit:
            limited = True
        recent.append(now)
        _hits[key] = recent
    return limited
