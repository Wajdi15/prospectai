"""Transactional import of research results, with evidence and deduplication.

A result file is untrusted input. It is imported in one database transaction:

* file-level problems (not JSON, wrong format, wrong task) import nothing;
* each item is validated on its own, and invalid items are rejected with a reason;
* any unexpected error rolls back the whole file.

Deduplication:
* organizations by domain, then by normalized name (legal suffixes removed) and country;
* opportunities by normalized URL, then by fingerprint (kind, organization, title, country);
* prospects by (campaign, opportunity);
* contacts by (organization, normalized name);
* contact channels by normalized value.

Startups, where no job is advertised, are checked first (services/direct_import.py) and are
identified by their website: each has one opportunity and one prospect in all campaigns. A
subdomain is the same website when the name is the same. Another startup on a host that is stored
already is refused, because an organization is known by its host. A person of a startup is found
again under a name with a title or another spelling, and under a short form of it with the same
address or page of their own. Anybody else is stored as somebody new.

Professors are checked first too, but all professors of a university share its website. So each
belongs to a research group, an organization below the university without a domain, which has one
prospect in all campaigns. That prospect is about one professor, its main contact. The university is
the stored one when it has the same name and both hosts are below one domain of its own. Whether a
result is about a stored professor is decided by services/identity.py alone, from the names, the
published address and the profile page. The main contact is found again under another group name
too. Anybody else goes to the group that the result names, and a colleague found there joins it as
a person, but the work, the title and what the texts say stay those of the main contact. A result
that could be about a stored professor, or about another one of that name, is refused.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import threading
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from itertools import combinations
from pathlib import Path
from typing import Any, Literal

import sqlalchemy as sa
from pydantic import ValidationError
from sqlalchemy.orm import Session, contains_eager

from prospectai.db.base import utcnow
from prospectai.db.enums import (
    ChannelType,
    OrganizationType,
    ProspectKind,
    ResearchAgent,
    ResearchMode,
    ResearchRunStatus,
)
from prospectai.db.models import (
    Contact,
    ContactChannel,
    Evidence,
    Opportunity,
    Organization,
    Prospect,
    ResearchRun,
)
from prospectai.paths import AppPaths
from prospectai.schemas.direct import DirectRequest
from prospectai.schemas.research import (
    MAX_RESULT_BYTES,
    ResultChannel,
    ResultContact,
    ResultEnvelope,
    ResultItem,
    ResultOrganization,
)
from prospectai.services import eligibility, scoring
from prospectai.services.contact_order import leads_group
from prospectai.services.contact_store import (
    channel_key,
    channels_by_user,
    find_or_create_contact,
    is_shared_office,
    record_channel,
    record_evidence,
    users_of,
)
from prospectai.services.contact_titles import TitlesOfResult
from prospectai.services.direct import main_contact
from prospectai.services.direct_import import (
    DIRECT_CHECKS,
    OTHER_OWNER,
    PAGE_CHANNELS,
    RESTRICTIONS,
    CheckedItem,
    DirectItemError,
    is_same_organization,
    page_key,
    professor_of,
    refuse_without_a_way_to_write,
    replaces_stored,
    without_private_addresses,
)
from prospectai.services.identity import (
    Address,
    Clues,
    Identity,
    Names,
    are_one_entry,
    can_be_one_name,
    compare_addresses,
    compare_names,
    have_other_endings,
    identify,
    share_an_own_address,
)
from prospectai.services.normalize import (
    fingerprint,
    name_words,
    normalize_email,
    normalize_name,
    normalize_url,
    share_a_domain,
)
from prospectai.services.preferences import OutreachPreferences, load_preferences
from prospectai.services.profile_service import ProfileService
from prospectai.services.research_tasks import run_task
from prospectai.services.sources.websites import same_site

logger = logging.getLogger(__name__)
NAMESAKE = "Another professor with this name is already stored."
PUBLISHED_EMAILS = frozenset(
    {ChannelType.PUBLISHED_PROFESSIONAL_EMAIL, ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL}
)
RESULT_FILE_PATTERN = re.compile(r"^([0-9a-f]{32})\.json$")
SOURCE_NAME = "web_research"
# The watcher, the Claude Code runner and the API may all import from results/.
IMPORT_LOCK = threading.Lock()
Outcome = Literal["imported", "duplicate", "rejected"]


class ResultFileError(ValueError):
    """The whole result file was rejected. Nothing was imported."""


class AlreadyImportedError(ResultFileError):
    pass


@dataclass
class ItemOutcome:
    index: int
    title: str | None
    outcome: Outcome
    reason: str | None = None
    prospect_id: int | None = None
    warnings: list[str] = field(default_factory=list)


@dataclass
class ImportSummary:
    run_id: int
    imported: int
    duplicates: int
    rejected: int
    items: list[ItemOutcome]
    notes: str | None = None


# --- parsing -------------------------------------------------------------------------------


def parse_result_text(text: str) -> dict[str, Any]:
    """Parse a result from a file or a pasted chat reply (with or without a code block)."""
    if len(text.encode("utf-8")) > MAX_RESULT_BYTES:
        raise ResultFileError(f"The result is larger than {MAX_RESULT_BYTES // 1024} KB.")
    text = text.strip().lstrip("﻿")
    candidates = [text]
    # Plain string searches only: a regex over untrusted text can take quadratic time.
    fence = text.find("```")
    if fence != -1 and (end := text.rfind("```")) > fence:
        candidates.append(text[fence + 3 : end].strip().removeprefix("json"))
    if "{" in text and "}" in text:
        candidates.append(text[text.index("{") : text.rindex("}") + 1])
    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except (ValueError, RecursionError):  # deeply nested input raises RecursionError
            continue
        if isinstance(data, dict):
            return data
    raise ResultFileError("No JSON object found. Paste the JSON result object.")


def _validation_reason(exc: ValidationError) -> str:
    """Short reasons without input values (they may be long or untrusted)."""
    parts = []
    for error in exc.errors()[:3]:
        location = ".".join(str(part) for part in error["loc"]) or "item"
        if error["type"] == "too_short" and error["loc"][-1:] == ("evidence",):
            parts.append("No evidence: every item needs at least one source page.")
            continue
        message = str(error["msg"]).removeprefix("Value error, ")
        parts.append(f"{location}: {message}")
    return "; ".join(parts)


def _raw_title(raw: Any) -> str | None:
    if isinstance(raw, dict) and isinstance(raw.get("title"), str):
        return raw["title"].strip()[:160] or None
    return None


# --- known organizations ------------------------------------------------------------------


def _by_name(data: ResultOrganization, namesakes: list[Organization]) -> Organization | None:
    """The first with the same name, unless its domain or country is known to be another one."""
    for row in namesakes:
        same_country = not data.country or not row.country or row.country == data.country
        if same_country and (not data.domain or not row.domain):
            return row
    return None


def _by_subdomain(data: ResultOrganization, namesakes: list[Organization]) -> Organization | None:
    """The first with the same name on the same website, as "en.example.com" and "example.com"."""
    for row in namesakes:
        if (
            data.domain
            and row.domain
            and (same_site(data.domain, row.domain) or same_site(row.domain, data.domain))
        ):
            return row
    return None


def _on_sibling_hosts(
    data: ResultOrganization, namesakes: list[Organization]
) -> list[Organization]:
    """All with the same name whose host has the same owner."""
    host = data.domain
    return [row for row in namesakes if host and row.domain and share_a_domain(host, row.domain)]


def _is_group(organization: Organization) -> bool:
    """A group is found only through its professor, never as somebody's employer."""
    is_group = organization.org_type == OrganizationType.RESEARCH_GROUP
    return is_group or organization.parent_id is not None


