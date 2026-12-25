"""Contact intelligence: ProspectAI's own sources and optional providers, end to end.

Every action here is started by the user for one organization, contact channel or job
board. Nothing runs in the background. Each source must be turned on in Settings first.
"""

from __future__ import annotations

import logging
import math
import re
import threading
import uuid
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from prospectai.db.base import utcnow
from prospectai.db.enums import (
    DIRECT_KINDS,
    ChannelType,
    OrganizationType,
    ProspectKind,
    ResearchAgent,
    ResearchMode,
    ResearchRunStatus,
    SourceType,
    VerificationStatus,
)
from prospectai.db.models import ContactChannel, Organization, Prospect, ResearchRun
from prospectai.paths import AppPaths
from prospectai.services import eligibility
from prospectai.services.campaigns import default_campaign
from prospectai.services.contact_store import (
    EMAIL_TYPES,
    find_or_create_contact,
    record_channel,
    record_evidence,
)
from prospectai.services.direct_import import is_own_site
from prospectai.services.html_extract import is_advert_url
from prospectai.services.http_client import SafeHttpClient
from prospectai.services.normalize import (
    InvalidUrlError,
    domain_of,
    normalize_name,
    validate_public_url,
)
from prospectai.services.preferences import load_preferences
from prospectai.services.profile_service import ProfileService
from prospectai.services.research_import import IMPORT_LOCK, ImportSummary, ResearchImporter
from prospectai.services.robots import RobotsCache
from prospectai.services.secrets import (
    SecretStore,
    SecretStoreUnavailableError,
    provider_secret_name,
)
from prospectai.services.sources import cordis, job_boards
from prospectai.services.sources.hunter import HunterClient, Verification
from prospectai.services.sources.quota import (
    QuotaExhaustedError,
    QuotaGuard,
    SourceError,
    SourceUnavailableError,
)
from prospectai.services.sources.registries import (
    CompaniesHouse,
    OpenAlex,
    RechercheEntreprises,
    RegistryRecord,
)
from prospectai.services.sources.registry import SOURCES, SourceInfo
from prospectai.services.sources.verifalia import CREDITS_PER_CHECK, VerifaliaClient
from prospectai.services.sources.websites import WebsiteReader

logger = logging.getLogger(__name__)

SHARED_SITE = (
    "This website is a page on a site shared with others. Add the startup's own website first."
)

REGISTRY_SOURCES = ("companies_house", "recherche_entreprises", "openalex")
REGISTRY_EVIDENCE_TYPE = {
    "companies_house": SourceType.COMPANY_REGISTRY,
    "recherche_entreprises": SourceType.COMPANY_REGISTRY,
    "ror": SourceType.RESEARCH_DATABASE,
}
# Providers whose "limit reached" answer means a quota for the rest of the period, not a
# short rate limit.
QUOTA_PROVIDERS = ("hunter", "verifalia", "openalex")
# Held from the balance check to the recorded call, so two requests at the same time cannot
# both see the last free credit and spend a paid one.
PAID_CALL_LOCKS = {"hunter": threading.Lock(), "verifalia": threading.Lock()}


@dataclass
class Outcome:
    """What an action did, in words the UI can show."""

    created: int = 0
    upgraded: int = 0
    unchanged: int = 0
    skipped: list[str] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)
    suggestions: dict[str, list[str]] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _in_register(organization: Organization) -> Organization:
    """Registers list the university of a research group, not the group."""
    return organization.parent or organization


