"""Limits for messages to startups and research groups, where no job is advertised.

They keep the user from writing to several people at one place: one open message at a time, a
waiting period after a message was sent, and whatever the organization says about applications.
This module holds the queries and the texts. The eligibility check (services/eligibility.py)
and the draft lifecycle (services/drafts.py, services/draft_tasks.py) apply them; none of these
is imported here, so all of them can import this.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

import sqlalchemy as sa
from pydantic import ValidationError
from sqlalchemy.orm import Session

from prospectai.db.enums import (
    DIRECT_KINDS,
    ApplicationPolicy,
    ChannelType,
    DraftStatus,
    ProspectKind,
    ResearchAgent,
    ResearchRunStatus,
)
from prospectai.db.models import (
    Contact,
    ContactChannel,
    Draft,
    Evidence,
    Opportunity,
    Organization,
    Prospect,
    ResearchRun,
    SuppressionEntry,
)
from prospectai.schemas.drafts import DraftTask
from prospectai.services.contact_order import (
    EMAIL_TYPES,
    ORDERED_KINDS,
    channel_rank,
    is_application_address,
    person_rank,
)
from prospectai.services.normalize import domain_of
from prospectai.services.sources.websites import is_denied_host
from prospectai.services.suppression import SuppressionIndex

FORMS_ARE_FOR_DIRECT = "Contact forms are used only for startups and professors."
POLICY_TEXTS = {
    ApplicationPolicy.PAGE_ONLY: "They ask for applications through their page only",
    ApplicationPolicy.NO_UNSOLICITED: "They do not accept unsolicited messages",
}
# Email addresses that say nothing about whose they are when no person is stored with them.
OWNER_UNKNOWN = EMAIL_TYPES - {ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL}
# What several groups of a university can share. An address of one person is never among them.
SHARED_CHANNELS = (
    ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL,
    ChannelType.APPLICATION_URL,
    ChannelType.CONTACT_FORM,
    ChannelType.BUSINESS_PHONE,
)


# --- organizations --------------------------------------------------------------------------


def organization_label(organization: Organization) -> str:
    """A group is named with its university: "Data Systems Group" alone could be anywhere."""
    if organization.parent is None:
        return organization.name
    return f"{organization.name}, {organization.parent.name}"


def with_university(organization: Organization | None) -> list[Organization]:
    """Whose do-not-contact entries count: a group's own and those of its university."""
    if organization is None:
        return []
    return [organization, organization.parent] if organization.parent else [organization]


def own_evidence(prospect: Prospect) -> sa.ColumnElement[bool]:
    """Evidence about this startup or group itself.

    Evidence of people and addresses is left out: it says nothing about the work, and the page may
    be about an advertised job or, for a shared address, another group. Evidence that belongs only
    to an organization is left out too, because a university's covers every group.
    """
    subject = Evidence.prospect_id == prospect.id
    if prospect.opportunity_id is not None:
        subject = sa.or_(Evidence.opportunity_id == prospect.opportunity_id, subject)
    return sa.and_(subject, Evidence.contact_id.is_(None), Evidence.contact_channel_id.is_(None))


def own_domain(organization: Organization) -> str | None:
    """A group has no domain of its own, so the host of its page stands in for it."""
    if organization.domain or organization.parent_id is None or not organization.website_url:
        return organization.domain
    return domain_of(organization.website_url)


# --- who to write to ------------------------------------------------------------------------


def rank_of(kind: ProspectKind, channel: ContactChannel, contact: Contact | None) -> int:
    # An address without a known owner may be anybody's, so it must not pass for the general
    # address. The website scan also stores hiring@ and similar as personal: those are not.
    anybodys = channel.channel_type in OWNER_UNKNOWN and not is_application_address(channel.value)
    return channel_rank(
        kind,
        channel.channel_type,
        channel.value,
        named=anybodys or contact is not None,
        role_title=contact.role_title if contact else None,
    )