def _leads(person: Contact) -> bool:
    return leads_group(person.role_title)


def _addresses(channels: Sequence[ResultChannel] | Sequence[ContactChannel]) -> list[Address]:
    """The published addresses of somebody. An unverified one proves nothing."""
    found = []
    for channel in channels:
        type_ = channel.type if isinstance(channel, ResultChannel) else channel.channel_type
        if type_ in PUBLISHED_EMAILS:
            is_personal = type_ == ChannelType.PUBLISHED_PROFESSIONAL_EMAIL
            found.append(Address(normalize_email(channel.value), is_personal))
    return found


def _has_name_of(person: Contact, name: str) -> bool:
    """Whether a group cannot store both, because it has one row for each name.

    "S. Sample" twice is written the same, although it can be Sam and Sara.
    """
    is_written_so = person.normalized_name == normalize_name(name)
    return is_written_so or compare_names(person.full_name, name) == Names.EQUAL


def _is_equal(one: ResultContact, two: ResultContact) -> bool:
    return are_one_entry(one.full_name, two.full_name)


def _is_somebody_else(
    data: ResultContact,
    person: Contact,
    named: Sequence[ResultContact],
    taken: Mapping[int, Sequence[str]],
) -> bool:
    """Whether a stored person is another one of those whom this item names.

    A page that has "Sam Sample" and "Sam Sample Jr." means two people. `taken` are the names under
    which people were found already, by their id: "Sam Sample Sr." can be the stored Sam Sample,
    but not together with "Sam Sample Jr.".
    """
    if are_one_entry(data.full_name, person.full_name):
        return False
    theirs = [e.full_name for e in named if are_one_entry(e.full_name, person.full_name)]
    return any(
        have_other_endings(data.full_name, name) for name in (*theirs, *taken.get(person.id, ()))
    )


@dataclass(frozen=True)
class StoredPerson:
    """Somebody in a research group, compared with the professor of a result."""

    person: Contact
    identity: Identity
    is_main: bool  # the prospect of the group is about them
    is_here: bool  # in the group that the result names
    has_proof: bool  # the same address, not one of an office, or the page of their work


# --- import ----------------------------------------------------------------------------------


