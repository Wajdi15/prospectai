"""Campaign management and scoring settings."""

from __future__ import annotations

import sqlalchemy as sa
from fastapi import APIRouter, HTTPException, status

from prospectai.api.deps import SessionDep
from prospectai.db.models import Campaign
from prospectai.schemas.campaigns import (
    CampaignCreate,
    CampaignOut,
    CampaignUpdate,
    CriterionInfo,
    RescoreOut,
)
from prospectai.services import campaigns, scoring
from prospectai.services.profile_service import ProfileService

router = APIRouter(prefix="/api/campaigns", tags=["campaigns"])


def _out(campaign: Campaign, stats: campaigns.CampaignStats) -> CampaignOut:
    return CampaignOut(
        id=campaign.id,
        name=campaign.name,
        kind=campaign.kind,
        status=campaign.status,
        daily_target=campaign.daily_target,
        target_countries=list(campaign.target_countries or []),
        keywords=list(campaign.keywords or []),
        scoring_weights=scoring.campaign_weights(campaign),  # type: ignore[arg-type]
        uses_default_weights=not campaign.scoring_weights,
        is_demo=campaign.is_demo,
        created_at=campaign.created_at,
        prospect_count=stats.prospect_count,
        new_today=stats.new_today,
        average_score=stats.average_score,
        by_status=stats.by_status or {},
        run_count=stats.run_count,
        last_run_at=stats.last_run_at,
    )


def _one(session: SessionDep, campaign: Campaign) -> CampaignOut:
    return _out(campaign, campaigns.campaign_stats(session, [campaign.id])[campaign.id])


def _get(session: SessionDep, campaign_id: int) -> Campaign:
    try:
        return campaigns.get_campaign(session, campaign_id)
    except campaigns.CampaignNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc


def _unprocessable(exc: Exception) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc))


@router.get("/scoring", response_model=list[CriterionInfo])
def scoring_criteria() -> list[CriterionInfo]:
    return [
        CriterionInfo(key=key, label=label, default_weight=scoring.DEFAULT_WEIGHTS[key])
        for key, label in scoring.CRITERIA.items()
    ]


@router.get("", response_model=list[CampaignOut])
def list_campaigns(session: SessionDep) -> list[CampaignOut]:
    rows = list(session.scalars(sa.select(Campaign).order_by(Campaign.status, Campaign.id)))
    stats = campaigns.campaign_stats(session, [c.id for c in rows])
    return [_out(c, stats[c.id]) for c in rows]


@router.post("", response_model=CampaignOut, status_code=status.HTTP_201_CREATED)
def create_campaign(body: CampaignCreate, session: SessionDep) -> CampaignOut:
    profile = ProfileService(session).get()
    if profile is None or profile.onboarding_completed_at is None:
        raise _unprocessable(ValueError("Finish onboarding before creating campaigns."))
    try:
        campaign = campaigns.create_campaign(session, profile, body.model_dump(mode="json"))
    except (campaigns.CampaignError, scoring.WeightsError) as exc:
        raise _unprocessable(exc) from exc
    return _one(session, campaign)


@router.get("/{campaign_id}", response_model=CampaignOut)
def get_campaign(campaign_id: int, session: SessionDep) -> CampaignOut:
    return _one(session, _get(session, campaign_id))


@router.patch("/{campaign_id}", response_model=CampaignOut)
def update_campaign(campaign_id: int, body: CampaignUpdate, session: SessionDep) -> CampaignOut:
    campaign = _get(session, campaign_id)
    changes = body.model_dump(mode="json", exclude_unset=True)
    try:
        campaigns.update_campaign(session, campaign, changes)
    except (campaigns.CampaignError, scoring.WeightsError) as exc:
        session.rollback()
        raise _unprocessable(exc) from exc
    return _one(session, campaign)


@router.delete("/{campaign_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_campaign(campaign_id: int, session: SessionDep) -> None:
    campaign = _get(session, campaign_id)
    try:
        campaigns.delete_campaign(session, campaign)
    except campaigns.CampaignError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.post("/{campaign_id}/rescore", response_model=RescoreOut)
def rescore_campaign(campaign_id: int, session: SessionDep) -> RescoreOut:
    campaign = _get(session, campaign_id)
    scored = scoring.rescore(session, campaign_id=campaign.id)
    session.commit()
    return RescoreOut(scored=scored)
