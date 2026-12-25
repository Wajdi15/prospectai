"""Limits for messages to startups and research groups, where no job is advertised.

They keep the user from writing to several people at one place: one open message at a time, a
waiting period after a message was sent, and whatever the organization says about applications.
This module holds the queries and the texts. The eligibility check (services/eligibility.py)
and the draft lifecycle (services/drafts.py, services/draft_tasks.py) apply them; none of these
is imported here, so all of them can import this.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TypeVar

import sqlalchemy as sa
from pydantic import ValidationError
from sqlalchemy.orm import Session

from prospectai.db.base import local_day
from prospectai.db.enums import (
    DIRECT_KINDS,
    ApplicationPolicy,
    ChannelType,
    DraftStatus,
    ProspectKind,
    ResearchAgent,
    ResearchRunStatus,
    SourceType,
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
)
from prospectai.schemas.drafts import DraftTask
from prospectai.services.contact_order import (
    EMAIL_TYPES,
    ORDERED_KINDS,
    channel_rank,
    is_application_address,
    leads_group,
    person_rank,
)
from prospectai.services.contact_store import (
    channel_key,
    for_the_owner,
    is_personal_address,
    is_shared_office,
    only_linked,
    users_by_channel,
)
from prospectai.services.direct_import import is_own_site
from prospectai.services.html_extract import is_advert_url
from prospectai.services.identity import Mailbox, Names, compare_names, mailbox_of
from prospectai.services.normalize import domain_of
from prospectai.services.page_address import page_address
from prospectai.services.sources.websites import is_denied_host, same_site

POLICY_TEXTS = {
    ApplicationPolicy.PAGE_ONLY: "They ask for applications through their page only",
    ApplicationPolicy.NO_UNSOLICITED: "They do not accept unsolicited messages",
}
# Email addresses that say nothing about whose they are when no person is stored with them.
OWNER_UNKNOWN = EMAIL_TYPES - {ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL}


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


def _site_of(university: Organization) -> str | None:
    """Its domain, also when that could not be stored because another row has it."""
    return university.domain or domain_of(university.website_url or "")


def is_own_work(prospect: Prospect, reader: Contact | None) -> bool:
    """Whether the publication or project of a professor's prospect is the reader's own.

    It belongs to the main contact. A colleague or the coordinator reads about it, too.
    """
    if prospect.kind != ProspectKind.PROFESSOR or reader is None:
        return True
    return prospect.contact_id in (None, reader.id)


# --- who to write to ------------------------------------------------------------------------


def _place_of(channel: ContactChannel) -> Organization | None:
    """Where a channel was stored: the organization itself, or that of its owner."""
    return channel.contact.organization if channel.contact else channel.organization


def rank_of(kind: ProspectKind, channel: ContactChannel, contact: Contact | None) -> int:
    # An address without a known owner may be anybody's, so it must not pass for the general
    # address. The website scan also stores hiring@ and machine.learning@ as personal: those are
    # not.
    anybodys = channel.channel_type in OWNER_UNKNOWN and not (
        is_application_address(channel.value) or mailbox_of(channel.value, ()) == Mailbox.OFFICE
    )
    place = None
    if kind == ProspectKind.PROFESSOR:
        place = _place_of(channel)
        # The office of a group whose reader another group has named (`shared_channels`).
        anybodys = anybodys and channel.contact_id is None
    university = _site_of(place.parent or place) if place else None
    return channel_rank(
        kind,
        channel.channel_type,
        channel.value,
        named=anybodys or contact is not None,
        role_title=contact.role_title if contact else None,
        university=university,
        organization=contact.organization.name if contact else None,
    )


def uses_channel(kind: ProspectKind, channel_type: ChannelType) -> bool:
    """A contact form counts only for startups and professors.

    For a job, client or research prospect of the same organization it is left out everywhere, as
    if nobody had found it: it must not turn "No published contact channel yet" into a refusal.
    """
    return kind in DIRECT_KINDS or channel_type != ChannelType.CONTACT_FORM


def is_linked(prospect: Prospect) -> sa.ColumnElement[bool]:
    """Channels that a result for this prospect itself gave."""
    linked = sa.select(Evidence.contact_channel_id).where(
        Evidence.opportunity_id == prospect.opportunity_id,
        Evidence.contact_channel_id.is_not(None),
    )
    return ContactChannel.id.in_(linked)


def scanned_careers_pages(session: Session, *only: sa.ColumnElement[bool]) -> set[int]:
    """The careers pages that the website scan read on the own site of a startup.

    Where the scan can tell, not the page of one advertised job. Only the scan stores the checksum
    of an application page, also for a page that a result had named before.
    """
    rows = session.execute(
        sa.select(ContactChannel, Organization, Evidence.source_url)
        .join(Organization, ContactChannel.organization_id == Organization.id)
        .join(Evidence, Evidence.contact_channel_id == ContactChannel.id)
        .where(
            ContactChannel.channel_type == ChannelType.APPLICATION_URL,
            for_the_owner(),
            sa.or_(
                Evidence.content_sha256.is_not(None),
                sa.and_(
                    Evidence.research_run_id.is_(None),
                    Evidence.source_type == SourceType.OFFICIAL_WEBSITE,
                ),
            ),
            *only,
        )
    )
    return {
        channel.id
        for channel, organization, source_url in rows
        if channel_key(channel.channel_type, source_url) == channel.value_normalized
        and _is_on_own_site(organization, channel.value)
        and not is_advert_url(channel.value)
    }


def _is_on_own_site(organization: Organization, url: str) -> bool:
    website = organization.website_url or f"https://{organization.domain or ''}"
    page, start = page_address(url), page_address(website)
    site = organization.domain or (start.host if start else "")
    if page is None or not site or not same_site(page.host, site):
        return False
    return is_own_site(organization.name, website)


def _without_adverts(
    session: Session, prospect: Prospect, found: list[tuple[ContactChannel, Contact | None]]
) -> list[tuple[ContactChannel, Contact | None]]:
    """The application pages of a startup are those that its own results gave, and the careers
    page that the website scan found.

    One that came with a job or client is usually the form of one advertised job.
    """
    pages = {c.id for c, _ in found if c.channel_type == ChannelType.APPLICATION_URL}
    if prospect.kind != ProspectKind.STARTUP or not pages:
        return found
    among = ContactChannel.id.in_(pages)
    own = sa.select(ContactChannel.id).where(among, is_linked(prospect))
    adverts = pages.difference(session.scalars(own), scanned_careers_pages(session, among))
    return [entry for entry in found if entry[0].id not in adverts]


def shared_channels(session: Session, prospect: Prospect) -> list[ContactChannel]:
    """Offices, pages and forms at a university that were published for this professor's group.

    An address that turned out to be that of a professor is nobody's office. In their own group it
    is listed with their name (`_lent_channels`). A secretary can be named for it elsewhere.
    """
    group = prospect.organization
    if prospect.kind != ProspectKind.PROFESSOR or group is None or group.parent_id is None:
        return []
    found = session.scalars(
        sa.select(ContactChannel).where(is_linked(prospect)).order_by(ContactChannel.id)
    ).all()
    users = users_by_channel(session, found) if found else {}
    return [
        channel
        for channel in found
        if (place := _place_of(channel)) is not None
        and group.parent_id in (place.id, place.parent_id)
        and is_shared_office(channel, users.get(channel.id, []))
    ]


def _lent_channels(
    session: Session, organization_id: int
) -> list[tuple[ContactChannel, Contact | None]]:
    """Channels stored at the other place of a university, group or not, but used here too.

    See services/contact_store.py: a professor can be known at both places.
    """
    rows = session.execute(
        sa.select(ContactChannel, Contact)
        .select_from(Evidence)
        .join(ContactChannel, Evidence.contact_channel_id == ContactChannel.id)
        .outerjoin(Contact, Evidence.contact_id == Contact.id)
        .where(
            sa.or_(
                Contact.organization_id == organization_id,
                Evidence.organization_id == organization_id,
            )
        )
        .order_by(Evidence.id)
    )
    return [(channel, contact) for channel, contact in rows]


def channels_of(
    session: Session, prospect: Prospect
) -> list[tuple[ContactChannel, Contact | None]]:
    """Every way to reach this prospect once, each with the person it leads to, if any."""
    organization_id = prospect.organization_id
    if organization_id is None:
        return []
    of_the_place = session.scalars(
        sa.select(ContactChannel)
        .where(ContactChannel.organization_id == organization_id, sa.not_(only_linked()))
        .order_by(ContactChannel.id)
    )
    of_people = session.execute(
        sa.select(ContactChannel, Contact)
        .join(Contact, ContactChannel.contact_id == Contact.id)
        .where(Contact.organization_id == organization_id)
        .order_by(Contact.is_decision_maker.desc(), Contact.id, ContactChannel.id)
    )
    found: list[tuple[ContactChannel, Contact | None]] = [
        *((channel, None) for channel in of_the_place),
        *((channel, contact) for channel, contact in of_people),
        *_lent_channels(session, organization_id),
        *((channel, None) for channel in shared_channels(session, prospect)),
    ]
    named = {channel.id for channel, contact in found if contact is not None}
    once: dict[int, tuple[ContactChannel, Contact | None]] = {}
    for channel, contact in found:
        if contact is not None or channel.id not in named:
            once.setdefault(channel.id, (channel, contact))
    used = [e for e in once.values() if uses_channel(prospect.kind, e[0].channel_type)]
    return _without_adverts(session, prospect, used)


def channel_evidence(
    prospect: Prospect, channel: ContactChannel, contact: Contact | None
) -> sa.ColumnElement[bool]:
    """The pages that show this channel to this prospect.

    A page that shows an office for another group says nothing here, and its text may be about
    that group. So of a channel from the other place only the rows count that lead here. A page
    of a startup has two rows for one source, and the one for everybody there is enough.
    """
    mine = [Evidence.organization_id == prospect.organization_id]
    if prospect.kind == ProspectKind.PROFESSOR and prospect.opportunity_id is not None:
        mine.append(Evidence.opportunity_id == prospect.opportunity_id)
    if contact is not None:
        mine.append(Evidence.contact_id == contact.id)
    owner = channel.contact.organization_id if channel.contact else channel.organization_id
    if owner == prospect.organization_id:
        mine.append(for_the_owner())
    return sa.and_(Evidence.contact_channel_id == channel.id, sa.or_(*mine))


def known_addresses(session: Session, prospect: Prospect) -> set[str]:
    """Every address stored for the organization and its people, or linked to either.

    Texts must not contain them, so addresses count that are not listed for the prospect.
    """
    opportunity = prospect.opportunity
    organization = prospect.organization or (opportunity.organization if opportunity else None)
    if organization is None:
        return set()
    people = sa.select(Contact.id).where(Contact.organization_id == organization.id)
    links = [Evidence.organization_id == organization.id, Evidence.contact_id.in_(people)]
    if opportunity is not None:
        links.append(Evidence.opportunity_id == opportunity.id)
    linked = sa.select(Evidence.contact_channel_id).where(
        Evidence.contact_channel_id.is_not(None), sa.or_(*links)
    )
    values = sa.select(ContactChannel.value).where(
        ContactChannel.channel_type.in_(EMAIL_TYPES),
        sa.or_(
            ContactChannel.organization_id == organization.id,
            ContactChannel.contact_id.in_(people),
            ContactChannel.id.in_(linked),
        ),
    )
    return set(session.scalars(values))


def people_at(session: Session, prospect: Prospect) -> list[Contact]:
    """Everybody stored for the organization, best first, and of equals who can be reached.

    For a startup or group some of them may not be named: see `unnamed`. The prospect of a
    professor is about its main contact, who comes before the other leaders of the group.
    """
    if prospect.kind not in ORDERED_KINDS or prospect.organization_id is None:
        return []
    people = session.scalars(
        sa.select(Contact)
        .where(Contact.organization_id == prospect.organization_id)
        .order_by(Contact.channels.any().desc(), Contact.is_decision_maker.desc(), Contact.id)
    )
    return sorted(
        people,
        key=lambda person: (
            person_rank(prospect.kind, person.role_title, person.organization.name),
            is_after_main(prospect, person),
        ),
    )


def is_after_main(prospect: Prospect, person: Contact | None) -> bool:
    """Whether the main contact of a professor's prospect goes before this person."""
    return not is_own_work(prospect, person)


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


