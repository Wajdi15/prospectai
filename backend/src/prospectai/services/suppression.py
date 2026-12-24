"""The do-not-contact list.

Entries block drafts to an email address, a domain (and its subdomains), an organization or
a person. Nothing is ever removed automatically except entries whose end date has passed.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime

import sqlalchemy as sa
from sqlalchemy.orm import Session

from prospectai.db.base import utcnow
from prospectai.db.enums import SuppressionKind
from prospectai.db.models import Contact, ContactChannel, Organization, SuppressionEntry
from prospectai.services.normalize import domain_of, is_valid_email, normalize_email

DOMAIN_PATTERN = re.compile(r"^(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


class SuppressionError(ValueError):
    pass


def normalize_value(session: Session, kind: SuppressionKind, value: str) -> str:
    text = value.strip()
    if kind == SuppressionKind.EMAIL:
        if not is_valid_email(text):
            raise SuppressionError("Enter a valid email address.")
        return normalize_email(text)
    if kind == SuppressionKind.DOMAIN:
        # A pasted web address or email address is reduced to its domain.
        if "://" in text:
            text = domain_of(text) or ""
        domain = text.lower().rpartition("@")[2].rstrip(".")
        domain = domain.removeprefix("www.")
        if not DOMAIN_PATTERN.match(domain):
            raise SuppressionError("Enter a domain such as example.com.")
        return domain
    model = Organization if kind == SuppressionKind.ORGANIZATION else Contact
    if not text.isdigit() or session.get(model, int(text)) is None:
        raise SuppressionError(f"Unknown {kind.value}.")
    return str(int(text))


def add_entry(
    session: Session,
    kind: SuppressionKind,
    value: str,
    reason: str | None = None,
    expires_at: datetime | None = None,
) -> SuppressionEntry:
    """Add an entry, or update the reason and end date of an existing one. Flushes only."""
    normalized = normalize_value(session, kind, value)
    if expires_at is not None:
        expires_at = expires_at.astimezone(UTC)
    if expires_at is not None and expires_at <= utcnow():
        raise SuppressionError("The end date must be in the future.")
    entry = session.scalars(
        sa.select(SuppressionEntry).where(
            SuppressionEntry.kind == kind, SuppressionEntry.value_normalized == normalized
        )
    ).first()
    if entry is None:
        entry = SuppressionEntry(kind=kind, value_normalized=normalized)
        session.add(entry)
    entry.reason = (reason or "").strip()[:300] or None
    entry.expires_at = expires_at
    session.flush()
    return entry


def active_entries(session: Session, now: datetime | None = None) -> list[SuppressionEntry]:
    now = now or utcnow()
    return list(
        session.scalars(
            sa.select(SuppressionEntry)
            .where(sa.or_(SuppressionEntry.expires_at.is_(None), SuppressionEntry.expires_at > now))
            .order_by(SuppressionEntry.created_at.desc(), SuppressionEntry.id.desc())
        )
    )


def listed_contacts(session: Session) -> list[Contact]:
    """Everybody on the list, by name or by an exact address, as in `match_person`."""
    entries = active_entries(session)
    ids = [int(e.value_normalized) for e in entries if e.kind == SuppressionKind.CONTACT]
    addresses = [e.value_normalized for e in entries if e.kind == SuppressionKind.EMAIL]
    owners = sa.select(ContactChannel.contact_id).where(
        ContactChannel.value_normalized.in_(addresses)
    )
    return list(
        session.scalars(
            sa.select(Contact).where(sa.or_(Contact.id.in_(ids), Contact.id.in_(owners)))
        )
    )


def entry_label(session: Session, entry: SuppressionEntry) -> str:
    if entry.kind == SuppressionKind.ORGANIZATION:
        organization = session.get(Organization, int(entry.value_normalized))
        return organization.name if organization else "Deleted organization"
    if entry.kind == SuppressionKind.CONTACT:
        contact = session.get(Contact, int(entry.value_normalized))
        return contact.full_name if contact else "Deleted person"
    return entry.value_normalized


@dataclass
class SuppressionIndex:
    """All active entries, loaded once per check."""

    entries: dict[tuple[SuppressionKind, str], SuppressionEntry] = field(default_factory=dict)

    @classmethod
    def load(cls, session: Session, now: datetime | None = None) -> SuppressionIndex:
        return cls({(e.kind, e.value_normalized): e for e in active_entries(session, now)})

    def _domain(self, domain: str | None) -> SuppressionEntry | None:
        if not domain:
            return None
        labels = domain.lower().rstrip(".").removeprefix("www.").split(".")
        for start in range(len(labels) - 1):
            entry = self.entries.get((SuppressionKind.DOMAIN, ".".join(labels[start:])))
            if entry is not None:
                return entry
        return None

    @property
    def lists_people(self) -> bool:
        """Whether anybody can be listed: by name, by an exact address, or as the one who leads a
        research group. A domain says nothing about people."""
        return any(kind != SuppressionKind.DOMAIN for kind, _ in self.entries)

    def match_person(self, contact_id: int, addresses: Iterable[str]) -> SuppressionEntry | None:
        """An entry on the person or on one of their exact addresses.

        A blocked domain covers the addresses there, but it says nothing about the person.
        """
        keys = [(SuppressionKind.CONTACT, str(contact_id))]
        keys.extend((SuppressionKind.EMAIL, normalize_email(address)) for address in addresses)
        return next((self.entries[key] for key in keys if key in self.entries), None)

    def match(
        self,
        *,
        email: str | None = None,
        domains: tuple[str | None, ...] = (),
        organization_ids: tuple[int, ...] = (),
        contact_id: int | None = None,
    ) -> SuppressionEntry | None:
        checks: list[SuppressionEntry | None] = []
        if email:
            normalized = normalize_email(email)
            checks.append(self.entries.get((SuppressionKind.EMAIL, normalized)))
            checks.append(self._domain(normalized.rpartition("@")[2]))
        checks.extend(self._domain(domain) for domain in domains)
        checks.extend(
            self.entries.get((SuppressionKind.ORGANIZATION, str(organization_id)))
            for organization_id in organization_ids
        )
        if contact_id is not None:
            checks.append(self.entries.get((SuppressionKind.CONTACT, str(contact_id))))
        return next((entry for entry in checks if entry is not None), None)