def uses_channel(kind: ProspectKind, channel_type: ChannelType) -> bool:
    """A contact form counts only for startups and professors.

    For a job, client or research prospect of the same organization it is left out everywhere, as
    if nobody had found it: it must not turn "No published contact channel yet" into a refusal.
    """
    return kind in DIRECT_KINDS or channel_type != ChannelType.CONTACT_FORM


def shared_channels(session: Session, prospect: Prospect) -> list[ContactChannel]:
    """Channels of a professor's university that were published for this professor's group."""
    group = prospect.organization
    if prospect.kind != ProspectKind.PROFESSOR or group is None or group.parent_id is None:
        return []
    linked = sa.select(Evidence.contact_channel_id).where(
        Evidence.opportunity_id == prospect.opportunity_id,
        Evidence.contact_channel_id.is_not(None),
    )
    return list(
        session.scalars(
            sa.select(ContactChannel)
            .where(
                ContactChannel.organization_id == group.parent_id,
                ContactChannel.contact_id.is_(None),
                ContactChannel.channel_type.in_(SHARED_CHANNELS),
                ContactChannel.id.in_(linked),
            )
            .order_by(ContactChannel.id)
        )
    )


def people_at(session: Session, prospect: Prospect) -> list[Contact]:
    """Everybody stored for the organization, best first, and of equals who can be reached.

    For a startup or group some of them may not be named: see `unnamed`.
    """
    if prospect.kind not in ORDERED_KINDS or prospect.organization_id is None:
        return []
    people = session.scalars(
        sa.select(Contact)
        .where(Contact.organization_id == prospect.organization_id)
        .order_by(Contact.channels.any().desc(), Contact.is_decision_maker.desc(), Contact.id)
    )
    return sorted(people, key=lambda person: person_rank(prospect.kind, person.role_title))


def _is_accepted(page: str) -> bool:
    return not is_denied_host(domain_of(page) or "")


def unnamed(session: Session, prospect: Prospect) -> frozenset[int]:
    """Ids of the people whom a message to this startup or group must not go to or name.

    Another agent may have found them only on LinkedIn or a similar site, which is not accepted
    as a source here. The do-not-contact list and the removal of names must still know them.
    """
    if prospect.kind not in DIRECT_KINDS or prospect.organization_id is None:
        return frozenset()
    page = sa.func.coalesce(Evidence.source_url, Contact.profile_url)
    found = session.execute(
        sa.select(Contact.id, page)
        .outerjoin(Evidence, Evidence.contact_id == Contact.id)
        .where(Contact.organization_id == prospect.organization_id)
    ).all()
    accepted = {id_ for id_, url in found if url is None or _is_accepted(url)}
    return frozenset(id_ for id_, _ in found) - accepted


def main_contact(session: Session, prospect: Prospect) -> Contact | None:
    """The best person to write to, with or without an address."""
    hidden = unnamed(session, prospect)
    return next((p for p in people_at(session, prospect) if p.id not in hidden), None)


def person_source(session: Session, kind: ProspectKind, person: Contact) -> str | None:
    """The page on which this person was found first, for a startup or group an accepted one."""
    pages = session.scalars(
        sa.select(Evidence.source_url).where(Evidence.contact_id == person.id).order_by(Evidence.id)
    )
    for page in (*pages, person.profile_url):
        if page and (kind not in DIRECT_KINDS or _is_accepted(page)):
            return page
    return None


def listed_people(
    suppression: SuppressionIndex,
    kind: ProspectKind,
    people: Sequence[Contact],
    channels: Iterable[tuple[ContactChannel, Contact | None]],
) -> dict[int, SuppressionEntry]:
    """Who is on the do-not-contact list, by name or by any exact address of theirs.

    An address that never gets a draft counts too: the user may have listed just that one.
    """
    if kind not in ORDERED_KINDS:
        return {}
    addresses: dict[int, list[str]] = {person.id: [] for person in people}
    for channel, contact in channels:
        if contact is not None and channel.channel_type in EMAIL_TYPES:
            addresses[contact.id].append(channel.value)
    entries = ((id_, suppression.match_person(id_, own)) for id_, own in addresses.items())
    return {id_: entry for id_, entry in entries if entry is not None}