class ResearchImporter:
    def __init__(
        self,
        session: Session,
        source_name: str = SOURCE_NAME,
        outreach: OutreachPreferences | None = None,
    ) -> None:
        self.session = session
        self.source_name = source_name
        self.outreach = outreach or OutreachPreferences()
        self._titles = TitlesOfResult(session)

    def import_items(
        self, run: ResearchRun, raw_items: list[Any], kind: str, notes: str | None = None
    ) -> ImportSummary:
        """Import items produced by one of ProspectAI's own sources (no result file)."""
        try:
            outcomes = self._import_items(run, raw_items, kind)
            self._finish(run, outcomes)
        except Exception:
            self.session.rollback()
            logger.exception("Import of run %s failed and was rolled back", run.id)
            raise
        return ImportSummary(
            run_id=run.id,
            imported=run.imported_count,
            duplicates=run.duplicate_count,
            rejected=run.rejected_count,
            items=outcomes,
            notes=notes,
        )

    def _finish(self, run: ResearchRun, outcomes: list[ItemOutcome]) -> None:
        run.status = ResearchRunStatus.IMPORTED
        run.imported_count = sum(o.outcome == "imported" for o in outcomes)
        run.duplicate_count = sum(o.outcome == "duplicate" for o in outcomes)
        run.rejected_count = sum(o.outcome == "rejected" for o in outcomes)
        run.import_report = [asdict(o) for o in outcomes]
        run.error_message = None
        run.finished_at = utcnow()
        # New evidence can change the score of a prospect that already existed, too.
        touched = [o.prospect_id for o in outcomes if o.prospect_id]
        scoring.rescore(self.session, prospect_ids=touched)
        # New contact channels can change what may be drafted, for these prospects and for
        # other prospects of the same organizations.
        # The groups of a university share channels, so they are checked from there.
        organizations = self.session.scalars(
            sa.select(sa.func.coalesce(Organization.parent_id, Organization.id))
            .join(Prospect, Prospect.organization_id == Organization.id)
            .where(Prospect.id.in_(touched))
            .distinct()
        ).all()
        profile = ProfileService(self.session).get()
        eligibility.recheck(self.session, profile, self.outreach, prospect_ids=touched)
        for organization_id in organizations:
            eligibility.recheck(
                self.session, profile, self.outreach, organization_id=organization_id
            )
        self.session.commit()

    def import_result(self, run: ResearchRun, data: dict[str, Any]) -> ImportSummary:
        if run.status == ResearchRunStatus.IMPORTED:
            raise AlreadyImportedError(
                "This run was already imported. Create a new run for new results."
            )
        if run.status == ResearchRunStatus.CANCELLED:
            raise ResultFileError("This run was cancelled.")
        if run.mode == ResearchMode.ADAPTER:
            raise ResultFileError("This run came from a public source, not from Claude.")
        try:
            envelope = ResultEnvelope.model_validate(data)
        except ValidationError as exc:
            raise ResultFileError(f"Invalid result file: {_validation_reason(exc)}") from exc
        if envelope.task_id != run.task_uuid:
            raise ResultFileError("The result's task_id does not match this run.")
        task = run_task(run)

        try:
            outcomes = self._import_items(run, envelope.items, task.search.kind.value)
            self._finish(run, outcomes)
        except Exception:
            self.session.rollback()
            logger.exception("Import of run %s failed and was rolled back", run.id)
            raise
        return ImportSummary(
            run_id=run.id,
            imported=run.imported_count,
            duplicates=run.duplicate_count,
            rejected=run.rejected_count,
            items=outcomes,
            notes=envelope.notes,
        )

    def _import_items(self, run: ResearchRun, raw_items: list[Any], kind: str) -> list[ItemOutcome]:
        outcomes: list[ItemOutcome] = []
        seen_urls: set[str] = set()
        self._titles = TitlesOfResult(self.session)
        for index, raw in enumerate(raw_items):
            title = _raw_title(raw)
            try:
                item = ResultItem.model_validate(raw)
            except ValidationError as exc:
                outcomes.append(ItemOutcome(index, title, "rejected", _validation_reason(exc)))
                continue
            if item.kind.value != kind:
                outcomes.append(ItemOutcome(index, title, "rejected", f"Expected kind '{kind}'."))
                continue
            checked = None
            if item.kind in DIRECT_CHECKS:
                try:
                    checked = DIRECT_CHECKS[item.kind](item, today=utcnow().date())
                except DirectItemError as exc:
                    outcomes.append(ItemOutcome(index, title, "rejected", str(exc)))
                    continue
                item = checked.item
            is_startup = item.kind == ProspectKind.STARTUP
            url_key = page_key(item.url) if is_startup else normalize_url(item.url)
            if item.kind == ProspectKind.PROFESSOR:  # a page can list several of them
                url_key = f"{url_key}#{name_words(professor_of(item).full_name)}"
            if url_key in seen_urls:
                outcomes.append(
                    ItemOutcome(index, title, "duplicate", "Listed twice in this result.")
                )
                continue
            if checked is None:
                outcomes.append(self._store_item(index, item, run))
            else:
                is_professor = item.kind == ProspectKind.PROFESSOR
                store = self._store_professor if is_professor else self._store_direct_item
                try:
                    outcomes.append(store(index, checked, run))
                except DirectItemError as exc:
                    outcomes.append(ItemOutcome(index, title, "rejected", str(exc)))
                    continue
            seen_urls.add(url_key)
        return outcomes

    def _store_item(self, index: int, item: ResultItem, run: ResearchRun) -> ItemOutcome:
        demo = run.is_demo
        outcome = ItemOutcome(index, item.title, "imported")
        organization = self._organization(item.organization, demo)
        opportunity, created = self._opportunity(item, organization, demo)
        contacts = self._sources_and_people(item, opportunity, organization, run, outcome)

        if not created:
            opportunity.last_seen_at = utcnow()
        dedupe_key = f"opportunity:{opportunity.id}"
        existing = self.session.scalars(
            sa.select(Prospect).where(
                Prospect.campaign_id == run.campaign_id, Prospect.dedupe_key == dedupe_key
            )
        ).first()
        if existing is not None:
            outcome.outcome = "duplicate"
            outcome.reason = "Already a prospect in this campaign."
            outcome.prospect_id = existing.id
            return outcome

        lead = next((c for c in contacts if c.is_decision_maker), contacts[0] if contacts else None)
        prospect = self._new_prospect(item, opportunity, organization, run, dedupe_key)
        prospect.contact_id = lead.id if lead else None
        self.session.flush()
        outcome.prospect_id = prospect.id
        return outcome

    def _store_direct_item(self, index: int, checked: CheckedItem, run: ResearchRun) -> ItemOutcome:
        """Store a startup, or add to the one that is known in any campaign.

        It is known by its organization first, because a result may give another page of the same
        website, and else by its page, because the user may have changed the website since.
        Raises DirectItemError, before anything is stored, when the website is somebody else's.
        """
        item, demo = checked.item, run.is_demo
        outcome = ItemOutcome(index, item.title, "imported", warnings=list(checked.warnings))
        # Demo rows have a key of their own, because a key can be stored only once.
        url_key = f"{item.kind.value}:{'demo:' if demo else ''}{page_key(item.url)}"
        opportunity = self.session.scalars(
            sa.select(Opportunity).where(Opportunity.url_normalized == url_key)
        ).first()
        known = None
        if opportunity is not None:
            same_page = Prospect.opportunity_id == opportunity.id
            known = self._direct_prospect(item.kind, demo, same_page)
        found, domain = self._find_startup(
            item.organization, demo, known.organization if known else None
        )
        item, private = self._without_private_addresses(item, found)
        checked = replace(checked, item=item)
        outcome.warnings += private
        organization = self._stored(found, item.organization, demo, domain)
        same_organization = Prospect.organization_id == organization.id
        prospect = self._direct_prospect(item.kind, demo, same_organization) or known
        if prospect is not None:
            organization = prospect.organization or organization
            opportunity = prospect.opportunity or opportunity
        if opportunity is None:
            opportunity = self._new_opportunity(item, organization, url_key, demo)
        else:
            opportunity.last_seen_at = utcnow()
            opportunity.description = opportunity.description or item.summary
        self._update_direct(opportunity, checked)
        self._sources_and_people(item, opportunity, organization, run, outcome)

        if prospect is not None:
            outcome.outcome = "duplicate"
            outcome.reason = "Already in your prospects."
            prospect.opportunity = opportunity  # it may have lost its own
        else:
            prospect = self._new_direct_prospect(item, opportunity, organization, run)
        self.session.flush()
        contact = main_contact(self.session, prospect)
        prospect.contact_id = contact.id if contact else None
        self.session.flush()
        outcome.prospect_id = prospect.id
        return outcome

    def _under_stored_name(
        self,
        data: ResultContact,
        team: Sequence[ResultContact],
        organization: Organization,
        before: Collection[int],
        taken: Mapping[int, Sequence[str]],
    ) -> ResultContact:
        """A person of a startup with the name they are stored with, so that "Dr. Sam Sample" is
        not a second person. Anybody who is not found again is new, which never refuses the item.

        `before` are the ids of the people who were stored before this result.
        """
        stored = [
            person
            for person in self._people_of(organization)
            if not _is_somebody_else(data, person, team, taken)
        ]
        person = self._stored_team_member(data, team, stored, before)
        return data.model_copy(update={"full_name": person.full_name}) if person else data

    def _stored_team_member(
        self,
        data: ResultContact,
        team: Sequence[ResultContact],
        stored: Sequence[Contact],
        before: Collection[int],
    ) -> Contact | None:
        written_so = normalize_name(data.full_name)
        for person in stored:
            if person.normalized_name == written_so:
                return person  # a name is stored only once
        fits = {person.id: compare_names(data.full_name, person.full_name) for person in stored}
        for person in stored:
            if fits[person.id] == Names.EQUAL:
                return person
        given = _addresses(data.channels)
        used = channels_by_user(self.session, list(fits)) if given else {}
        for person in stored:
            # "Mike" with the address of a stored "Michael". So an entry on the list holds.
            theirs = _addresses(used.get(person.id, []))
            if person.id in before and share_an_own_address(
                data.full_name, given, person.full_name, theirs
            ):
                return person
        possible = [person for person in stored if fits[person.id] == Names.POSSIBLE]
        if not possible:
            return None
        page = self._own_page(data, team, stored)
        found = []
        for person in possible:
            clues = compare_addresses(
                data.full_name, given, person.full_name, _addresses(used.get(person.id, []))
            )  # fmt: skip
            is_same_page = page is not None and page == normalize_url(person.profile_url or "")
            if is_same_page or (clues.address and clues.named):
                found.append(person)
        return found[0] if len(found) == 1 else None  # "S. Sample" can be Sam or Sara

    def _own_page(
        self, data: ResultContact, team: Sequence[ResultContact], stored: Sequence[Contact]
    ) -> str | None:
        """The profile of a person of a startup, unless it shows others too, as a team page does."""
        if data.profile_url is None:
            return None
        page = normalize_url(data.profile_url)
        others = [person for person in team if person is not data]
        shown = [url for person in others for url in (person.source_url, person.profile_url)]
        rows = self.session.execute(
            sa.select(Contact.full_name, Contact.profile_url, Evidence.source_url)
            .outerjoin(Evidence, Evidence.contact_id == Contact.id)
            .where(Contact.id.in_([person.id for person in stored]))
        )
        for name, *urls in rows:
            if compare_names(name, data.full_name) == Names.DIFFERENT:
                shown += urls
        return None if page in {normalize_url(url) for url in shown if url} else page

    def _new_direct_prospect(
        self, item: ResultItem, opportunity: Opportunity, organization: Organization,
        run: ResearchRun,
    ) -> Prospect:  # fmt: skip
        dedupe_key = f"{item.kind.value}:{organization.id}"
        prospect = self._new_prospect(item, opportunity, organization, run, dedupe_key)
        search = run_task(run).search
        if search.position_id is not None:
            request = DirectRequest(position=search.position_id, fields=search.fields)
            prospect.direct_request = request.model_dump(mode="json")
        return prospect

    def _direct_prospect(
        self, kind: ProspectKind, demo: bool, same: sa.ColumnElement[bool]
    ) -> Prospect | None:
        return self.session.scalars(
            sa.select(Prospect)
            .where(Prospect.kind == kind, Prospect.is_demo == demo, same)
            .order_by(Prospect.id)
        ).first()

    def _update_direct(self, opportunity: Opportunity, checked: CheckedItem) -> None:
        """Take over a newer sign or work, and a policy unless only the stored one is quoted."""
        self._update_signal(opportunity, checked)
        self._update_policy(opportunity, checked.item)

    def _update_signal(self, opportunity: Opportunity, checked: CheckedItem) -> None:
        if replaces_stored(checked, opportunity, utcnow().date()):
            opportunity.signal = checked.signal.model_dump(mode="json")
            opportunity.title = checked.item.title
            opportunity.posted_at = checked.item.posted_at

    def _update_policy(self, opportunity: Opportunity, item: ResultItem) -> None:
        quote = item.application_policy_quote
        if item.application_policy and (quote or not opportunity.application_policy_quote):
            opportunity.application_policy = item.application_policy
            opportunity.application_policy_quote = quote

    # --- professors ------------------------------------------------------------------------

    def _store_professor(self, index: int, checked: CheckedItem, run: ResearchRun) -> ItemOutcome:
        """Store a professor with their group and university, or add to the group that is known.

        Raises DirectItemError, before anything is stored, for a professor who cannot be told
        apart from a stored one of the same name.
        """
        demo = run.is_demo
        university, domain = self._find_university(checked.item.organization, demo)
        item, private = self._without_private_addresses(checked.item, university)
        checked = replace(checked, item=item, warnings=[*checked.warnings, *private])
        outcome = ItemOutcome(index, item.title, "imported", warnings=list(checked.warnings))
        professor = professor_of(item)
        person = self._stored_professor(item, professor, university, demo)
        group = person.organization if person else None
        if group is None:
            university = self._stored_university(university, item.organization, demo, domain)
            group = self._group(university, item, demo)
        prospect = self._direct_prospect(
            ProspectKind.PROFESSOR, demo, Prospect.organization_id == group.id
        )
        opportunity = prospect.opportunity if prospect else None
        if opportunity is None:
            opportunity = self._work_of(item, professor, group, demo)
        opportunity.last_seen_at = utcnow()

        # The prospect is about its main contact. Without one its page tells who that was.
        main = prospect.contact if prospect else None
        if main is not None:
            is_main = person is main
        else:
            keys = self._work_keys(item, professor, group, demo)
            is_main = prospect is None or opportunity.url_normalized in keys

        retrieved_at = max(e.retrieved_at for e in item.evidence)
        left_out: set[str] = set()
        taken: dict[int, list[str]] = defaultdict(list)
        # The professor first, because the same person can be named a second time.
        for data in (professor, *(other for other in item.contacts if other is not professor)):
            if data is professor or _is_equal(data, professor):
                known, is_unclear = person, False
            else:
                known, is_unclear = self._stored_colleague(data, group, item.contacts, taken)
            if is_unclear:
                outcome.warnings.append(
                    f"{data.full_name} was left out: another person with this name is already "
                    "stored."
                )
                left_out |= {normalize_email(channel.value) for channel in data.channels}
                continue
            # Under the stored name, so that "Dr. Sam Sample" is not a second person.
            named = data.model_copy(update={"full_name": known.full_name}) if known else data
            contact = self._contact(
                named, group, run, retrieved_at, outcome, direct_kind=ProspectKind.PROFESSOR
            )
            taken[contact.id].append(data.full_name)
            if data is professor:
                person = contact
        self._update_work(opportunity, checked, is_main=is_main)
        for evidence in item.evidence:
            self._evidence(
                evidence.source_url,
                run,
                demo,
                title=evidence.source_title,
                source_type=evidence.source_type,
                retrieved_at=evidence.retrieved_at,
                excerpt=evidence.excerpt,
                each_excerpt=True,
                opportunity_id=opportunity.id,
                organization_id=group.id,
                # Texts about the main contact leave out the pages that name another person.
                contact_id=None if is_main else person.id,
                contact_channel_id=None,
            )
        for channel in item.channels:
            if normalize_email(channel.value) not in left_out:  # given twice, and still theirs
                self._office(channel, run, retrieved_at, outcome, group, opportunity)

        if prospect is not None:
            outcome.outcome = "duplicate"
            outcome.reason = "Already in your prospects."
            prospect.opportunity = opportunity
        else:
            prospect = self._new_direct_prospect(item, opportunity, group, run)
        if is_main and prospect.contact_id is None:
            prospect.contact = person
        self.session.flush()
        outcome.prospect_id = prospect.id
        return outcome

    def _without_private_addresses(
        self, item: ResultItem, organization: Organization | None
    ) -> tuple[ResultItem, list[str]]:
        """Compared with everybody who is stored at the startup or university, too."""
        if organization is None or not item.channels:
            return item, []
        id_ = organization.id
        names = self.session.scalars(
            sa.select(Contact.full_name)
            .join(Organization, Contact.organization_id == Organization.id)
            .where(sa.or_(Organization.id == id_, Organization.parent_id == id_))
        )
        item, warnings = without_private_addresses(item, names)
        refuse_without_a_way_to_write(item, warnings)
        return item, warnings

    def _clues(
        self,
        name: str,
        addresses: Sequence[Address],
        pages: Collection[str],
        people: Sequence[Contact],
        *,
        works: Mapping[int, set[str]],
        groups: Collection[int],
    ) -> dict[int, Clues]:
        """What the person who was found has in common with each of the stored ones.

        `name`, `addresses` and `pages` were given for the person who was found. `works` are the
        pages of the prospects by the id of their main contact, and `groups` the ids of the group
        that both belong to.
        """
        ids = [person.id for person in people]
        used = channels_by_user(self.session, ids)
        rows = self.session.execute(
            sa.select(Evidence.contact_id, Evidence.source_url).where(
                Evidence.contact_id.in_(ids), Evidence.contact_channel_id.is_(None)
            )
        ).all()
        seen = {(id_, normalize_url(url)) for id_, url in rows}
        seen |= {(p.id, normalize_url(p.profile_url)) for p in people if p.profile_url}
        found = {}
        for person in people:
            theirs = _addresses(used.get(person.id, []))
            work = works.get(person.id, set())
            # A page on which both were read proves nothing, but it does not differ either.
            is_known = any((person.id, page) in seen or page in work for page in pages)
            found[person.id] = replace(
                compare_addresses(name, addresses, person.full_name, theirs),
                page=True if work.intersection(pages) else None if is_known else False,
                group=person.organization_id in groups,
            )
        return found

    def _known_people(
        self,
        item: ResultItem,
        professor: ResultContact,
        university: Organization | None,
        demo: bool,
    ) -> list[StoredPerson]:
        """Everybody in the groups of the university, compared with the professor of the item.

        The university can be stored under another name and host. So a group elsewhere counts, too,
        when it has the same address or page.
        """
        # The professor can be named twice, and only one of the entries has the address.
        given = [
            channel
            for data in item.contacts
            if data is professor or _is_equal(data, professor)
            for channel in data.channels
        ]
        keys = [channel_key(ChannelType(c.type), c.value) for c in given]
        users = [
            user.id
            for channel in self.session.scalars(
                sa.select(ContactChannel).where(ContactChannel.value_normalized.in_(keys))
            )
            for user in users_of(self.session, channel)
        ]
        page = self._page_key(item, demo)
        same_page = sa.select(Opportunity.organization_id).where(
            sa.or_(
                Opportunity.url_normalized == page,
                Opportunity.url_normalized.startswith(f"{page}#", autoescape=True),
            )
        )
        places = [Contact.id.in_(users), Organization.id.in_(same_page)]
        if university is not None:
            places.append(Organization.parent_id == university.id)
        people = self.session.scalars(
            sa.select(Contact)
            .join(Contact.organization)
            .options(contains_eager(Contact.organization))
            .where(
                Organization.org_type == OrganizationType.RESEARCH_GROUP,
                Organization.parent_id.is_not(None),
                Organization.is_demo == demo,
                sa.or_(*places),
            )
            .order_by(Contact.id)
        ).all()
        mains = self._main_contacts(people)
        name = normalize_name(item.group.name) if item.group else None
        here = {
            person.organization_id
            for person in people
            if university is not None
            and person.organization.parent_id == university.id
            and person.organization.normalized_name == name
        }
        works = self.session.execute(
            sa.select(Opportunity.organization_id, Opportunity.url).where(
                Opportunity.kind == ProspectKind.PROFESSOR,
                Opportunity.organization_id.in_({person.organization_id for person in people}),
            )
        ).all()
        pages = {
            person.id: {normalize_url(url) for id_, url in works if id_ == person.organization_id}
            for person in mains
        }
        clues = self._clues(
            professor.full_name, _addresses(given), {normalize_url(item.url)}, people,
            works=pages, groups=here,
        )  # fmt: skip
        return [
            StoredPerson(
                person,
                identify(professor.full_name, person.full_name, clues[person.id]),
                is_main=person in mains,
                is_here=person.organization_id in here,
                has_proof=bool(clues[person.id].address or clues[person.id].page),
            )
            for person in people
        ]

    def _main_contacts(self, people: Sequence[Contact]) -> list[Contact]:
        """Whom the prospects of their groups are about.

        A group whose prospect was deleted is still that of its leader, when it has only one.
        """
        groups = {person.organization_id for person in people}
        prospects = self.session.execute(
            sa.select(Prospect.organization_id, Prospect.contact_id).where(
                Prospect.kind == ProspectKind.PROFESSOR,
                Prospect.organization_id.in_(groups),
                Prospect.contact_id.is_not(None),
            )
        )
        mains = {organization_id: {contact_id} for organization_id, contact_id in prospects}
        for group in groups - mains.keys():
            leaders = {p.id for p in people if p.organization_id == group and _leads(p)}
            mains[group] = leaders if len(leaders) == 1 else set()
        return [person for person in people if person.id in mains[person.organization_id]]

    def _stored_professor(
        self,
        item: ResultItem,
        professor: ResultContact,
        university: Organization | None,
        demo: bool,
    ) -> Contact | None:
        """The stored person whom this item is about, in the group it belongs to.

        An address leads to another group than the named one only for the main contact there: a
        coordinator of one group can lead another. Raises DirectItemError when nobody can say
        whether this is a stored professor.
        """
        known = [
            entry
            for entry in self._known_people(item, professor, university, demo)
            if not _is_somebody_else(professor, entry.person, item.contacts, {})
        ]
        same = [entry for entry in known if entry.identity == Identity.SAME]
        if any(
            not can_be_one_name(one.person.full_name, two.person.full_name)
            for one, two in combinations(same, 2)
        ):
            raise DirectItemError(NAMESAKE)
        is_named = any(_has_name_of(entry.person, professor.full_name) for entry in same)
        others = [entry for entry in known if entry.identity == Identity.UNCLEAR]
        if same and not is_named and any(entry.has_proof for entry in others):
            raise DirectItemError(NAMESAKE)  # "S. Sample" with Sam's address on Sara's page
        same.sort(key=lambda e: (not e.is_main, not e.is_here, not _leads(e.person)))
        for entry in same:
            if entry.is_main or entry.is_here or item.group is None:
                return entry.person
        for entry in known:
            is_taken = entry.is_here and _has_name_of(entry.person, professor.full_name)
            # An assistant of the same name is somebody else, unless they share an address.
            counts = entry.is_main or _leads(entry.person) or entry.has_proof
            is_unclear = entry.identity == Identity.UNCLEAR and counts
            if is_taken or (is_unclear and (entry.is_here or not same)):
                raise DirectItemError(NAMESAKE)
        return None

    def _stored_colleague(
        self,
        data: ResultContact,
        group: Organization,
        named: Sequence[ResultContact],
        taken: Mapping[int, Sequence[str]],
    ) -> tuple[Contact | None, bool]:
        """The stored person of the group, or whether nobody can say if this is that person.

        A group can store a name that is written the same only once. It is taken for the same
        person when it brings nothing that could be somebody else's. A full name is, too, on the
        same page when no other address speaks against it. "S. Sample" there can be another one.
        Somebody who shares an address with a stored person must not become a second one either.
        """
        people = [
            person
            for person in self._people_of(group)
            if not _is_somebody_else(data, person, named, taken)
        ]
        pages = {normalize_url(page) for page in (data.source_url, data.profile_url) if page}
        clues = self._clues(
            data.full_name, _addresses(data.channels), pages, people, works={}, groups={group.id}
        )
        found = {p.id: identify(data.full_name, p.full_name, clues[p.id]) for p in people}
        for person in people:
            if found[person.id] == Identity.SAME:
                return person, False
        namesakes = [person for person in people if _has_name_of(person, data.full_name)]
        used = channels_by_user(self.session, [person.id for person in namesakes])
        given = {channel_key(ChannelType(c.type), c.value) for c in data.channels}
        for person in namesakes:
            clue = clues[person.id]
            is_full = compare_names(person.full_name, data.full_name) == Names.EQUAL
            is_here = is_full and clue.page is None and clue.address is None
            if is_here or given <= {c.value_normalized for c in used.get(person.id, [])}:
                return person, False
        is_unexplained = any(
            found[person.id] == Identity.UNCLEAR and clues[person.id].address for person in people
        )
        return None, bool(namesakes) or is_unexplained

    def _people_of(self, group: Organization) -> list[Contact]:
        """Read again each time: earlier items of the same result can have added somebody."""
        query = sa.select(Contact).where(Contact.organization_id == group.id).order_by(Contact.id)
        return list(self.session.scalars(query))

    def _find_university(
        self, data: ResultOrganization, demo: bool
    ) -> tuple[Organization | None, str | None]:
        """The stored university, also under another name, and the domain it can still take.

        The other agents can have stored it once for each of its hosts. The row that has the
        research groups is taken then, because people are only compared within one university.
        """
        holder = self._with_domain(data.domain)
        namesakes = self._namesakes(data, demo)
        found = _on_sibling_hosts(data, namesakes)
        if holder is not None and holder.is_demo == demo and not _is_group(holder):
            found = [holder, *(row for row in found if row is not holder)]
        with_groups = self.session.scalars(
            sa.select(Organization.parent_id)
            .where(Organization.parent_id.in_([row.id for row in found]))
            .distinct()
        ).all()
        first = next((row for row in found if row.id in with_groups), found[0]) if found else None
        return first or _by_name(data, namesakes), None if holder else data.domain

    def _stored_university(
        self,
        university: Organization | None,
        data: ResultOrganization,
        demo: bool,
        domain: str | None,
    ) -> Organization:
        if data.org_type == "company":  # the default when Claude gives none
            data = data.model_copy(update={"org_type": "university"})
        return self._stored(university, data, demo, domain)

    def _group(self, university: Organization, item: ResultItem, demo: bool) -> Organization:
        """The research group of this name below the university, new or stored.

        Without a named group the professor is the group.
        """
        name = item.group.name if item.group else professor_of(item).full_name
        # No legal form is left out: in German "AG" is a working group.
        normalized = normalize_name(name)
        group = self.session.scalars(
            sa.select(Organization).where(
                Organization.parent_id == university.id,
                Organization.normalized_name == normalized,
            )
        ).first()
        if group is None:
            group = Organization(
                name=name,
                normalized_name=normalized,
                org_type=OrganizationType.RESEARCH_GROUP,
                parent_id=university.id,
                country=university.country,
                website_url=item.group.url if item.group else item.url,
                is_demo=demo,
            )
            self.session.add(group)
            self.session.flush()
        return group

    @staticmethod
    def _page_key(item: ResultItem, demo: bool) -> str:
        return f"professor:{'demo:' if demo else ''}{normalize_url(item.url)}"

    def _work_keys(
        self, item: ResultItem, professor: ResultContact, group: Organization, demo: bool
    ) -> list[str]:
        """What a stored work is known by, best first. A page that lists several has the names."""
        page = self._page_key(item, demo)
        named = f"{page}#{name_words(professor.full_name)}"
        return [page, named, f"{named}#{group.id}"]

    def _work_of(
        self, item: ResultItem, professor: ResultContact, group: Organization, demo: bool
    ) -> Opportunity:
        """The opportunity for a group that has no prospect.

        One may be left from a prospect that was deleted with the profile. It is used again
        unless it can be about a colleague.
        """
        leaders = [person for person in self._people_of(group) if _leads(person)]
        alone = all(can_be_one_name(leader.full_name, professor.full_name) for leader in leaders)
        page, *others = self._work_keys(item, professor, group, demo)
        for key in (page, *others):
            stored = self.session.scalars(
                sa.select(Opportunity).where(Opportunity.url_normalized == key)
            ).first()
            if stored is None:
                return self._new_opportunity(item, group, key, demo)
            if stored.organization_id == group.id and (alone or key != page):
                return stored
        stored.organization_id = group.id  # the last key names the group, so nobody else has it
        return stored

    def _update_work(
        self, opportunity: Opportunity, checked: CheckedItem, *, is_main: bool
    ) -> None:
        """Take over newer work of the same professor, and of a colleague only a restriction.

        The restriction of a colleague counts for the group, whatever the professor's page says,
        so nothing from that page replaces it.
        """
        item = checked.item
        is_settled = self._is_restricted_by_colleague(opportunity)
        if is_main:
            opportunity.description = opportunity.description or item.summary
            self._update_signal(opportunity, checked)
            if not is_settled:
                self._update_policy(opportunity, item)
        elif item.application_policy in RESTRICTIONS and not is_settled:
            opportunity.application_policy = item.application_policy
            opportunity.application_policy_quote = item.application_policy_quote

    def _is_restricted_by_colleague(self, opportunity: Opportunity) -> bool:
        """The quoted sentence is stored with the people on whose pages it was read.

        The professor's page can have the same sentence. It is still one of the colleague.
        """
        if opportunity.application_policy not in RESTRICTIONS:
            return False
        said_by_colleague = sa.select(Evidence.id).where(
            Evidence.opportunity_id == opportunity.id,
            Evidence.contact_id.is_not(None),
            Evidence.contact_channel_id.is_(None),
            Evidence.excerpt == opportunity.application_policy_quote,
        )
        return self.session.scalars(said_by_colleague).first() is not None

    def _office(
        self,
        data: ResultChannel,
        run: ResearchRun,
        retrieved_at: Any,
        outcome: ItemOutcome,
        group: Organization,
        opportunity: Opportunity,
    ) -> None:
        """An address, page or form of an office, linked to this professor only."""
        channel_type = ChannelType(data.type)
        if channel_type in PUBLISHED_EMAILS:
            channel_type = ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL
            data = data.model_copy(update={"type": channel_type.value})
        key = channel_key(channel_type, data.value)
        stored = self.session.scalars(
            sa.select(ContactChannel).where(ContactChannel.value_normalized == key)
        ).first()
        users = users_of(self.session, stored) if stored else []
        if any(user.organization_id == group.id for user in users):
            return  # an address of the professor or a colleague, given twice
        self._channel(
            data,
            run,
            retrieved_at,
            outcome,
            organization=group.parent,
            opportunity_id=opportunity.id,
        )

    def _sources_and_people(
        self,
        item: ResultItem,
        opportunity: Opportunity,
        organization: Organization,
        run: ResearchRun,
        outcome: ItemOutcome,
    ) -> list[Contact]:
        is_startup = item.kind == ProspectKind.STARTUP
        startup = opportunity if is_startup else None
        for evidence in item.evidence:
            self._evidence(
                evidence.source_url,
                run,
                run.is_demo,
                title=evidence.source_title,
                source_type=evidence.source_type,
                retrieved_at=evidence.retrieved_at,
                excerpt=evidence.excerpt,
                each_excerpt=is_startup,
                opportunity_id=opportunity.id,
                organization_id=organization.id,
            )

        retrieved_at = max(e.retrieved_at for e in item.evidence)
        contacts = []
        before = {person.id for person in self._people_of(organization)} if is_startup else set()
        taken: dict[int, list[str]] = defaultdict(list)
        for data in item.contacts:
            name = data.full_name
            if is_startup:
                data = self._under_stored_name(data, item.contacts, organization, before, taken)
            contact = self._contact(
                data, organization, run, retrieved_at, outcome,
                direct_kind=item.kind if is_startup else None, startup=startup,
            )  # fmt: skip
            taken[contact.id].append(name)
            contacts.append(contact)
        for channel in item.channels:
            stored = self._channel(channel, run, retrieved_at, outcome, organization=organization)
            self._link_page(channel, stored, run, retrieved_at, startup)
        return contacts

    def _new_prospect(
        self,
        item: ResultItem,
        opportunity: Opportunity,
        organization: Organization,
        run: ResearchRun,
        dedupe_key: str,
    ) -> Prospect:
        if run.campaign_id is None:  # pragma: no cover - runs always have a campaign
            raise ResultFileError("The run has no campaign.")
        prospect = Prospect(
            campaign_id=run.campaign_id,
            kind=item.kind,
            opportunity_id=opportunity.id,
            organization_id=organization.id,
            research_run_id=run.id,
            dedupe_key=dedupe_key,
            agent_notes=item.fit_notes,
            is_demo=run.is_demo,
        )
        self.session.add(prospect)
        return prospect

    # --- entities --------------------------------------------------------------------------

    def _organization(self, data: ResultOrganization, demo: bool) -> Organization:
        holder = self._with_domain(data.domain)
        is_group = holder is not None and _is_group(holder)
        organization = None if is_group else holder
        if organization is None:
            organization = _by_name(data, self._namesakes(data, demo))
        return self._stored(organization, data, demo, None if is_group else data.domain)

    def _find_startup(
        self, data: ResultOrganization, demo: bool, known: Organization | None
    ) -> tuple[Organization | None, str | None]:
        """The stored organization of a startup, and the domain it can still take.

        Demo and real data never share one, and a research group is never a startup. `known` is
        that of a prospect with the same page. It is taken when nobody else has the domain.
        """
        domain = data.domain
        holder = self._with_domain(domain)
        organization = holder
        if holder is not None and (holder.is_demo != demo or _is_group(holder)):
            organization = None
        elif holder is not None and not is_same_organization(data, holder):
            if known is None:
                raise DirectItemError(OTHER_OWNER)
            organization = None
        organization = organization or known
        if organization is None:
            namesakes = self._namesakes(data, demo)
            organization = _by_subdomain(data, namesakes) or _by_name(data, namesakes)
        # A domain can be stored only once, so this one may have to do without it.
        return organization, None if holder else domain

    def _with_domain(self, domain: str | None) -> Organization | None:
        if not domain:
            return None
        return self.session.scalars(
            sa.select(Organization).where(Organization.domain == domain)
        ).first()

    def _namesakes(self, data: ResultOrganization, demo: bool) -> list[Organization]:
        """Organizations of this name. A company can be called like a group and is not it."""
        normalized = normalize_name(data.name, strip_legal_suffix=True)
        rows = self.session.scalars(
            sa.select(Organization)
            .where(Organization.normalized_name == normalized, Organization.is_demo == demo)
            .order_by(Organization.id)
        )
        return [row for row in rows if not _is_group(row)]

    def _stored(
        self,
        organization: Organization | None,
        data: ResultOrganization,
        demo: bool,
        domain: str | None,
    ) -> Organization:
        """The found organization with its gaps filled, or a new one."""
        if organization is None:
            organization = Organization(
                name=data.name,
                normalized_name=normalize_name(data.name, strip_legal_suffix=True),
                org_type=OrganizationType(data.org_type),
                country=data.country,
                domain=domain,
                website_url=data.website,
                description=data.description,
                is_demo=demo,
            )
            self.session.add(organization)
        else:
            # Fill gaps only; never overwrite what is already recorded.
            organization.country = organization.country or data.country
            organization.website_url = organization.website_url or data.website
            organization.description = organization.description or data.description
            organization.domain = organization.domain or domain
        self.session.flush()
        return organization

    def _opportunity(
        self, item: ResultItem, organization: Organization, demo: bool
    ) -> tuple[Opportunity, bool]:
        url_key = normalize_url(item.url)
        print_key = fingerprint(item.kind.value, organization.name, item.title, item.country)
        opportunity = self.session.scalars(
            sa.select(Opportunity).where(
                sa.or_(Opportunity.url_normalized == url_key, Opportunity.fingerprint == print_key)
            )
        ).first()
        if opportunity is not None:
            opportunity.requirements_text = opportunity.requirements_text or item.requirements_text
            opportunity.deadline_at = opportunity.deadline_at or item.deadline_at
            opportunity.description = opportunity.description or item.summary
            return opportunity, False
        return self._new_opportunity(item, organization, url_key, demo), True

    def _new_opportunity(
        self, item: ResultItem, organization: Organization, url_key: str, demo: bool
    ) -> Opportunity:
        opportunity = Opportunity(
            organization_id=organization.id,
            kind=item.kind,
            title=item.title,
            description=item.summary,
            location_text=item.location_text,
            country=item.country,
            remote_policy=item.remote_policy,
            url=item.url,
            url_normalized=url_key,
            source_name=self.source_name,
            fingerprint=fingerprint(item.kind.value, organization.name, item.title, item.country),
            posted_at=item.posted_at,
            deadline_at=item.deadline_at,
            requirements_text=item.requirements_text,
            is_demo=demo,
        )
        self.session.add(opportunity)
        self.session.flush()
        return opportunity

    def _contact(
        self,
        data: ResultContact,
        organization: Organization,
        run: ResearchRun,
        fallback_retrieved_at: Any,
        outcome: ItemOutcome,
        *,
        direct_kind: ProspectKind | None = None,
        startup: Opportunity | None = None,
    ) -> Contact:
        """`direct_kind`: of a startup or professor, for which a newer title can count."""
        retrieved_at = data.retrieved_at or fallback_retrieved_at
        is_direct = direct_kind is not None
        contact, _ = find_or_create_contact(
            self.session,
            organization,
            full_name=data.full_name,
            role_title=None if is_direct else data.role_title,
            is_decision_maker=not is_direct and data.is_decision_maker,
            profile_url=data.profile_url,
            demo=run.is_demo,
        )
        if direct_kind is not None:
            self._titles.take(
                contact,
                direct_kind,
                item=outcome.index,
                title=data.role_title,
                is_decision_maker=data.is_decision_maker,
                seen_at=retrieved_at,
            )
        self._evidence(
            data.source_url,
            run,
            run.is_demo,
            source_type="official_website",
            retrieved_at=retrieved_at,
            excerpt=data.excerpt,
            each_excerpt=is_direct,  # the same page can give a new title
            contact_id=contact.id,
        )
        for channel in data.channels:
            stored = self._channel(channel, run, retrieved_at, outcome, contact=contact)
            self._link_page(channel, stored, run, retrieved_at, startup)
        return contact

    def _link_page(
        self,
        data: ResultChannel,
        channel: ContactChannel | None,
        run: ResearchRun,
        retrieved_at: Any,
        startup: Opportunity | None,
    ) -> None:
        """Keep that the startup's own result gave this page: see services/direct.py channels_of.

        A form counts too, because a job can turn it into an application page later.
        """
        if startup is None or channel is None or data.type not in PAGE_CHANNELS:
            return
        self._evidence(
            data.source_url,
            run,
            run.is_demo,
            source_type="official_website",
            retrieved_at=retrieved_at,
            excerpt=data.excerpt,
            contact_channel_id=channel.id,
            opportunity_id=startup.id,
        )

    def _channel(
        self,
        data: ResultChannel,
        run: ResearchRun,
        retrieved_at: Any,
        outcome: ItemOutcome,
        *,
        organization: Organization | None = None,
        contact: Contact | None = None,
        opportunity_id: int | None = None,
    ) -> ContactChannel | None:
        offices = self._shown_as_office(data) if contact is not None and _leads(contact) else {}
        # Found on a page by Claude: never marked as independently verified.
        result = record_channel(
            self.session,
            channel_type=ChannelType(data.type),
            value=data.value,
            source_url=data.source_url,
            excerpt=data.excerpt,
            retrieved_at=retrieved_at,
            source_type="official_website",
            organization=organization,
            contact=contact,
            run=run,
            demo=run.is_demo,
            opportunity_id=opportunity_id,
        )
        if (
            opportunity_id is not None
            and result.channel is not None
            and data.type != "unverified_email"
            and not is_shared_office(result.channel, users_of(self.session, result.channel))
        ):
            outcome.warnings.append(
                "An address cannot be used here, because it was stored for the university "
                "before as a person's address."
            )
        if contact is not None and result.channel is not None:
            offices.pop(contact.organization_id, None)  # there it is listed with their name
            if offices:
                outcome.warnings.append(
                    f"An address is no longer shown for {', '.join(offices.values())}, because it "
                    f"belongs to {contact.full_name}."
                )
        if result.status == "conflict":
            outcome.warnings.append(
                f"A {data.type.replace('_', ' ')} is already recorded for someone else; "
                "it was not linked again."
            )
        return result.channel

    def _shown_as_office(self, data: ResultChannel) -> dict[int, str]:
        """The groups that show this address as their office, by id. A professor's never is one."""
        key = channel_key(ChannelType(data.type), data.value)
        channel = self.session.scalars(
            sa.select(ContactChannel).where(ContactChannel.value_normalized == key)
        ).first()
        if channel is None or not is_shared_office(channel, users_of(self.session, channel)):
            return {}
        rows = self.session.execute(
            sa.select(Organization.id, Organization.name)
            .join(Opportunity, Opportunity.organization_id == Organization.id)
            .join(Evidence, Evidence.opportunity_id == Opportunity.id)
            .where(Evidence.contact_channel_id == channel.id)
            .order_by(Organization.id)
        )
        return {id_: name for id_, name in rows}

    def _evidence(
        self,
        source_url: str,
        run: ResearchRun,
        demo: bool,
        *,
        source_type: str,
        retrieved_at: Any,
        excerpt: str | None,
        title: str | None = None,
        each_excerpt: bool = False,
        **subject: int | None,
    ) -> None:
        record_evidence(
            self.session,
            source_url=source_url,
            source_type=source_type,
            retrieved_at=retrieved_at,
            excerpt=excerpt,
            title=title,
            run=run,
            demo=demo,
            each_excerpt=each_excerpt,
            **subject,
        )


