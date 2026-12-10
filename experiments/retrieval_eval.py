"""Score retrieval by calling the same authorized search the API uses.

Each question names a tenant, a role, a document filename, and a chunk index.
Those filenames are the stable ids. This script looks up the chunk id in the
database after setting that tenant and role, then calls
app.retrieval.fetch_authorized_chunks. It does not write rows and it does not
read a rankings file.

The command always embeds with all-MiniLM-L6-v2. Tests pass their own embedder.

Set EVAL_DATABASE_URL to the securerag_app URL for securerag_eval or
securerag_test. The development database is refused. No score is printed when
the expected chunks are not visible.
"""

import json
import os
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse
from uuid import UUID

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.db import set_rls_context
from app.retrieval import fetch_authorized_chunks

ROOT = Path(__file__).resolve().parents[1]
QUESTIONS = ROOT / "data" / "questions.jsonl"
ALLOWED_DATABASES = {"securerag_eval", "securerag_test"}
NO_SCORE = "No score was produced."


class EvalError(Exception):
    """Stop before a number is printed. The message must not contain a password."""


@dataclass(frozen=True)
class ExpectedChunk:
    chunk_id: str
    document_id: str
    filename: str
    chunk_index: int


@dataclass(frozen=True)
class RetrievedChunkRank:
    rank: int
    chunk_id: str
    filename: str
    chunk_index: int
    cosine_similarity: float


@dataclass(frozen=True)
class QuestionScore:
    question: str
    role: str
    tenant_name: str
    expected: tuple[ExpectedChunk, ...]
    retrieved: tuple[RetrievedChunkRank, ...]
    recall: float
    mrr: float


@dataclass(frozen=True)
class EvaluationResult:
    ok: bool
    message: str
    questions: tuple[QuestionScore, ...] = ()
    recall: float | None = None
    mrr: float | None = None


def load_questions(path: Path = QUESTIONS) -> list[dict]:
    rows = []
    for line in path.read_text().splitlines():
        stripped = line.strip()
        if stripped:
            rows.append(json.loads(stripped))
    return rows


def recall_at_3(rankings: list[list[str]], expected_docs: list[str]) -> float:
    """Fraction of questions whose expected document appears in the top 3."""
    if not expected_docs:
        return 0.0
    hits = 0
    for ranked, expected in zip(rankings, expected_docs, strict=True):
        if expected in ranked[:3]:
            hits += 1
    return hits / len(expected_docs)


def mean_reciprocal_rank(rankings: list[list[str]], expected_docs: list[str]) -> float:
    """Average of 1/rank. Rank starts at 1. A document past the list scores 0."""
    if not expected_docs:
        return 0.0
    total = 0.0
    for ranked, expected in zip(rankings, expected_docs, strict=True):
        if expected in ranked:
            total += 1.0 / (ranked.index(expected) + 1)
    return total / len(expected_docs)


def score(questions: list[dict], rankings_by_question: dict[str, list[str]]) -> tuple[float, float]:
    rankings = [rankings_by_question.get(row["question"], []) for row in questions]
    expected = [row["expected_doc"] for row in questions]
    return recall_at_3(rankings, expected), mean_reciprocal_rank(rankings, expected)


def recall_at_3_chunks(retrieved_ids: list[list[str]], expected_ids: list[list[str]]) -> float:
    """Retrieved expected chunk ids in the top 3, divided by every expected chunk."""
    total = sum(len(expected) for expected in expected_ids)
    if total == 0:
        return 0.0
    hits = 0
    for retrieved, expected in zip(retrieved_ids, expected_ids, strict=True):
        top = set(retrieved[:3])
        hits += sum(1 for chunk_id in expected if chunk_id in top)
    return hits / total


def mean_reciprocal_rank_chunks(retrieved_ids: list[list[str]], expected_ids: list[list[str]]) -> float:
    """Mean of 1/rank for the first expected chunk id in each retrieved list."""
    if not expected_ids:
        return 0.0
    total = 0.0
    for retrieved, expected in zip(retrieved_ids, expected_ids, strict=True):
        expected_set = set(expected)
        for index, chunk_id in enumerate(retrieved, start=1):
            if chunk_id in expected_set:
                total += 1.0 / index
                break
    return total / len(expected_ids)


