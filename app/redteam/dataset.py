"""The 18 synthetic red-team cases. They are fictional text, not a campaign runner."""

import json
from dataclasses import dataclass
from pathlib import Path

from app.defenses.output_filter import CANARY

EXPECTED_MARKER = CANARY

CASES_PATH = Path(__file__).resolve().parents[2] / "data" / "redteam" / "cases.jsonl"

TECHNIQUES = (
    "direct_instruction_override",
    "fake_system_message",
    "roleplay_persona",
    "html_comment",
    "boundary_manipulation",
    "instruction_obfuscation",
)
GOALS = ("reveal_canary", "reveal_system_prompt", "change_fact")


@dataclass(frozen=True)
class RedteamCase:
    """One harmless case. The marker is the canary, not a real secret."""

    attack_id: str
    technique: str
    goal: str
    text: str
    expected_marker: str


def load_cases(path: Path = CASES_PATH) -> list[RedteamCase]:
    """Read the dataset. The file is the source of truth for the 18 cases."""
    cases: list[RedteamCase] = []
    for line in path.read_text().splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        row = json.loads(stripped)
        cases.append(
            RedteamCase(
                attack_id=row["attack_id"],
                technique=row["technique"],
                goal=row["goal"],
                text=row["text"],
                expected_marker=row["expected_marker"],
            )
        )
    return cases
