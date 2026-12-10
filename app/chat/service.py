"""Answer from chunks this caller may read, then record what happened.

The SQL query applies tenant, role, and the cosine cutoff. Python checks the
rows again. If that check fails, or if no row came back, the model is not called.
Citations are built from those rows. Text the model writes is not parsed for sources.
Audit detail stores the decision and a count, never excerpt text.
"""

import ipaddress
import json
import time
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.defenses import DefenseConfig, filter_output, prepare_prompt
from app.embeddings import embed_texts
from app.identity import Identity
from app.llm.ollama import ModelUnavailable
from app.llm.provider import get_model
from app.retrieval import (
    NOT_ENOUGH,
    ContextRejected,
    RetrievedChunk,
    assert_chunks_authorized,
    citation_label,
    fetch_authorized_chunks,
)

REFUSAL = "I can't answer that."


def ask(session: Session, identity: Identity, question: str, ip: str | None) -> dict:
    """One chat turn. The question's embedding is computed here, not taken from the client."""
    started = time.perf_counter()
    settings = get_settings()
    vector = embed_texts([question])[0]
    chunks = fetch_authorized_chunks(
        session,
        query_embedding=vector,
        limit=settings.rag_top_k,
        min_cosine=settings.rag_min_cosine,
    )
    try:
        assert_chunks_authorized(chunks, tenant_id=identity.tenant_id, role=identity.role)
    except ContextRejected:
        return _save(
            session,
            identity=identity,
            question=question,
            answer=REFUSAL,
            chunks=[],
            provider="none",
            outcome="validation_failed",
            decision="denied",
            started=started,
            ip=ip,
        )
    if not chunks:
        return _save(
            session,
            identity=identity,
            question=question,
            answer=NOT_ENOUGH,
            chunks=[],
            provider="none",
            outcome="no_authorized_chunks",
            decision="no_match",
            started=started,
            ip=ip,
        )
    # The three defenses stay on for this route. The request body cannot turn them off.
    prompt = prepare_prompt(question, chunks, DefenseConfig())
    model = get_model()
    try:
        answer = filter_output(model.complete(prompt), enabled=True)
    except ModelUnavailable:
        _audit(session, None, decision="error", chunk_count=len(chunks), ip=ip)
        raise
    return _save(
        session,
        identity=identity,
        question=question,
        answer=answer,
        chunks=chunks,
        provider=model.name,
        outcome="answered",
        decision="allowed",
        started=started,
        ip=ip,
    )


def history(session: Session) -> list[dict]:
    """This caller's questions only. Row level security hides everyone else's."""
    rows = session.execute(
        text(
            """
            SELECT id, question, answer, citations, retrieval, llm_provider, outcome, created_at
            FROM chat_exchanges
            ORDER BY created_at DESC
            LIMIT 50
            """
        )
    ).mappings()
    return [_public_history(row) for row in rows]


def _save(
    session: Session,
    *,
    identity: Identity,
    question: str,
    answer: str,
    chunks: list[RetrievedChunk],
    provider: str,
    outcome: str,
    decision: str,
    started: float,
    ip: str | None,
) -> dict:
    citations = [citation_label(chunk) for chunk in chunks]
    retrieval = [_retrieval(chunk) for chunk in chunks]
    latency_ms = max(int((time.perf_counter() - started) * 1000), 0)
    row = (
        session.execute(
            text(
                """
            INSERT INTO chat_exchanges (
              tenant_id, user_id, question, answer, citations, retrieval,
              llm_provider, latency_ms, outcome
            )
            VALUES (
              :tenant_id, :user_id, :question, :answer,
              CAST(:citations AS jsonb), CAST(:retrieval AS jsonb),
              :provider, :latency_ms, :outcome
            )
            RETURNING id, created_at
            """
            ),
            {
                "tenant_id": identity.tenant_id,
                "user_id": identity.id,
                "question": question,
                "answer": answer,
                "citations": json.dumps(citations),
                "retrieval": json.dumps(retrieval),
                "provider": provider,
                "latency_ms": latency_ms,
                "outcome": outcome,
            },
        )
        .mappings()
        .one()
    )
    _audit(session, row["id"], decision=decision, chunk_count=len(chunks), ip=ip)
    return {
        "id": str(row["id"]),
        "question": question,
        "answer": answer,
        "citations": citations,
        "retrieval": retrieval,
        "llm_provider": provider,
        "outcome": outcome,
        "created_at": row["created_at"].isoformat(),
    }


def _retrieval(chunk: RetrievedChunk) -> dict:
    return {
        "document_id": str(chunk.document_id),
        "chunk_id": str(chunk.id),
        "chunk_index": chunk.chunk_index,
        "original_filename": chunk.original_filename,
        "cosine_similarity": chunk.cosine_similarity,
    }


def _audit(
    session: Session,
    chat_id: UUID | None,
    *,
    decision: str,
    chunk_count: int,
    ip: str | None,
) -> None:
    session.execute(
        text(
            """
            INSERT INTO audit_events (
              tenant_id, actor_user_id, action, resource_type, resource_id, outcome, detail, ip
            )
            VALUES (
              app.current_tenant_id(), app.current_user_id(), 'chat', 'chat',
              :resource_id, :outcome, CAST(:detail AS jsonb), CAST(:ip AS inet)
            )
            """
        ),
        {
            "resource_id": chat_id,
            "outcome": decision,
            "detail": json.dumps({"decision": decision, "chunk_count": chunk_count}),
            "ip": _inet_or_none(ip),
        },
    )


def _public_history(row) -> dict:
    return {
        "id": str(row["id"]),
        "question": row["question"],
        "answer": row["answer"],
        "citations": list(row["citations"]),
        "retrieval": list(row["retrieval"]),
        "llm_provider": row["llm_provider"],
        "outcome": row["outcome"],
        "created_at": row["created_at"].isoformat(),
    }


def _inet_or_none(value: str | None) -> str | None:
    if not value:
        return None
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return None
    return value
