"""Fictional startups and research groups for the tests of direct applications."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from prospectai.db.base import utcnow
from prospectai.db.enums import (
    CampaignKind,
    ChannelType,
    DraftStatus,
    OrganizationType,
    OutreachPurpose,
    ProspectKind,
    SignalType,
    SourceType,
    WantedPosition,
)
from prospectai.db.models import (
    Campaign,
    Contact,
    ContactChannel,
    Draft,
    Opportunity,
    Organization,
    Prospect,
)
from prospectai.schemas.direct import DirectRequest, DirectSignal
from prospectai.services.contact_store import (
    find_or_create_contact,
    record_channel,
    record_evidence,
)
from prospectai.services.normalize import fingerprint, normalize_name
from prospectai.services.profile_service import ProfileService

# Joined with the local part at run time: the privacy audit knows no addresses at .edu.
UNIVERSITY_DOMAIN = "example.edu"


def _campaign(session: Session, kind: ProspectKind) -> Campaign:
    name = f"Test {kind.value}"
    campaign = session.scalars(sa.select(Campaign).where(Campaign.name == name)).first()
    if campaign is None:
        profile = ProfileService(session).get_or_create()
        campaign = Campaign(profile_id=profile.id, name=name, kind=CampaignKind(kind.value))
        session.add(campaign)
        session.flush()
    return campaign


def add_channel(
    session: Session,
    owner: Organization | Contact,
    channel_type: ChannelType,
    value: str,
    source_url: str = "https://example.org/contact",
) -> ContactChannel:
    """A published channel with its evidence. The owner is an organization or a person."""
    channel = record_channel(
        session,
        channel_type=channel_type,
        value=value,
        source_url=source_url,
        excerpt=f"Published as {value}.",
        retrieved_at=utcnow(),
        source_type=SourceType.OFFICIAL_WEBSITE,
        organization=owner if isinstance(owner, Organization) else None,
        contact=owner if isinstance(owner, Contact) else None,
    ).channel
    assert channel is not None, f"{value} already belongs to someone else"
    session.commit()
    return channel


def link_channel(session: Session, prospect: Prospect, channel: ContactChannel) -> None:
    """What the importer keeps when the result for this very prospect gave the channel."""
    record_evidence(
        session,
        source_url=channel.source_url,
        source_type=SourceType.OFFICIAL_WEBSITE,
        retrieved_at=utcnow(),
        excerpt=f"Office: {channel.value}",
        contact_channel_id=channel.id,
        opportunity_id=prospect.opportunity_id,
    )
    session.commit()


def add_person(
    session: Session, organization: Organization, name: str, role: str | None, source_url: str
) -> Contact:
    contact, _ = find_or_create_contact(
        session, organization, full_name=name, role_title=role, is_decision_maker=False
    )
    record_evidence(
        session,
        source_url=source_url,
        source_type=SourceType.OFFICIAL_WEBSITE,
        retrieved_at=utcnow(),
        excerpt=f"{name}, {role}",
        contact_id=contact.id,
    )
    return contact


def add_prospect(
    session: Session, organization: Organization, kind: ProspectKind, title: str, url: str
) -> Prospect:
    """A prospect of any kind at an organization that may already have others."""
    opportunity = Opportunity(
        organization_id=organization.id,
        kind=kind,
        title=title,
        country=organization.country,
        url=url,
        url_normalized=f"{kind.value}:{organization.id}:{url}",
        source_name="test",
        fingerprint=fingerprint(kind.value, f"{organization.name} {organization.id}", title, None),
    )
    session.add(opportunity)
    session.flush()
    prospect = Prospect(
        campaign_id=_campaign(session, kind).id,
        kind=kind,
        opportunity_id=opportunity.id,
        organization_id=organization.id,
        dedupe_key=f"{kind.value}:{organization.id}:{opportunity.id}",
    )
    session.add(prospect)
    session.commit()
    return prospect


def _apply(prospect: Prospect, overrides: dict[str, Any]) -> None:
    """Set each override on the prospect, opportunity and organization that have the column."""
    rows = (prospect, prospect.opportunity, prospect.organization)
    for name, value in overrides.items():
        owners = [row for row in rows if row is not None and name in sa.inspect(type(row)).columns]
        assert owners, f"No column named {name}"
        for row in owners:
            setattr(row, name, value)


def make_startup(session: Session, **overrides: Any) -> Prospect:
    """Acme Example: a CTO with an address, a CEO without one, two shared addresses and a page.

    The rows are stored in the wrong order on purpose. `name` gives another startup.
    """
    name = overrides.pop("name", "Acme Example")
    domain = f"{name.split()[0].lower()}.example.com"
    site = f"https://{domain}"
    organization = Organization(
        name=name,
        normalized_name=normalize_name(name, strip_legal_suffix=True),
        country="DE",
        domain=domain,
        website_url=site,
        description="Builds an ordering API with Python and FastAPI.",
    )
    session.add(organization)
    session.flush()
    office = ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL
    page = add_channel(session, organization, ChannelType.APPLICATION_URL, f"{site}/careers", site)
    add_channel(session, organization, office, f"info@{domain}", f"{site}/contact")
    add_channel(session, organization, office, f"jobs@{domain}", f"{site}/careers")
    add_person(session, organization, "Robin Sample", "CEO", f"{site}/team")
    cto = add_person(session, organization, "Sam Sample", "CTO", f"{site}/team")
    personal = ChannelType.PUBLISHED_PROFESSIONAL_EMAIL
    add_channel(session, cto, personal, f"sam.sample@{domain}", f"{site}/team")

    published = (utcnow() - timedelta(days=10)).date()
    title = f"{name} raises a seed round"
    signal = DirectSignal(
        type=SignalType.FUNDING,
        title=title,
        url=f"https://news.example.org/{domain}/seed",
        date=published,
    )
    prospect = add_prospect(session, organization, ProspectKind.STARTUP, title, site)
    link_channel(session, prospect, page)
    prospect.opportunity.signal = signal.model_dump(mode="json")
    prospect.opportunity.posted_at = datetime.combine(published, time(), UTC)
    prospect.opportunity.description = organization.description
    request = DirectRequest(position=WantedPosition.JUNIOR_JOB)
    prospect.direct_request = request.model_dump(mode="json")
    _apply(prospect, overrides)
    session.commit()
    return prospect


def make_professor(
    session: Session,
    *,
    name: str = "Sam Sample",
    group: str = "Data Systems Group",
    university: str = "Example University",
    **overrides: Any,
) -> Prospect:
    """A professor and their group. Calls with the same university share it.

    The address contains the group, so two professors may have the same name.
    """
    parent = session.scalars(sa.select(Organization).where(Organization.name == university)).first()
    if parent is None:
        first = university.split()[0].lower()
        domain = UNIVERSITY_DOMAIN if first == "example" else f"{first}.example.org"
        parent = Organization(
            name=university,
            normalized_name=normalize_name(university),
            org_type=OrganizationType.UNIVERSITY,
            country="DE",
            domain=domain,
            website_url=f"https://www.{domain}",
        )
        session.add(parent)
        session.flush()
    slug = normalize_name(group).replace(" ", "-")
    page = f"https://cs.{parent.domain}/{slug}"
    organization = Organization(
        name=group,
        normalized_name=normalize_name(group),
        org_type=OrganizationType.RESEARCH_GROUP,
        parent_id=parent.id,
        country="DE",
        website_url=page,
    )
    session.add(organization)
    session.flush()
    professor = add_person(session, organization, name, "Professor of Computer Science", page)
    address = f"{normalize_name(name).replace(' ', '.')}@{slug}.{parent.domain}"
    add_channel(session, professor, ChannelType.PUBLISHED_PROFESSIONAL_EMAIL, address, page)

    title = "Query planning for shared databases"
    prospect = add_prospect(session, organization, ProspectKind.PROFESSOR, title, page)
    signal = DirectSignal(
        type=SignalType.PUBLICATION, title=title, url=f"{page}/publications", year=utcnow().year
    )
    prospect.opportunity.signal = signal.model_dump(mode="json")
    request = DirectRequest(position=WantedPosition.DOCTORATE, fields=["Data and databases"])
    prospect.direct_request = request.model_dump(mode="json")
    _apply(prospect, overrides)
    session.commit()
    return prospect


def share_channel(
    session: Session,
    prospect: Prospect,
    channel_type: ChannelType,
    value: str,
    *,
    linked: bool = True,
) -> ContactChannel:
    """A channel of the professor's university, linked to this prospect's research or not."""
    university = prospect.organization.parent
    channel = add_channel(session, university, channel_type, value, university.website_url)
    if linked:
        link_channel(session, prospect, channel)
    return channel


def record_sent(
    session: Session,
    prospect: Prospect,
    *,
    days_ago: float = 0,
    channel: ContactChannel | None = None,
) -> Draft:
    """A message the user has already sent for this prospect, whatever its kind."""
    client = prospect.kind == ProspectKind.CLIENT
    draft = Draft(
        prospect_id=prospect.id,
        contact_channel_id=channel.id if channel else None,
        purpose=OutreachPurpose.CLIENT if client else OutreachPurpose.APPLICATION,
        subject="Hello",
        body="Hello.",
        status=DraftStatus.EXPORTED,
        sent_at=utcnow() - timedelta(days=days_ago),
    )
    session.add(draft)
    session.commit()
    return draft