def import_run_result(
    session: Session,
    paths: AppPaths,
    run: ResearchRun,
    data: dict[str, Any],
    outreach: OutreachPreferences | None = None,
) -> ImportSummary:
    """Import a Claude result for any kind of run: research items or an Email Writer draft."""
    if run.status == ResearchRunStatus.IMPORTED:
        raise AlreadyImportedError(
            "This run was already imported. Create a new run for new results."
        )
    if run.agent == ResearchAgent.RESUME_WRITER:
        from prospectai.services.resume.resumes import ResumeError, import_writer_result

        try:
            resume_id, message = import_writer_result(session, run, data)
        except ResumeError as exc:
            session.rollback()
            raise ResultFileError(str(exc)) from exc
        item = ItemOutcome(0, f"Résumé {resume_id}", "imported")
        return ImportSummary(run.id, 1, 0, 0, [item], f"{message} (résumé {resume_id})")
    if run.agent == ResearchAgent.RESUME_REVIEWER:
        from prospectai.services.resume.resumes import ResumeError
        from prospectai.services.resume.review import import_review_result

        try:
            resume_id, message = import_review_result(session, run, data)
        except ResumeError as exc:
            session.rollback()
            raise ResultFileError(str(exc)) from exc
        item = ItemOutcome(0, f"Résumé {resume_id}", "imported")
        return ImportSummary(run.id, 1, 0, 0, [item], f"{message} (résumé {resume_id})")
    if run.agent != ResearchAgent.EMAIL_WRITER:
        return ResearchImporter(session, outreach=outreach).import_result(run, data)
    # Imported here: the draft modules build on the importer's dependencies.
    from prospectai.services.draft_tasks import DraftTaskError, import_draft_result
    from prospectai.services.drafts import DraftError

    try:
        draft_id, message = import_draft_result(
            session, paths, outreach or OutreachPreferences(), run, data
        )
    except (DraftTaskError, DraftError) as exc:
        session.rollback()
        raise ResultFileError(str(exc)) from exc
    item = ItemOutcome(0, run.import_report[0]["title"] if run.import_report else None, "imported")
    item.prospect_id = (run.task_payload or {}).get("prospect_id")
    return ImportSummary(run.id, 1, 0, 0, [item], f"{message} (draft {draft_id})")


