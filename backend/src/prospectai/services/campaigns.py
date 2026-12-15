"""Default campaigns. Full campaign management arrives in Phase 4.

Each research run belongs to a campaign. Until users can create their own, every profile
gets one default campaign per prospect kind, with the daily target from onboarding.
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.orm import Session

from prospectai.db.enums import CampaignKind, ProspectKind
from prospectai.db.models import Campaign, UserProfile

DEFAULT_CAMPAIGN_NAMES = {
    ProspectKind.JOB: "Jobs",
    ProspectKind.CLIENT: "Clients",
    ProspectKind.RESEARCH: "Research",
}


def default_campaign(session: Session, profile: UserProfile, kind: ProspectKind) -> Campaign:
    name = DEFAULT_CAMPAIGN_NAMES[kind]
    campaign = session.scalars(
        sa.select(Campaign).where(Campaign.profile_id == profile.id, Campaign.name == name)
    ).first()
    if campaign is None:
        campaign = Campaign(
            profile_id=profile.id,
            name=name,
            kind=CampaignKind(kind.value),
            daily_target=int((profile.daily_targets or {}).get(kind.value, 0)),
            target_countries=list(profile.target_countries or []),
        )
        session.add(campaign)
        session.flush()
    return campaign