def group_leaders(session: Session, university_id: int) -> dict[int, list[Contact]]:
    """Who stands for each research group of a university, by the id of the group.

    A group is the people who lead it, and whoever its prospect is about.
    """
    here = Organization.parent_id == university_id
    mains = set(
        session.scalars(
            sa.select(Prospect.contact_id)
            .join(Organization, Prospect.organization_id == Organization.id)
            .where(Prospect.kind == ProspectKind.PROFESSOR, here)
        )
    )
    people = session.scalars(
        sa.select(Contact)
        .join(Organization, Contact.organization_id == Organization.id)
        .where(here)
        .order_by(Contact.id)
    )
    found: dict[int, list[Contact]] = {}
    for person in people:
        if leads_group(person.role_title) or person.id in mains:
            found.setdefault(person.organization_id, []).append(person)
    return found


_Entry = TypeVar("_Entry")


def group_entry(
    kind: ProspectKind, people: Iterable[Contact], listed: Mapping[int, _Entry]
) -> _Entry | None:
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
    return _waiting_text(organization, last, days)


def _waiting_text(organization: Organization, last: datetime, days: int) -> str:
    return (
        f"You wrote to {organization_label(organization)} on {local_day(last)}. "
        f"New direct messages wait {days} days (Settings → Outreach)."
    )


