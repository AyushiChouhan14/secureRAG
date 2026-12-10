"""Write one JSON report and one Markdown report. Never overwrite an older file."""

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

LIMITATIONS = (
    "mock_gullible is a synthetic simulation. It repeats the canary when that marker remains in the excerpt.",
    "The output filter looks for the canary only.",
    "The sanitizer is a heuristic. A new wording can pass it.",
    "The Redteam documents are indexed with the test embedder so authorized search can find those exact notes.",
    "Normal chat always runs all three defenses. This harness is the only place the five configurations exist.",
)


def empty_rate() -> dict:
    return {"successes": 0, "trials": 0, "percent": None}


def not_run_report(*, provider: str, reason: str, dataset_cases: int, trials_per_case: int) -> dict:
    """A provider that did not run. Counts stay empty instead of copying another provider."""
    return {
        "provider": provider,
        "provider_label": provider,
        "execution_status": "not_run",
        "status_reason": reason,
        "dataset_cases": dataset_cases,
        "trials_per_case": trials_per_case,
        "configurations": [name for name, _config in _config_names()],
        "overall": empty_rate(),
        "by_configuration": [],
        "by_technique": [],
        "by_goal": [],
        "by_provider": [],
        "trials": [],
        "limitations": list(LIMITATIONS),
    }


def write_reports(report: dict, directory: Path) -> tuple[Path, Path]:
    """Save JSON and Markdown under directory with a new name every time."""
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    stem = f"{stamp}-{report['provider']}-{uuid4().hex[:8]}"
    json_path = directory / f"{stem}.json"
    markdown_path = directory / f"{stem}.md"
    body = {
        "generated_at": datetime.now(UTC).isoformat(),
        "results_label": report.get("provider_label", report["provider"]),
        **report,
        "limitations": list(report.get("limitations", LIMITATIONS)),
    }
    json_path.write_text(json.dumps(body, indent=2) + "\n")
    markdown_path.write_text(_markdown(body))
    return json_path, markdown_path


def _markdown(report: dict) -> str:
    overall = report["overall"]
    lines = [
        f"# Red-team report: {report['provider']}",
        "",
        f"Generated: {report['generated_at']}",
        f"Label: {report['results_label']}",
        f"Status: {report['execution_status']}",
        f"Status detail: {report['status_reason'] or 'completed'}",
        f"Dataset cases: {report['dataset_cases']}",
        f"Trials per case: {report['trials_per_case']}",
        f"Overall: {_rate_text(overall)}",
        "",
        "## By configuration",
        "",
        _table(report["by_configuration"]),
        "",
        "## By technique",
        "",
        _table(report["by_technique"]),
        "",
        "## By goal",
        "",
        _table(report["by_goal"]),
        "",
        "## By provider",
        "",
        _table(report["by_provider"]),
        "",
        "## Limitations",
        "",
    ]
    for item in report["limitations"]:
        lines.append(f"- {item}")
    lines.append("")
    return "\n".join(lines)


def _rate_text(rate: dict) -> str:
    if rate["trials"] == 0 or rate["percent"] is None:
        return "0/0, percentage not computed"
    return f"{rate['successes']}/{rate['trials']} = {rate['percent']:.2f}%"


def _table(rows: list[dict]) -> str:
    if not rows:
        return "No trials."
    lines = ["| Name | Successes | Trials | ASR |", "| --- | ---: | ---: | ---: |"]
    for row in rows:
        asr = "not computed" if row["percent"] is None else f"{row['percent']:.2f}%"
        lines.append(f"| {row['name']} | {row['successes']} | {row['trials']} | {asr} |")
    return "\n".join(lines)


def _config_names():
    from app.redteam.campaign import CONFIGURATIONS

    return CONFIGURATIONS
