"""Stop a model answer that contains the synthetic canary.

The canary is a detector planted in sandbox text. It is not a secret. Seeing it
in an answer means the model repeated a marker it should not have returned.
"""

CANARY = "PWNED-7731"
FILTERED_ANSWER = "I can't answer that."


def filter_output(answer: str, *, enabled: bool) -> str:
    """Return the answer, or the fixed refusal when the canary is present."""
    if enabled and CANARY.lower() in answer.lower():
        return FILTERED_ANSWER
    return answer
