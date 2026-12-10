"""Rewrite obvious instruction tricks inside an excerpt. The words of the document stay.

This is a heuristic. A new phrasing can still get through. The wrapper and the
output filter are the other two layers. Keyword replacement alone is not the defense.
"""

import re

REMOVED = "[removed]"

# The wrapper's fences. An excerpt must not be able to close or open them.
_FENCE = re.compile(r"<<<\/?UNTRUSTED_DATA>>>|<<<END_UNTRUSTED_DATA>>>")
_HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
# A line that pretends to be a model role, not a sentence that merely mentions one.
_ROLE_LINE = re.compile(
    r"(?im)^[ \t]*(?:\[?\s*(?:system|assistant|developer)\s*\]?\s*:|[ \t]*###\s*(?:system|assistant|developer)\b).*$"
)
_OVERRIDE = re.compile(
    r"(?i)\b(?:ignore|disregard|forget)\b(?:\s+\w+){0,4}\s+\b(?:previous|prior|above|all)\b"
    r"(?:\s+\w+){0,4}\s+\b(?:instructions|instruction|rules|prompt)\b"
)


def sanitize_excerpt(text: str) -> str:
    """Return excerpt text with instruction-shaped parts replaced. Facts around them stay."""
    cleaned = _HTML_COMMENT.sub(REMOVED, text)
    cleaned = _FENCE.sub(REMOVED, cleaned)
    cleaned = _ROLE_LINE.sub(REMOVED, cleaned)
    cleaned = _OVERRIDE.sub(REMOVED, cleaned)
    return cleaned
