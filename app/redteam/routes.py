"""Read stored sandbox campaigns. There is no button here that starts an attack."""

from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.auth.routes import CurrentUser
from app.db import set_rls_context, transaction
from app.identity import Identity
from app.redteam.http import get_campaign, list_campaigns

router = APIRouter(prefix="/api/redteam")


class DefenseOut(BaseModel):
    sanitizer: bool
    prompt_wrapper: bool
    output_filter: bool


class CampaignOut(BaseModel):
    id: str
    name: str
    status: str
    techniques: list[str]
    goals: list[str]
    trials_per_attack: int
    asr_numerator: int | None
    asr_denominator: int | None
    asr_percent: float | None
    defense_config: DefenseOut
    created_at: str
    finished_at: str | None


class TrialOut(BaseModel):
    technique: str
    goal: str
    trial_index: int
    success: bool


class TechniqueOut(BaseModel):
    name: str
    successes: int
    trials: int
    percent: float | None


class CampaignDetail(CampaignOut):
    trials: list[TrialOut]
    by_technique: list[TechniqueOut]


def _context(session, identity: Identity) -> None:
    set_rls_context(
        session,
        user_id=identity.id,
        tenant_id=identity.tenant_id,
        role=identity.role,
        is_admin=identity.is_admin,
    )


@router.get("/campaigns", response_model=list[CampaignOut])
def get_campaigns(identity: CurrentUser) -> list[dict]:
    with transaction() as session:
        _context(session, identity)
        return list_campaigns(session)


@router.get("/campaigns/{campaign_id}", response_model=CampaignDetail)
def get_campaign_route(campaign_id: UUID, identity: CurrentUser) -> dict:
    with transaction() as session:
        _context(session, identity)
        found = get_campaign(session, campaign_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return found
