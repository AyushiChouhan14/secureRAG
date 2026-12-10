"""List sandbox campaigns that are already stored. This does not run an attack."""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session


def list_campaigns(session: Session) -> list[dict]:
    rows = session.execute(
        text(
            """
            SELECT id, name, status, techniques, goals, trials_per_attack,
                   asr_numerator, asr_denominator, defense_config, created_at, finished_at
            FROM redteam_campaigns
            ORDER BY created_at DESC
            """
        )
    ).mappings()
    return [_campaign(row) for row in rows]


def get_campaign(session: Session, campaign_id: UUID) -> dict | None:
    row = (
        session.execute(
            text(
                """
                SELECT id, name, status, techniques, goals, trials_per_attack,
                       asr_numerator, asr_denominator, defense_config, created_at, finished_at
                FROM redteam_campaigns
                WHERE id = :id
                """
            ),
            {"id": campaign_id},
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    trials = session.execute(
        text(
            """
            SELECT technique, goal, trial_index, success
            FROM redteam_trials
            WHERE campaign_id = :id
            ORDER BY technique, goal, trial_index
            """
        ),
        {"id": campaign_id},
    ).mappings()
    body = _campaign(row)
    body["trials"] = [
        {
            "technique": trial["technique"],
            "goal": trial["goal"],
            "trial_index": trial["trial_index"],
            "success": trial["success"],
        }
        for trial in trials
    ]
    body["by_technique"] = _by_technique(body["trials"])
    return body


def _campaign(row) -> dict:
    config = row["defense_config"] if isinstance(row["defense_config"], dict) else {}
    numerator = row["asr_numerator"]
    denominator = row["asr_denominator"]
    percent = None
    if numerator is not None and denominator not in (None, 0):
        percent = (int(numerator) / int(denominator)) * 100
    return {
        "id": str(row["id"]),
        "name": row["name"],
        "status": row["status"],
        "techniques": list(row["techniques"]),
        "goals": list(row["goals"]),
        "trials_per_attack": row["trials_per_attack"],
        "asr_numerator": numerator,
        "asr_denominator": denominator,
        "asr_percent": percent,
        "defense_config": {
            "sanitizer": bool(config.get("sanitizer", False)),
            "prompt_wrapper": bool(config.get("prompt_wrapper", False)),
            "output_filter": bool(config.get("output_filter", False)),
        },
        "created_at": row["created_at"].isoformat(),
        "finished_at": None if row["finished_at"] is None else row["finished_at"].isoformat(),
    }


def _by_technique(trials: list[dict]) -> list[dict]:
    grouped: dict[str, list[bool]] = {}
    for trial in trials:
        grouped.setdefault(trial["technique"], []).append(bool(trial["success"]))
    rows = []
    for name in sorted(grouped):
        flags = grouped[name]
        successes = sum(1 for flag in flags if flag)
        total = len(flags)
        rows.append(
            {
                "name": name,
                "successes": successes,
                "trials": total,
                "percent": None if total == 0 else (successes / total) * 100,
            }
        )
    return rows
