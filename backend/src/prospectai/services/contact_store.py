"""Store contacts, contact channels and evidence with one set of rules.

Used by the research importer (Claude results) and by ProspectAI's own sources (websites,
registries, job boards, optional providers).

* A channel is identified by its normalized value and belongs to one owner (a contact or
  an organization). A value already recorded for another owner is never re-linked.
* A channel type only moves up, as stronger evidence arrives:
  unverified email < verified email < email published on a page, and
  contact form < application page.
* Evidence is recorded once per subject and source URL, and for startups once per excerpt.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

import sqlalchemy as sa
from sqlalchemy.orm import Session

from prospectai.db.enums import ChannelType, SourceType
from prospectai.db.models import Contact, ContactChannel, Evidence, Organization, ResearchRun
from prospectai.services.normalize import (
    normalize_email,
    normalize_name,
    normalize_phone,
    normalize_url,
)

EMAIL_TYPES = frozenset(
    {
        ChannelType.PUBLISHED_PROFESSIONAL_EMAIL,
        ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL,
        ChannelType.VERIFIED_EMAIL,
        ChannelType.UNVERIFIED_EMAIL,
    }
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
    if session.scalars(sa.select(Evidence.id).where(*conditions)).first():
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
) -> ChannelOutcome:
    if (organization is None) == (contact is None):
        raise ValueError("A channel belongs to exactly one organization or contact.")
    key = channel_key(channel_type, value)
    owner = (contact.id if contact else None, organization.id if organization else None)
    channel = session.scalars(
        sa.select(ContactChannel).where(ContactChannel.value_normalized == key)
    ).first()
    status: ChannelStatus
    if channel is not None:
        if (channel.contact_id, channel.organization_id) != owner:
            return ChannelOutcome(None, "conflict")
        status = "unchanged"
        if any(
            channel.channel_type in ranks
            and channel_type in ranks
            and ranks[channel_type] > ranks[channel.channel_type]
            for ranks in (EMAIL_RANK, PAGE_RANK)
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
    )
    return ChannelOutcome(channel, status)


def find_or_create_contact(
    session: Session,
    organization: Organization,
    *,
    full_name: str,
    role_title: str | None,
    is_decision_maker: bool,
    profile_url: str | None = None,
    demo: bool = False,
) -> tuple[Contact, bool]:
    normalized = normalize_name(full_name)
    contact = session.scalars(
        sa.select(Contact).where(
            Contact.organization_id == organization.id, Contact.normalized_name == normalized
        )
    ).first()
    if contact is not None:
        # Fill gaps only; never overwrite what is already recorded.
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
