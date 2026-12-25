"""Whom the do-not-contact list means, however a page writes their name or address.

An entry on a person, on an address of theirs, or on the research group they lead is an entry on
that person. An address means whoever it is stored with and also whoever it names, because a result
can give it to the wrong person. One of an office ("jobs@") is only about that address.

At one company or university an entry counts for everybody there who can be the same person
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
from prospectai.services.contact_order import EMAIL_TYPES, is_office_address
from prospectai.services.contact_store import users_by_channel
from prospectai.services.direct import group_leaders, own_domain, with_university
from prospectai.services.direct_text import ListedNames
from prospectai.services.identity import can_be_address_of, can_be_listed_as, name_in_address
from prospectai.services.normalize import domain_of, is_free_mail_domain, normalize_name
from prospectai.services.sources.websites import same_site
from prospectai.services.suppression import SuppressionIndex


def _place_of(organization: Organization) -> int:
    """The groups of a university are one place: a person can be known in several of them."""
    return organization.parent_id or organization.id


CAN_BE = "This can be {}, who is on your do-not-contact list."
CAN_HAVE = "This can be the person with the address {}, which is on your do-not-contact list."


@dataclass(frozen=True)
class Listing:
    """The entry by which somebody counts as listed.

    `can_be` is the reason for those who are not on the list themselves: they, or an address, can
    be somebody who is.
    """

    entry: SuppressionEntry
    can_be: str | None = None

    @property
    def reason(self) -> str:
        why = f" ({self.entry.reason})" if self.entry.reason else ""
        return self.can_be or f"On your do-not-contact list{why}."

    def of(self, name: str) -> Listing:
        """For somebody who can be the person of this name, who counts as listed."""
        return self if self.can_be else Listing(self.entry, CAN_BE.format(name))


def _by_address(value: str, entry: SuppressionEntry) -> Listing:
    return Listing(entry, CAN_HAVE.format(value))


@dataclass(frozen=True)
class ListedHere:
    """Everybody at one company or university who counts as listed, with the entry that says so."""

    entries: Mapping[int, Listing] = field(default_factory=dict)  # by the contact's id
    people: Sequence[Contact] = ()
    # The names of everybody else there, when somebody is listed.
    others: Sequence[str] = ()
    # Listed addresses that name somebody, whoever they are stored with: "sam.sample@".
    addresses: Sequence[tuple[str, SuppressionEntry]] = ()

    @property
    def names(self) -> list[tuple[str, Listing]]:
        """The names in the listed addresses: "sam sample"."""
        named = ((name_in_address(v), _by_address(v, entry)) for v, entry in self.addresses)
        return [(name, listing) for name, listing in named if name]

    @property
    def full_names(self) -> list[str]:
        """How everybody who counts as listed is called, also "Sam Sample" of "sam.sample@"."""
        stored = [person.full_name for person in self.people]
        named = [name.title() for name, _ in self.names if " " in name]
        return list(dict.fromkeys((*stored, *named)))

    def reader_of(self, value: str) -> Listing | None:
        """The entry on somebody whose address this can be. Nobody has said whose it is."""
        people = [(person.full_name, self.entries[person.id]) for person in self.people]
        people.sort(key=lambda known: known[1].can_be is not None)
        for name, listing in (*people, *self.names):
            if can_be_address_of(value, name):
                return listing.of(name)
        name = name_in_address(value) if self.addresses else None  # "sam@" of a listed "ssample@"
        return next(
            (_by_address(v, e) for v, e in self.addresses if name and can_be_address_of(v, name)),
            None,
        )


class ListedPeople:
    """The people on the list, loaded once per check. Other people are read only where one is."""

    def __init__(self, session: Session, suppression: SuppressionIndex) -> None:
        self._session = session
        # Listed addresses that can name somebody, and the places where they are stored.
        self._addresses: list[tuple[str, set[int], SuppressionEntry]] = []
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
                if is_office_address(value):
                    continue  # it says nothing about the people who read it
                readers = users.get(channel.id, []) if channel else []
                for person in readers:
                    found.setdefault(person.id, entry)
                stored_at = [person.organization for person in readers]
                if channel is not None and channel.organization is not None:
                    stored_at.append(channel.organization)
                self._addresses.append((value, {_place_of(row) for row in stored_at}, entry))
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
        """The hosts of each place: of its websites, and of every address that is stored there.

        A company can write from another host than that of its website. A public mail provider is
        nobody's place.
        """
        sites: dict[int, set[str]] = {}
        places: dict[int, int] = {}
        for row in self._session.scalars(sa.select(Organization)):
            places[row.id] = _place_of(row)
            hosts = (row.domain, domain_of(row.website_url or ""))
            sites.setdefault(places[row.id], set()).update(filter(None, hosts))
        owner = sa.func.coalesce(Contact.organization_id, ContactChannel.organization_id)
        stored = self._session.execute(
            sa.select(owner, ContactChannel.value_normalized)
            .outerjoin(Contact, ContactChannel.contact_id == Contact.id)
            .where(ContactChannel.channel_type.in_(EMAIL_TYPES))
        )
        for organization_id, value in stored:
            host = value.rpartition("@")[2]
            if organization_id in places and host and not is_free_mail_domain(host):
                sites[places[organization_id]].add(host)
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
        entries = {person.id: Listing(entry) for person, entry in listed}
        here = sa.or_(Organization.id == place, Organization.parent_id == place)
        people = self._session.scalars(
            sa.select(Contact)
            .join(Contact.organization)
            .options(contains_eager(Contact.organization))
            .where(here)
            .order_by(Contact.id)
        ).all()
        named = {
            person.id: _by_address(value, entry)
            for value, entry in reversed(addresses)
            for person in people
            if person.id not in entries and can_be_address_of(value, person.full_name)
        }
        # Whoever is meant by an address counts under every spelling of their name, too.
        meant = [
            (person.full_name, known[person.id].of(person.full_name))
            for known in (entries, named)
            for person in people
            if person.id in known
        ]
        can_be = {}
        for person in people:
            spelled = (e for listed, e in meant if can_be_listed_as(listed, person.full_name))
            if (other := next(spelled, None)) is not None:
                can_be[person.id] = other
        entries = named | can_be | entries
        found = [person for person in people if person.id in entries]
        others = [person.full_name for person in people if person.id not in entries]
        return ListedHere(entries, found, others, addresses)

    def _addresses_at(self, place: int) -> list[tuple[str, SuppressionEntry]]:
        """The listed addresses of this place. The name in one says whose it is."""
        sites = self._sites.get(place, set())
        found = []
        for value, found_at, entry in self._addresses:
            host = value.rpartition("@")[2]
            is_here = any(same_site(host, site) or same_site(site, host) for site in sites)
            if place in found_at or is_here:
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
    listed = here.full_names
    if prospect.kind in DIRECT_KINDS:
        listed += [person.full_name for person in everywhere.everybody()]
    organizations = with_university(organization)
    names = [row.name for row in organizations]
    # News often leave out "GmbH", and then the company can look like the founder's last name.
    kept = [*names, *(normalize_name(name, strip_legal_suffix=True) for name in names)]
    related = Organization.id.in_([row.id for row in organizations])
    if organization is not None and organization.parent_id is not None:
        related |= Organization.parent_id == organization.parent_id
    own = here.full_names
    for person in session.scalars(sa.select(Contact).join(Contact.organization).where(related)):
        (own if person.id in here.entries else kept).append(person.full_name)
    return ListedNames(listed, own, kept)