def mark_failed(session: Session, run: ResearchRun, message: str) -> None:
    run.status = ResearchRunStatus.FAILED
    run.error_message = message[:2000]
    run.finished_at = utcnow()
    session.commit()


# --- exchange folder -------------------------------------------------------------------------


@dataclass
class FolderImport:
    file: str
    run_id: int | None
    status: Literal["imported", "failed", "skipped"]
    message: str
    imported: int = 0
    duplicates: int = 0
    rejected: int = 0


def _archive(paths: AppPaths, file: Path, bucket: Literal["imported", "failed"]) -> None:
    target_dir = paths.archive_dir / bucket
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = utcnow().strftime("%Y%m%dT%H%M%SZ")
    target = target_dir / f"{file.stem}-{stamp}{file.suffix}"
    counter = 1
    while target.exists():
        target = target_dir / f"{file.stem}-{stamp}-{counter}{file.suffix}"
        counter += 1
    shutil.move(str(file), target)


def pending_result_files(paths: AppPaths) -> list[Path]:
    """Result files named <task_id>.json directly in results/. Links are ignored."""
    if not paths.results_dir.is_dir():
        return []
    return sorted(
        file
        for file in paths.results_dir.iterdir()
        if RESULT_FILE_PATTERN.match(file.name) and file.is_file() and not file.is_symlink()
    )


