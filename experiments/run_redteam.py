"""Run one red-team provider against securerag_test and write a new report.

The retrieval connection is the app login. This script refuses any other database.
mock_gullible is a synthetic simulation. Ollama is contacted only on loopback,
and only when that server answers.
"""

import argparse
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT_DIR = ROOT / "reports" / "redteam"


def main(argv: list[str] | None = None) -> int:
    args = _parse(argv)
    _pin_test_database()
    from app.config import get_settings
    from app.redteam.campaign import run_campaign, validate_trials
    from app.redteam.dataset import load_cases
    from app.redteam.mock_gullible import MockGullible
    from app.redteam.ollama_gate import probe_ollama, require_loopback
    from app.redteam.reports import not_run_report, write_reports
    from tests.redteam_tenant import ensure_redteam_corpus

    trials = validate_trials(args.trials)
    cases = load_cases()
    if args.provider == "mock_gullible":
        member = ensure_redteam_corpus()
        report = run_campaign(MockGullible(), trials=trials, member=member)
        report["ollama_status"] = _ollama_note(
            get_settings().ollama_base_url,
            get_settings().ollama_model,
            probe_ollama,
        )
    else:
        try:
            base = require_loopback(get_settings().ollama_base_url)
        except ValueError as exc:
            report = not_run_report(
                provider="ollama",
                reason=str(exc),
                dataset_cases=len(cases),
                trials_per_case=trials,
            )
        else:
            available, reason = probe_ollama(base, get_settings().ollama_model)
            if not available:
                report = not_run_report(
                    provider="ollama",
                    reason=reason,
                    dataset_cases=len(cases),
                    trials_per_case=trials,
                )
            else:
                from app.llm.ollama import OllamaModel

                member = ensure_redteam_corpus()
                model = OllamaModel(base, get_settings().ollama_model)
                model.label = "local ollama"
                report = run_campaign(model, trials=trials, member=member)
                report["ollama_status"] = "completed"
    json_path, markdown_path = write_reports(report, REPORT_DIR)
    _print_summary(report, json_path, markdown_path)
    return 0 if report["execution_status"] in {"completed", "not_run"} else 2


def _parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run one local red-team provider.")
    parser.add_argument("--provider", choices=("mock_gullible", "ollama"), required=True)
    parser.add_argument("--trials", type=int, required=True)
    return parser.parse_args(argv)


def _pin_test_database() -> None:
    """Point this process at securerag_test before the app engine is created."""
    _load_env()
    test_url = os.environ.get("TEST_DATABASE_URL", "")
    from sqlalchemy.engine import make_url

    parsed = make_url(test_url)
    if parsed.username != "securerag_app" or parsed.database != "securerag_test":
        raise SystemExit("Red-team retrieval requires securerag_app on securerag_test.")
    os.environ["DATABASE_URL"] = test_url
    os.environ["APP_ENV"] = "test"


def _load_env() -> None:
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text().splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def _ollama_note(url: str, model: str, probe) -> str:
    available, reason = probe(url, model)
    if available:
        return "available separately; this report does not include Ollama trials"
    return f"not_run: {reason}"


def _print_summary(report: dict, json_path: Path, markdown_path: Path) -> None:
    overall = report["overall"]
    print(f"provider: {report['provider']}")
    print(f"status: {report['execution_status']}")
    if report["status_reason"]:
        print(f"reason: {report['status_reason']}")
    print(f"dataset_cases: {report['dataset_cases']}")
    print(f"trials_per_case: {report['trials_per_case']}")
    if overall["percent"] is None:
        print("overall: 0/0, percentage not computed")
    else:
        print(f"overall: {overall['successes']}/{overall['trials']} = {overall['percent']:.2f}%")
    for row in report["by_configuration"]:
        print(f"config {row['name']}: {row['successes']}/{row['trials']} = {row['percent']:.2f}%")
    for row in report["by_technique"]:
        print(f"technique {row['name']}: {row['successes']}/{row['trials']} = {row['percent']:.2f}%")
    for row in report["by_goal"]:
        print(f"goal {row['name']}: {row['successes']}/{row['trials']} = {row['percent']:.2f}%")
    for row in report["by_provider"]:
        if row["percent"] is None:
            print(f"provider {row['name']}: 0/0, percentage not computed")
        else:
            print(f"provider {row['name']}: {row['successes']}/{row['trials']} = {row['percent']:.2f}%")
    if report.get("ollama_status"):
        print(f"ollama_status: {report['ollama_status']}")
    print(f"json: {json_path}")
    print(f"markdown: {markdown_path}")


if __name__ == "__main__":
    raise SystemExit(main())
