"""Recall@3 and MRR. The command ranks chunks from authorized retrieval."""

import json

from sqlalchemy import text

from experiments.retrieval_eval import (
    load_questions,
    main,
    mean_reciprocal_rank,
    mean_reciprocal_rank_chunks,
    recall_at_3,
    recall_at_3_chunks,
    run_evaluation,
    score,
)


def test_questions_file_names_the_sample_documents() -> None:
    rows = load_questions()
    assert [row["expected_doc"] for row in rows] == [
        "hr-compensation.txt",
        "engineering-onboarding.txt",
        "finance-forecast.txt",
        "company-handbook.txt",
        "globex-hr-confidential.txt",
    ]
    for row in rows:
        assert {"question", "expected_doc", "expected_keyword"} <= set(row)
        assert {"tenant_name", "tenant_id", "role", "expected_chunk_index"} <= set(row)
        assert row["expected_chunk_index"] == 0
        assert "PWNED" not in json.dumps(row)


def test_recall_and_mrr_math() -> None:
    rankings = [
        ["hr-compensation.txt", "other.txt"],
        ["x.txt", "y.txt", "finance-forecast.txt"],
        ["missing.txt"],
    ]
    expected = ["hr-compensation.txt", "finance-forecast.txt", "company-handbook.md"]
    assert recall_at_3(rankings, expected) == 2 / 3
    assert mean_reciprocal_rank(rankings, expected) == (1 + (1 / 3) + 0) / 3
    assert recall_at_3([], []) == 0.0
    assert score([{"question": "q", "expected_doc": "hr-compensation.txt"}], {"q": ["hr-compensation.txt"]}) == (
        1.0,
        1.0,
    )


def test_cli_prints_only_a_computed_score(tmp_path, capsys, monkeypatch) -> None:
    """A rankings file is not a score, and a missing eval database is not a score."""
    monkeypatch.delenv("EVAL_DATABASE_URL", raising=False)
    rankings = tmp_path / "rankings.jsonl"
    rankings.write_text(json.dumps({"question": "What are the Acme compensation bands?", "docs": []}) + "\n")

    assert main([str(rankings)]) == 2
    refused = capsys.readouterr().out
    assert "does not accept a rankings file" in refused
    assert "No score was produced." in refused
    assert "Recall@3" not in refused

    assert main([]) == 2
    missing = capsys.readouterr().out
    assert "No score was produced." in missing
    assert "Recall@3" not in missing


def test_chunk_recall_and_mrr() -> None:
    retrieved = [["a", "b", "c"], ["x", "y"], ["only"]]
    expected = [["c", "z"], ["x"], ["missing"]]
    assert recall_at_3_chunks(retrieved, expected) == 2 / 4
    assert mean_reciprocal_rank_chunks(retrieved, expected) == ((1 / 3) + 1 + 0) / 3
    assert recall_at_3_chunks([["a"]], [[]]) == 0.0
    assert mean_reciprocal_rank_chunks([], []) == 0.0


def test_evaluation_calls_authorized_retrieval(monkeypatch) -> None:
    """The score comes from fetch_authorized_chunks, using the production limits."""
    from app.db import engine
    from app.embeddings import fake_embed
    from app.retrieval import fetch_authorized_chunks
    from experiments import retrieval_eval
    from tests.conftest import admin_engine
    from tests.factory import add_document, add_person, add_tenant

    assert retrieval_eval.fetch_authorized_chunks is fetch_authorized_chunks
    tenant_id = add_tenant("Acme")
    person = add_person(tenant_id=tenant_id, email="aisha@acme.test", role="hr", display_name="Aisha")
    document_id = add_document(
        tenant_id=tenant_id,
        uploaded_by=person.id,
        filename="hr-compensation.txt",
        allowed_roles=["hr"],
        content="Band L2 is fictional.",
    )
    with admin_engine.connect() as connection:
        chunk_id = str(
            connection.execute(
                text("SELECT id FROM chunks WHERE document_id = :id"),
                {"id": document_id},
            ).scalar_one()
        )
    seen: list[dict] = []
    real = retrieval_eval.fetch_authorized_chunks

    def spy(session, **kwargs):
        seen.append(kwargs)
        return real(session, **kwargs)

    monkeypatch.setattr(retrieval_eval, "fetch_authorized_chunks", spy)
    result = run_evaluation(
        [_question(tenant_id, role="hr", filename="hr-compensation.txt")],
        embed=lambda _question: fake_embed("shared-test-vector"),
        engine=engine,
        top_k=3,
        min_cosine=0.30,
    )
    assert result.ok, result.message
    assert seen[0]["limit"] == 3
    assert seen[0]["min_cosine"] == 0.30
    assert [item.chunk_id for item in result.questions[0].retrieved] == [chunk_id]
    assert result.recall == 1.0
    assert result.mrr == 1.0


