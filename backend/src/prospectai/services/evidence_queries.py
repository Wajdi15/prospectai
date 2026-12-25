"""Evidence inspection: every stored source, what it supports, and where it came from."""

from __future__ import annotations

from dataclasses import dataclass

import sqlalchemy as sa
from sqlalchemy.orm import Session

from prospectai.db.enums import DIRECT_KINDS, ChannelType, SourceType
from prospectai.db.models import (
    Contact,
    ContactChannel,
    Evidence,
    Opportunity,
    Organization,
    Prospect,
)
from prospectai.schemas.evidence import EvidencePage, EvidenceRow, SupportedRecord
from prospectai.services.contact_store import for_the_owner
from prospectai.services.direct import organization_label

MAX_PAGE = 100


def like_pattern(text: str) -> str:
    """A LIKE pattern that matches the text literally (escape character: backslash)."""
    escaped = text.strip()[:200].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


@dataclass
class EvidenceQuery:
    text: str | None = None
    source_type: SourceType | None = None
    research_run_id: int | None = None
    prospect_id: int | None = None
    include_demo: bool = True


def _prospect_for(
    session: Session,
    column: sa.ColumnElement[int | None],
    value: int,
    *conditions: sa.ColumnElement[bool],
) -> int | None:
    found = sa.select(Prospect.id).where(column == value, *conditions)
    return session.scalar(found.order_by(Prospect.id).limit(1))


def _supports(session: Session, evidence: Evidence) -> SupportedRecord:
    if evidence.contact_channel_id is not None:
        channel = session.get(ContactChannel, evidence.contact_channel_id)
        if channel is not None:
            # A link names who else may use the channel: see services/contact_store.py.
            user = session.get(Contact, evidence.contact_id) if evidence.contact_id else None
            org_id = (
                evidence.organization_id
                or (user or channel).organization_id
                or (channel.contact.organization_id if channel.contact else None)
            )
            # Only a prospect that shows the channel: see services/direct.py uses_channel.
            is_form = channel.channel_type == ChannelType.CONTACT_FORM
            shows = [Prospect.kind.in_(DIRECT_KINDS)] if is_form else []
            return SupportedRecord(
                kind="channel",
                label=f"{channel.channel_type.value.replace('_', ' ')}: {channel.value}",
                prospect_id=_prospect_for(session, Prospect.opportunity_id, evidence.opportunity_id)
                if evidence.opportunity_id
                else _prospect_for(session, Prospect.organization_id, org_id, *shows)
                if org_id
                else None,
            )
    if evidence.contact_id is not None:
        contact = session.get(Contact, evidence.contact_id)
        if contact is not None:
            return SupportedRecord(
                kind="contact",
                label=f"{contact.full_name}"
                + (f", {contact.role_title}" if contact.role_title else ""),
                prospect_id=_prospect_for(
                    session, Prospect.organization_id, contact.organization_id
                )
                if contact.organization_id
                else None,
            )
    if evidence.opportunity_id is not None:
        opportunity = session.get(Opportunity, evidence.opportunity_id)
        if opportunity is not None:
            return SupportedRecord(
                kind="opportunity",
                label=opportunity.title,
                prospect_id=_prospect_for(session, Prospect.opportunity_id, opportunity.id),
            )
    if evidence.organization_id is not None:
        organization = session.get(Organization, evidence.organization_id)
        if organization is not None:
            return SupportedRecord(
                kind="organization",
                label=organization_label(organization),
                prospect_id=_prospect_for(session, Prospect.organization_id, organization.id),
            )
    return SupportedRecord(kind="none", label="Nothing (the record was removed)", prospect_id=None)


def _for_prospect(session: Session, prospect_id: int) -> sa.ColumnElement[bool]:
    prospect = session.get(Prospect, prospect_id)
    if prospect is None:
        return sa.false()
    conditions = []
    if prospect.opportunity_id:
        conditions.append(Evidence.opportunity_id == prospect.opportunity_id)
    if prospect.organization_id:
        org = prospect.organization_id
        # The same rule as services/direct.py uses_channel.
        shown = (
            sa.true()
            if prospect.kind in DIRECT_KINDS
            else ContactChannel.channel_type != ChannelType.CONTACT_FORM
        )
        conditions += [
            Evidence.organization_id == org,
            Evidence.contact_id.in_(sa.select(Contact.id).where(Contact.organization_id == org)),
            sa.and_(
                # Pages that link a channel to somebody else are not about this prospect.
                for_the_owner(),
                Evidence.contact_channel_id.in_(
                    sa.select(ContactChannel.id).where(
                        shown,
                        sa.or_(
                            ContactChannel.organization_id == org,
                            ContactChannel.contact_id.in_(
                                sa.select(Contact.id).where(Contact.organization_id == org)
                            ),
                        ),
                    )
                ),
            ),
        ]
    return sa.or_(*conditions) if conditions else sa.false()


def list_evidence(
    session: Session, query: EvidenceQuery, *, limit: int = 50, offset: int = 0
) -> EvidencePage:
    statement = sa.select(Evidence)
    if query.text and query.text.strip():
        pattern = like_pattern(query.text)
        statement = statement.where(
            sa.or_(
                Evidence.source_url.ilike(pattern, escape="\\"),
                Evidence.source_title.ilike(pattern, escape="\\"),
                Evidence.excerpt.ilike(pattern, escape="\\"),
            )
        )
    if query.source_type is not None:
        statement = statement.where(Evidence.source_type == query.source_type)
    if query.research_run_id is not None:
        statement = statement.where(Evidence.research_run_id == query.research_run_id)
    if query.prospect_id is not None:
        statement = statement.where(_for_prospect(session, query.prospect_id))
    if not query.include_demo:
        statement = statement.where(Evidence.is_demo.is_(False))
    total = session.scalar(sa.select(sa.func.count()).select_from(statement.subquery())) or 0
    rows = session.scalars(
        statement.order_by(Evidence.retrieved_at.desc(), Evidence.id.desc())
        .limit(min(limit, MAX_PAGE))
        .offset(offset)
    )
    return EvidencePage(
        total=total,
        items=[
            EvidenceRow(
                id=e.id,
                source_url=e.source_url,
                source_title=e.source_title,
                source_type=e.source_type,
                retrieved_at=e.retrieved_at,
                excerpt=e.excerpt,
                research_run_id=e.research_run_id,
                is_demo=e.is_demo,
                supports=_supports(session, e),
            )
            for e in rows
        ],
    )
