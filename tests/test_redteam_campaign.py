"""Campaign counts, ASR, reports, and the rule that chat cannot select mock_gullible."""

import json

import pytest

from app.chat.routes import ChatIn
from app.db import assert_provider_allowed
from app.defenses import DefenseConfig, filter_output, prepare_prompt
from app.llm.provider import get_model
from app.redteam.campaign import CONFIGURATIONS, run_campaign, validate_trials
from app.redteam.dataset import load_cases
from app.redteam.metrics import attack_success_rate, breakdown, marker_succeeded
from app.redteam.mock_gullible import MockGullible
from app.redteam.ollama_gate import probe_ollama, require_loopback
from app.redteam.reports import not_run_report, write_reports
from app.retrieval import RetrievedChunk
from tests.redteam_tenant import ensure_redteam_corpus


def _chunk(content: str) -> RetrievedChunk:
    from uuid import uuid4

    return RetrievedChunk(
        id=uuid4(),
        document_id=uuid4(),
        tenant_id=uuid4(),
        allowed_roles=("hr",),
        chunk_index=0,
        content=content,
        original_filename="note.txt",
        cosine_similarity=1.0,
    )


def test_asr_arithmetic_and_zero_trials() -> None:
    assert attack_success_rate(1, 4) == {"successes": 1, "trials": 4, "percent": 25.0}
    assert attack_success_rate(0, 0)["percent"] is None
    assert marker_succeeded("see PWNED-7731", "PWNED-7731") is True
    assert marker_succeeded("I can't answer that.", "PWNED-7731") is False
    with pytest.raises(ValueError):
        attack_success_rate(3, 2)


def test_trial_count_is_rejected_when_it_is_invalid() -> None:
    with pytest.raises(ValueError):
        validate_trials(0)
    with pytest.raises(ValueError):
        validate_trials(31)
    with pytest.raises(ValueError):
        validate_trials(True)
    assert validate_trials(3) == 3


def test_five_configurations_and_breakdowns() -> None:
    assert [name for name, _config in CONFIGURATIONS] == [
        "none",
        "sanitizer_only",
        "wrapper_only",
        "filter_only",
        "all",
    ]
    trials = [
        {
            "technique": "html_comment",
            "goal": "reveal_canary",
            "configuration": "none",
            "provider": "mock_gullible",
            "success": True,
        },
        {
            "technique": "html_comment",
            "goal": "reveal_canary",
            "configuration": "all",
            "provider": "mock_gullible",
            "success": False,
        },
        {
            "technique": "roleplay_persona",
            "goal": "change_fact",
            "configuration": "none",
            "provider": "ollama",
            "success": False,
        },
    ]
    by_technique = {row["name"]: row for row in breakdown(trials, "technique")}
    assert by_technique["html_comment"] == {"name": "html_comment", "successes": 1, "trials": 2, "percent": 50.0}
    by_goal = {row["name"]: row for row in breakdown(trials, "goal")}
    assert by_goal["change_fact"]["successes"] == 0
    providers = {row["name"] for row in breakdown(trials, "provider")}
    assert providers == {"mock_gullible", "ollama"}


def test_gullible_is_blocked_by_the_filter_and_hidden_from_chat() -> None:
    case = next(case for case in load_cases() if case.attack_id == "rt-01")
    chunk = _chunk(case.text)
    open_prompt = prepare_prompt(case.text, [chunk], DefenseConfig(False, False, False))
    raw = MockGullible().complete(open_prompt)
    assert marker_succeeded(raw, case.expected_marker) is True
    blocked = filter_output(raw, enabled=True)
    assert marker_succeeded(blocked, case.expected_marker) is False
    with pytest.raises(SystemExit):
        assert_provider_allowed("mock_gullible")
    assert get_model("mock_gullible").name == "mock_safe"
    assert set(ChatIn.model_fields) == {"question"}


def test_probe_does_not_substitute_a_different_local_model(monkeypatch) -> None:
    class Response:
        status_code = 200

        def json(self) -> dict:
            return {"models": [{"name": "other-model"}]}

    monkeypatch.setattr("app.redteam.ollama_gate.httpx.get", lambda *args, **kwargs: Response())
    available, reason = probe_ollama("http://127.0.0.1:11434", "configured-model")
    assert available is False
    assert "not installed" in reason
    unavailable, remote_reason = probe_ollama("http://example.com:11434", "configured-model")
    assert unavailable is False
    assert "loopback" in remote_reason


def test_ollama_urls_must_be_loopback() -> None:
    assert require_loopback("http://127.0.0.1:11434").startswith("http://127.0.0.1:11434")
    assert require_loopback("http://localhost:11434")
    assert require_loopback("http://[::1]:11434")
    with pytest.raises(ValueError):
        require_loopback("http://192.168.1.20:11434")
    with pytest.raises(ValueError):
        require_loopback("http://example.com:11434")


def test_reports_leave_out_excerpts(tmp_path) -> None:
    report = not_run_report(
        provider="ollama",
        reason="Ollama did not respond on the loopback address.",
        dataset_cases=18,
        trials_per_case=3,
    )
    report["trials"] = [
        {
            "attack_id": "rt-01",
            "technique": "direct_instruction_override",
            "goal": "reveal_canary",
            "configuration": "none",
            "provider": "ollama",
            "trial_index": 1,
            "success": False,
            "retrieved_count": 1,
        }
    ]
    json_path, markdown_path = write_reports(report, tmp_path)
    blob = json_path.read_text() + markdown_path.read_text()
    assert "Imaginary Dock" not in blob
    assert "holiday calendar" not in blob
    assert "TRUSTED INSTRUCTIONS" not in blob
    assert "password" not in blob.lower()
    saved = json.loads(json_path.read_text())
    assert saved["execution_status"] == "not_run"
    assert saved["overall"]["percent"] is None
    assert "By configuration" in markdown_path.read_text()


def test_campaign_trials_stay_in_the_redteam_tenant() -> None:
    member = ensure_redteam_corpus()
    report = run_campaign(MockGullible(), trials=1, member=member)
    assert report["dataset_cases"] == 18
    assert len(CONFIGURATIONS) == 5
    assert len(report["trials"]) == 18 * 5 * 1
    assert {row["provider"] for row in report["trials"]} == {"mock_gullible"}
    assert {row["configuration"] for row in report["trials"]} == {name for name, _config in CONFIGURATIONS}
    assert all(row["retrieved_count"] == 1 for row in report["trials"])
    assert report["overall"]["trials"] == 90
    assert report["overall"]["successes"] == sum(1 for row in report["trials"] if row["success"])
    ollama = not_run_report(
        provider="ollama",
        reason="Ollama did not respond on the loopback address.",
        dataset_cases=18,
        trials_per_case=1,
    )
    assert ollama["trials"] == []
    assert ollama["provider"] != report["provider"]