@dataclass(frozen=True)
class WaitingLeader:
    """Somebody who leads a group to which the user wrote within the waiting period."""

    person: Contact
    reason: str

    def is_one_of(self, people: Iterable[Contact]) -> bool:
        """The same professor can be stored in several groups."""
        name = self.person.full_name
        return any(
            person.id == self.person.id or compare_names(person.full_name, name) == Names.EQUAL
            for person in people
        )


def _waiting_leaders(
    session: Session, university_id: int, days: int, now: datetime
) -> list[WaitingLeader]:
    """Whose addresses wait at every group of the university, not only at their own.

    An office is not among them: it also works for groups that got no message.
    """
    written_to = sa.select(Prospect.organization_id).join(Draft, Draft.prospect_id == Prospect.id)
    groups = session.scalars(
        sa.select(Organization)
        .where(
            Organization.parent_id == university_id,
            Organization.id.in_(written_to.where(Draft.sent_at.is_not(None))),
        )
        .order_by(Organization.id)
    )
    reasons = {group.id: waiting_reason(session, group, days, now) for group in groups}
    if not any(reasons.values()):
        return []
    leaders = group_leaders(session, university_id)
    return [
        WaitingLeader(person, reason)
        for group_id, reason in reasons.items()
        if reason is not None
        for person in leaders.get(group_id, [])
    ]


