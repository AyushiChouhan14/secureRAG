"""Local embeddings. Tests use a fake so they never download or call the network.

APP_ENV=test selects the fake. A real upload uses all-MiniLM-L6-v2, which
downloads once into the local cache and then runs offline.
"""

import hashlib
from functools import lru_cache

from app.config import get_settings


def fake_embed(text: str) -> list[float]:
    """Build 384 numbers in [-1, 1] from the SHA-256 of the text."""
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    values: list[float] = []
    while len(values) < 384:
        digest = hashlib.sha256(digest).digest()
        for byte in digest:
            values.append((byte / 127.5) - 1.0)
            if len(values) == 384:
                break
    return values


def embed_texts(texts: list[str]) -> list[list[float]]:
    """One 384-number vector per text. Tests get the fake. The API gets MiniLM."""
    if not texts:
        return []
    if get_settings().app_env == "test":
        return [fake_embed(text) for text in texts]
    model = _minilm()
    vectors = model.encode(list(texts), normalize_embeddings=True)
    return [vector.tolist() for vector in vectors]


@lru_cache
def _minilm():
    """Load the local model once per process. Importing it is what downloads the weights."""
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(get_settings().embedding_model)


def vector_literal(values: list[float]) -> str:
    """Text form Postgres can cast to vector. The value is passed as a parameter."""
    if len(values) != 384:
        raise ValueError("Embeddings in this project have 384 dimensions.")
    return "[" + ",".join(f"{value:.8f}" for value in values) + "]"