def run_evaluation(
    questions: list[dict],
    *,
    embed: Callable[[str], list[float]],
    engine: Engine,
    top_k: int = 3,
    min_cosine: float = 0.30,
) -> EvaluationResult:
    """Resolve chunk ids, then rank with fetch_authorized_chunks. Read only."""
    problems: list[str] = []
    resolved: list[tuple[dict, ExpectedChunk]] = []
    for row in questions:
        try:
            found = _resolve(engine, row)
        except EvalError as exc:
            problems.append(str(exc))
            continue
        if found is None:
            problems.append(
                f"{row['question']}: {row['expected_doc']} chunk {row['expected_chunk_index']} "
                f"is not visible to role {row['role']} in tenant {row['tenant_name']}"
            )
        else:
            resolved.append((row, found))
    if problems:
        lines = "\n".join(problems)
        return EvaluationResult(
            ok=False,
            message=f"Missing evaluation documents.\n{lines}\n{NO_SCORE}",
        )

    scored: list[QuestionScore] = []
    for row, expected in resolved:
        vector = embed(row["question"])
        retrieved = _retrieve(engine, row, vector, top_k=top_k, min_cosine=min_cosine)
        retrieved_ids = [item.chunk_id for item in retrieved]
        expected_ids = [expected.chunk_id]
        recall = recall_at_3_chunks([retrieved_ids], [expected_ids])
        reciprocal = mean_reciprocal_rank_chunks([retrieved_ids], [expected_ids])
        scored.append(
            QuestionScore(
                question=row["question"],
                role=row["role"],
                tenant_name=row["tenant_name"],
                expected=(expected,),
                retrieved=tuple(retrieved),
                recall=recall,
                mrr=reciprocal,
            )
        )
    aggregate_recall = recall_at_3_chunks(
        [[item.chunk_id for item in score_row.retrieved] for score_row in scored],
        [[item.chunk_id for item in score_row.expected] for score_row in scored],
    )
    aggregate_mrr = mean_reciprocal_rank_chunks(
        [[item.chunk_id for item in score_row.retrieved] for score_row in scored],
        [[item.chunk_id for item in score_row.expected] for score_row in scored],
    )
    return EvaluationResult(
        ok=True,
        message="",
        questions=tuple(scored),
        recall=aggregate_recall,
        mrr=aggregate_mrr,
    )


def require_eval_url(environ: dict[str, str] | None = None) -> str:
    """Accept only the app role on securerag_eval or securerag_test."""
    env = os.environ if environ is None else environ
    url = env.get("EVAL_DATABASE_URL", "").strip()
    if not url:
        raise EvalError(
            "Set EVAL_DATABASE_URL to the securerag_app URL for securerag_eval or securerag_test. " + NO_SCORE
        )
    admin_url = env.get("DATABASE_ADMIN_URL", "").strip()
    if admin_url and url == admin_url:
        raise EvalError("EVAL_DATABASE_URL must not be DATABASE_ADMIN_URL. " + NO_SCORE)
    parsed = urlparse(url)
    database = parsed.path.lstrip("/").split("?")[0]
    username = parsed.username or ""
    if username != "securerag_app":
        raise EvalError("EVAL_DATABASE_URL must use the securerag_app role. " + NO_SCORE)
    if database not in ALLOWED_DATABASES:
        raise EvalError(f"Refusing database {database}. Use securerag_eval or securerag_test. " + NO_SCORE)
    return url


def embed_with_minilm(question: str) -> list[float]:
    """The evaluation command uses MiniLM, including when APP_ENV is test."""
    from app.embeddings import _minilm

    vector = _minilm().encode([question], normalize_embeddings=True)[0]
    return vector.tolist()


