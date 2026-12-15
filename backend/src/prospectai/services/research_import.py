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
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

import sqlalchemy as sa
from pydantic import ValidationError
from sqlalchemy.orm import Session

from prospectai.db.base import utcnow
from prospectai.db.enums import ChannelType, ResearchRunStatus, SourceType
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
from prospectai.schemas.research import (
    EMAIL_CHANNEL_TYPES,
    MAX_RESULT_BYTES,
    ResultChannel,
    ResultContact,
    ResultEnvelope,
    ResultItem,
    ResultOrganization,
)
from prospectai.services.normalize import (
    fingerprint,
    normalize_email,
    normalize_name,
    normalize_phone,
    normalize_url,
    sha256_text,
)
from prospectai.services.research_tasks import run_task

logger = logging.getLogger(__name__)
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
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    if fenced:
        candidates.append(fenced.group(1))
    if "{" in text and "}" in text:
        candidates.append(text[text.index("{") : text.rindex("}") + 1])
    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except ValueError:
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


# --- import ----------------------------------------------------------------------------------


class ResearchImporter:
    def __init__(self, session: Session) -> None:
        self.session = session

    def import_result(self, run: ResearchRun, data: dict[str, Any]) -> ImportSummary:
        if run.status == ResearchRunStatus.IMPORTED:
            raise AlreadyImportedError(
                "This run was already imported. Create a new run for new results."
            )
        if run.status == ResearchRunStatus.CANCELLED:
            raise ResultFileError("This run was cancelled.")
        try:
            envelope = ResultEnvelope.model_validate(data)
        except ValidationError as exc:
            raise ResultFileError(f"Invalid result file: {_validation_reason(exc)}") from exc
        if envelope.task_id != run.task_uuid:
            raise ResultFileError("The result's task_id does not match this run.")
        task = run_task(run)

        try:
            outcomes = self._import_items(run, envelope.items, task.search.kind.value)
            run.status = ResearchRunStatus.IMPORTED
            run.imported_count = sum(o.outcome == "imported" for o in outcomes)
            run.duplicate_count = sum(o.outcome == "duplicate" for o in outcomes)
            run.rejected_count = sum(o.outcome == "rejected" for o in outcomes)
            run.import_report = [asdict(o) for o in outcomes]
            run.error_message = None
            run.finished_at = utcnow()
            self.session.commit()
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
            url_key = normalize_url(item.url)
            if url_key in seen_urls:
                outcomes.append(
                    ItemOutcome(index, title, "duplicate", "Listed twice in this result.")
                )
                continue
            seen_urls.add(url_key)
            outcomes.append(self._store_item(index, item, run))
        return outcomes

    def _store_item(self, index: int, item: ResultItem, run: ResearchRun) -> ItemOutcome:
        demo = run.is_demo
        outcome = ItemOutcome(index, item.title, "imported")
        organization = self._organization(item.organization, demo)
        opportunity, created = self._opportunity(item, organization, demo)

        for evidence in item.evidence:
            self._evidence(
                evidence.source_url,
                run,
                demo,
                title=evidence.source_title,
                source_type=evidence.source_type,
                retrieved_at=evidence.retrieved_at,
                excerpt=evidence.excerpt,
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

        if run.campaign_id is None:  # pragma: no cover - runs always have a campaign
            raise ResultFileError("The run has no campaign.")
        lead = next((c for c in contacts if c.is_decision_maker), contacts[0] if contacts else None)
        prospect = Prospect(
            campaign_id=run.campaign_id,
            kind=item.kind,
            opportunity_id=opportunity.id,
            organization_id=organization.id,
            contact_id=lead.id if lead else None,
            research_run_id=run.id,
            dedupe_key=dedupe_key,
            agent_notes=item.fit_notes,
            is_demo=demo,
        )
        self.session.add(prospect)
        self.session.flush()
        outcome.prospect_id = prospect.id
        return outcome

    # --- entities --------------------------------------------------------------------------

    def _organization(self, data: ResultOrganization, demo: bool) -> Organization:
        domain = data.domain
        normalized = normalize_name(data.name, strip_legal_suffix=True)
        organization = None
        if domain:
            organization = self.session.scalars(
                sa.select(Organization).where(Organization.domain == domain)
            ).first()
        if organization is None:
            candidates = self.session.scalars(
                sa.select(Organization).where(
                    Organization.normalized_name == normalized, Organization.is_demo == demo
                )
            ).all()
            for candidate in candidates:
                same_country = (
                    not data.country or not candidate.country or (candidate.country == data.country)
                )
                compatible_domain = not domain or not candidate.domain
                if same_country and compatible_domain:
                    organization = candidate
                    break
        if organization is None:
            organization = Organization(
                name=data.name,
                normalized_name=normalized,
                org_type=data.org_type,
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
            if domain and not organization.domain:
                organization.domain = domain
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
            source_name=SOURCE_NAME,
            fingerprint=print_key,
            posted_at=item.posted_at,
            deadline_at=item.deadline_at,
            requirements_text=item.requirements_text,
            is_demo=demo,
        )
        self.session.add(opportunity)
        self.session.flush()
        return opportunity, True

    def _contact(
        self,
        data: ResultContact,
        organization: Organization,
        run: ResearchRun,
        fallback_retrieved_at: Any,
        outcome: ItemOutcome,
    ) -> Contact:
        normalized = normalize_name(data.full_name)
        contact = self.session.scalars(
            sa.select(Contact).where(
                Contact.organization_id == organization.id, Contact.normalized_name == normalized
            )
        ).first()
        if contact is None:
            contact = Contact(
                organization_id=organization.id,
                full_name=data.full_name,
                normalized_name=normalized,
                role_title=data.role_title,
                is_decision_maker=data.is_decision_maker,
                profile_url=data.profile_url,
                is_demo=run.is_demo,
            )
            self.session.add(contact)
            self.session.flush()
        else:
            contact.role_title = contact.role_title or data.role_title
            contact.profile_url = contact.profile_url or data.profile_url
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
    ) -> ContactChannel | None:
        if data.type in EMAIL_CHANNEL_TYPES:
            value_key = normalize_email(data.value)
        elif data.type == "business_phone":
            value_key = normalize_phone(data.value)
        else:
            value_key = normalize_url(data.value)
        channel = self.session.scalars(
            sa.select(ContactChannel).where(ContactChannel.value_normalized == value_key)
        ).first()
        owner_contact_id = contact.id if contact else None
        owner_org_id = organization.id if organization else None
        if channel is not None:
            if (channel.contact_id, channel.organization_id) != (owner_contact_id, owner_org_id):
                outcome.warnings.append(
                    f"A {data.type.replace('_', ' ')} is already recorded for someone else; "
                    "it was not linked again."
                )
                return None
        else:
            channel = ContactChannel(
                contact_id=owner_contact_id,
                organization_id=owner_org_id,
                channel_type=ChannelType(data.type),
                value=data.value,
                value_normalized=value_key,
                source_url=data.source_url,
                # Found on a page, not independently verified.
                verified_at=None,
                verification_method=None,
                is_demo=run.is_demo,
            )
            self.session.add(channel)
            self.session.flush()
        self._evidence(
            data.source_url,
            run,
            run.is_demo,
            source_type="official_website",
            retrieved_at=retrieved_at,
            excerpt=data.excerpt,
            contact_channel_id=channel.id,
        )
        return channel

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
        **subject: int | None,
    ) -> None:
        """Record where a fact came from, once per subject and source URL."""
        conditions = [Evidence.source_url == source_url]
        for column, value in subject.items():
            conditions.append(getattr(Evidence, column) == value)
        if self.session.scalars(sa.select(Evidence.id).where(*conditions)).first():
            return
        self.session.add(
            Evidence(
                source_url=source_url,
                source_title=title,
                source_type=SourceType(source_type),
                retrieved_at=retrieved_at,
                excerpt=excerpt,
                content_sha256=sha256_text(excerpt) if excerpt else None,
                research_run_id=run.id,
                is_demo=demo,
                **subject,
            )
        )
        self.session.flush()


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
        if file.stat().st_size > MAX_RESULT_BYTES:
            raise ResultFileError("The result file is too large.")
        data = parse_result_text(file.read_text(encoding="utf-8", errors="replace"))
        summary = ResearchImporter(session).import_result(run, data)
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
