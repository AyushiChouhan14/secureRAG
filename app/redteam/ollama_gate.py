"""Allow Ollama only on a loopback address. A remote host is refused."""

from urllib.parse import urlparse

import httpx

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def require_loopback(url: str) -> str:
    """Return the URL when its host is loopback. Otherwise raise ValueError."""
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or host not in LOOPBACK_HOSTS:
        raise ValueError(f"Ollama host {host or '(missing)'} is not a loopback address.")
    return url.rstrip("/")


def probe_ollama(url: str, model: str) -> tuple[bool, str]:
    """See whether loopback Ollama has the configured model. Do not swap in another model."""
    try:
        base = require_loopback(url)
    except ValueError as exc:
        return False, str(exc)
    try:
        response = httpx.get(f"{base}/api/tags", timeout=2.0)
    except httpx.HTTPError:
        return False, "Ollama did not respond on the loopback address."
    if response.status_code != 200:
        return False, f"Ollama returned HTTP {response.status_code}."
    try:
        installed = [item.get("name", "") for item in response.json().get("models", [])]
    except ValueError:
        return False, "Ollama did not return a model list."
    if model not in installed:
        return (
            False,
            "Ollama is on loopback, but the configured model is not installed. No other model was substituted.",
        )
    return True, "The configured Ollama model responded on the loopback address."
