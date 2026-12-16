"""Public sources, optional providers and the contact-intelligence actions that use them."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Request, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from prospectai.api.deps import PathsDep, SecretStoreDep, SessionDep
from prospectai.api.research import _run_out
from prospectai.db.enums import ProspectKind, QuotaPeriod, VerificationStatus
from prospectai.db.models import ContactChannel, Organization, ResearchRun
from prospectai.schemas.profile import ShortTextList
from prospectai.schemas.research_api import ImportOut
from prospectai.services import contact_intel as intel
from prospectai.services.preferences import SourceSetting, load_preferences, save_preferences
from prospectai.services.research_import import ImportSummary
from prospectai.services.secrets import SecretStoreUnavailableError, provider_secret_name
from prospectai.services.sources import cordis
from prospectai.services.sources.quota import (
    QuotaExhaustedError,
    SourceError,
    SourceUnavailableError,
)
from prospectai.services.sources.registry import SOURCES

router = APIRouter(tags=["sources"])

SourceId = Annotated[str, Path(pattern=r"^[a-z_]{2,40}$")]
Secret = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]
BoardName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=80)]
OptionalName = Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] | None
RegistryId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=4, max_length=40)]


def get_intel(
    request: Request, session: SessionDep, paths: PathsDep, store: SecretStoreDep
) -> intel.ContactIntel:
    return intel.ContactIntel(
        session, paths, store, request.app.state.http_client, request.app.state.robots_cache
    )


IntelDep = Annotated[intel.ContactIntel, Depends(get_intel)]


def _http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, SourceUnavailableError):
        return HTTPException(status.HTTP_409_CONFLICT, str(exc))
    if isinstance(exc, QuotaExhaustedError):
        return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, str(exc))
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc))


def _source(source_id: str) -> None:
    if source_id not in SOURCES:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown source.")


# --- settings ---------------------------------------------------------------------------


class CredentialOut(BaseModel):
    name: str
    label: str
    is_set: bool


class UsageOut(BaseModel):
    period: QuotaPeriod
    period_start: date
    request_count: int
    blocked_reason: str | None


class SourceOut(BaseModel):
    id: str
    name: str
    kind: Literal["public_source", "provider"]
    purpose: str
    sends: str
    docs_url: str
    limits: str
    available: bool
    unavailable_reason: str | None
    credentials: list[CredentialOut]
    credentials_optional: bool
    enabled: bool
    max_requests_per_period: int | None
    usage: UsageOut
    keychain_error: str | None


class SourceSettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool
    max_requests_per_period: int | None = Field(None, ge=0, le=100_000)


class CredentialsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    values: dict[str, Secret]


class BalanceOut(BaseModel):
    detail: str
    remaining: float | None
    resets_at: datetime | None
    plan: str | None


@router.get("/api/sources", response_model=list[SourceOut])
def list_sources(service: IntelDep) -> list[SourceOut]:
    result = []
    for info in SOURCES.values():
        keychain_error = None
        credentials = []
        for field in info.credentials:
            try:
                is_set = bool(service.credential(info.id, field.name))
            except SourceUnavailableError as exc:
                is_set, keychain_error = False, str(exc)
            credentials.append(CredentialOut(name=field.name, label=field.label, is_set=is_set))
        setting = service.preferences.source(info.id)
        guard = service.guard(info.id)
        usage = guard.usage()
        result.append(
            SourceOut(
                id=info.id,
                name=info.name,
                kind=info.kind,
                purpose=info.purpose,
                sends=info.sends,
                docs_url=info.docs_url,
                limits=info.limits,
                available=info.available,
                unavailable_reason=info.unavailable_reason,
                credentials=credentials,
                credentials_optional=info.credentials_optional,
                enabled=setting.enabled and info.available,
                max_requests_per_period=setting.max_requests_per_period,
                usage=UsageOut(
                    period=info.period,
                    period_start=usage.period_start,
                    request_count=usage.request_count,
                    blocked_reason=guard.blocked_reason(),
                ),
                keychain_error=keychain_error,
            )
        )
    service.session.rollback()  # listing never creates usage rows
    return result


@router.put("/api/sources/{source_id}/settings", status_code=status.HTTP_204_NO_CONTENT)
def update_source(source_id: SourceId, body: SourceSettingsIn, paths: PathsDep) -> None:
    _source(source_id)
    if body.enabled and not SOURCES[source_id].available:
        raise HTTPException(status.HTTP_409_CONFLICT, SOURCES[source_id].unavailable_reason)
    preferences = load_preferences(paths)
    preferences.sources[source_id] = SourceSetting(**body.model_dump())
    save_preferences(paths, preferences)


@router.put("/api/sources/{source_id}/credentials", status_code=status.HTTP_204_NO_CONTENT)
def set_credentials(source_id: SourceId, body: CredentialsIn, store: SecretStoreDep) -> None:
    _source(source_id)
    try:
        names = {field: provider_secret_name(source_id, field) for field in body.values}
    except KeyError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown field.") from exc
    try:
        for field, name in names.items():
            store.set(name, body.values[field])
    except SecretStoreUnavailableError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc


@router.delete("/api/sources/{source_id}/credentials", status_code=status.HTTP_204_NO_CONTENT)
def delete_credentials(source_id: SourceId, store: SecretStoreDep) -> None:
    _source(source_id)
    try:
        for field in SOURCES[source_id].credentials:
            store.delete(provider_secret_name(source_id, field.name))
    except SecretStoreUnavailableError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc


@router.get("/api/sources/{source_id}/balance", response_model=BalanceOut)
def source_balance(source_id: SourceId, service: IntelDep) -> BalanceOut:
    """Ask a provider how much of its free allowance is left. This call is free."""
    _source(source_id)
    try:
        service.require(source_id)
        if source_id == "hunter":
            balance = intel.HunterClient(
                service.http, service.credential("hunter", "api_key") or ""
            ).balance("searches")
        elif source_id == "verifalia":
            balance = intel.VerifaliaClient(
                service.http,
                service.credential("verifalia", "username") or "",
                service.credential("verifalia", "password") or "",
            ).balance()
        else:
            raise SourceError("This source has no balance to check.")
    except SourceError as exc:
        raise _http_error(exc) from exc
    return BalanceOut(**balance.__dict__)


# --- new prospects from job boards and CORDIS -------------------------------------------


class JobBoardIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Literal["greenhouse", "lever"]
    board: BoardName
    organization: OptionalName = None
    website: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2048)] | None = None
    keywords: ShortTextList = []
    limit: int = Field(25, ge=1, le=100)


def _import_out(service: intel.ContactIntel, summary: ImportSummary) -> ImportOut:
    run = service.session.get(ResearchRun, summary.run_id)
    assert run is not None  # noqa: S101 - just created
    return ImportOut(run=_run_out(run, with_report=True), notes=summary.notes)


@router.post("/api/sources/job-board", response_model=ImportOut)
def import_job_board(body: JobBoardIn, service: IntelDep) -> ImportOut:
    try:
        summary = service.import_job_board(
            body.source,
            body.board,
            organization=body.organization or None,
            website=body.website or None,
            keywords=body.keywords,
            limit=body.limit,
        )
    except SourceError as exc:
        raise _http_error(exc) from exc
    return _import_out(service, summary)


class CordisOut(BaseModel):
    imports_folder: str
    files: list[str]
    indexed_file: str | None
    indexed_at: str | None
    projects: int
    organizations: int


def _cordis_out(paths: PathsDep) -> CordisOut:
    state = cordis.status(paths)
    return CordisOut(
        imports_folder=str(paths.imports_dir),
        files=[f.name for f in cordis.dataset_files(paths)],
        indexed_file=state.file,
        indexed_at=state.indexed_at,
        projects=state.projects,
        organizations=state.organizations,
    )


@router.get("/api/sources/cordis", response_model=CordisOut)
def cordis_status(paths: PathsDep) -> CordisOut:
    return _cordis_out(paths)


@router.post("/api/sources/cordis/index", response_model=CordisOut)
def cordis_index(paths: PathsDep, service: IntelDep) -> CordisOut:
    try:
        service.require("cordis")
        cordis.build_index(paths)
    except SourceError as exc:
        raise _http_error(exc) from exc
    return _cordis_out(paths)


class CordisSearchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    keywords: Annotated[ShortTextList, Field(min_length=1, max_length=5)]
    kind: Literal["research", "client"] = "research"
    limit: int = Field(25, ge=1, le=100)


@router.post("/api/sources/cordis/search", response_model=ImportOut)
def cordis_search(body: CordisSearchIn, service: IntelDep) -> ImportOut:
    try:
        summary = service.import_cordis(body.keywords, ProspectKind(body.kind), body.limit)
    except SourceError as exc:
        raise _http_error(exc) from exc
    return _import_out(service, summary)


# --- organizations ----------------------------------------------------------------------


class OutcomeOut(BaseModel):
    created: int
    upgraded: int
    unchanged: int
    skipped: list[str]
    messages: list[str]
    suggestions: dict[str, list[str]]


class WebsiteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=4, max_length=2048)]


class RegistrySearchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Literal["companies_house", "recherche_entreprises", "openalex"]
    query: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] | None = None


class RegistryCandidate(BaseModel):
    source: str
    registry_id: str
    name: str
    country: str
    status: str | None
    summary: str
    page_url: str
    name_matches: bool


class RegistrySearchOut(BaseModel):
    candidates: list[RegistryCandidate]
    note: str | None


class RegistryLinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Literal["companies_house", "recherche_entreprises", "openalex"]
    registry_id: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=4, max_length=40)
    ]


def _organization(service: intel.ContactIntel, organization_id: int) -> Organization:
    organization = service.session.get(Organization, organization_id)
    if organization is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organization not found.")
    if organization.is_demo:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Demo organizations are fictional and are never looked up."
        )
    return organization


@router.put("/api/organizations/{organization_id}/website", status_code=status.HTTP_204_NO_CONTENT)
def set_website(organization_id: int, body: WebsiteIn, service: IntelDep) -> None:
    try:
        service.set_website(_organization(service, organization_id), body.url)
    except SourceError as exc:
        raise _http_error(exc) from exc


@router.post("/api/organizations/{organization_id}/scan-website", response_model=OutcomeOut)
def scan_website(organization_id: int, service: IntelDep) -> OutcomeOut:
    try:
        outcome = service.scan_website(_organization(service, organization_id))
    except SourceError as exc:
        raise _http_error(exc) from exc
    return OutcomeOut(**outcome.as_dict())


@router.post(
    "/api/organizations/{organization_id}/registry/search", response_model=RegistrySearchOut
)
def registry_search(
    organization_id: int, body: RegistrySearchIn, service: IntelDep
) -> RegistrySearchOut:
    organization = _organization(service, organization_id)
    try:
        records, note = service.registry_search(organization, body.source, body.query)
    except SourceError as exc:
        raise _http_error(exc) from exc
    return RegistrySearchOut(
        candidates=[
            RegistryCandidate(
                source=body.source,
                registry_id=r.registry_id,
                name=r.name,
                country=r.country,
                status=r.status,
                summary=r.summary,
                page_url=r.page_url,
                name_matches=intel.name_matches(organization, r),
            )
            for r in records
        ],
        note=note,
    )


@router.post("/api/organizations/{organization_id}/registry/link", response_model=OutcomeOut)
def registry_link(organization_id: int, body: RegistryLinkIn, service: IntelDep) -> OutcomeOut:
    try:
        outcome = service.registry_link(
            _organization(service, organization_id), body.source, body.registry_id
        )
    except SourceError as exc:
        raise _http_error(exc) from exc
    return OutcomeOut(**outcome.as_dict())


@router.post("/api/organizations/{organization_id}/hunter", response_model=OutcomeOut)
def hunter_search(organization_id: int, service: IntelDep) -> OutcomeOut:
    try:
        outcome = service.hunter_search(_organization(service, organization_id))
    except SourceError as exc:
        raise _http_error(exc) from exc
    return OutcomeOut(**outcome.as_dict())


# --- channels ---------------------------------------------------------------------------


class VerifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["hunter", "verifalia"]


class VerifyOut(BaseModel):
    status: VerificationStatus
    method: str
    detail: str


@router.post("/api/channels/{channel_id}/verify", response_model=VerifyOut)
def verify_channel(channel_id: int, body: VerifyIn, service: IntelDep) -> VerifyOut:
    channel = service.session.get(ContactChannel, channel_id)
    if channel is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Contact channel not found.")
    try:
        verification = service.verify_channel(channel, body.provider)
    except SourceError as exc:
        raise _http_error(exc) from exc
    return VerifyOut(**verification.__dict__)
