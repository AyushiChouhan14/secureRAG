"""Chat HTTP API. Role and tenant come from the session, not the JSON body."""

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from app.auth.routes import CsrfUser, CurrentUser
from app.chat.service import ask, history
from app.db import set_rls_context, transaction
from app.identity import Identity
from app.llm.ollama import ModelUnavailable

router = APIRouter(prefix="/api/chat")


class ChatIn(BaseModel):
    """A question. Extra fields, including role and tenant_id, are ignored."""

    model_config = ConfigDict(extra="ignore")

    question: str = Field(min_length=1, max_length=4000)


class RetrievalOut(BaseModel):
    document_id: str
    chunk_id: str
    chunk_index: int
    original_filename: str
    cosine_similarity: float


class ChatOut(BaseModel):
    id: str
    question: str
    answer: str
    citations: list[str]
    retrieval: list[RetrievalOut]
    llm_provider: str
    outcome: str
    created_at: str


def _context(session, identity: Identity) -> None:
    set_rls_context(
        session,
        user_id=identity.id,
        tenant_id=identity.tenant_id,
        role=identity.role,
        is_admin=identity.is_admin,
    )


def _client_ip(request: Request) -> str | None:
    if request.client is None:
        return None
    return request.client.host


@router.post("", response_model=ChatOut)
def post_chat(body: ChatIn, request: Request, identity: CsrfUser) -> dict:
    with transaction() as session:
        _context(session, identity)
        try:
            return ask(session, identity, body.question, _client_ip(request))
        except ModelUnavailable:
            # Caught here so the audit row commits. The error text has no prompt.
            pass
    raise HTTPException(status_code=503, detail="The local model is unavailable.")


@router.get("/history", response_model=list[ChatOut])
def get_history(identity: CurrentUser) -> list[dict]:
    with transaction() as session:
        _context(session, identity)
        return history(session)
