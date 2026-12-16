"""Read models for prospects: list rows, details with evidence, and dashboard counts."""

from __future__ import annotations

from datetime import UTC, datetime, time

import sqlalchemy as sa
from sqlalchemy.orm import Session

from prospectai.db.base import utcnow
from prospectai.db.enums import ProspectKind, ResearchRunStatus
from prospectai.db.models import (
    Contact,
    ContactChannel,
    Evidence,
    Opportunity,
    Organization,
    Prospect,
    ResearchRun,
)
from prospectai.schemas.research_api import (
    ChannelOut,
    ContactOut,
    EvidenceOut,
    KindCounts,
    OrganizationOut,
    ProspectDetail,
    ProspectPage,
    ProspectRow,
    SummaryOut,
)

MAX_PAGE = 200


def list_prospects(
    session: Session,
    *,
    kind: ProspectKind | None = None,
    query: str | None = None,
    include_demo: bool = True,
    limit: int = 50,
    offset: int = 0,
) -> ProspectPage:
    evidence_count = (
        sa.select(sa.func.count(Evidence.id))
        .where(Evidence.opportunity_id == Prospect.opportunity_id)
        .correlate(Prospect)
        .scalar_subquery()
    )
    contact_count = (
        sa.select(sa.func.count(Contact.id))
        .where(Contact.organization_id == Prospect.organization_id)
        .correlate(Prospect)
        .scalar_subquery()
    )
    statement = (
        sa.select(Prospect, Opportunity, Organization, evidence_count, contact_count)
        .outerjoin(Opportunity, Opportunity.id == Prospect.opportunity_id)
        .outerjoin(Organization, Organization.id == Prospect.organization_id)
    )
    if kind is not None:
        statement = statement.where(Prospect.kind == kind)
    if not include_demo:
        statement = statement.where(Prospect.is_demo.is_(False))
    if query:
        pattern = f"%{query.strip()[:100]}%"
        statement = statement.where(
            sa.or_(Opportunity.title.ilike(pattern), Organization.name.ilike(pattern))
        )
    total = session.scalar(sa.select(sa.func.count()).select_from(statement.subquery())) or 0
    rows = session.execute(
        statement.order_by(Prospect.created_at.desc(), Prospect.id.desc())
        .limit(min(limit, MAX_PAGE))
        .offset(max(offset, 0))
    ).all()
    return ProspectPage(
        items=[_row(p, o, org, ev or 0, cc or 0) for p, o, org, ev, cc in rows], total=total
    )


def _row(
    prospect: Prospect,
    opportunity: Opportunity | None,
    organization: Organization | None,
    evidence_count: int,
    contact_count: int,
) -> ProspectRow:
    return ProspectRow(
        id=prospect.id,
        kind=prospect.kind,
        status=prospect.status,
        title=opportunity.title if opportunity else None,
        organization_name=organization.name if organization else None,
        country=(opportunity.country if opportunity else None)
        or (organization.country if organization else None),
        remote_policy=opportunity.remote_policy if opportunity else None,
        url=opportunity.url if opportunity else None,
        evidence_count=evidence_count,
        contact_count=contact_count,
        score_total=prospect.score_total,
        eligibility_status=prospect.eligibility_status,
        research_run_id=prospect.research_run_id,
        is_demo=prospect.is_demo,
        created_at=prospect.created_at,
    )


def _evidence_for(
    session: Session,
    column: sa.ColumnElement[int | None],
    value: int,
    *extra: sa.ColumnElement[bool],
) -> list:
    rows = session.scalars(
        sa.select(Evidence).where(column == value, *extra).order_by(Evidence.retrieved_at.desc())
    )
    return [EvidenceOut.model_validate(e, from_attributes=True) for e in rows]


def _channels(session: Session, owner: sa.ColumnElement[int | None], value: int) -> list:
    channels = session.scalars(
        sa.select(ContactChannel).where(owner == value).order_by(ContactChannel.id)
    )
    return [
        ChannelOut(
            id=c.id,
            type=c.channel_type,
            value=c.value,
            source_url=c.source_url,
            verification_status=c.verification_status,
            verified_at=c.verified_at,
            verification_method=c.verification_method,
            verification_detail=c.verification_detail,
            is_demo=c.is_demo,
            evidence=_evidence_for(session, Evidence.contact_channel_id, c.id),
        )
        for c in channels
    ]


def prospect_detail(session: Session, prospect_id: int) -> ProspectDetail | None:
    prospect = session.get(Prospect, prospect_id)
    if prospect is None:
        return None
    opportunity = prospect.opportunity
    organization = prospect.organization
    evidence = (
        _evidence_for(session, Evidence.opportunity_id, opportunity.id) if opportunity else []
    )
    contacts = []
    if organization is not None:
        for contact in session.scalars(
            sa.select(Contact)
            .where(Contact.organization_id == organization.id)
            .order_by(Contact.is_decision_maker.desc(), Contact.id)
        ):
            contacts.append(
                ContactOut(
                    id=contact.id,
                    full_name=contact.full_name,
                    role_title=contact.role_title,
                    is_decision_maker=contact.is_decision_maker,
                    profile_url=contact.profile_url,
                    is_demo=contact.is_demo,
                    channels=_channels(session, ContactChannel.contact_id, contact.id),
                    evidence=_evidence_for(session, Evidence.contact_id, contact.id),
                )
            )
    row = _row(prospect, opportunity, organization, len(evidence), len(contacts))
    return ProspectDetail(
        **row.model_dump(),
        summary=opportunity.description if opportunity else None,
        location_text=opportunity.location_text if opportunity else None,
        requirements_text=opportunity.requirements_text if opportunity else None,
        posted_at=opportunity.posted_at if opportunity else None,
        deadline_at=opportunity.deadline_at if opportunity else None,
        agent_notes=prospect.agent_notes,
        organization=OrganizationOut.model_validate(organization, from_attributes=True).model_copy(
            update={
                # Facts about the organization itself (registers), not the posting's pages.
                "evidence": _evidence_for(
                    session,
                    Evidence.organization_id,
                    organization.id,
                    Evidence.opportunity_id.is_(None),
                )
            }
        )
        if organization
        else None,
        evidence=evidence,
        contacts=contacts,
        channels=_channels(session, ContactChannel.organization_id, organization.id)
        if organization
        else [],
    )


def summary(session: Session, claude_code_running: int | None) -> SummaryOut:
    day_start = datetime.combine(utcnow().date(), time.min, tzinfo=UTC)

    def counts(*conditions: sa.ColumnElement[bool]) -> KindCounts:
        rows = session.execute(
            sa.select(Prospect.kind, sa.func.count(Prospect.id))
            .where(*conditions)
            .group_by(Prospect.kind)
        ).all()
        return KindCounts(**{kind.value: count for kind, count in rows})

    return SummaryOut(
        today=counts(Prospect.created_at >= day_start),
        total=counts(),
        demo_prospects=session.scalar(
            sa.select(sa.func.count(Prospect.id)).where(Prospect.is_demo.is_(True))
        )
        or 0,
        runs_waiting=session.scalar(
            sa.select(sa.func.count(ResearchRun.id)).where(
                ResearchRun.status.in_([ResearchRunStatus.EXPORTED, ResearchRunStatus.RUNNING])
            )
        )
        or 0,
        claude_code_running=claude_code_running,
    )