def format_result(result: EvaluationResult) -> str:
    if not result.ok:
        return result.message
    lines: list[str] = []
    for item in result.questions:
        lines.append(f"question: {item.question}")
        lines.append(f"tenant: {item.tenant_name} role: {item.role}")
        lines.append("expected:")
        for chunk in item.expected:
            lines.append(f"  {chunk.chunk_id} {chunk.filename} chunk {chunk.chunk_index}")
        lines.append("retrieved:")
        if not item.retrieved:
            lines.append("  none")
        for chunk in item.retrieved:
            lines.append(
                f"  {chunk.rank}. {chunk.chunk_id} {chunk.filename} "
                f"chunk {chunk.chunk_index} cosine {chunk.cosine_similarity:.6f}"
            )
        lines.append(f"Recall@3 {item.recall:.6f}")
        lines.append(f"MRR {item.mrr:.6f}")
        lines.append("")
    lines.append(f"Aggregate Recall@3 {result.recall:.6f}")
    lines.append(f"Aggregate MRR {result.mrr:.6f}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args:
        print("This evaluation does not accept a rankings file. " + NO_SCORE)
        return 2
    try:
        url = require_eval_url()
        from app.config import get_settings

        settings = get_settings()
        engine = create_engine(url, pool_pre_ping=True)
        try:
            result = run_evaluation(
                load_questions(),
                embed=embed_with_minilm,
                engine=engine,
                top_k=settings.rag_top_k,
                min_cosine=settings.rag_min_cosine,
            )
        finally:
            engine.dispose()
    except EvalError as exc:
        print(str(exc))
        return 2
    except Exception as exc:
        print(_public_error(exc))
        print(NO_SCORE)
        return 2
    print(format_result(result))
    if not result.ok:
        return 2
    return 0


def _resolve(engine: Engine, row: dict) -> ExpectedChunk | None:
    _require_fields(row)
    tenant_id = UUID(str(row["tenant_id"]))
    filename = row["expected_doc"]
    chunk_index = int(row["expected_chunk_index"])

    def read(session: Session) -> ExpectedChunk | None:
        tenant = session.execute(
            text("SELECT name FROM tenants WHERE id = :id"),
            {"id": tenant_id},
        ).scalar_one_or_none()
        if tenant is None:
            raise EvalError(f"Tenant {row['tenant_name']} is not visible.")
        if tenant != row["tenant_name"]:
            raise EvalError(f"Tenant {tenant_id} is named {tenant}, not {row['tenant_name']}.")
        found = (
            session.execute(
                text(
                    """
                SELECT c.id AS chunk_id, c.chunk_index, d.id AS document_id, d.original_filename
                FROM chunks AS c
                JOIN documents AS d ON d.id = c.document_id
                WHERE d.original_filename = :filename
                  AND c.chunk_index = :chunk_index
                """
                ),
                {"filename": filename, "chunk_index": chunk_index},
            )
            .mappings()
            .all()
        )
        if len(found) > 1:
            raise EvalError(f"More than one chunk matches {filename} chunk {chunk_index}.")
        if not found:
            return None
        match = found[0]
        return ExpectedChunk(
            chunk_id=str(match["chunk_id"]),
            document_id=str(match["document_id"]),
            filename=match["original_filename"],
            chunk_index=match["chunk_index"],
        )

    return _read(engine, tenant_id, row["role"], read)


def _retrieve(engine: Engine, row: dict, vector: list[float], *, top_k: int, min_cosine: float):
    def read(session: Session) -> list[RetrievedChunkRank]:
        chunks = fetch_authorized_chunks(
            session,
            query_embedding=vector,
            limit=top_k,
            min_cosine=min_cosine,
        )
        return [
            RetrievedChunkRank(
                rank=index,
                chunk_id=str(chunk.id),
                filename=chunk.original_filename,
                chunk_index=chunk.chunk_index,
                cosine_similarity=chunk.cosine_similarity,
            )
            for index, chunk in enumerate(chunks, start=1)
        ]

    return _read(engine, UUID(str(row["tenant_id"])), row["role"], read)


def _read(engine: Engine, tenant_id: UUID, role: str, query):
    session = Session(engine)
    try:
        session.begin()
        # Read-only so an evaluation cannot insert, update, or delete rows.
        session.execute(text("SET TRANSACTION READ ONLY"))
        set_rls_context(session, tenant_id=tenant_id, role=role, is_admin=False)
        return query(session)
    finally:
        session.rollback()
        session.close()


def _require_fields(row: dict) -> None:
    required = ("question", "tenant_name", "tenant_id", "role", "expected_doc", "expected_chunk_index")
    missing = [key for key in required if key not in row]
    if missing:
        raise EvalError("Question is missing " + ", ".join(missing) + ".")


def _public_error(exc: Exception) -> str:
    message = re.sub(r"://[^@\s/]+@", "://", str(exc))
    return f"{type(exc).__name__}: {message}"


if __name__ == "__main__":
    raise SystemExit(main())
