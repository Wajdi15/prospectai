"""Whom the do-not-contact list means, however a page writes their name or address.

An entry on a person, on an address of theirs, or on the research group they lead is an entry on
that person. At one company or university it counts for everybody there who can be the same person
(services/identity.py): a later result may call Sam Sample "Dr. Sam Sample" or "S. Sample, CFA".
When in doubt somebody counts as listed, because a message to the wrong person cannot be undone.
So a relative or a namesake there can be blocked as well, until the entry is removed.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

import sqlalchemy as sa
from sqlalchemy.orm import Session, contains_eager

from prospectai.db.enums import DIRECT_KINDS, SuppressionKind
from prospectai.db.models import (
    Contact,
    ContactChannel,
    Organization,
    Prospect,
    SuppressionEntry,
)
from prospectai.services.contact_store import users_by_channel
from prospectai.services.direct import group_leaders, own_domain, with_university
from prospectai.services.direct_text import ListedNames
from prospectai.services.identity import can_be_address_of, can_be_listed_as, name_in_address
from prospectai.services.normalize import domain_of, normalize_name
from prospectai.services.sources.websites import same_site
from prospectai.services.suppression import SuppressionIndex


def _place_of(organization: Organization) -> int:
    """The groups of a university are one place: a person can be known in several of them."""
    return organization.parent_id or organization.id


@dataclass(frozen=True)
class ListedHere:
    """Everybody at one company or university who counts as listed, with the entry that says so."""

    entries: Mapping[int, SuppressionEntry] = field(default_factory=dict)  # by the contact's id
    people: Sequence[Contact] = ()
    # Names that are only known from a listed address, because nobody is stored with it.
    names: Sequence[tuple[str, SuppressionEntry]] = ()

    def reader_of(self, value: str) -> SuppressionEntry | None:
        """The entry on somebody whose address this can be. Nobody has said whose it is."""
        known = [(person.full_name, self.entries[person.id]) for person in self.people]
        return next(
            (e for name, e in (*known, *self.names) if can_be_address_of(value, name)), None
        )


class ListedPeople:
    """The people on the list, loaded once per check. Other people are read only where one is."""

    def __init__(self, session: Session, suppression: SuppressionIndex) -> None:
        self._session = session
        # Listed addresses that nobody is stored with, and where they were found, if they were.
        self._addresses: list[tuple[str, int | None, SuppressionEntry]] = []
        listed = self._on_the_list(suppression)
        self._sites = self._sites_by_place() if self._addresses else {}
        people = session.scalars(
            sa.select(Contact)
            .join(Contact.organization)
            .options(contains_eager(Contact.organization))
            .where(Contact.id.in_(listed))
            .order_by(Contact.id)
        )
        self._by_place: dict[int, list[tuple[Contact, SuppressionEntry]]] = {}
        for person in people if listed else ():
            here = self._by_place.setdefault(_place_of(person.organization), [])
            here.append((person, listed[person.id]))
        self._known: dict[int, ListedHere] = {}

    def _on_the_list(self, suppression: SuppressionIndex) -> dict[int, SuppressionEntry]:
        """By the id of the contact. The entry on the person counts before one on an address."""
        by_kind: dict[SuppressionKind, dict[str, SuppressionEntry]] = {}
        for (kind, value), entry in suppression.entries.items():
            by_kind.setdefault(kind, {})[value] = entry
        found = {int(id_): e for id_, e in by_kind.get(SuppressionKind.CONTACT, {}).items()}
        if addresses := by_kind.get(SuppressionKind.EMAIL):
            channels = {
                channel.value_normalized: channel
                for channel in self._session.scalars(
                    sa.select(ContactChannel).where(ContactChannel.value_normalized.in_(addresses))
                )
            }
            users = users_by_channel(self._session, channels.values())
            for value, entry in addresses.items():
                channel = channels.get(value)
                readers = users.get(channel.id, []) if channel else []
                for person in readers:
                    found.setdefault(person.id, entry)
                if not readers:
                    place = channel.organization if channel else None
                    self._addresses.append((value, _place_of(place) if place else None, entry))
        if SuppressionKind.ORGANIZATION in by_kind or SuppressionKind.DOMAIN in by_kind:
            for person, entry in self._leaders_of_listed_groups(suppression):
                found.setdefault(person.id, entry)
        return found

    def _leaders_of_listed_groups(
        self, suppression: SuppressionIndex
    ) -> Iterable[tuple[Contact, SuppressionEntry]]:
        """An entry on a group, or on its own domain, is one on everybody who leads it."""
        groups = self._session.scalars(
            sa.select(Organization)
            .where(Organization.parent_id.is_not(None))
            .order_by(Organization.id)
        ).all()
        entries: dict[int, SuppressionEntry] = {}
        universities: dict[int, None] = {}
        for group in groups:
            entry = suppression.match(organization_ids=(group.id,), domains=(own_domain(group),))
            if entry is not None:
                entries[group.id] = entry
                universities[_place_of(group)] = None
        for university_id in universities:
            for group_id, leaders in group_leaders(self._session, university_id).items():
                if group_id in entries:
                    yield from ((leader, entries[group_id]) for leader in leaders)

    def _sites_by_place(self) -> dict[int, set[str]]:
        sites: dict[int, set[str]] = {}
        for row in self._session.scalars(sa.select(Organization)):
            hosts = (row.domain, domain_of(row.website_url or ""))
            sites.setdefault(_place_of(row), set()).update(filter(None, hosts))
        return sites

    def everybody(self) -> list[Contact]:
        """Everybody on the list, wherever they work."""
        return [person for here in self._by_place.values() for person, _ in here]

    def at(self, organization: Organization | None) -> ListedHere:
        if organization is None:
            return ListedHere()
        place = _place_of(organization)
        if place not in self._known:
            self._known[place] = self._who_counts(place)
        return self._known[place]

    def _who_counts(self, place: int) -> ListedHere:
        listed = self._by_place.get(place, [])
        addresses = self._addresses_at(place)
        if not listed and not addresses:
            return ListedHere()
        entries = {person.id: entry for person, entry in listed}
        here = sa.or_(Organization.id == place, Organization.parent_id == place)
        people = self._session.scalars(
            sa.select(Contact)
            .join(Contact.organization)
            .options(contains_eager(Contact.organization))
            .where(here)
            .order_by(Contact.id)
        ).all()
        for person in people:
            if person.id in entries:
                continue
            name = person.full_name
            entry = next(
                (e for p, e in listed if can_be_listed_as(p.full_name, name)), None
            ) or next((e for value, e in addresses if can_be_address_of(value, name)), None)
            if entry is not None:
                entries[person.id] = entry
        names = [(name, entry) for value, entry in addresses if (name := name_in_address(value))]
        return ListedHere(entries, [person for person in people if person.id in entries], names)

    def _addresses_at(self, place: int) -> list[tuple[str, SuppressionEntry]]:
        """Listed addresses of this place without a person: the name in it says whose it is."""
        sites = self._sites.get(place, set())
        found = []
        for value, found_at, entry in self._addresses:
            host = value.rpartition("@")[2]
            is_here = any(same_site(host, site) or same_site(site, host) for site in sites)
            if found_at == place or is_here:
                found.append((value, entry))
        return found


def listed_names(session: Session, prospect: Prospect) -> ListedNames:
    """The do-not-contact list, for texts about the organization of this prospect.

    It includes everybody there who can be a listed person, and whoever leads a listed group.
    Everybody else at the organization, its parent and the parent's other groups keeps their name.
    A startup or professor is not told about anybody else on the list either.
    """
    organization = prospect.organization
    everywhere = ListedPeople(session, SuppressionIndex.load(session))
    here = everywhere.at(organization)
    listed = [person.full_name for person in here.people]
    if prospect.kind in DIRECT_KINDS:
        listed += [person.full_name for person in everywhere.everybody()]
    organizations = with_university(organization)
    names = [row.name for row in organizations]
    # News often leave out "GmbH", and then the company can look like the founder's last name.
    kept = [*names, *(normalize_name(name, strip_legal_suffix=True) for name in names)]
    related = Organization.id.in_([row.id for row in organizations])
    if organization is not None and organization.parent_id is not None:
        related |= Organization.parent_id == organization.parent_id
    own = []
    for person in session.scalars(sa.select(Contact).join(Contact.organization).where(related)):
        (own if person.id in here.entries else kept).append(person.full_name)
    return ListedNames(listed, own, kept)
