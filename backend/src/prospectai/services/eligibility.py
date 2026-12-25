"""Contact eligibility: a mandatory check before any outreach draft.

It is separate from the score, and a high score never changes it. Every contact channel of a
prospect is checked on its own:

1. Only published channels qualify: an email address the organization published, or its own
   application page (for applications). Phones, and addresses found by a provider but not
   seen on the organization's pages, never get a draft.
2. Addresses a check found undeliverable are excluded.
3. The do-not-contact list wins over everything. Entries of a university cover its groups. An
   entry on a person or on one of their addresses counts for every address that this person uses,
   and for everybody at the same organization who can be the same person: nobody of them is
   written to, greeted or named (services/listed_people.py). An entry on a group is one on
   everybody who leads it.
4. No second message to the same channel for the same prospect, and no new client message
   to an organization contacted within the waiting period.
5. Startups and research groups have a waiting period of their own, and what they say about
   applications counts (services/direct.py). The address of a professor also waits where another
   group shows it, and any personal address that got a message waits everywhere.
6. Client messages are unsolicited marketing, so the country rules apply
   (services/outreach_rules.py). A missing country, a missing rule or a rule that depends on
   facts ProspectAI cannot check all mean "unknown": no draft.

The channels of startups, professors and clients come in the order in which to write to them
(services/contact_order.py). The first one that can be used is suggested. An address of theirs
that looks like a person's, but was stored without one, comes last: it is never suggested, and a
message there greets nobody, because it can reach anybody.

"Eligible" means only that these checks passed. It is not legal advice.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal

import sqlalchemy as sa
from sqlalchemy.orm import Session

from prospectai.db.base import utcnow
from prospectai.db.enums import (
    DIRECT_KINDS,
    ChannelType,
    EligibilityStatus,
    OutreachPurpose,
    ProspectKind,
    VerificationStatus,
)
from prospectai.db.models import (
    Contact,
    ContactChannel,
    Draft,
    Opportunity,
    Organization,
    Prospect,
    UserProfile,
)
from prospectai.services import direct
from prospectai.services.contact_order import (
    EMAIL_TYPES,
    ORDERED_KINDS,
    OTHER,
    is_called_professor,
    person_to_greet,
    rank_label,
)
from prospectai.services.contact_store import users_by_channel
from prospectai.services.identity import (
    Mailbox,
    can_be_address_of,
    has_only_a_salutation,
    has_only_initials,
    mailbox_of,
)
from prospectai.services.listed_people import ListedHere, ListedPeople, Listing
from prospectai.services.normalize import domain_of
from prospectai.services.outreach_rules import (
    PARTNERSHIP_PREFIXES,
    CountryRule,
    Requirement,
    RuleOutcome,
    country_name,
    effective_rule,
)
from prospectai.services.preferences import OutreachPreferences
from prospectai.services.suppression import SuppressionIndex

DraftForm = Literal["email", "application_page", "none"]

EMAIL_CHANNELS = frozenset(
    {ChannelType.PUBLISHED_PROFESSIONAL_EMAIL, ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL}
)
UNPUBLISHED_EMAILS = frozenset({ChannelType.VERIFIED_EMAIL, ChannelType.UNVERIFIED_EMAIL})
_SEVERITY = {
    EligibilityStatus.ELIGIBLE: 0,
    EligibilityStatus.UNKNOWN: 1,
    EligibilityStatus.INELIGIBLE: 2,
}


def purpose_for(prospect: Prospect) -> OutreachPurpose:
    return (
        OutreachPurpose.CLIENT
        if prospect.kind == ProspectKind.CLIENT
        else OutreachPurpose.APPLICATION
    )


@dataclass
class ChannelEligibility:
    channel: ContactChannel
    contact: Contact | None
    status: EligibilityStatus = EligibilityStatus.ELIGIBLE
    reasons: list[str] = field(default_factory=list)
    requirements: list[Requirement] = field(default_factory=list)
    form: DraftForm = "none"
    rank: int = OTHER
    rank_label: str = "Other"
    # Who a message here greets by name: the owner of the channel, else the best person known.
    # Never somebody on the do-not-contact list, so a greeting must take the name from here.
    greets: Contact | None = None
    # It looks like the address of a person, and nobody knows whose it is.
    is_anybodys: bool = False
    adds_title: bool = False  # a startup or group: a professor is greeted as "Professor"

    def block(self, status: EligibilityStatus, reason: str) -> None:
        if _SEVERITY[status] > _SEVERITY[self.status]:
            self.status = status
        self.reasons.append(reason)

    @property
    def greeted_name(self) -> str | None:
        """Not that of "M. Dupont", which would read as if M. were a first name.

        In "Dear Professor M. Huber," it is one.
        """
        if self.greets is None:
            return None
        name, role = self.greets.full_name, self.greets.role_title
        if not has_only_a_salutation(name):
            return name
        is_right = self.adds_title and is_called_professor(role, name) and has_only_initials(name)
        return name if is_right else None

    @property
    def named(self) -> bool:
        return self.channel.channel_type == ChannelType.PUBLISHED_PROFESSIONAL_EMAIL


@dataclass
class ProspectEligibility:
    status: EligibilityStatus
    reasons: list[str]
    purpose: OutreachPurpose
    channels: list[ChannelEligibility]
    # People without any channel, best first.
    people: list[Contact] = field(default_factory=list)
    # Everybody at the organization who counts as on the do-not-contact list, by their id, and all
    # their names. A listed address can name somebody who is not stored. When the list is about
    # anybody there, `other_names` are those of everybody else.
    do_not_contact: Mapping[int, Listing] = field(default_factory=dict)
    listed_names: tuple[str, ...] = ()
    other_names: tuple[str, ...] = ()

    def for_channel(self, channel_id: int) -> ChannelEligibility | None:
        return next((c for c in self.channels if c.channel.id == channel_id), None)

    @property
    def suggested(self) -> ChannelEligibility | None:
        usable = (c for c in self.channels if c.status == EligibilityStatus.ELIGIBLE)
        return next((c for c in usable if c.rank < OTHER), None)

    @property
    def suggested_channel_id(self) -> int | None:
        return self.suggested.channel.id if self.suggested else None


def registered_company(organization: Organization | None, register: str) -> bool:
    """Linked to that register, not dissolved, and not a partnership number."""
    if organization is None or organization.registry_source != register:
        return False
    status = (organization.registry_status or "").lower()
    if status and status != "active":
        return False
    number = (organization.registry_id or "").upper()
    return bool(number) and not number.startswith(PARTNERSHIP_PREFIXES.get(register, ()))


def _fmt(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d")


class EligibilityChecker:
    """Checks prospects against one snapshot of profile, rules and do-not-contact list."""

    def __init__(
        self,
        session: Session,
        profile: UserProfile | None,
        preferences: OutreachPreferences,
        now: datetime | None = None,
    ) -> None:
        self.session = session
        self.profile = profile
        self.preferences = preferences
        self.now = now or utcnow()
        self.suppression = SuppressionIndex.load(session, self.now)
        self.listed = ListedPeople(session, self.suppression)
        universities = sa.select(Organization.parent_id).where(Organization.parent_id.is_not(None))
        self._universities = frozenset(session.scalars(universities.distinct()))
        self._names: dict[int, list[str]] = {}
        self._waiting: dict[int, direct.Waiting] = {}

    # --- data ------------------------------------------------------------------------------

    def _anybodys(
        self, prospect: Prospect, channels: Iterable[tuple[ContactChannel, Contact | None]]
    ) -> frozenset[int]:
        """Ids of the channels that look like the address of a person who is not known.

        The website scan stores such addresses, and Claude may have given one as an office. The
        channels of a job or research prospect have no order, so there it stays what it was.
        """
        organization = prospect.organization
        if prospect.kind not in ORDERED_KINDS or organization is None:
            return frozenset()
        found = set()
        for channel, contact in channels:
            is_owned = contact is not None or channel.contact_id is not None
            if is_owned or channel.channel_type not in EMAIL_TYPES:
                continue
            kind = mailbox_of(channel.value, self._names_at(organization))
            is_unclear = kind == Mailbox.UNCLEAR and channel.channel_type in direct.OWNER_UNKNOWN
            if is_unclear or kind in (Mailbox.KNOWN_PERSON, Mailbox.PERSON):
                found.add(channel.id)
        return frozenset(found)

    def _names_at(self, organization: Organization) -> list[str]:
        """Of everybody at a company, or at a university and in its groups."""
        id_ = organization.parent_id or organization.id
        if id_ not in self._names:
            here = sa.or_(Organization.id == id_, Organization.parent_id == id_)
            names = sa.select(Contact.full_name).join(Contact.organization).where(here)
            self._names[id_] = list(self.session.scalars(names))
        return self._names[id_]

    def _waiting_at(self, organization: Organization | None) -> direct.Waiting | None:
        """The addresses that wait, although the message was about another group."""
        id_ = self._university_of(organization)
        days = self.preferences.direct_cooldown_days
        if id_ is None or not days:
            return None
        if id_ not in self._waiting:
            self._waiting[id_] = direct.Waiting.load(self.session, id_, days, self.now)
        return self._waiting[id_]

    def _university_of(self, organization: Organization | None) -> int | None:
        """Only a university with research groups has an id here."""
        id_ = (organization.parent_id or organization.id) if organization else None
        return id_ if id_ in self._universities else None

    def _sent_to_channel(self, prospect_id: int) -> dict[int, datetime]:
        rows = self.session.execute(
            sa.select(Draft.contact_channel_id, sa.func.max(Draft.sent_at))
            .where(
                Draft.prospect_id == prospect_id,
                Draft.sent_at.is_not(None),
                Draft.contact_channel_id.is_not(None),
            )
            .group_by(Draft.contact_channel_id)
        )
        return {channel_id: sent for channel_id, sent in rows if channel_id is not None}

    def _last_client_contact(self, organization_id: int) -> datetime | None:
        return self.session.scalar(
            sa.select(sa.func.max(Draft.sent_at))
            .join(Prospect, Draft.prospect_id == Prospect.id)
            .where(
                Prospect.organization_id == organization_id,
                Draft.purpose == OutreachPurpose.CLIENT,
                Draft.sent_at.is_not(None),
            )
        )

    # --- checks ----------------------------------------------------------------------------

    def check(self, prospect: Prospect) -> ProspectEligibility:
        purpose = purpose_for(prospect)
        organization = prospect.organization
        opportunity: Opportunity | None = prospect.opportunity
        sent = self._sent_to_channel(prospect.id)
        cooldown_hit: datetime | None = None
        if purpose == OutreachPurpose.CLIENT and organization is not None:
            last = self._last_client_contact(organization.id)
            days = self.preferences.client_cooldown_days
            if last is not None and days and last > self.now - timedelta(days=days):
                cooldown_hit = last
        country_rules = (
            self._country_checks(organization, opportunity)
            if purpose == OutreachPurpose.CLIENT
            else None
        )
        is_direct = prospect.kind in DIRECT_KINDS
        waiting = policy = None
        if is_direct and organization is not None:
            days = self.preferences.direct_cooldown_days
            waiting = direct.waiting_reason(self.session, organization, days, self.now)
            policy = direct.policy_reason(opportunity)

        channels = direct.channels_of(self.session, prospect)
        anybodys = self._anybodys(prospect, channels)
        ranks = {
            channel.id: OTHER
            if channel.id in anybodys
            else direct.rank_of(prospect.kind, channel, contact)
            for channel, contact in channels
        }
        # Job and research prospects have one rank for everything and so keep their order.
        channels.sort(
            key=lambda entry: (ranks[entry[0].id], direct.is_after_main(prospect, entry[1]))
        )
        everyone = direct.people_at(self.session, prospect)
        here = self.listed.at(organization)
        listed = here.entries
        # An address can be shown without the person who reads it, or with another one.
        elsewhere = self._waiting_at(organization) if is_direct else None
        is_needed = bool(listed or (elsewhere and elsewhere.leaders))
        users = users_by_channel(self.session, (c for c, _ in channels)) if is_needed else {}
        readers = {
            channel.id: [*([contact] if contact else []), *users.get(channel.id, [])]
            for channel, contact in channels
        }
        # Somebody who may not be named still counts when listed: a group is its leader.
        hidden = direct.unnamed(self.session, prospect)
        everyone = [p for p in everyone if p.id in listed or p.id not in hidden]
        whole_group = direct.group_entry(prospect.kind, everyone, listed)
        channels = [entry for entry in channels if not (entry[1] and entry[1].id in hidden)]
        reachable = {contact.id for _, contact in channels if contact}
        people = [p for p in everyone if p.id not in hidden | reachable]
        best = person_to_greet(prospect.kind, [p for p in everyone if p.id not in listed])

        results = []
        for channel, contact in channels:
            rank = ranks[channel.id]
            result = ChannelEligibility(
                channel, contact, rank=rank, rank_label=rank_label(prospect.kind, rank),
                is_anybodys=channel.id in anybodys, adds_title=is_direct,
            )  # fmt: skip
            person_entry = self._entry_on_reader(channel, readers[channel.id], here)
            if person_entry is None:
                result.greets = contact or (None if result.is_anybodys else best)
            self._channel_type(result, purpose)
            if result.form != "none":
                self._suppression(result, organization, person_entry or whole_group)
                if policy and channel.channel_type != ChannelType.APPLICATION_URL:
                    result.block(EligibilityStatus.INELIGIBLE, policy)
                if channel.id in sent:
                    result.block(
                        EligibilityStatus.INELIGIBLE,
                        "You already sent a message here for this prospect on "
                        f"{_fmt(sent[channel.id])}.",
                    )
                if waiting:
                    result.block(EligibilityStatus.INELIGIBLE, waiting)
                if elsewhere and organization is not None:
                    for reason in elsewhere.reasons(channel, readers[channel.id], organization):
                        result.block(EligibilityStatus.INELIGIBLE, reason)
            if cooldown_hit is not None and organization is not None:
                result.block(
                    EligibilityStatus.INELIGIBLE,
                    f"You contacted {organization.name} about client work on {_fmt(cooldown_hit)}. "
                    f"New client messages wait {self.preferences.client_cooldown_days} days "
                    "(Settings → Outreach).",
                )
            if result.form != "none":
                if purpose == OutreachPurpose.APPLICATION:
                    result.requirements = [Requirement.IDENTIFY_SENDER]
                elif country_rules is not None:
                    self._apply_country_rules(result, country_rules, organization)
                self._profile_requirements(result)
            results.append(result)
        summary = self._summary(purpose, results)
        summary.people = people
        summary.do_not_contact = listed
        summary.listed_names = tuple(here.full_names)
        summary.other_names = tuple(here.others)
        return summary

    @staticmethod
    def _entry_on_reader(
        channel: ContactChannel, readers: Sequence[Contact], here: ListedHere
    ) -> Listing | None:
        """The entry on somebody who reads this channel, or whose address it can be.

        A page can give an address without a person, or a result with the wrong one.
        """
        found = [here.entries[person.id] for person in readers if person.id in here.entries]
        if found:
            return min(found, key=lambda listing: listing.can_be is not None)
        is_email = channel.channel_type in EMAIL_TYPES
        if not is_email or any(can_be_address_of(channel.value, p.full_name) for p in readers):
            return None
        return here.reader_of(channel.value)

    def _channel_type(self, result: ChannelEligibility, purpose: OutreachPurpose) -> None:
        channel = result.channel
        kind = channel.channel_type
        if kind == ChannelType.BUSINESS_PHONE:
            result.block(
                EligibilityStatus.INELIGIBLE,
                "Phone numbers are for calling. ProspectAI drafts emails and application "
                "messages only.",
            )
        elif kind in UNPUBLISHED_EMAILS:
            result.block(
                EligibilityStatus.INELIGIBLE,
                "This address was not seen on the organization's own pages. ProspectAI only "
                "drafts to addresses the organization published.",
            )
        elif kind == ChannelType.APPLICATION_URL:
            if purpose == OutreachPurpose.CLIENT:
                result.block(
                    EligibilityStatus.INELIGIBLE,
                    "An application page is for applications, not for offering services.",
                )
            else:
                result.form = "application_page"
        elif kind == ChannelType.CONTACT_FORM:
            # Only startups and professors have one here (`channels_for`). The user pastes the
            # text there, as on an application page.
            result.form = "application_page"
        elif kind in EMAIL_CHANNELS:
            result.form = "email"
            if channel.verification_status == VerificationStatus.UNDELIVERABLE:
                result.block(
                    EligibilityStatus.INELIGIBLE,
                    "A check found that this address does not accept mail.",
                )

    def _suppression(
        self,
        result: ChannelEligibility,
        organization: Organization | None,
        inherited: Listing | None,
    ) -> None:
        """`inherited` is the entry of the person or group behind the channel, if any."""
        channel = result.channel
        organizations = direct.with_university(organization)
        entry = self.suppression.match(
            email=channel.value if result.form == "email" else None,
            domains=(
                domain_of(channel.value) if result.form == "application_page" else None,
                *(direct.own_domain(row) for row in organizations),
            ),
            organization_ids=tuple(row.id for row in organizations),
            contact_id=result.contact.id if result.contact else None,
        )
        listing = Listing(entry) if entry is not None else inherited
        if listing is not None:
            result.block(EligibilityStatus.INELIGIBLE, listing.reason)

    def _country_checks(
        self, organization: Organization | None, opportunity: Opportunity | None
    ) -> list[tuple[str, CountryRule | None]] | str:
        """Countries whose rules apply: the recipient's and your own. A string is a problem."""
        recipient = (organization.country if organization else None) or (
            opportunity.country if opportunity else None
        )
        if not recipient:
            return "The organization's country is not known, so its rules cannot be checked."
        sender = self.profile.current_country if self.profile else None
        if not sender:
            return "Set the country you work from in Profile: its rules apply too."
        overrides = self.preferences.rules
        return [
            (code, effective_rule(code, overrides)) for code in dict.fromkeys((recipient, sender))
        ]

    def _apply_country_rules(
        self,
        result: ChannelEligibility,
        rules: list[tuple[str, CountryRule | None]] | str,
        organization: Organization | None,
    ) -> None:
        if isinstance(rules, str):
            result.block(EligibilityStatus.UNKNOWN, rules)
            return
        requirements: list[Requirement] = []
        for code, rule in rules:
            name = country_name(code)
            if rule is None:
                result.block(
                    EligibilityStatus.UNKNOWN,
                    f"No rule for {name}. Add one in Settings → Outreach rules.",
                )
                continue
            outcome = rule.named if result.named else rule.organizational
            what = "a person's work address" if result.named else "an organization's address"
            if outcome == RuleOutcome.CONSENT:
                result.block(
                    EligibilityStatus.INELIGIBLE,
                    f"{name}: unsolicited client email to {what} needs prior consent.",
                )
            elif outcome in (RuleOutcome.REVIEW, RuleOutcome.UNKNOWN):
                detail = f" {rule.note}" if rule.note else ""
                result.block(
                    EligibilityStatus.UNKNOWN,
                    f"{name}: for {what} this depends on facts ProspectAI cannot check.{detail} "
                    "Decide in Settings → Outreach rules.",
                )
            else:
                if rule.company_register and not registered_company(
                    organization, rule.company_register
                ):
                    result.block(
                        EligibilityStatus.UNKNOWN,
                        f"{name}: allowed only for registered companies. Link the "
                        "organization to its official register record to confirm it is one.",
                    )
                requirements.extend(rule.requirements)
        result.requirements = list(dict.fromkeys(requirements))

    def _profile_requirements(self, result: ChannelEligibility) -> None:
        profile = self.profile
        if Requirement.IDENTIFY_SENDER in result.requirements and not (
            profile and (profile.display_name or "").strip()
        ):
            result.block(EligibilityStatus.UNKNOWN, "Add your name in Profile → Outreach.")
        if Requirement.POSTAL_ADDRESS in result.requirements and not (
            profile and (profile.postal_address or "").strip()
        ):
            result.block(
                EligibilityStatus.UNKNOWN,
                "Add your postal address in Profile → Outreach: these rules require it.",
            )

    @staticmethod
    def _summary(
        purpose: OutreachPurpose, results: list[ChannelEligibility]
    ) -> ProspectEligibility:
        usable = [r for r in results if r.status == EligibilityStatus.ELIGIBLE]
        if usable:
            return ProspectEligibility(
                EligibilityStatus.ELIGIBLE,
                [f"{len(usable)} of {len(results)} contact channels can be used."],
                purpose,
                results,
            )
        if not results:
            return ProspectEligibility(
                EligibilityStatus.UNKNOWN,
                ["No published contact channel yet."],
                purpose,
                results,
            )
        status = (
            EligibilityStatus.UNKNOWN
            if any(r.status == EligibilityStatus.UNKNOWN for r in results)
            else EligibilityStatus.INELIGIBLE
        )
        reasons = list(dict.fromkeys(reason for r in results for reason in r.reasons))[:5]
        return ProspectEligibility(status, reasons, purpose, results)


def store(prospect: Prospect, result: ProspectEligibility, now: datetime) -> None:
    prospect.eligibility_status = result.status
    prospect.eligibility_reasons = result.reasons
    prospect.eligibility_checked_at = now


def recheck(
    session: Session,
    profile: UserProfile | None,
    preferences: OutreachPreferences,
    *,
    prospect_ids: Iterable[int] | None = None,
    organization_id: int | None = None,
) -> int:
    """Re-check and store the summary on prospects. Flushes; the caller commits.

    An organization includes its research groups: they share its channels and block list entries.
    """
    checker = EligibilityChecker(session, profile, preferences)
    query = sa.select(Prospect)
    if prospect_ids is not None:
        ids = list(dict.fromkeys(prospect_ids))
        if not ids:
            return 0
        query = query.where(Prospect.id.in_(ids))
    if organization_id is not None:
        groups = sa.select(Organization.id).where(Organization.parent_id == organization_id)
        query = query.where(
            sa.or_(
                Prospect.organization_id == organization_id, Prospect.organization_id.in_(groups)
            )
        )
    count = 0
    for prospect in session.scalars(query):
        store(prospect, checker.check(prospect), checker.now)
        count += 1
    session.flush()
    return count
