"""Campaigns: named searches with their own targets, keywords and scoring weights.

Every prospect belongs to one campaign. Research runs go to the campaign the user picks;
without a choice they go to the oldest active campaign of the right kind, which is created
on first use (see DEFAULT_CAMPAIGN_NAMES).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, time
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from prospectai.db.base import utcnow
from prospectai.db.enums import CampaignKind, CampaignStatus, ProspectKind
from prospectai.db.models import Campaign, Prospect, ResearchRun, UserProfile
from prospectai.schemas.profile import DailyTargets
from prospectai.services import scoring

DEFAULT_CAMPAIGN_NAMES = {
    ProspectKind.JOB: "Jobs",
    ProspectKind.CLIENT: "Clients",
    ProspectKind.RESEARCH: "Research",
    ProspectKind.STARTUP: "Startups",
    ProspectKind.PROFESSOR: "Professors",
}
# Changing one of these scores the campaign's prospects again.
SCORED_FIELDS = {"scoring_weights", "keywords", "target_countries"}


class CampaignError(ValueError):
    """A campaign request that cannot be carried out, with a message for the user."""


class CampaignNotFoundError(CampaignError):
    pass


def accepts(campaign: Campaign, kind: ProspectKind) -> bool:
    return campaign.kind == CampaignKind.MIXED or campaign.kind.value == kind.value


def _unique_name(session: Session, profile_id: int, name: str) -> str:
    taken = {
        n.casefold()
        for n in session.scalars(sa.select(Campaign.name).where(Campaign.profile_id == profile_id))
    }
    candidate, number = name, 2
    while candidate.casefold() in taken:
        candidate, number = f"{name} {number}", number + 1
    return candidate


def stored_default(session: Session, profile: UserProfile, kind: ProspectKind) -> Campaign | None:
    """The oldest active campaign of this kind, or a paused one if none is active."""
    for wanted in (CampaignStatus.ACTIVE, CampaignStatus.PAUSED):
        campaign = session.scalars(
            sa.select(Campaign)
            .where(
                Campaign.profile_id == profile.id,
                Campaign.kind == CampaignKind(kind.value),
                Campaign.status == wanted,
            )
            .order_by(Campaign.id)
        ).first()
        if campaign is not None:
            return campaign
    return None


def default_campaign(
    session: Session, profile: UserProfile, kind: ProspectKind, *, demo: bool = False
) -> Campaign:
    """Where a run goes when the user chose no campaign: the stored one, or else a new one.

    One that is made for the demo is removed with it, unless the user has worked with it.
    """
    campaign = stored_default(session, profile, kind)
    if campaign is not None:
        return campaign
    # Profiles saved before a kind existed have no target for it. An explicit 0 stays 0.
    targets = {**DailyTargets().model_dump(), **(profile.daily_targets or {})}
    campaign = Campaign(
        profile_id=profile.id,
        name=_unique_name(session, profile.id, DEFAULT_CAMPAIGN_NAMES[kind]),
        kind=CampaignKind(kind.value),
        daily_target=int(targets[kind.value]),
        target_countries=list(profile.target_countries or []),
        is_demo=demo,
    )
    session.add(campaign)
    session.flush()
    return campaign


def get_campaign(session: Session, campaign_id: int) -> Campaign:
    campaign = session.get(Campaign, campaign_id)
    if campaign is None:
        raise CampaignNotFoundError("Campaign not found.")
    return campaign


def campaign_for_run(
    session: Session,
    profile: UserProfile,
    campaign_id: int | None,
    kind: ProspectKind,
    *,
    demo: bool = False,
) -> Campaign:
    if campaign_id is None:
        return default_campaign(session, profile, kind, demo=demo)
    campaign = get_campaign(session, campaign_id)
    if campaign.profile_id != profile.id:  # pragma: no cover - one profile per database
        raise CampaignNotFoundError("Campaign not found.")
    if campaign.status != CampaignStatus.ACTIVE:
        raise CampaignError(f"“{campaign.name}” is {campaign.status.value}. Resume it first.")
    if not accepts(campaign, kind):
        raise CampaignError(
            f"“{campaign.name}” is a {campaign.kind.value} campaign and cannot take "
            f"{kind.value} prospects."
        )
    return campaign


def open_campaigns(session: Session, profile: UserProfile, kind: ProspectKind) -> list[Campaign]:
    """Those the user can choose for a run that finds this kind."""
    active = sa.select(Campaign).where(
        Campaign.profile_id == profile.id, Campaign.status == CampaignStatus.ACTIVE
    )
    return [c for c in session.scalars(active.order_by(Campaign.id)) if accepts(c, kind)]


def _check_name(session: Session, profile_id: int, name: str, exclude: int | None) -> None:
    statement = sa.select(Campaign.id).where(
        Campaign.profile_id == profile_id, sa.func.lower(Campaign.name) == name.casefold()
    )
    if exclude is not None:
        statement = statement.where(Campaign.id != exclude)
    if session.scalar(statement) is not None:
        raise CampaignError("A campaign with this name already exists.")


def create_campaign(session: Session, profile: UserProfile, data: dict[str, Any]) -> Campaign:
    _check_name(session, profile.id, data["name"], None)
    weights = data.get("scoring_weights")
    campaign = Campaign(
        profile_id=profile.id,
        name=data["name"],
        kind=CampaignKind(data["kind"]),
        daily_target=data.get("daily_target", 0),
        target_countries=list(data.get("target_countries") or []),
        keywords=list(data.get("keywords") or []),
        scoring_weights=scoring.validate_weights(weights) if weights else None,
    )
    session.add(campaign)
    session.commit()
    return campaign


def update_campaign(session: Session, campaign: Campaign, changes: dict[str, Any]) -> Campaign:
    """Apply a partial update. `scoring_weights: None` goes back to the default weights."""
    if "name" in changes:
        _check_name(session, campaign.profile_id, changes["name"], campaign.id)
    if "kind" in changes and CampaignKind(changes["kind"]) != campaign.kind:
        new_kind = CampaignKind(changes["kind"])
        kinds = set(
            session.scalars(
                sa.select(Prospect.kind).where(Prospect.campaign_id == campaign.id).distinct()
            )
        )
        if new_kind != CampaignKind.MIXED and kinds - {ProspectKind(new_kind.value)}:
            raise CampaignError(
                "This campaign has prospects of another kind. Use “mixed” or keep the kind."
            )
    for field, value in changes.items():
        if field == "scoring_weights" and value is not None:
            value = scoring.validate_weights(value)
        if field in ("target_countries", "keywords"):
            value = list(value or [])
        setattr(campaign, field, value)
    campaign.is_demo = False  # changed by the user, so it stays when the demo is removed
    if SCORED_FIELDS & changes.keys():
        scoring.rescore(session, campaign_id=campaign.id)
    session.commit()
    return campaign


def delete_campaign(session: Session, campaign: Campaign) -> None:
    count = session.scalar(
        sa.select(sa.func.count(Prospect.id)).where(Prospect.campaign_id == campaign.id)
    )
    if count:
        raise CampaignError(
            f"This campaign has {count} prospect(s). Archive it instead: archived campaigns "
            "keep their prospects and evidence."
        )
    session.delete(campaign)
    session.commit()


# --- statistics ------------------------------------------------------------------------------


@dataclass
class CampaignStats:
    prospect_count: int = 0
    new_today: int = 0
    average_score: float | None = None
    by_status: dict[str, int] | None = None
    run_count: int = 0
    last_run_at: datetime | None = None


def campaign_stats(session: Session, campaign_ids: list[int]) -> dict[int, CampaignStats]:
    stats = {i: CampaignStats(by_status={}) for i in campaign_ids}
    if not campaign_ids:
        return stats
    day_start = datetime.combine(utcnow().date(), time.min, tzinfo=UTC)
    for campaign_id, prospect_status, count, today in session.execute(
        sa.select(
            Prospect.campaign_id,
            Prospect.status,
            sa.func.count(Prospect.id),
            sa.func.sum(sa.case((Prospect.created_at >= day_start, 1), else_=0)),
        )
        .where(Prospect.campaign_id.in_(campaign_ids))
        .group_by(Prospect.campaign_id, Prospect.status)
    ):
        entry = stats[campaign_id]
        entry.by_status = {**(entry.by_status or {}), prospect_status.value: count}
        entry.new_today += today or 0
        entry.prospect_count += count
    for campaign_id, average in session.execute(
        sa.select(Prospect.campaign_id, sa.func.avg(Prospect.score_total))
        .where(Prospect.campaign_id.in_(campaign_ids), Prospect.score_total.is_not(None))
        .group_by(Prospect.campaign_id)
    ):
        stats[campaign_id].average_score = round(float(average), 1)
    for campaign_id, run_count, last_run in session.execute(
        sa.select(
            ResearchRun.campaign_id,
            sa.func.count(ResearchRun.id),
            sa.func.max(ResearchRun.created_at),
        )
        .where(ResearchRun.campaign_id.in_(campaign_ids))
        .group_by(ResearchRun.campaign_id)
    ):
        stats[campaign_id].run_count = run_count
        stats[campaign_id].last_run_at = last_run
    return stats
