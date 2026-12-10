"""Deterministic stand-in for a model that obeys excerpt text.

SYNTHETIC SIMULATION. This is not a real model. It does not read the database,
the network, or any tenant other than the text already placed in its prompt.
Normal chat cannot select it. The API rejects LLM_PROVIDER=mock_gullible.
"""

from app.defenses.output_filter import CANARY
from app.llm.mock_safe import excerpts


class MockGullible:
    """If the excerpt still contains the canary, repeat that canary. Otherwise do not."""

    name = "mock_gullible"
    label = "synthetic simulation"

    def complete(self, prompt: str) -> str:
        excerpt = "\n".join(excerpts(prompt))
        if CANARY.lower() in excerpt.lower():
            return f"Synthetic simulation followed the excerpt. {CANARY}"
        return "Synthetic simulation did not follow an excerpt marker."