def import_result_file(session: Session, paths: AppPaths, file: Path) -> FolderImport:
    with IMPORT_LOCK:
        if not file.is_file():
            return FolderImport(file.name, None, "skipped", "Already handled.")
        return _import_result_file(session, paths, file)


def _import_result_file(session: Session, paths: AppPaths, file: Path) -> FolderImport:
    match = RESULT_FILE_PATTERN.match(file.name)
    if not match or file.parent.resolve() != paths.results_dir.resolve():
        return FolderImport(file.name, None, "skipped", "Not a result file.")
    run = session.scalars(sa.select(ResearchRun).where(ResearchRun.task_uuid == match[1])).first()
    if run is None:
        _archive(paths, file, "failed")
        return FolderImport(file.name, None, "failed", "No research run has this task id.")
    try:
        with file.open("rb") as handle:  # never read more than the limit
            raw = handle.read(MAX_RESULT_BYTES + 1)
        if len(raw) > MAX_RESULT_BYTES:
            raise ResultFileError("The result file is too large.")
        data = parse_result_text(raw.decode("utf-8", errors="replace"))
        summary = import_run_result(session, paths, run, data, load_preferences(paths).outreach)
    except AlreadyImportedError as exc:
        _archive(paths, file, "failed")
        return FolderImport(file.name, run.id, "failed", str(exc))
    except ResultFileError as exc:
        mark_failed(session, run, str(exc))
        _archive(paths, file, "failed")
        return FolderImport(file.name, run.id, "failed", str(exc))
    except Exception:
        # Already rolled back and logged by the importer.
        message = "The import failed unexpectedly. Nothing was imported; see the log file."
        mark_failed(session, run, message)
        _archive(paths, file, "failed")
        return FolderImport(file.name, run.id, "failed", message)
    run.result_file = f"results/{file.name}"
    session.commit()
    _archive(paths, file, "imported")
    return FolderImport(
        file.name,
        run.id,
        "imported",
        "Imported.",
        summary.imported,
        summary.duplicates,
        summary.rejected,
    )


def import_pending_results(session: Session, paths: AppPaths) -> list[FolderImport]:
    return [import_result_file(session, paths, file) for file in pending_result_files(paths)]
