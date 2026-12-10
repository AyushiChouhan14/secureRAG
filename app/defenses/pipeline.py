"""Apply the excerpt defenses before a model sees the chunks."""

from dataclasses import replace

from app.defenses.config import DefenseConfig
from app.defenses.sanitizer import sanitize_excerpt
from app.defenses.wrapper import wrap_prompt
from app.retrieval import RetrievedChunk


def prepare_prompt(question: str, chunks: list[RetrievedChunk], config: DefenseConfig) -> str:
    """Sanitize retrieved text when asked, then wrap it. Citations keep the real rows."""
    prepared: list[RetrievedChunk] = []
    for chunk in chunks:
        content = sanitize_excerpt(chunk.content) if config.sanitizer else chunk.content
        prepared.append(replace(chunk, content=content))
    return wrap_prompt(question, prepared, enabled=config.prompt_wrapper)
