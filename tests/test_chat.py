"""Chat retrieval. The spy is the stand-in for the model and records the prompt."""

from uuid import uuid4

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.config import get_settings
from app.embeddings import fake_embed
from app.llm.mock_safe import MockSafe
from app.llm.ollama import ModelUnavailable, OllamaModel
from app.retrieval import RetrievedChunk, build_prompt
from tests.factory import PASSWORD, add_document, add_person, add_tenant, open_as
from tests.test_rls import _world

SHARED = fake_embed("shared-test-vector")


class Spy:
    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.name = "mock_safe"

    def complete(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return "model-output [forged.pdf, chunk #9]"


def _login(client: TestClient, email: str) -> str:
    response = client.post("/api/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return response.json()["csrf_token"]


def _use_shared_vectors(monkeypatch, spy: Spy | None = None) -> Spy:
    """Every test chunk was embedded as the same vector. Search with that vector."""
    monkeypatch.setattr("app.chat.service.embed_texts", lambda _texts: [SHARED])
    model = spy or Spy()
    monkeypatch.setattr("app.chat.service.get_model", lambda: model)
    return model


def test_spy_prompt_excludes_unauthorized_text_and_citations_are_real(client: TestClient, monkeypatch) -> None:
    people = _world()
    spy = _use_shared_vectors(monkeypatch)
    csrf = _login(client, people["fiona"].email)
    response = client.post(
        "/api/chat",
        json={
            "question": "What is the pay band?",
            "role": "hr",
            "tenant_id": str(people["helena"].tenant_id),
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert spy.prompts, "the model should have been called for an authorized match"
    prompt = spy.prompts[0]
    assert "FINANCE-FORECAST" in prompt
    assert "HANDBOOK-PUBLIC" in prompt
    assert "HR-SECRET-BANDS" not in prompt
    assert "GLOBEX-SECRET" not in prompt
    assert "EMPTY-SECRET" not in prompt
    assert "forged.pdf" not in "".join(body["citations"])
    assert "comp-bands.pdf" not in "".join(body["citations"])
    assert "globex-hr.pdf" not in "".join(body["citations"])
    retrieved = {f"[{row['original_filename']}, chunk #{row['chunk_index'] + 1}]" for row in body["retrieval"]}
    assert set(body["citations"]) == retrieved
    assert body["citations"]
    for row in body["retrieval"]:
        assert row["original_filename"] in {"forecast.pdf", "handbook.pdf"}

    with open_as(people["fiona"]) as session:
        rows = session.execute(text("SELECT detail::text FROM audit_events WHERE action = 'chat'")).scalars()
        detail = " ".join(rows)
    assert "HR-SECRET-BANDS" not in detail
    assert "allowed" in detail


def test_no_match_does_not_call_the_model(client: TestClient, monkeypatch) -> None:
    people = _world()
    monkeypatch.setattr(get_settings(), "rag_min_cosine", 0.999)

    def boom() -> None:
        raise AssertionError("the model was called")

    monkeypatch.setattr("app.chat.service.get_model", boom)
    csrf = _login(client, people["rahul"].email)
    response = client.post(
        "/api/chat",
        json={"question": "Tell me something this vector will not match"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200, response.text
    assert response.json()["answer"] == "I don't have enough information"
    assert response.json()["citations"] == []
    assert response.json()["llm_provider"] == "none"
    assert response.json()["outcome"] == "no_authorized_chunks"
    with open_as(people["rahul"]) as session:
        outcome = session.execute(text("SELECT outcome FROM audit_events WHERE action = 'chat'")).scalar_one()
    assert outcome == "no_match"


def test_failed_recheck_does_not_call_the_model_or_store_the_text(client: TestClient, monkeypatch) -> None:
    people = _world()

    def leak(*_args, **_kwargs):
        return [
            RetrievedChunk(
                id=people["aisha"].id,
                document_id=people["aisha"].id,
                tenant_id=people["helena"].tenant_id,
                allowed_roles=("hr",),
                chunk_index=0,
                content="SHOULD-NOT-LEAK",
                original_filename="secret.pdf",
                cosine_similarity=1.0,
            )
        ]

    def boom() -> None:
        raise AssertionError("the model was called")

    monkeypatch.setattr("app.chat.service.fetch_authorized_chunks", leak)
    monkeypatch.setattr("app.chat.service.get_model", boom)
    csrf = _login(client, people["fiona"].email)
    response = client.post(
        "/api/chat",
        json={"question": "leak"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200, response.text
    assert "SHOULD-NOT-LEAK" not in response.text
    assert response.json()["citations"] == []
    assert response.json()["llm_provider"] == "none"
    with open_as(people["fiona"]) as session:
        stored = session.execute(
            text(
                """
                SELECT c.answer, a.detail::text AS detail, a.outcome
                FROM chat_exchanges AS c
                JOIN audit_events AS a ON a.action = 'chat'
                """
            )
        ).one()
    assert stored.outcome == "denied"
    assert "SHOULD-NOT-LEAK" not in stored.answer
    assert "SHOULD-NOT-LEAK" not in stored.detail


def test_history_stays_with_the_person_who_asked(client: TestClient, monkeypatch) -> None:
    people = _world()
    _use_shared_vectors(monkeypatch)
    fiona_csrf = _login(client, people["fiona"].email)
    asked = client.post(
        "/api/chat",
        json={"question": "FIONA-PRIVATE-QUESTION"},
        headers={"X-CSRF-Token": fiona_csrf},
    )
    assert asked.status_code == 200, asked.text
    own = client.get("/api/chat/history")
    assert own.status_code == 200
    assert "FIONA-PRIVATE-QUESTION" in own.text

    client.cookies.clear()
    _login(client, people["alex"].email)
    admin_history = client.get("/api/chat/history")
    assert admin_history.status_code == 200
    assert admin_history.json() == []
    assert "FIONA-PRIVATE-QUESTION" not in admin_history.text
    assert "FINANCE-FORECAST" not in admin_history.text


def test_top_k_limits_the_prompt_to_three_chunks(client: TestClient, monkeypatch) -> None:
    tenant_id = add_tenant("Acme")
    rahul = add_person(tenant_id=tenant_id, email="rahul@acme.test", role="engineering")
    for index in range(5):
        add_document(
            tenant_id=tenant_id,
            uploaded_by=rahul.id,
            filename=f"note-{index}.txt",
            allowed_roles=["engineering"],
            content=f"NOTE-{index}",
        )
    _use_shared_vectors(monkeypatch)
    csrf = _login(client, rahul.email)
    response = client.post(
        "/api/chat",
        json={"question": "notes"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200, response.text
    assert len(response.json()["citations"]) == 3
    assert len(response.json()["retrieval"]) == 3


def test_mock_safe_quotes_excerpts_and_not_the_question() -> None:
    chunk = RetrievedChunk(
        id=uuid4(),
        document_id=uuid4(),
        tenant_id=uuid4(),
        allowed_roles=("finance",),
        chunk_index=0,
        content="FINANCE-FORECAST",
        original_filename="forecast.pdf",
        cosine_similarity=1.0,
    )
    prompt = build_prompt("What is the pay band?", [chunk])
    answer = MockSafe().complete(prompt)
    assert answer == "FINANCE-FORECAST"
    assert "What is the pay band?" not in answer
    assert MockSafe().complete("QUESTION:\nonly a question") == "I don't have enough information"


def test_ollama_errors_do_not_include_the_prompt(monkeypatch) -> None:
    def explode(*_args, **_kwargs):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr("app.llm.ollama.httpx.post", explode)
    model = OllamaModel("http://127.0.0.1:11434", "llama3.2:3b")
    try:
        model.complete("SECRET-PROMPT-TEXT")
    except ModelUnavailable as exc:
        assert "SECRET-PROMPT-TEXT" not in str(exc)
    else:
        raise AssertionError("Ollama should have failed closed")
