"""Application tracker and analytics API models."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, ConfigDict, StringConstraints

from prospectai.db.enums import ActivityKind, EligibilityStatus, ProspectKind, ProspectStatus


class ActivityIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: ActivityKind
    description: Annotated[str, StringConstraints(max_length=2000)] | None = None
    occurred_at: AwareDatetime | None = None
    resume_id: int | None = None


class FollowUpIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    follow_up_at: AwareDatetime | None


class LastActivity(BaseModel):
    kind: ActivityKind
    label: str
    description: str | None
    occurred_at: datetime


class TrackerRowOut(BaseModel):
    prospect_id: int
    kind: ProspectKind
    title: str
    organization_name: str | None
    campaign_id: int
    campaign_name: str
    status: ProspectStatus
    eligibility_status: EligibilityStatus
    follow_up_at: datetime | None
    overdue: bool
    sent_at: datetime | None
    last_activity: LastActivity | None
    is_demo: bool


class FunnelOut(BaseModel):
    found: int
    shortlisted: int
    reached: int
    replied: int
    interviewed: int
    offers: int


class NamedFunnel(FunnelOut):
    name: str
    campaign_id: int | None = None


class WeekOut(BaseModel):
    week_start: str
    sent: int
    replies: int


class AnalyticsOut(BaseModel):
    total: FunnelOut
    by_campaign: list[NamedFunnel]
    by_source: list[NamedFunnel]
    by_status: dict[str, int]
    drafts: dict[str, int]
    weekly: list[WeekOut]
    follow_ups_due: int
    notes: list[str]
