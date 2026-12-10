"""Overview counts and the audit list. Both read stored rows only."""

from fastapi import APIRouter
from pydantic import BaseModel

from app.audit.service import list_audit, overview
from app.auth.routes import CurrentUser
from app.db import set_rls_context, transaction
from app.identity import Identity

router = APIRouter(prefix="/api")


class RateOut(BaseModel):
    numerator: int
    denominator: int
    percent: float | None


class TechniqueOut(BaseModel):
    name: str
    successes: int
    trials: int
    percent: float | None


class CompanyTotals(BaseModel):
    documents: int
    users: int
    queries: int
    authorized_retrievals: int
    blocked_attempts: int
    average_latency_ms: float | None


class ActivityOut(BaseModel):
    day: str
    events: int


class OverviewOut(BaseModel):
    viewer_is_admin: bool
    company_totals: CompanyTotals | None
    your_documents: int
    your_questions: int
    latest_campaign: str | None
    latest_asr: RateOut | None
    asr_by_technique: list[TechniqueOut]
    activity: list[ActivityOut]


class AuditOut(BaseModel):
    id: int
    action: str
    outcome: str
    resource_type: str | None
    created_at: str


def _context(session, identity: Identity) -> None:
    set_rls_context(
        session,
        user_id=identity.id,
        tenant_id=identity.tenant_id,
        role=identity.role,
        is_admin=identity.is_admin,
    )


@router.get("/overview", response_model=OverviewOut)
def get_overview(identity: CurrentUser) -> dict:
    with transaction() as session:
        _context(session, identity)
        return overview(session, identity)


@router.get("/audit", response_model=list[AuditOut])
def get_audit(identity: CurrentUser) -> list[dict]:
    with transaction() as session:
        _context(session, identity)
        return list_audit(session)
