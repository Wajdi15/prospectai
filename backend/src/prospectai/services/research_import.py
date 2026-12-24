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
already is refused, because an organization is known by its host.

Professors are checked first too, but all professors of a university share its website. So each
belongs to a research group, an organization below the university without a domain. A group is
known by the published address of its professor, then by the profile page of the same person, then
by its name below the same university, and has one prospect in all campaigns. That prospect is
about one professor, its main contact. A colleague found later joins the group as a person, but
the work, the title and what the texts say stay those of the main contact.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import threading
from collections.abc import Collection
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

import sqlalchemy as sa
from pydantic import ValidationError
from sqlalchemy.orm import Session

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
from prospectai.services.contact_order import person_rank
from prospectai.services.contact_store import (
    EMAIL_TYPES,
    channel_key,
    find_or_create_contact,
    record_channel,
    record_evidence,
    users_of,
)
from prospectai.services.direct import SHARED_CHANNELS, main_contact
from prospectai.services.direct_import import (
    DIRECT_CHECKS,
    OTHER_OWNER,
    RESTRICTIONS,
    CheckedItem,
    DirectItemError,
    is_same_organization,
    professor_of,
    replaces_stored,
)
from prospectai.services.normalize import (
    domain_of,
    fingerprint,
    is_same_person,
    name_words,
    normalize_name,
    normalize_url,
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


def _is_group(organization: Organization) -> bool:
    """A group is found only through its professor, never as somebody's employer."""
    is_group = organization.org_type == OrganizationType.RESEARCH_GROUP
    return is_group or organization.parent_id is not None


def _leads(person: Contact) -> bool:
    return person_rank(ProspectKind.PROFESSOR, person.role_title) == 1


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
            url_key = normalize_url(item.url)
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
        url_key = f"{item.kind.value}:{'demo:' if demo else ''}{normalize_url(item.url)}"
        opportunity = self.session.scalars(
            sa.select(Opportunity).where(Opportunity.url_normalized == url_key)
        ).first()
        known = None
        if opportunity is not None:
            same_page = Prospect.opportunity_id == opportunity.id
            known = self._direct_prospect(item.kind, demo, same_page)
        organization = self._direct_organization(
            item.organization, demo, known.organization if known else None
        )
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
        self._sources_and_people(item, opportunity, organization, run, outcome, each_excerpt=True)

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
        item = checked.item
        if replaces_stored(checked, opportunity, utcnow().date()):
            opportunity.signal = checked.signal.model_dump(mode="json")
            opportunity.title = item.title
            opportunity.posted_at = item.posted_at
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
        item, demo = checked.item, run.is_demo
        outcome = ItemOutcome(index, item.title, "imported", warnings=list(checked.warnings))
        professor = professor_of(item)
        group = self._known_group(item, professor, demo)
        if group is None:
            university = self._university(item, professor, demo)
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
            is_main = self._is_person(professor, main, group)
        else:
            keys = self._work_keys(item, professor, group, demo)
            is_main = prospect is None or opportunity.url_normalized in keys

        retrieved_at = max(e.retrieved_at for e in item.evidence)
        stored = {}
        for data in item.contacts:
            known = self._stored_name(data, group, main if is_main and data is professor else None)
            stored[id(data)] = self._contact(known, group, run, retrieved_at, outcome)
        person = stored[id(professor)]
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

    def _people_of(self, group: Organization) -> list[Contact]:
        """Read again each time: earlier items of the same result can have added somebody."""
        query = sa.select(Contact).where(Contact.organization_id == group.id).order_by(Contact.id)
        return list(self.session.scalars(query))

    def _with_address(self, data: ResultContact, types: Collection[ChannelType]) -> list[Contact]:
        """Whoever already uses an email address of this person."""
        channels = [(ChannelType(channel.type), channel.value) for channel in data.channels]
        keys = [channel_key(type_, value) for type_, value in channels if type_ in types]
        found = self.session.scalars(
            sa.select(ContactChannel).where(ContactChannel.value_normalized.in_(keys))
        )
        return [user for channel in found for user in users_of(self.session, channel)]

    def _is_person(self, data: ResultContact, person: Contact, group: Organization) -> bool:
        """Whether this is that person of the group.

        A short name such as "S. Sample" can fit two leaders. Then only the address tells.
        """
        if not is_same_person(data.full_name, person.full_name):
            return False
        words = name_words(data.full_name)
        if words == name_words(person.full_name) or person in self._with_address(data, EMAIL_TYPES):
            return True
        others = (p for p in self._people_of(group) if p is not person and _leads(p))
        return not any(is_same_person(data.full_name, other.full_name) for other in others)

    def _known_group(
        self, item: ResultItem, professor: ResultContact, demo: bool
    ) -> Organization | None:
        """The stored group of this professor, by their published address or profile page.

        Neither is enough alone: an office can stand for two professors, and one page can list
        them all. So the name must be that of the same person.
        """

        def is_theirs(group: Organization | None, people: list[Contact]) -> bool:
            if group is None or group.org_type != OrganizationType.RESEARCH_GROUP:
                return False
            is_usable = group.parent_id is not None and group.is_demo == demo
            return is_usable and any(
                is_same_person(person.full_name, professor.full_name) for person in people
            )

        for user in self._with_address(professor, PUBLISHED_EMAILS):
            if is_theirs(user.organization, [user]):
                return user.organization

        page = normalize_url(item.url)
        rows = self.session.execute(
            sa.select(Opportunity, Evidence.source_url)
            .outerjoin(Evidence, Evidence.opportunity_id == Opportunity.id)
            .where(
                Opportunity.kind == ProspectKind.PROFESSOR,
                Opportunity.is_demo == demo,
                sa.or_(*(
                    column.contains(domain_of(item.url) or "", autoescape=True)
                    for column in (Opportunity.url, Evidence.source_url)
                )),
            )
            .order_by(Opportunity.id, Evidence.id)
        )  # fmt: skip
        for opportunity, source_url in rows:
            group = opportunity.organization
            if page not in (normalize_url(opportunity.url), normalize_url(source_url or "")):
                continue
            if group and is_theirs(group, [p for p in self._people_of(group) if _leads(p)]):
                return group
        return None

    def _university(self, item: ResultItem, professor: ResultContact, demo: bool) -> Organization:
        """The university, new or stored, also under another name or without a domain."""
        data = item.organization
        holder = self._with_domain(data.domain)
        university = holder
        if holder is None or holder.is_demo != demo or _is_group(holder):
            namesakes = self._namesakes(data, demo)
            university = _by_subdomain(data, namesakes) or _by_name(data, namesakes)
        if university is not None and item.group is None:
            leaders = self.session.scalars(
                sa.select(Contact)
                .join(Organization, Contact.organization_id == Organization.id)
                .where(Organization.parent_id == university.id)
            )
            name = name_words(professor.full_name)
            if any(_leads(person) and name_words(person.full_name) == name for person in leaders):
                raise DirectItemError(NAMESAKE)
        if data.org_type == "company":  # the default when Claude gives none
            data = data.model_copy(update={"org_type": "university"})
        return self._stored(university, data, demo, None if holder else data.domain)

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

    def _work_keys(
        self, item: ResultItem, professor: ResultContact, group: Organization, demo: bool
    ) -> list[str]:
        """What a stored work is known by, best first. A page that lists several has the names."""
        page = f"professor:{'demo:' if demo else ''}{normalize_url(item.url)}"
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
        alone = all(is_same_person(p.full_name, professor.full_name) for p in leaders)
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

    def _stored_name(
        self, data: ResultContact, group: Organization, main: Contact | None
    ) -> ResultContact:
        """The person under the name that is stored, so that "Dr. Sam Sample" is not a second one.

        A short name such as "S. Sample" needs more than the name: an address of theirs, or
        `main`, the main contact whom this item is about.
        """
        people = self._people_of(group)
        words = name_words(data.full_name)
        users = self._with_address(data, EMAIL_TYPES)
        proven = (
            person
            for person in people
            if (person is main or person in users)
            and is_same_person(person.full_name, data.full_name)
        )
        exact = (p for p in people if p.normalized_name == normalize_name(data.full_name))
        same = (p for p in people if name_words(p.full_name) == words)
        found = next(proven, None) or next(exact, None) or next(same, None)
        return data.model_copy(update={"full_name": found.full_name}) if found else data

    def _update_work(
        self, opportunity: Opportunity, checked: CheckedItem, *, is_main: bool
    ) -> None:
        """Take over newer work of the same professor, and of a colleague only a restriction."""
        item = checked.item
        if is_main:
            opportunity.description = opportunity.description or item.summary
            self._update_direct(opportunity, checked)
        elif opportunity.application_policy is None and item.application_policy in RESTRICTIONS:
            opportunity.application_policy = item.application_policy
            opportunity.application_policy_quote = item.application_policy_quote

    def _office(
        self,
        data: ResultChannel,
        run: ResearchRun,
        retrieved_at: Any,
        outcome: ItemOutcome,
        group: Organization,
        opportunity: Opportunity,
    ) -> None:
        """An address, page or form of the university, linked to this professor only."""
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
        *,
        each_excerpt: bool = False,
    ) -> list[Contact]:
        for evidence in item.evidence:
            self._evidence(
                evidence.source_url,
                run,
                run.is_demo,
                title=evidence.source_title,
                source_type=evidence.source_type,
                retrieved_at=evidence.retrieved_at,
                excerpt=evidence.excerpt,
                each_excerpt=each_excerpt,
                opportunity_id=opportunity.id,
                organization_id=organization.id,
            )

        retrieved_at = max(e.retrieved_at for e in item.evidence)
        contacts = [
            self._contact(contact, organization, run, retrieved_at, outcome)
            for contact in item.contacts
        ]
        for channel in item.channels:
            self._channel(channel, run, retrieved_at, outcome, organization=organization)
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

    def _direct_organization(
        self, data: ResultOrganization, demo: bool, known: Organization | None
    ) -> Organization:
        """The organization of a startup, new or stored.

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
        return self._stored(organization, data, demo, None if holder else domain)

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
    ) -> Contact:
        contact, _ = find_or_create_contact(
            self.session,
            organization,
            full_name=data.full_name,
            role_title=data.role_title,
            is_decision_maker=data.is_decision_maker,
            profile_url=data.profile_url,
            demo=run.is_demo,
        )
        retrieved_at = data.retrieved_at or fallback_retrieved_at
        self._evidence(
            data.source_url,
            run,
            run.is_demo,
            source_type="official_website",
            retrieved_at=retrieved_at,
            excerpt=data.excerpt,
            contact_id=contact.id,
        )
        for channel in data.channels:
            self._channel(channel, run, retrieved_at, outcome, contact=contact)
        return contact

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
        if data.type != "unverified_email" and result.channel is not None:
            # Its type is also that of older prospects, so it was not changed for this one.
            kept = result.channel.channel_type
            is_hidden = opportunity_id is not None and kept not in SHARED_CHANNELS
            if is_hidden or kept in EMAIL_TYPES - PUBLISHED_EMAILS:
                outcome.warnings.append(
                    "An address cannot be used here, because it was stored for the university "
                    "before as an unverified or a person's address."
                )
        if result.status == "conflict":
            outcome.warnings.append(
                f"A {data.type.replace('_', ' ')} is already recorded for someone else; "
                "it was not linked again."
            )
        return result.channel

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
            session, outreach or OutreachPreferences(), run, data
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
        summary = import_run_result(session, run, data, load_preferences(paths).outreach)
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
