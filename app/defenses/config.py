"""Which defenses to apply. Secure chat turns all three on and does not accept a client override."""

from dataclasses import dataclass


@dataclass(frozen=True)
class DefenseConfig:
    """Each flag is independent. The defaults are the production chat settings."""

    sanitizer: bool = True
    prompt_wrapper: bool = True
    output_filter: bool = True
