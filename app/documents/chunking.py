"""Turn extracted text into overlapping chunks.

A token here is one whitespace-separated word. That keeps tests offline.
The real embedding model counts subwords; 200 words is the same order of size
the spec asks for, and CHUNK_TOKENS / CHUNK_OVERLAP still control the cut.
"""

import re

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def clean_text(raw: str) -> str:
    """Drop nulls and control characters. Leave the words themselves alone."""
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = _CONTROL.sub("", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def chunk_text(text: str, *, size: int, overlap: int) -> list[str]:
    """Split cleaned text into windows of `size` words, stepping by size - overlap."""
    if size < 1:
        raise ValueError("CHUNK_TOKENS must be at least 1.")
    if overlap < 0 or overlap >= size:
        raise ValueError("CHUNK_OVERLAP must be zero or more, and smaller than CHUNK_TOKENS.")
    words = text.split()
    if not words:
        return []
    chunks: list[str] = []
    start = 0
    step = size - overlap
    while start < len(words):
        piece = words[start : start + size]
        chunks.append(" ".join(piece))
        if start + size >= len(words):
            break
        start += step
    return chunks