def group_entry(
    kind: ProspectKind, people: Iterable[Contact], listed: Mapping[int, SuppressionEntry]
) -> SuppressionEntry | None:
    """The do-not-contact entry that covers a professor's whole group.

    A group is the person who leads it: writing to its office would still be writing to them.
    With a second leader who is not on the list, the group stays open.
    """
    if kind != ProspectKind.PROFESSOR:
        return None
    leaders = [person for person in people if person_rank(kind, person.role_title) == 1]
    if not leaders or any(person.id not in listed for person in leaders):
        return None
    return listed[leaders[0].id]


# --- limits ---------------------------------------------------------------------------------


def last_message(session: Session, organization_id: int) -> datetime | None:
    """When the user last wrote there, for a prospect of any kind."""
    return session.scalar(
        sa.select(sa.func.max(Draft.sent_at))
        .join(Prospect, Draft.prospect_id == Prospect.id)
        .where(Prospect.organization_id == organization_id)
    )


def waiting_reason(
    session: Session, organization: Organization, days: int, now: datetime
) -> str | None:
    last = last_message(session, organization.id) if days else None
    if last is None or last <= now - timedelta(days=days):
        return None
    return (
        f"You wrote to {organization_label(organization)} on {last:%Y-%m-%d}. "
        f"New direct messages wait {days} days (Settings → Outreach)."
    )


def policy_reason(opportunity: Opportunity | None) -> str | None:
    """Why only the application page is left. Without a stored quote none is made up."""
    policy = opportunity.application_policy if opportunity else None
    if opportunity is None or policy not in POLICY_TEXTS:
        return None
    quote = (opportunity.application_policy_quote or "").strip()
    return f"{POLICY_TEXTS[policy]}: “{quote}”" if quote else f"{POLICY_TEXTS[policy]}."


def waiting_email_runs(session: Session) -> Iterator[tuple[ResearchRun, DraftTask]]:
    """Email Writer runs without a result yet. An unreadable task cannot be imported either."""
    runs = session.scalars(
        sa.select(ResearchRun)
        .where(
            ResearchRun.agent == ResearchAgent.EMAIL_WRITER,
            ResearchRun.status.in_((ResearchRunStatus.EXPORTED, ResearchRunStatus.RUNNING)),
        )
        .order_by(ResearchRun.id)
    )
    for run in runs:
        try:
            yield run, DraftTask.model_validate(run.task_payload)
        except ValidationError:
            continue


@dataclass(frozen=True)
class OpenMessage:
    """The message that keeps the place, a draft or a waiting run, and the text for the user."""

    reason: str
    draft_id: int | None = None
    run_id: int | None = None


def open_message(
    session: Session,
    prospect: Prospect,
    *,
    exclude_run_id: int | None = None,
    exclude_draft_id: int | None = None,
) -> OpenMessage | None:
    """Why this startup or professor prospect cannot get a message now. Others always can.

    The message may belong to another startup or professor prospect of the same organization.
    A run's own result and a draft that is being finished exclude themselves.
    """
    organization = prospect.organization
    if prospect.kind not in DIRECT_KINDS or organization is None:
        return None

    def message(what: str, **found: int) -> OpenMessage:
        name = organization_label(organization)
        reason = f"There is already an open message to {name} ({what}). Finish or discard it first."
        return OpenMessage(reason, **found)

    prospect_ids = session.scalars(
        sa.select(Prospect.id).where(
            Prospect.organization_id == organization.id, Prospect.kind.in_(DIRECT_KINDS)
        )
    ).all()
    draft_ids = session.scalars(
        sa.select(Draft.id)
        .where(
            Draft.prospect_id.in_(prospect_ids),
            Draft.status != DraftStatus.DISCARDED,
            Draft.sent_at.is_(None),
        )
        .order_by(Draft.id)
    )
    for draft_id in draft_ids:
        if draft_id != exclude_draft_id:
            return message(f"draft {draft_id}", draft_id=draft_id)
    for run, task in waiting_email_runs(session):
        if task.prospect_id in prospect_ids and run.id != exclude_run_id:
            return message(f"research run {run.id}", run_id=run.id)
    return None
