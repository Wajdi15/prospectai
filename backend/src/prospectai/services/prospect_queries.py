"""Read models for prospects: filtered lists, details with evidence, and dashboard counts."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, time
from typing import Any

import sqlalchemy as sa
from pydantic import ValidationError
from sqlalchemy.orm import InstrumentedAttribute, Session, aliased, joinedload

from prospectai.db.base import utcnow
from prospectai.db.enums import (
    DIRECT_KINDS,
    ChannelType,
    EligibilityStatus,
    ProspectKind,
    ProspectStatus,
    RemotePolicy,
    ResearchRunStatus,
)
from prospectai.db.models import (
    Activity,
    Campaign,
    Contact,
    ContactChannel,
    Evidence,
    Opportunity,
    Organization,
    Prospect,
    ResearchRun,
    Resume,
)
from prospectai.schemas.direct import read_request, read_signal
from prospectai.schemas.research_api import (
    ActivityOut,
    ChannelOut,
    ContactOut,
    EvidenceOut,
    KindCounts,
    OrganizationOut,
    ProspectDetail,
    ProspectFilters,
    ProspectPage,
    ProspectRow,
    ScoreOut,
    SummaryOut,
)
from prospectai.services.contact_store import PAGE_RANK, only_linked
from prospectai.services.direct import (
    channel_evidence,
    channels_of,
    organization_label,
    scanned_careers_pages,
    unnamed,
    with_university,
)
from prospectai.services.direct_text import POSITION_LABELS
from prospectai.services.evidence_queries import like_pattern

MAX_PAGE = 200


@dataclass
class ProspectQuery:
    """Filters for the prospect list and for exports. Every field is optional."""

    campaign_id: int | None = None
    kind: ProspectKind | None = None
    statuses: list[ProspectStatus] = field(default_factory=list)
    country: str | None = None
    source: str | None = None
    remote_policy: RemotePolicy | None = None
    min_score: int | None = None
    has_contact: bool | None = None
    eligibility: EligibilityStatus | None = None
    text: str | None = None
    include_demo: bool = True
    sort: str = "newest"


# Pages about the work. For a professor, pages of a colleague or an address are stored with the
# person or the channel as well, and are shown there.
_ABOUT_THE_WORK = (Evidence.contact_id.is_(None), Evidence.contact_channel_id.is_(None))


def _of_university(column: InstrumentedAttribute[Any]) -> sa.ScalarSelect[Any]:
    """A column of the university of a research group, and NULL for all others."""
    university = aliased(Organization)
    return (
        sa.select(getattr(university, column.key))
        .where(university.id == Organization.parent_id)
        .correlate(Organization)
        .scalar_subquery()
    )


def _country() -> sa.ColumnElement[str | None]:
    own = (Opportunity.country, Organization.country)
    return sa.func.coalesce(*own, _of_university(Organization.country))


def _counts() -> tuple[sa.ScalarSelect[int], sa.ScalarSelect[int]]:
    evidence_count = (
        sa.select(sa.func.count(Evidence.id))
        .where(Evidence.opportunity_id == Prospect.opportunity_id, *_ABOUT_THE_WORK)
        .correlate(Prospect)
        .scalar_subquery()
    )
    contact_count = (
        sa.select(sa.func.count(Contact.id))
        .where(Contact.organization_id == Prospect.organization_id)
        .correlate(Prospect)
        .scalar_subquery()
    )
    return evidence_count, contact_count


def filtered(session: Session, query: ProspectQuery) -> sa.Select[Any]:
    """Prospects with their opportunity, organization and campaign, filtered and sorted."""
    evidence_count, contact_count = _counts()
    country = _country()
    statement = (
        sa.select(Prospect, Opportunity, Organization, Campaign, evidence_count, contact_count)
        .join(Campaign, Campaign.id == Prospect.campaign_id)
        .outerjoin(Opportunity, Opportunity.id == Prospect.opportunity_id)
        .outerjoin(Organization, Organization.id == Prospect.organization_id)
        .options(joinedload(Organization.parent))  # for the label of a research group
    )
    if query.campaign_id is not None:
        statement = statement.where(Prospect.campaign_id == query.campaign_id)
    if query.kind is not None:
        statement = statement.where(Prospect.kind == query.kind)
    if query.statuses:
        statement = statement.where(Prospect.status.in_(query.statuses))
    if query.country:
        statement = statement.where(country == query.country.upper())
    if query.source:
        statement = statement.where(Opportunity.source_name == query.source)
    if query.remote_policy is not None:
        statement = statement.where(Opportunity.remote_policy == query.remote_policy)
    if query.min_score is not None:
        statement = statement.where(Prospect.score_total >= query.min_score)
    if query.has_contact is not None:
        has_contact = sa.or_(
            sa.exists().where(Contact.organization_id == Prospect.organization_id),
            # The same rules as services/direct.py channels_of.
            sa.exists().where(
                ContactChannel.organization_id == Prospect.organization_id,
                sa.not_(only_linked()),
                sa.or_(
                    ContactChannel.channel_type.not_in(PAGE_RANK),
                    sa.and_(
                        ContactChannel.channel_type == ChannelType.CONTACT_FORM,
                        Prospect.kind.in_(DIRECT_KINDS),
                    ),
                    sa.and_(
                        ContactChannel.channel_type == ChannelType.APPLICATION_URL,
                        sa.or_(
                            Prospect.kind != ProspectKind.STARTUP,
                            sa.exists().where(
                                Evidence.contact_channel_id == ContactChannel.id,
                                Evidence.opportunity_id == Prospect.opportunity_id,
                            ),
                            ContactChannel.id.in_(scanned_careers_pages(session)),
                        ),
                    ),
                ),
            ),
            sa.exists().where(
                Evidence.organization_id == Prospect.organization_id,
                Evidence.contact_channel_id.is_not(None),
            ),
        )
        statement = statement.where(has_contact if query.has_contact else sa.not_(has_contact))
    if query.eligibility is not None:
        statement = statement.where(Prospect.eligibility_status == query.eligibility)
    if not query.include_demo:
        statement = statement.where(Prospect.is_demo.is_(False))
    if query.text and query.text.strip():
        # LIKE wildcards typed by the user are matched literally.
        pattern = like_pattern(query.text[:100])
        # As in services/direct.py organization_label. NULL without a university.
        label = Organization.name + ", " + _of_university(Organization.name)
        statement = statement.where(
            sa.or_(
                Opportunity.title.ilike(pattern, escape="\\"),
                Organization.name.ilike(pattern, escape="\\"),
                label.ilike(pattern, escape="\\"),
                Prospect.notes.ilike(pattern, escape="\\"),
            )
        )
    order = {
        "score": [Prospect.score_total.desc().nulls_last()],
        "deadline": [Opportunity.deadline_at.asc().nulls_last()],
        "posted": [Opportunity.posted_at.desc().nulls_last()],
        "organization": [sa.func.lower(Organization.name).asc().nulls_last()],
    }.get(query.sort, [])
    return statement.order_by(*order, Prospect.created_at.desc(), Prospect.id.desc())


def list_prospects(
    session: Session, query: ProspectQuery, *, limit: int = 50, offset: int = 0
) -> ProspectPage:
    statement = filtered(session, query)
    total = session.scalar(sa.select(sa.func.count()).select_from(statement.subquery())) or 0
    rows = session.execute(statement.limit(min(limit, MAX_PAGE)).offset(max(offset, 0))).all()
    return ProspectPage(items=[to_row(*row) for row in rows], total=total)


def filter_options(session: Session) -> ProspectFilters:
    country = _country()
    countries = session.scalars(
        sa.select(country)
        .select_from(Prospect)
        .outerjoin(Opportunity, Opportunity.id == Prospect.opportunity_id)
        .outerjoin(Organization, Organization.id == Prospect.organization_id)
        .where(country.is_not(None))
        .distinct()
        .order_by(country)
    )
    sources = session.scalars(
        sa.select(Opportunity.source_name)
        .join(Prospect, Prospect.opportunity_id == Opportunity.id)
        .distinct()
        .order_by(Opportunity.source_name)
    )
    return ProspectFilters(countries=list(countries), sources=list(sources))


def to_row(
    prospect: Prospect,
    opportunity: Opportunity | None,
    organization: Organization | None,
    campaign: Campaign,
    evidence_count: int | None,
    contact_count: int | None,
) -> ProspectRow:
    return ProspectRow(
        id=prospect.id,
        kind=prospect.kind,
        status=prospect.status,
        title=opportunity.title if opportunity else None,
        organization_name=organization_label(organization) if organization else None,
        country=(opportunity.country if opportunity else None)
        or next((row.country for row in with_university(organization) if row.country), None),
        remote_policy=opportunity.remote_policy if opportunity else None,
        url=opportunity.url if opportunity else None,
        source_name=opportunity.source_name if opportunity else None,
        evidence_count=evidence_count or 0,
        contact_count=contact_count or 0,
        score_total=prospect.score_total,
        eligibility_status=prospect.eligibility_status,
        campaign_id=campaign.id,
        campaign_name=campaign.name,
        research_run_id=prospect.research_run_id,
        posted_at=opportunity.posted_at if opportunity else None,
        deadline_at=opportunity.deadline_at if opportunity else None,
        is_demo=prospect.is_demo,
        created_at=prospect.created_at,
    )


def score_out(breakdown: dict[str, Any] | None) -> ScoreOut | None:
    if not breakdown:
        return None
    try:
        return ScoreOut.model_validate(breakdown)
    except ValidationError:
        return None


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


def _channels(session: Session, prospect: Prospect) -> dict[int | None, list[ChannelOut]]:
    """The channels by the id of the person they lead to, and all others under None."""
    found: dict[int | None, list[ChannelOut]] = {}
    for c, contact in sorted(channels_of(session, prospect), key=lambda entry: entry[0].id):
        pages = channel_evidence(prospect, c, contact)
        channel = ChannelOut(
            id=c.id,
            type=c.channel_type,
            value=c.value,
            source_url=c.source_url,
            verification_status=c.verification_status,
            verified_at=c.verified_at,
            verification_method=c.verification_method,
            verification_detail=c.verification_detail,
            is_demo=c.is_demo,
            evidence=_evidence_for(session, Evidence.contact_channel_id, c.id, pages),
        )
        found.setdefault(contact.id if contact else None, []).append(channel)
    return found


def _organization_out(session: Session, organization: Organization) -> OrganizationOut:
    """The organization with its register data, which a research group has from its university."""
    found = OrganizationOut.model_validate(organization, from_attributes=True)
    # Facts about the organization itself (registers), not the posting's pages.
    facts = (Evidence.opportunity_id.is_(None), Evidence.contact_channel_id.is_(None))
    evidence = [
        row
        for place in with_university(organization)
        for row in _evidence_for(session, Evidence.organization_id, place.id, *facts)
    ]
    parent = organization.parent
    if parent is None:
        return found.model_copy(update={"evidence": evidence})
    return found.model_copy(
        update={
            "evidence": evidence,
            "parent_name": parent.name,
            "country": organization.country or parent.country,
            "registry_source": parent.registry_source,
            "registry_id": parent.registry_id,
            "registry_status": parent.registry_status,
        }
    )


def _policy_page(session: Session, opportunity: Opportunity) -> str | None:
    """The page where the sentence about applications was read. It is stored as evidence."""
    if not opportunity.application_policy_quote:
        return None
    return session.scalars(
        sa.select(Evidence.source_url)
        .where(
            Evidence.opportunity_id == opportunity.id,
            Evidence.excerpt == opportunity.application_policy_quote,
        )
        .order_by(Evidence.retrieved_at.desc(), Evidence.id.desc())
    ).first()


def prospect_detail(session: Session, prospect_id: int) -> ProspectDetail | None:
    prospect = session.get(Prospect, prospect_id)
    if prospect is None:
        return None
    opportunity = prospect.opportunity
    organization = prospect.organization
    evidence = (
        _evidence_for(session, Evidence.opportunity_id, opportunity.id, *_ABOUT_THE_WORK)
        if opportunity
        else []
    )
    channels = _channels(session, prospect)
    contacts = []
    hidden = unnamed(session, prospect)
    if organization is not None:
        for contact in session.scalars(
            sa.select(Contact)
            .where(Contact.organization_id == organization.id, Contact.id.not_in(hidden))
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
                    channels=channels.get(contact.id, []),
                    evidence=_evidence_for(
                        session,
                        Evidence.contact_id,
                        contact.id,
                        Evidence.contact_channel_id.is_(None),
                    ),
                )
            )
    row = to_row(
        prospect, opportunity, organization, prospect.campaign, len(evidence), len(contacts)
    )
    activities = session.scalars(
        sa.select(Activity)
        .where(Activity.prospect_id == prospect.id)
        .order_by(Activity.occurred_at.desc(), Activity.id.desc())
        .limit(100)
    )
    request = read_request(prospect)
    return ProspectDetail(
        **row.model_dump(),
        summary=opportunity.description if opportunity else None,
        location_text=opportunity.location_text if opportunity else None,
        requirements_text=opportunity.requirements_text if opportunity else None,
        agent_notes=prospect.agent_notes,
        notes=prospect.notes,
        eligibility_reasons=list(prospect.eligibility_reasons or []),
        follow_up_at=prospect.follow_up_at,
        first_seen_at=opportunity.first_seen_at if opportunity else None,
        last_seen_at=opportunity.last_seen_at if opportunity else None,
        score=score_out(prospect.score_breakdown),
        activities=activities_out(session, list(activities)),
        organization=_organization_out(session, organization) if organization else None,
        evidence=evidence,
        contacts=contacts,
        channels=channels.get(None, []),
        signal=read_signal(opportunity) if opportunity else None,
        position=POSITION_LABELS[request.position] if request else None,
        fields=request.fields if request else [],
        application_policy=opportunity.application_policy if opportunity else None,
        application_policy_quote=opportunity.application_policy_quote if opportunity else None,
        application_policy_url=_policy_page(session, opportunity) if opportunity else None,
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


def activities_out(session: Session, activities: list[Activity]) -> list[ActivityOut]:
    """Timeline entries, each with the version of the résumé it records."""
    resume_ids = {a.resume_id for a in activities if a.resume_id is not None}
    versions = (
        {
            resume_id: version
            for resume_id, version in session.execute(
                sa.select(Resume.id, Resume.version).where(Resume.id.in_(resume_ids))
            )
        }
        if resume_ids
        else {}
    )
    return [
        ActivityOut(
            id=a.id,
            kind=a.kind,
            description=a.description,
            occurred_at=a.occurred_at,
            resume_id=a.resume_id,
            resume_version=versions.get(a.resume_id) if a.resume_id is not None else None,
        )
        for a in activities
    ]
