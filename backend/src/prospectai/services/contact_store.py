"""Store contacts, contact channels and evidence with one set of rules.

Used by the research importer (Claude results) and by ProspectAI's own sources (websites,
registries, job boards, optional providers).

* A channel is identified by its normalized value and belongs to one owner (a contact or
  an organization). A value already recorded for another owner is never re-linked.
* A channel type only moves up, as stronger evidence arrives:
  unverified email < verified email < email published on a page, and
  contact form < application page.
* Evidence is recorded once per subject and source URL, and for startups and professors once per
  excerpt.

The groups of a university share its website and offices, and a professor can be known twice: in
their group, and at the university from an advertised position. A channel is stored only once, so
its Evidence says who else may use it:

* a row with nothing but the channel was found for the owner, and everybody there may use it;
* a row that also names an opportunity links an office to one professor, also when another group
  has named the person who reads it. For a startup it says that its own result gave this
  application page or form, and not an advertised job;
* a row that also names a person or an organization lends them a channel of the other place:
  the university, or another of its groups where the same person was found.

Without a row of the first sort the channel is shown only where the others lead: see
`only_linked`. Whoever writes to a channel writes to everybody who uses it (`users_of`).
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

import sqlalchemy as sa
from sqlalchemy.orm import Session

from prospectai.db.enums import ChannelType, SourceType
from prospectai.db.models import Contact, ContactChannel, Evidence, Organization, ResearchRun
from prospectai.services.contact_order import EMAIL_TYPES, is_office_address, leads_group
from prospectai.services.identity import (
    Clues,
    Identity,
    can_be_address_of,
    identify,
    is_private_address,
)
from prospectai.services.normalize import (
    normalize_email,
    normalize_name,
    normalize_phone,
    normalize_url,
)

EMAIL_RANK = {
    ChannelType.UNVERIFIED_EMAIL: 0,
    ChannelType.VERIFIED_EMAIL: 1,
    ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL: 2,
    ChannelType.PUBLISHED_PROFESSIONAL_EMAIL: 2,
}
# A contact form serves only startups and professors, an application page also advertised jobs.
# So it must not matter whether the website scan or the job finds the page first.
PAGE_RANK = {ChannelType.CONTACT_FORM: 0, ChannelType.APPLICATION_URL: 1}
# What several groups of a university can share.
SHARED_CHANNELS = frozenset(
    {
        ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL,
        ChannelType.APPLICATION_URL,
        ChannelType.CONTACT_FORM,
        ChannelType.BUSINESS_PHONE,
    }
)

ChannelStatus = Literal["created", "upgraded", "unchanged", "conflict"]


@dataclass
class ChannelOutcome:
    channel: ContactChannel | None
    status: ChannelStatus


def channel_key(channel_type: ChannelType, value: str) -> str:
    if channel_type in EMAIL_TYPES:
        return normalize_email(value)
    if channel_type == ChannelType.BUSINESS_PHONE:
        return normalize_phone(value)
    return normalize_url(value)


def record_evidence(
    session: Session,
    *,
    source_url: str,
    source_type: SourceType | str,
    retrieved_at: datetime,
    excerpt: str | None,
    title: str | None = None,
    run: ResearchRun | None = None,
    demo: bool = False,
    content_sha256: str | None = None,
    each_excerpt: bool = False,
    **subject: int | None,
) -> bool:
    """Record where a fact came from, once per subject and source URL. True if new.

    With `each_excerpt` a known page is recorded again for another excerpt: one page can report
    two growth signs, or a growth sign and how to apply.
    """
    conditions = [Evidence.source_url == source_url]
    if each_excerpt and excerpt:
        conditions.append(Evidence.excerpt == excerpt)
    for column, value in subject.items():
        conditions.append(getattr(Evidence, column) == value)
    known = session.scalars(sa.select(Evidence).where(*conditions)).first()
    if known is not None:
        # Now ProspectAI has read a page itself that a result only named.
        known.content_sha256 = known.content_sha256 or content_sha256
        return False
    session.add(
        Evidence(
            source_url=source_url,
            source_title=title,
            source_type=SourceType(source_type),
            retrieved_at=retrieved_at,
            excerpt=excerpt,
            content_sha256=content_sha256,
            research_run_id=run.id if run else None,
            is_demo=demo,
            **subject,
        )
    )
    session.flush()
    return True


def for_the_owner() -> sa.ColumnElement[bool]:
    """Pages that show a channel for its owner, without a link to anybody else."""
    links = (Evidence.opportunity_id, Evidence.contact_id, Evidence.organization_id)
    return sa.and_(*(column.is_(None) for column in links))


def only_linked() -> sa.ColumnElement[bool]:
    """Channels that were found for a professor only, not for everybody at the university."""
    rows = sa.select(Evidence.id).where(Evidence.contact_channel_id == ContactChannel.id)
    linked = rows.where(sa.not_(for_the_owner())).correlate(ContactChannel).exists()
    return sa.and_(linked, ~rows.where(for_the_owner()).correlate(ContactChannel).exists())


def _is_only_linked(session: Session, channel: ContactChannel) -> bool:
    found = sa.select(ContactChannel.id).where(ContactChannel.id == channel.id, only_linked())
    return session.scalar(found) is not None


def _uses(owned: sa.ColumnElement[bool], lent: sa.ColumnElement[bool]) -> sa.Subquery:
    """Pairs of a channel and a person: its owner, and everybody it was lent to."""
    owners = sa.select(
        ContactChannel.id.label("channel_id"), ContactChannel.contact_id.label("contact_id")
    ).where(ContactChannel.contact_id.is_not(None), owned)
    borrowers = sa.select(Evidence.contact_channel_id, Evidence.contact_id).where(
        Evidence.contact_channel_id.is_not(None), Evidence.contact_id.is_not(None), lent
    )
    return sa.union(owners, borrowers).subquery()


def users_by_channel(
    session: Session, channels: Iterable[ContactChannel]
) -> dict[int, list[Contact]]:
    """Whom a message to each of these channels reaches, as far as it is known."""
    ids = [channel.id for channel in channels]
    uses = _uses(ContactChannel.id.in_(ids), Evidence.contact_channel_id.in_(ids))
    rows = session.execute(
        sa.select(uses.c.channel_id, Contact)
        .join(Contact, Contact.id == uses.c.contact_id)
        .order_by(Contact.id)
    )
    found: dict[int, list[Contact]] = {}
    for channel_id, person in rows:
        found.setdefault(channel_id, []).append(person)
    return found


def users_of(session: Session, channel: ContactChannel) -> list[Contact]:
    """The person a channel belongs to, and those it was lent to."""
    return users_by_channel(session, [channel]).get(channel.id, [])


def channels_by_user(
    session: Session, person_ids: Collection[int]
) -> dict[int, list[ContactChannel]]:
    """The other way round: every channel that each of these people uses."""
    uses = _uses(ContactChannel.contact_id.in_(person_ids), Evidence.contact_id.in_(person_ids))
    rows = session.execute(
        sa.select(uses.c.contact_id, ContactChannel)
        .join(ContactChannel, ContactChannel.id == uses.c.channel_id)
        .order_by(ContactChannel.id)
    )
    found: dict[int, list[ContactChannel]] = {}
    for person_id, channel in rows:
        found.setdefault(person_id, []).append(channel)
    return found


def _is_read_by_an_office(channel: ContactChannel, users: Iterable[Contact]) -> bool:
    """Whether several groups can have this channel: no professor uses it, and it is not named
    after somebody who does. They can use it without being stored as its owner."""
    people = {person.id: person for person in users}
    if channel.contact is not None:
        people[channel.contact.id] = channel.contact
    if any(leads_group(person.role_title) for person in people.values()):
        return False
    names = [person.full_name for person in people.values()]
    if not names or channel.channel_type not in EMAIL_TYPES:
        return True
    # "sam@" with Samuel next to it is his: here somebody has said who reads it.
    is_theirs = any(can_be_address_of(channel.value, name) for name in names)
    return not is_theirs and not is_private_address(channel.value, names)


def is_shared_office(channel: ContactChannel, users: Iterable[Contact]) -> bool:
    """Whether a channel is shown as an office to the professors it is linked to.

    A personal address without a person is not: nobody knows whose it is.
    """
    has_known_reader = channel.contact_id is not None
    is_published = channel.channel_type in SHARED_CHANNELS or (
        has_known_reader and channel.channel_type == ChannelType.PUBLISHED_PROFESSIONAL_EMAIL
    )
    return is_published and _is_read_by_an_office(channel, users)


def is_personal_address(session: Session, channel: ContactChannel, users: list[Contact]) -> bool:
    """Whether a message to this address goes to a person, and not to an office.

    An address that is linked to a professor as an office stays one, although another group says
    who reads it. Without a person only its form can say so: "robin.sample@".
    """
    if channel.channel_type not in EMAIL_TYPES or is_office_address(channel.value):
        return False
    if not users:
        return is_private_address(channel.value, [])
    if not _is_read_by_an_office(channel, users):
        return True
    link = sa.select(Evidence.id).where(
        Evidence.contact_channel_id == channel.id, Evidence.opportunity_id.is_not(None)
    )
    is_published_as_one = channel.channel_type == ChannelType.PUBLISHED_PROFESSIONAL_EMAIL
    return is_published_as_one and session.scalars(link).first() is None


def _lent_to(
    session: Session,
    channel: ContactChannel,
    contact: Contact | None,
    organization: Organization | None,
) -> dict[str, int | None] | None:
    """The link that lets the same person, or their university, use a channel stored elsewhere.

    The other place is the university, or another of its groups. None when the channel belongs to
    somebody else. Rows are never moved: older prospects need them.
    """
    owner = channel.contact
    there = owner.organization if owner else channel.organization
    here = contact.organization if contact else organization
    if there is None or here is None:
        return None
    if contact is None:
        # An advertised position gives the address of a professor of one of the groups.
        is_group = there.parent_id == here.id
        return {"organization_id": here.id, "contact_id": None} if is_group else None
    is_sibling = there.parent_id is not None and there.parent_id == here.parent_id
    is_related = there.parent_id == here.id or here.parent_id == there.id or is_sibling
    if there.id == here.id:
        is_related = owner is None
    if not is_related:
        return None
    if owner is None and here.parent_id != there.id and not _is_only_linked(session, channel):
        return None
    if any(
        identify(user.full_name, contact.full_name, Clues(address=True)) != Identity.SAME
        for user in users_of(session, channel)
    ):
        return None
    return {"contact_id": contact.id, "organization_id": None}


def _can_be_linked(session: Session, channel: ContactChannel, university: Organization) -> bool:
    """Whether an office that was stored for a person can be linked to a professor as well."""
    place = channel.contact.organization if channel.contact else None
    is_there = place is not None and university.id in (place.id, place.parent_id)
    return is_there and _is_read_by_an_office(channel, users_of(session, channel))


def record_channel(
    session: Session,
    *,
    channel_type: ChannelType,
    value: str,
    source_url: str,
    excerpt: str | None,
    retrieved_at: datetime,
    source_type: SourceType | str,
    organization: Organization | None = None,
    contact: Contact | None = None,
    run: ResearchRun | None = None,
    demo: bool = False,
    title: str | None = None,
    content_sha256: str | None = None,
    opportunity_id: int | None = None,
) -> ChannelOutcome:
    """Store a channel with the page that shows it, or add the page to the stored one.

    With `opportunity_id` it is an office of the university, found for this professor only.
    """
    if (organization is None) == (contact is None):
        raise ValueError("A channel belongs to exactly one organization or contact.")
    key = channel_key(channel_type, value)
    owner = (contact.id if contact else None, organization.id if organization else None)
    channel = session.scalars(
        sa.select(ContactChannel).where(ContactChannel.value_normalized == key)
    ).first()
    status: ChannelStatus
    link: dict[str, int | None] = {
        "opportunity_id": opportunity_id,
        "contact_id": None,
        "organization_id": None,
    }
    if channel is not None:
        is_own = (channel.contact_id, channel.organization_id) == owner
        if not is_own and opportunity_id is not None:
            if organization is None or not _can_be_linked(session, channel, organization):
                return ChannelOutcome(None, "conflict")
        elif not is_own:
            lent = _lent_to(session, channel, contact, organization)
            if lent is None:
                return ChannelOutcome(None, "conflict")
            link |= lent
        status = "unchanged"
        # A page that prints an address proves it for everybody who uses it. But a form that was
        # found as an application page for one professor stays a form for the others.
        orders = [EMAIL_RANK]
        if is_own and (opportunity_id is None or _is_only_linked(session, channel)):
            orders.append(PAGE_RANK)
        if any(
            channel.channel_type in ranks
            and channel_type in ranks
            and ranks[channel_type] > ranks[channel.channel_type]
            for ranks in orders
        ):
            channel.channel_type = channel_type
            channel.source_url = source_url
            status = "upgraded"
    else:
        channel = ContactChannel(
            contact_id=owner[0],
            organization_id=owner[1],
            channel_type=channel_type,
            value=value,
            value_normalized=key,
            source_url=source_url,
            is_demo=demo,
        )
        session.add(channel)
        session.flush()
        status = "created"
    record_evidence(
        session,
        source_url=source_url,
        source_type=source_type,
        retrieved_at=retrieved_at,
        excerpt=excerpt,
        title=title,
        run=run,
        demo=demo,
        content_sha256=content_sha256,
        contact_channel_id=channel.id,
        **link,
    )
    return ChannelOutcome(channel, status)


def _is_not_older(session: Session, contact: Contact, seen_at: datetime) -> bool:
    """Whether a page was read on the day of the newest stored page about this person, or later."""
    last = session.scalar(
        sa.select(sa.func.max(Evidence.retrieved_at)).where(
            Evidence.contact_id == contact.id, Evidence.contact_channel_id.is_(None)
        )
    )
    return last is None or seen_at.astimezone(UTC).date() >= last.astimezone(UTC).date()


def find_or_create_contact(
    session: Session,
    organization: Organization,
    *,
    full_name: str,
    role_title: str | None,
    is_decision_maker: bool,
    profile_url: str | None = None,
    demo: bool = False,
    seen_at: datetime | None = None,
) -> tuple[Contact, bool]:
    """The person of this name at the organization, new or stored.

    Gaps are filled, and nothing that is stored is overwritten. Only with `seen_at`, the day on
    which a page showed this title, a newer title takes the place of the stored one: somebody who
    has left must not be greeted as the CTO.
    """
    normalized = normalize_name(full_name)
    contact = session.scalars(
        sa.select(Contact).where(
            Contact.organization_id == organization.id, Contact.normalized_name == normalized
        )
    ).first()
    if contact is not None:
        is_newer = (
            seen_at is not None
            and role_title
            and role_title != contact.role_title
            and _is_not_older(session, contact, seen_at)
        )
        if is_newer:
            contact.role_title, contact.is_decision_maker = role_title, is_decision_maker
        contact.role_title = contact.role_title or role_title
        contact.profile_url = contact.profile_url or profile_url
        contact.is_decision_maker = contact.is_decision_maker or is_decision_maker
        return contact, False
    contact = Contact(
        organization_id=organization.id,
        full_name=full_name,
        normalized_name=normalized,
        role_title=role_title,
        is_decision_maker=is_decision_maker,
        profile_url=profile_url,
        is_demo=demo,
    )
    session.add(contact)
    session.flush()
    return contact, True