class ContactIntel:
    def __init__(
        self,
        session: Session,
        paths: AppPaths,
        secrets: SecretStore,
        http: SafeHttpClient,
        robots: RobotsCache,
    ) -> None:
        self.session = session
        self.paths = paths
        self.secrets = secrets
        self.http = http
        self.robots = robots
        self.preferences = load_preferences(paths)

    def _recheck(self, organization_id: int | None) -> None:
        """Channels changed: re-check what may be drafted for this organization."""
        if organization_id is not None:
            eligibility.recheck(
                self.session,
                ProfileService(self.session).get(),
                self.preferences.outreach,
                organization_id=organization_id,
            )

    # --- configuration ------------------------------------------------------------------

    def credential(self, source_id: str, field_name: str) -> str | None:
        try:
            return self.secrets.get(provider_secret_name(source_id, field_name))
        except SecretStoreUnavailableError as exc:
            raise SourceUnavailableError(str(exc)) from exc

    def configured(self, info: SourceInfo) -> bool:
        if not info.credentials or info.credentials_optional:
            return True
        return all(self.credential(info.id, c.name) for c in info.credentials)

    def require(self, source_id: str) -> SourceInfo:
        info = SOURCES[source_id]
        if not info.available:
            raise SourceUnavailableError(
                info.unavailable_reason or f"{info.name} is not available."
            )
        if not self.preferences.source(source_id).enabled:
            raise SourceUnavailableError(f"{info.name} is turned off. Turn it on in Settings.")
        if not self.configured(info):
            raise SourceUnavailableError(f"Add the {info.name} credentials in Settings first.")
        return info

    def guard(self, source_id: str) -> QuotaGuard:
        info = SOURCES[source_id]
        cap = self.preferences.source(source_id).max_requests_per_period
        return QuotaGuard(self.session, source_id, info.period, cap)

    def _limited(self, guard: QuotaGuard, exc: QuotaExhaustedError, resets_at: Any = None) -> None:
        if guard.provider_id in QUOTA_PROVIDERS:
            guard.mark_exhausted(resets_at)
            self.session.commit()
        raise exc

    def _profile(self) -> Any:
        profile = ProfileService(self.session).get()
        if profile is None or profile.onboarding_completed_at is None:
            raise SourceError("Finish onboarding first.")
        return profile

    # --- job boards and CORDIS: new prospects -------------------------------------------

    def _adapter_run(
        self, agent: ResearchAgent, kind: ProspectKind, payload: dict[str, Any], requested: int
    ) -> ResearchRun:
        profile = self._profile()
        campaign = default_campaign(self.session, profile, kind)
        run = ResearchRun(
            campaign_id=campaign.id,
            mode=ResearchMode.ADAPTER,
            agent=agent,
            status=ResearchRunStatus.RUNNING,
            task_uuid=uuid.uuid4().hex,
            task_payload=payload,
            requested_count=requested,
            started_at=utcnow(),
        )
        self.session.add(run)
        self.session.commit()
        return run

    def _import(
        self, run: ResearchRun, source_name: str, items: list[dict[str, Any]], kind: str, note: str
    ) -> ImportSummary:
        with IMPORT_LOCK:
            return ResearchImporter(
                self.session, source_name, self.preferences.outreach
            ).import_items(run, items, kind, notes=note)

    def import_job_board(
        self,
        source: str,
        board: str,
        *,
        organization: str | None = None,
        website: str | None = None,
        keywords: list[str] | None = None,
        limit: int = 25,
    ) -> ImportSummary:
        if source not in ("greenhouse", "lever"):
            raise SourceError("Unknown job board.")
        self.require(source)
        profile = self._profile()
        board = job_boards.check_board_name(board)
        if website:
            try:
                website = validate_public_url(website)
            except InvalidUrlError as exc:
                raise SourceError(str(exc)) from exc
        words = [k.strip() for k in (keywords or []) if k.strip()]
        countries = list(profile.target_countries or [])
        guard = self.guard(source)
        guard.ensure_available(0, None)
        try:
            if source == "greenhouse":
                jobs = job_boards.greenhouse_jobs(
                    self.http, board, keywords=words, countries=countries, limit=limit,
                    website=website,
                )  # fmt: skip
            else:
                jobs = job_boards.lever_jobs(
                    self.http, board, organization=organization, keywords=words,
                    countries=countries, limit=limit, website=website,
                )  # fmt: skip
        finally:
            guard.record_call()
        run = self._adapter_run(
            ResearchAgent.JOB_HUNTER,
            ProspectKind.JOB,
            {"adapter": source, "board": board, "keywords": words, "countries": countries},
            limit,
        )
        note = (
            f"{len(jobs.items)} of {jobs.total} open jobs on the {source.title()} board "
            f"'{board}' matched your keywords and countries."
        )
        return self._import(run, source, jobs.items, "job", note)

    def import_cordis(
        self, keywords: list[str], kind: ProspectKind, limit: int = 25
    ) -> ImportSummary:
        self.require("cordis")
        profile = self._profile()
        if kind not in (ProspectKind.CLIENT, ProspectKind.RESEARCH):
            raise SourceError("CORDIS projects are research or client leads only.")
        countries = list(profile.target_countries or [])
        items = cordis.search_projects(
            self.paths, keywords=keywords, countries=countries, kind=kind.value, limit=limit
        )
        agent = (
            ResearchAgent.RESEARCH_HUNTER
            if kind == ProspectKind.RESEARCH
            else (ResearchAgent.CLIENT_HUNTER)
        )
        run = self._adapter_run(
            agent, kind, {"adapter": "cordis", "keywords": keywords, "countries": countries}, limit
        )
        note = f"{len(items)} ongoing EU projects matched, coordinated in your target countries."
        return self._import(run, "cordis", items, kind.value, note)

    # --- registries -----------------------------------------------------------------------

    def _registry_client(self, source: str) -> Any:
        self.require(source)
        if source == "companies_house":
            return CompaniesHouse(self.http, self.credential(source, "api_key") or "")
        if source == "recherche_entreprises":
            return RechercheEntreprises(self.http)
        return OpenAlex(self.http, self.credential(source, "api_key"))

    def registry_search(
        self, organization: Organization, source: str, query: str | None = None
    ) -> tuple[list[RegistryRecord], str | None]:
        if source not in REGISTRY_SOURCES:
            raise SourceError("Unknown registry.")
        organization = _in_register(organization)
        client = self._registry_client(source)
        guard = self.guard(source)
        guard.ensure_available(1, None)
        text = (query or organization.name).strip()
        note = None
        try:
            if source == "recherche_entreprises":
                records, skipped = client.search(text)
                if skipped:
                    note = (
                        f"{skipped} result(s) hidden: these companies object to the reuse of "
                        "their data for commercial prospecting."
                    )
            elif source == "openalex":
                records = client.search(text, organization.country)
            else:
                records = client.search(text)
        except QuotaExhaustedError as exc:
            self._limited(guard, exc)
            raise
        finally:
            guard.record_call()
        return records, note

    def registry_link(self, organization: Organization, source: str, registry_id: str) -> Outcome:
        if source not in REGISTRY_SOURCES:
            raise SourceError("Unknown registry.")
        client = self._registry_client(source)
        guard = self.guard(source)
        guard.ensure_available(1, None)
        try:
            record = client.fetch(registry_id)
        except QuotaExhaustedError as exc:
            self._limited(guard, exc)
            raise
        finally:
            guard.record_call()
        if record is None:
            raise SourceError("The registry has no record with that number.")
        return self._store_registry(_in_register(organization), record)

    def _store_registry(self, organization: Organization, record: RegistryRecord) -> Outcome:
        outcome = Outcome()
        other = (
            self.session.query(Organization)
            .filter(
                Organization.registry_source == record.source,
                Organization.registry_id == record.registry_id,
                Organization.id != organization.id,
            )
            .first()
        )
        if other is not None:
            raise SourceError(f"This registry record is already linked to '{other.name}'.")
        organization.registry_source = record.source
        organization.registry_id = record.registry_id
        organization.registry_status = record.status
        organization.country = organization.country or record.country
        if record.org_type and organization.org_type in (OrganizationType.COMPANY, None):
            organization.org_type = record.org_type
        if record.website and not organization.website_url:
            organization.website_url = record.website
            domain = domain_of(record.website)
            if domain and not organization.domain and not self._domain_taken(domain):
                organization.domain = domain
        evidence_type = REGISTRY_EVIDENCE_TYPE[record.source]
        record_evidence(
            self.session,
            source_url=record.page_url,
            source_type=evidence_type,
            retrieved_at=record.retrieved_at,
            excerpt=record.summary,
            title=f"{record.name} - official register",
            organization_id=organization.id,
        )
        outcome.messages.append(record.summary)
        if record.note:
            outcome.messages.append(record.note)
        for person in record.people:
            contact, created = find_or_create_contact(
                self.session,
                organization,
                full_name=person.full_name,
                role_title=person.role,
                is_decision_maker=person.is_decision_maker,
            )
            record_evidence(
                self.session,
                source_url=record.people_url or record.page_url,
                source_type=evidence_type,
                retrieved_at=record.retrieved_at,
                excerpt=f"{person.full_name}: {person.role}, listed in the official register.",
                title=f"{record.name} - officers",
                contact_id=contact.id,
            )
            if created:
                outcome.created += 1
            else:
                outcome.unchanged += 1
        self._recheck(organization.id)
        self.session.commit()
        return outcome

    def _domain_taken(self, domain: str) -> bool:
        return (
            self.session.query(Organization.id).filter(Organization.domain == domain).first()
            is not None
        )

    def _refuse_group(self, organization: Organization) -> None:
        """Its site is the university's: a search would collect addresses of everybody there."""
        if organization.org_type == OrganizationType.RESEARCH_GROUP:
            raise SourceError("Website tools are not available for research groups.")

    def set_website(self, organization: Organization, url: str) -> None:
        self._refuse_group(organization)
        try:
            url = validate_public_url(url)
        except InvalidUrlError as exc:
            raise SourceError(str(exc)) from exc
        domain = domain_of(url)
        if domain and domain != organization.domain:
            if self._domain_taken(domain):
                raise SourceError(f"Another organization already uses {domain}.")
            organization.domain = domain
        organization.website_url = url
        self.session.commit()

    # --- official websites ----------------------------------------------------------------

    def _has_prospect(self, organization: Organization, kinds: Iterable[ProspectKind]) -> bool:
        found = self.session.query(Prospect.id).filter(
            Prospect.organization_id == organization.id, Prospect.kind.in_(kinds)
        )
        return found.first() is not None

    def _refuse_shared_site(self, organization: Organization) -> None:
        """A search of the whole host would store the addresses of others for this startup."""
        website = organization.website_url
        if (
            website
            and self._has_prospect(organization, [ProspectKind.STARTUP])
            and not is_own_site(organization.name, website)
        ):
            raise SourceError(SHARED_SITE)

    def scan_website(self, organization: Organization) -> Outcome:
        self._refuse_group(organization)
        self.require("websites")
        domain = organization.domain or (
            domain_of(organization.website_url) if organization.website_url else None
        )
        if not domain:
            raise SourceError("Add the organization's website first.")
        self._refuse_shared_site(organization)
        start = organization.website_url or f"https://{domain}/"
        guard = self.guard("websites")
        guard.ensure_available(1, None)
        reader = WebsiteReader(self.http, self.robots)
        try:
            findings = reader.scan(start, domain)
        finally:
            guard.record_call()
        outcome = Outcome()
        for visit in findings.visits:
            if visit.outcome != "read":
                outcome.skipped.append(f"{visit.url}: {visit.note or visit.outcome}")
        for email, read in findings.emails:
            kind = (
                ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL
                if email.role
                else ChannelType.PUBLISHED_PROFESSIONAL_EMAIL
            )
            self._count(outcome, self._org_channel(organization, kind, email.value, read,
                                                   email.excerpt))  # fmt: skip
        for phone, read in findings.phones:
            self._count(outcome, self._org_channel(organization, ChannelType.BUSINESS_PHONE,
                                                   phone.value, read, phone.excerpt))  # fmt: skip
        # Nobody else can use a form (services/direct.py uses_channel), so it is stored in case
        # a startup or professor prospect follows, but not reported as something new.
        uses_forms = self._has_prospect(organization, DIRECT_KINDS)
        # Neither can a startup use the page of one advertised job.
        others = [kind for kind in ProspectKind if kind != ProspectKind.STARTUP]
        only_startups = self._has_prospect(
            organization, [ProspectKind.STARTUP]
        ) and not self._has_prospect(organization, others)
        # A page that is both stays an application page (services/contact_store.py).
        for kind, pages in (
            (ChannelType.APPLICATION_URL, findings.career_pages),
            (ChannelType.CONTACT_FORM, findings.contact_forms),
        ):
            for read in pages[:3]:
                excerpt = (read.page.title or read.page.text[:200]) or None
                status = self._org_channel(organization, kind, read.page.url, read, excerpt)
                if kind == ChannelType.CONTACT_FORM:
                    is_used = uses_forms
                else:
                    is_used = not (only_startups and is_advert_url(read.page.url))
                if is_used:
                    self._count(outcome, status)
        outcome.suggestions = {k: sorted(v) for k, v in findings.job_boards.items()}
        if not findings.visits or all(v.outcome != "read" for v in findings.visits):
            outcome.messages.append("No page could be read.")
        self._recheck(organization.id)
        self.session.commit()
        return outcome

    def _org_channel(
        self, organization: Organization, kind: ChannelType, value: str, read: Any, excerpt: Any
    ) -> str:
        result = record_channel(
            self.session,
            channel_type=kind,
            value=value,
            source_url=read.page.url,
            excerpt=excerpt,
            retrieved_at=read.retrieved_at,
            source_type=SourceType.OFFICIAL_WEBSITE,
            organization=organization,
            title=read.page.title or None,
            content_sha256=read.sha256,
        )
        return result.status

    @staticmethod
    def _count(outcome: Outcome, status: str) -> None:
        if status == "created":
            outcome.created += 1
        elif status == "upgraded":
            outcome.upgraded += 1
        elif status == "unchanged":
            outcome.unchanged += 1
        else:
            outcome.skipped.append("An address is already recorded for someone else.")

    # --- Hunter domain search -------------------------------------------------------------

    def hunter_search(self, organization: Organization) -> Outcome:
        self._refuse_group(organization)
        self.require("hunter")
        if not organization.domain:
            raise SourceError("Add the organization's website first.")
        self._refuse_shared_site(organization)
        client = HunterClient(self.http, self.credential("hunter", "api_key") or "")
        guard = self.guard("hunter")
        with PAID_CALL_LOCKS["hunter"]:  # balance check and call as one step
            balance = client.balance("searches")
            guard.ensure_available(1, balance)
            limit = min(10, math.floor(balance.remaining or 0))
            try:
                emails = client.domain_search(organization.domain, limit)
            except QuotaExhaustedError as exc:
                self._limited(guard, exc, balance.resets_at)
                raise
            finally:
                guard.record_call()
        outcome = Outcome(messages=[f"Hunter: {balance.detail} before this search."])
        confirm = self.preferences.source("websites").enabled
        reader = WebsiteReader(self.http, self.robots)
        for email in emails:
            contact = None
            if email.first_name and email.last_name and not email.generic:
                contact, _ = find_or_create_contact(
                    self.session,
                    organization,
                    full_name=f"{email.first_name} {email.last_name}",
                    role_title=email.position,
                    is_decision_maker=email.executive,
                )
            confirmed = reader.confirm_email(email.sources[0].uri, email.value) if confirm else None
            if confirmed:
                read, excerpt = confirmed
                kind = (
                    ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL
                    if email.generic
                    else ChannelType.PUBLISHED_PROFESSIONAL_EMAIL
                )
                result = record_channel(
                    self.session,
                    channel_type=kind,
                    value=email.value,
                    source_url=read.page.url,
                    excerpt=excerpt,
                    retrieved_at=read.retrieved_at,
                    source_type=SourceType.OFFICIAL_WEBSITE,
                    organization=None if contact else organization,
                    contact=contact,
                    title=read.page.title or None,
                    content_sha256=read.sha256,
                )
            else:
                source = email.sources[0]
                seen = f" (last seen {source.last_seen_on})" if source.last_seen_on else ""
                result = record_channel(
                    self.session,
                    channel_type=ChannelType.UNVERIFIED_EMAIL,
                    value=email.value,
                    source_url=source.uri,
                    excerpt=f"Hunter reports this address on this page{seen}. "
                    "ProspectAI has not seen it there itself.",
                    retrieved_at=utcnow(),
                    source_type=SourceType.CONTACT_PROVIDER,
                    organization=None if contact else organization,
                    contact=contact,
                    title="Reported by Hunter",
                )
            if contact is not None and result.channel is not None:
                record_evidence(
                    self.session,
                    source_url=result.channel.source_url,
                    source_type=SourceType.CONTACT_PROVIDER,
                    retrieved_at=utcnow(),
                    excerpt=f"Name and role reported by Hunter with {email.value}.",
                    contact_id=contact.id,
                )
            self._count(outcome, result.status)
        if not emails:
            outcome.messages.append("Hunter found no published addresses for this domain.")
        self._recheck(organization.id)
        self.session.commit()
        return outcome

    # --- verification ---------------------------------------------------------------------

    def verify_channel(self, channel: ContactChannel, provider: str) -> Verification:
        if channel.channel_type not in EMAIL_TYPES:
            raise SourceError("Only email addresses can be verified.")
        if channel.is_demo:
            raise SourceError("Demo addresses are fictional and are never sent to a provider.")
        if provider not in PAID_CALL_LOCKS:
            raise SourceError("Unknown verification provider.")
        self.require(provider)
        with PAID_CALL_LOCKS[provider]:  # two checks at once must not both pass the balance
            verification = self._check_address(channel.value, provider)
        channel.verification_status = verification.status
        channel.verified_at = utcnow()
        channel.verification_method = verification.method
        channel.verification_detail = verification.detail
        if (
            verification.status == VerificationStatus.DELIVERABLE
            and channel.channel_type == ChannelType.UNVERIFIED_EMAIL
        ):
            channel.channel_type = ChannelType.VERIFIED_EMAIL
        owner = channel.organization or (channel.contact.organization if channel.contact else None)
        # From the university, because its other prospects may use the address of a group too.
        self._recheck(_in_register(owner).id if owner else None)
        self.session.commit()
        return verification

    def _check_address(self, address: str, provider: str) -> Verification:
        guard = self.guard(provider)
        if provider == "hunter":
            hunter = HunterClient(self.http, self.credential("hunter", "api_key") or "")
            balance = hunter.balance("verifications")
            guard.ensure_available(0.5, balance)
            check = hunter.verify
        else:
            verifalia = VerifaliaClient(
                self.http,
                self.credential("verifalia", "username") or "",
                self.credential("verifalia", "password") or "",
            )
            balance = verifalia.balance()
            guard.ensure_available(CREDITS_PER_CHECK, balance)
            check = verifalia.verify
        try:
            return check(address)
        except QuotaExhaustedError as exc:
            self._limited(guard, exc, balance.resets_at)
            raise
        finally:
            guard.record_call()


_BRACKETS = re.compile(r"\([^)]*\)")
# Small linking words that registers and other sources often add or drop.
_NAME_FILLER = frozenset(
    {"and", "of", "the", "et", "en", "de", "du", "des", "la", "le", "les", "und", "der",
     "die", "das", "van", "von", "voor", "y", "e", "di", "del", "della"}
)  # fmt: skip


def _name_key(name: str) -> str:
    words = normalize_name(_BRACKETS.sub(" ", name), strip_legal_suffix=True).split()
    return " ".join(w for w in words if w not in _NAME_FILLER)


def name_matches(organization: Organization, record: RegistryRecord) -> bool:
    """True when a register uses the organization's name.

    Legal suffixes, an acronym in brackets and small linking words are ignored. This only
    decides whether the user sees a "different name" warning; the user always picks.
    """
    ours = _name_key(_in_register(organization).name)
    return bool(ours) and ours == _name_key(record.name)
