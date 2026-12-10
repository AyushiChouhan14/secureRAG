"""Prompt-injection defenses for text the caller is already allowed to read.

They do not grant access. Retrieval and the Python re-check still run first.
"""

from app.defenses.config import DefenseConfig
from app.defenses.output_filter import filter_output
from app.defenses.pipeline import prepare_prompt

__all__ = ["DefenseConfig", "filter_output", "prepare_prompt"]
