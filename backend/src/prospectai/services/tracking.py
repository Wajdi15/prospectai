"""Application tracking and analytics.

Everything here records what the user did and reports on it. A follow-up date is a reminder
for the user: ProspectAI never sends a follow-up, or anything else, by itself.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from sqlalchemy.orm import Session

from prospectai.db.base import utcnow
from prospectai.db.enums import ActivityKind, DraftStatus, ProspectStatus, ResumeStatus
from prospectai.db.models import Activity, Campaign, Draft, Opportunity, Prospect, Resume
from prospectai.services.direct import organization_label
from prospectai.services.prospect_service import STATUS_LABELS, set_status

LOGGABLE = (
    ActivityKind.APPLICATION_SUBMITTED,
    ActivityKind.MESSAGE_SENT_MANUALLY,
    ActivityKind.REPLY_RECEIVED,
    ActivityKind.INTERVIEW,
    ActivityKind.NOTE,
)
ACTIVITY_LABELS = {
    ActivityKind.CREATED: "Created",
    ActivityKind.STATUS_CHANGE: "Status changed",
    ActivityKind.NOTE: "Note",
    ActivityKind.APPLICATION_SUBMITTED: "Application sent",
    ActivityKind.MESSAGE_SENT_MANUALLY: "Message sent",
    ActivityKind.REPLY_RECEIVED: "Reply received",
    ActivityKind.INTERVIEW: "Interview",
    ActivityKind.FOLLOW_UP_DUE: "Follow-up reminder",
    ActivityKind.RESUME_PREPARED: "Résumé prepared",
}
PIPELINE = (
    ProspectStatus.CONTACTED,
    ProspectStatus.APPLIED,
    ProspectStatus.INTERVIEWING,
    ProspectStatus.OFFER,
)
REACHED = (*PIPELINE, ProspectStatus.REJECTED)
SENT_KINDS = (ActivityKind.APPLICATION_SUBMITTED, ActivityKind.MESSAGE_SENT_MANUALLY)
BEFORE_INTERVIEW = (
    ProspectStatus.NEW,
    ProspectStatus.REVIEWING,
    ProspectStatus.SHORTLISTED,
    ProspectStatus.CONTACTED,
    ProspectStatus.APPLIED,
)


class TrackingError(ValueError):
    pass


def log_activity(
    session: Session,
    prospect: Prospect,
    kind: ActivityKind,
    description: str | None = None,
    occurred_at: datetime | None = None,
    resume_id: int | None = None,
) -> Activity:
    if kind not in LOGGABLE:
        raise TrackingError("This kind of entry is recorded by ProspectAI itself.")
    now = utcnow()
    when = occurred_at.astimezone(UTC) if occurred_at else now
    if when > now + timedelta(minutes=5):
        raise TrackingError("Entries record what already happened; use a follow-up date instead.")
    text = (description or "").strip()[:2000] or None
    if kind == ActivityKind.NOTE and not text:
        raise TrackingError("A note needs some text.")
    if resume_id is not None:
        if kind != ActivityKind.APPLICATION_SUBMITTED:
            raise TrackingError("Only an application can record which résumé was sent.")
        resume = session.get(Resume, resume_id)
        if resume is None or resume.prospect_id != prospect.id:
            raise TrackingError("That résumé does not belong to this prospect.")
        if resume.status == ResumeStatus.DISCARDED:
            raise TrackingError("That résumé was discarded.")
    activity = Activity(
        prospect_id=prospect.id,
        campaign_id=prospect.campaign_id,
        resume_id=resume_id,
        kind=kind,
        description=text,
        occurred_at=when,
    )
    session.add(activity)
    if kind in SENT_KINDS and prospect.status in BEFORE_INTERVIEW[:3]:
        application = kind == ActivityKind.APPLICATION_SUBMITTED
        set_status(
            session, prospect, ProspectStatus.APPLIED if application else ProspectStatus.CONTACTED
        )
    elif kind == ActivityKind.INTERVIEW and prospect.status in BEFORE_INTERVIEW:
        set_status(session, prospect, ProspectStatus.INTERVIEWING)
    session.commit()
    return activity


def set_follow_up(session: Session, prospect: Prospect, when: datetime | None) -> Prospect:
    """Set or clear the reminder date. It only shows up in the tracker."""
    when = when.astimezone(UTC) if when else None
    prospect.follow_up_at = when
    if when is not None:
        session.add(
            Activity(
                prospect_id=prospect.id,
                campaign_id=prospect.campaign_id,
                kind=ActivityKind.FOLLOW_UP_DUE,
                description=f"Reminder set for {when:%Y-%m-%d}",
            )
        )
    session.commit()
    return prospect


# --- tracker --------------------------------------------------------------------------------


@dataclass
class TrackerRow:
    prospect: Prospect
    campaign_name: str
    title: str
    organization_name: str | None
    last_activity: Activity | None
    sent_at: datetime | None
    overdue: bool


def tracker(
    session: Session,
    *,
    campaign_id: int | None = None,
    statuses: list[ProspectStatus] | None = None,
    include_demo: bool = False,
    now: datetime | None = None,
) -> list[TrackerRow]:
    """Prospects you are working on: in the pipeline, with a reminder or with a sent message."""
    now = now or utcnow()
    sent = (
        sa.select(Draft.prospect_id, sa.func.max(Draft.sent_at).label("sent_at"))
        .where(Draft.sent_at.is_not(None))
        .group_by(Draft.prospect_id)
        .subquery()
    )
    query = (
        sa.select(Prospect, Campaign.name, sent.c.sent_at)
        .join(Campaign, Prospect.campaign_id == Campaign.id)
        .outerjoin(sent, sent.c.prospect_id == Prospect.id)
        .where(
            sa.or_(
                Prospect.status.in_(statuses or PIPELINE),
                Prospect.follow_up_at.is_not(None),
                sent.c.sent_at.is_not(None),
            )
            if not statuses
            else Prospect.status.in_(statuses)
        )
        .order_by(
            Prospect.follow_up_at.is_(None),
            Prospect.follow_up_at,
            Prospect.updated_at.desc(),
            Prospect.id.desc(),
        )
        .limit(500)
    )
    if campaign_id is not None:
        query = query.where(Prospect.campaign_id == campaign_id)
    if not include_demo:
        query = query.where(Prospect.is_demo.is_(False))
    rows = session.execute(query).all()
    ids = [row[0].id for row in rows]
    latest: dict[int, Activity] = {}
    if ids:
        for activity in session.scalars(
            sa.select(Activity)
            .where(
                Activity.prospect_id.in_(ids),
                # The status has its own column; reminders show as the follow-up date.
                Activity.kind.not_in((ActivityKind.STATUS_CHANGE, ActivityKind.FOLLOW_UP_DUE)),
            )
            .order_by(Activity.occurred_at.desc(), Activity.id.desc())
        ):
            if activity.prospect_id is not None:
                latest.setdefault(activity.prospect_id, activity)
    result = []
    for prospect, campaign_name, sent_at in rows:
        opportunity = prospect.opportunity
        organization = prospect.organization
        result.append(
            TrackerRow(
                prospect=prospect,
                campaign_name=campaign_name,
                title=opportunity.title
                if opportunity
                else (organization_label(organization) if organization else "Prospect"),
                organization_name=organization_label(organization) if organization else None,
                last_activity=latest.get(prospect.id),
                sent_at=sent_at,
                overdue=prospect.follow_up_at is not None and prospect.follow_up_at <= now,
            )
        )
    return result


# --- analytics ------------------------------------------------------------------------------


@dataclass
class Funnel:
    found: int = 0
    shortlisted: int = 0
    reached: int = 0
    replied: int = 0
    interviewed: int = 0
    offers: int = 0


@dataclass
class Analytics:
    total: Funnel
    by_campaign: list[tuple[int, str, Funnel]]
    by_source: list[tuple[str, Funnel]]
    by_status: dict[str, int]
    drafts: dict[str, int]
    weekly: list[tuple[str, int, int]]  # week start, messages sent, replies
    follow_ups_due: int
    notes: list[str] = field(default_factory=list)


def analytics(session: Session, *, include_demo: bool = False, weeks: int = 8) -> Analytics:
    """Counts per stage. A prospect counts once per stage it reached, from what you recorded."""
    demo_filter = [] if include_demo else [Prospect.is_demo.is_(False)]
    prospects = session.execute(
        sa.select(
            Prospect.id,
            Prospect.status,
            Prospect.campaign_id,
            Campaign.name,
            Opportunity.source_name,
            Prospect.follow_up_at,
        )
        .join(Campaign, Prospect.campaign_id == Campaign.id)
        .outerjoin(Opportunity, Prospect.opportunity_id == Opportunity.id)
        .where(*demo_filter)
    ).all()
    kinds_by_prospect: dict[int, set[ActivityKind]] = {}
    for prospect_id, kind in session.execute(
        sa.select(Activity.prospect_id, Activity.kind)
        .where(
            Activity.kind.in_((*SENT_KINDS, ActivityKind.REPLY_RECEIVED, ActivityKind.INTERVIEW))
        )
        .distinct()
    ):
        if prospect_id is not None:
            kinds_by_prospect.setdefault(prospect_id, set()).add(kind)

    total = Funnel()
    campaigns: dict[int, tuple[str, Funnel]] = {}
    sources: dict[str, Funnel] = {}
    by_status: Counter[str] = Counter()
    now = utcnow()
    due = 0
    for prospect_id, status, campaign_id, campaign_name, source, follow_up in prospects:
        kinds = kinds_by_prospect.get(prospect_id, set())
        stages = Funnel(found=1)
        stages.shortlisted = int(status == ProspectStatus.SHORTLISTED or status in REACHED)
        stages.reached = int(status in REACHED or bool(kinds & set(SENT_KINDS)))
        stages.replied = int(ActivityKind.REPLY_RECEIVED in kinds)
        stages.interviewed = int(
            status in (ProspectStatus.INTERVIEWING, ProspectStatus.OFFER)
            or ActivityKind.INTERVIEW in kinds
        )
        stages.offers = int(status == ProspectStatus.OFFER)
        stages.shortlisted = max(stages.shortlisted, stages.reached)
        for target in (
            total,
            campaigns.setdefault(campaign_id, (campaign_name, Funnel()))[1],
            sources.setdefault(source or "Not recorded", Funnel()),
        ):
            for name in ("found", "shortlisted", "reached", "replied", "interviewed", "offers"):
                setattr(target, name, getattr(target, name) + getattr(stages, name))
        by_status[STATUS_LABELS[status]] += 1
        if follow_up is not None and follow_up <= now:
            due += 1

    draft_filter = [] if include_demo else [Draft.is_demo.is_(False)]
    drafts: Counter[str] = Counter()
    for status, sent_at, count in session.execute(
        sa.select(Draft.status, Draft.sent_at.is_not(None), sa.func.count())
        .where(*draft_filter)
        .group_by(Draft.status, Draft.sent_at.is_not(None))
    ):
        drafts["created"] += count
        if status != DraftStatus.DISCARDED:
            drafts[status.value] += count
        if sent_at:
            drafts["sent"] += count

    start = (now - timedelta(days=now.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    ) - timedelta(weeks=weeks - 1)
    sent_weeks: Counter[str] = Counter()
    reply_weeks: Counter[str] = Counter()
    activity_query = (
        sa.select(Activity.kind, Activity.occurred_at)
        .join(Prospect, Activity.prospect_id == Prospect.id)
        .where(
            Activity.occurred_at >= start,
            Activity.kind.in_((*SENT_KINDS, ActivityKind.REPLY_RECEIVED)),
            *demo_filter,
        )
    )
    for kind, occurred in session.execute(activity_query):
        week = (occurred - timedelta(days=occurred.weekday())).strftime("%Y-%m-%d")
        (reply_weeks if kind == ActivityKind.REPLY_RECEIVED else sent_weeks)[week] += 1
    weekly = []
    for index in range(weeks):
        week = (start + timedelta(weeks=index)).strftime("%Y-%m-%d")
        weekly.append((week, sent_weeks[week], reply_weeks[week]))

    return Analytics(
        total=total,
        by_campaign=sorted(
            ((cid, name, funnel) for cid, (name, funnel) in campaigns.items()),
            key=lambda row: (-row[2].found, row[1].lower()),
        ),
        by_source=sorted(sources.items(), key=lambda row: (-row[1].found, row[0].lower())),
        by_status=dict(by_status),
        drafts=dict(drafts),
        weekly=weekly,
        follow_ups_due=due,
        notes=[
            "Stages come from what you recorded: statuses, sent drafts and timeline entries.",
        ],
    )