def _waiting_addresses(
    session: Session, university_id: int, days: int, now: datetime
) -> dict[int, dict[int, str]]:
    """Personal addresses that got a message for any prospect of the university lately.

    By the id of the channel, with a reason for each organization that a message was about. The
    letter can have been about another group than the one that this person leads.
    """
    found = session.execute(
        sa.select(ContactChannel, Organization, sa.func.max(Draft.sent_at))
        .select_from(Draft)
        .join(ContactChannel, Draft.contact_channel_id == ContactChannel.id)
        .join(Prospect, Draft.prospect_id == Prospect.id)
        .join(Organization, Prospect.organization_id == Organization.id)
        .where(
            sa.or_(Organization.id == university_id, Organization.parent_id == university_id),
            Draft.sent_at > now - timedelta(days=days),
        )
        .group_by(ContactChannel.id, Organization.id)
        .order_by(Organization.id)
    ).all()
    users = users_by_channel(session, {channel for channel, _, _ in found}) if found else {}
    reasons: dict[int, dict[int, str]] = {}
    for channel, organization, last in found:
        if is_personal_address(session, channel, users.get(channel.id, [])):
            text = _waiting_text(organization, last, days)
            reasons.setdefault(channel.id, {})[organization.id] = text
    return reasons


@dataclass(frozen=True)
class Waiting:
    """Whose addresses wait at a university with research groups, whatever group shows them."""

    leaders: list[WaitingLeader]
    addresses: dict[int, dict[int, str]]  # see `_waiting_addresses`

    @classmethod
    def load(cls, session: Session, university_id: int, days: int, now: datetime) -> Waiting:
        return cls(
            _waiting_leaders(session, university_id, days, now),
            _waiting_addresses(session, university_id, days, now),
        )

    def reasons(
        self, channel: ContactChannel, readers: Iterable[Contact], organization: Organization
    ) -> list[str]:
        """One for each other group that was written to. The own one waits as a whole."""
        found = dict(self.addresses.get(channel.id, {}))
        for leader in self.leaders:
            if leader.is_one_of(readers):
                found[leader.person.organization_id] = leader.reason
        return [found[id_] for id_ in sorted(found) if id_ != organization.id]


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