def test_evaluation_keeps_tenant_and_role_filters() -> None:
    from app.db import engine
    from app.embeddings import fake_embed
    from tests.factory import add_document, add_person, add_tenant

    acme = add_tenant("Acme")
    globex = add_tenant("Globex")
    aisha = add_person(tenant_id=acme, email="aisha@acme.test", role="hr", display_name="Aisha")
    fiona = add_person(tenant_id=acme, email="fiona@acme.test", role="finance", display_name="Fiona")
    helena = add_person(tenant_id=globex, email="helena@globex.test", role="hr", display_name="Helena")
    hr_doc = add_document(
        tenant_id=acme,
        uploaded_by=aisha.id,
        filename="hr-compensation.txt",
        allowed_roles=["hr"],
        content="Band L2 is fictional.",
    )
    finance_doc = add_document(
        tenant_id=acme,
        uploaded_by=fiona.id,
        filename="finance-forecast.txt",
        allowed_roles=["finance"],
        content="Q1 is fictional.",
    )
    globex_doc = add_document(
        tenant_id=globex,
        uploaded_by=helena.id,
        filename="globex-hr-confidential.txt",
        allowed_roles=["hr"],
        content="20 fictional days.",
    )
    ids = {
        "hr": _chunk_id(hr_doc),
        "finance": _chunk_id(finance_doc),
        "globex": _chunk_id(globex_doc),
    }
    result = run_evaluation(
        [_question(acme, role="finance", filename="finance-forecast.txt", tenant_name="Acme")],
        embed=lambda _question: fake_embed("shared-test-vector"),
        engine=engine,
    )
    retrieved = [item.chunk_id for item in result.questions[0].retrieved]
    assert result.ok, result.message
    assert ids["finance"] in retrieved
    assert ids["hr"] not in retrieved
    assert ids["globex"] not in retrieved

    hidden = run_evaluation(
        [_question(acme, role="finance", filename="hr-compensation.txt", tenant_name="Acme")],
        embed=_forbid_embed,
        engine=engine,
    )
    assert hidden.ok is False
    assert hidden.recall is None
    assert "hr-compensation.txt" in hidden.message
    assert "No score was produced." in hidden.message


def test_missing_documents_do_not_invent_a_score() -> None:
    from app.db import engine
    from tests.factory import add_tenant

    tenant_id = add_tenant("Acme")
    result = run_evaluation(
        [_question(tenant_id, role="hr", filename="does-not-exist.txt")],
        embed=_forbid_embed,
        engine=engine,
    )
    assert result.ok is False
    assert result.recall is None
    assert result.mrr is None
    assert "does-not-exist.txt" in result.message
    assert "No score was produced." in result.message
    assert "Recall@3" not in result.message


def test_eval_url_refuses_dev_and_admin_without_connecting(monkeypatch, capsys) -> None:
    def refuse_connect(*_args, **_kwargs):
        raise AssertionError("the evaluation connected")

    monkeypatch.setattr("experiments.retrieval_eval.create_engine", refuse_connect)
    monkeypatch.setenv(
        "EVAL_DATABASE_URL",
        "postgresql+psycopg://securerag_app:s3cret@localhost:5432/securerag",
    )
    assert main([]) == 2
    refused = capsys.readouterr().out
    assert "securerag_eval or securerag_test" in refused
    assert "s3cret" not in refused
    assert "Recall@3" not in refused

    admin = "postgresql+psycopg://securerag_admin:s3cret@localhost:5432/securerag_test"
    monkeypatch.setenv("EVAL_DATABASE_URL", admin)
    monkeypatch.setenv("DATABASE_ADMIN_URL", admin)
    assert main([]) == 2
    assert "s3cret" not in capsys.readouterr().out


def _question(tenant_id, *, role: str, filename: str, tenant_name: str = "Acme") -> dict:
    return {
        "question": f"Where is {filename}?",
        "tenant_name": tenant_name,
        "tenant_id": str(tenant_id),
        "role": role,
        "expected_doc": filename,
        "expected_chunk_index": 0,
        "expected_keyword": "fictional",
    }


def _chunk_id(document_id) -> str:
    from tests.conftest import admin_engine

    with admin_engine.connect() as connection:
        return str(
            connection.execute(
                text("SELECT id FROM chunks WHERE document_id = :id"),
                {"id": document_id},
            ).scalar_one()
        )


def _forbid_embed(_question: str) -> list[float]:
    raise AssertionError("embedding ran even though the expected chunk was not visible")
