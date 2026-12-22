"""Application tracker, timeline entries, follow-up reminders and analytics."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from prospectai.api.deps import SessionDep
from prospectai.db.enums import ProspectStatus
from prospectai.db.models import Prospect
from prospectai.schemas.research_api import ActivityOut
from prospectai.schemas.tracking import (
    ActivityIn,
    AnalyticsOut,
    FollowUpIn,
    FunnelOut,
    LastActivity,
    NamedFunnel,
    TrackerRowOut,
    WeekOut,
)
from prospectai.services import tracking

router = APIRouter(prefix="/api", tags=["tracking"])


def _prospect(session: SessionDep, prospect_id: int) -> Prospect:
    prospect = session.get(Prospect, prospect_id)
    if prospect is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Prospect not found.")
    return prospect


@router.get("/tracker", response_model=list[TrackerRowOut])
def tracker(
    session: SessionDep,
    campaign_id: int | None = None,
    statuses: Annotated[list[ProspectStatus] | None, Query(alias="status")] = None,
    include_demo: bool = False,
) -> list[TrackerRowOut]:
    rows = tracking.tracker(
        session, campaign_id=campaign_id, statuses=statuses, include_demo=include_demo
    )
    return [
        TrackerRowOut(
            prospect_id=row.prospect.id,
            kind=row.prospect.kind,
            title=row.title,
            organization_name=row.organization_name,
            campaign_id=row.prospect.campaign_id,
            campaign_name=row.campaign_name,
            status=row.prospect.status,
            eligibility_status=row.prospect.eligibility_status,
            follow_up_at=row.prospect.follow_up_at,
            overdue=row.overdue,
            sent_at=row.sent_at,
            last_activity=LastActivity(
                kind=row.last_activity.kind,
                label=tracking.ACTIVITY_LABELS[row.last_activity.kind],
                description=row.last_activity.description,
                occurred_at=row.last_activity.occurred_at,
            )
            if row.last_activity
            else None,
            is_demo=row.prospect.is_demo,
        )
        for row in rows
    ]


@router.post(
    "/prospects/{prospect_id}/activities",
    response_model=ActivityOut,
    status_code=status.HTTP_201_CREATED,
)
def add_activity(prospect_id: int, body: ActivityIn, session: SessionDep) -> ActivityOut:
    prospect = _prospect(session, prospect_id)
    try:
        activity = tracking.log_activity(
            session, prospect, body.kind, body.description, body.occurred_at, body.resume_id
        )
    except tracking.TrackingError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return ActivityOut(
        id=activity.id,
        kind=activity.kind,
        description=activity.description,
        occurred_at=activity.occurred_at,
    )


@router.put("/prospects/{prospect_id}/follow-up", status_code=status.HTTP_204_NO_CONTENT)
def set_follow_up(prospect_id: int, body: FollowUpIn, session: SessionDep) -> None:
    tracking.set_follow_up(session, _prospect(session, prospect_id), body.follow_up_at)


@router.get("/analytics", response_model=AnalyticsOut)
def analytics(session: SessionDep, include_demo: bool = False) -> AnalyticsOut:
    data = tracking.analytics(session, include_demo=include_demo)
    return AnalyticsOut(
        total=FunnelOut(**vars(data.total)),
        by_campaign=[
            NamedFunnel(name=name, campaign_id=cid, **vars(funnel))
            for cid, name, funnel in data.by_campaign
        ],
        by_source=[NamedFunnel(name=name, **vars(funnel)) for name, funnel in data.by_source],
        by_status=data.by_status,
        drafts=data.drafts,
        weekly=[WeekOut(week_start=w, sent=s, replies=r) for w, s, r in data.weekly],
        follow_ups_due=data.follow_ups_due,
        notes=data.notes,
    )
