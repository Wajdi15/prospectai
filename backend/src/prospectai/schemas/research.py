"""Versioned research task and result formats.

Task files are written by ProspectAI. Result files are written by Claude (Cowork, Claude
Code or a manual chat) and are untrusted input: every field is validated here, and each
result item is validated on its own so that one bad item does not block the rest.

Format identifiers are part of the file and change when the format changes.
"""

from __future__ import annotations

import datetime as dt
import re
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    StringConstraints,
    model_serializer,
    model_validator,
)

from prospectai.countries import COUNTRIES
from prospectai.db.enums import (
    DIRECT_KINDS,
    ApplicationPolicy,
    ProspectKind,
    RemotePolicy,
    ResearchAgent,
    SignalType,
    WantedPosition,
)
from prospectai.services.normalize import (
    InvalidUrlError,
    clean_text,
    domain_of,
    is_free_mail_domain,
    is_valid_email,
    normalize_name,
    phone_digits,
    validate_public_url,
)

TASK_FORMAT = "prospectai.research_task.v1"
RESULT_FORMAT = "prospectai.research_result.v1"
TASK_ID_PATTERN = r"^[0-9a-f]{32}$"
MAX_RESULT_ITEMS = 100
MAX_RESULT_BYTES = 2 * 1024 * 1024

# Agents that return new prospects. The Prospect Reviewer and Email Writer have
# instructions too, but they work on existing prospects (Phases 4 and 5).
AGENT_KIND: dict[ResearchAgent, ProspectKind] = {
    ResearchAgent.JOB_HUNTER: ProspectKind.JOB,
    ResearchAgent.CLIENT_HUNTER: ProspectKind.CLIENT,
    ResearchAgent.RESEARCH_HUNTER: ProspectKind.RESEARCH,
    ResearchAgent.COMPANY_RESEARCHER: ProspectKind.CLIENT,
    ResearchAgent.STARTUP_HUNTER: ProspectKind.STARTUP,
    ResearchAgent.PROFESSOR_HUNTER: ProspectKind.PROFESSOR,
}

_COUNTRY_BY_NAME = {name.casefold(): code for code, name in COUNTRIES.items()}


# --- field types -------------------------------------------------------------------------


def _clean(value: Any) -> Any:
    return clean_text(value) if isinstance(value, str) else value


def _truncate(limit: int):
    def apply(value: Any) -> Any:
        if isinstance(value, str):
            value = clean_text(value)
            if len(value) > limit:
                value = value[: limit - 1].rstrip() + "…"
        return value

    return apply


def _public_url(value: str) -> str:
    try:
        return validate_public_url(value)
    except InvalidUrlError as exc:
        raise ValueError(str(exc)) from exc


def _country(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    text = value.strip()
    if not text:
        return None
    code = text.upper() if len(text) == 2 else _COUNTRY_BY_NAME.get(text.casefold())
    if code not in COUNTRIES:
        raise ValueError("Use an ISO 3166-1 alpha-2 country code, for example DE.")
    return code


def _date_as_time(value: Any) -> Any:
    """Accept a date where a time is expected. It means the start of the day."""
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        value = date.fromisoformat(value.strip())
    if isinstance(value, date) and not isinstance(value, datetime):
        return datetime(value.year, value.month, value.day, tzinfo=UTC)
    return value


def _in_utc(value: datetime) -> datetime:
    """The database refuses a time without a zone, and that would undo the whole import."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    try:
        return value.astimezone(UTC)
    except OverflowError as exc:
        raise ValueError("This time is outside the calendar.") from exc


def _not_in_future(value: datetime) -> datetime:
    if value > datetime.now(UTC) + timedelta(days=1):
        raise ValueError("Retrieval date is in the future.")
    return value


def _day(value: Any) -> Any:
    """Accept a time where a day is expected, and read less than a day as no date.

    The day is the one that is written there: a page says when something happened in its own
    zone. Anything else is left for the normal check to refuse.
    """
    if not isinstance(value, str):
        return value
    text = value.strip()
    if not text or re.fullmatch(r"\d{4}(-\d{2})?", text):
        return None
    try:
        return datetime.fromisoformat(text).date()
    except ValueError:
        return value


def _source_type(value: Any) -> Any:
    return value if value in EVIDENCE_SOURCE_TYPES else "web_search"


Name = Annotated[str, BeforeValidator(_clean), StringConstraints(min_length=1, max_length=300)]
ShortName = Annotated[str, BeforeValidator(_clean), StringConstraints(min_length=1, max_length=200)]
PublicUrl = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=2048), AfterValidator(_public_url)
]
Country = Annotated[str | None, BeforeValidator(_country)]
# Always in UTC, whatever zone the result gives. Without one it is read as UTC.
When = Annotated[datetime, BeforeValidator(_date_as_time), AfterValidator(_in_utc)]
RetrievedAt = Annotated[When, AfterValidator(_not_in_future)]
Year = Annotated[int, Field(ge=1900, le=2100)]


EVIDENCE_SOURCE_TYPES = (
    "official_website",
    "job_board_api",
    "company_registry",
    "research_database",
    "public_dataset",
    "web_search",
)
EvidenceSourceType = Literal[
    "official_website",
    "job_board_api",
    "company_registry",
    "research_database",
    "public_dataset",
    "web_search",
]

# `verified_email` is not accepted from research results: only a mailbox check that
# ProspectAI runs itself (services/contact_intel.py) may set it.
ResultChannelType = Literal[
    "published_professional_email",
    "published_organizational_email",
    "unverified_email",
    "application_url",
    "business_phone",
    "contact_form",
]
# `research_group` is not offered: a group needs a parent university and no domain.
ResultOrganizationType = Literal[
    "company",
    "university",
    "research_institute",
    "public_body",
    "nonprofit",
    "other",
]
EMAIL_CHANNEL_TYPES = frozenset(
    {"published_professional_email", "published_organizational_email", "unverified_email"}
)


class _ResultModel(BaseModel):
    # Unknown keys are ignored rather than rejected: they are never stored.
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


# --- result format ------------------------------------------------------------------------


class ResultEvidence(_ResultModel):
    source_url: PublicUrl
    source_title: Annotated[str, BeforeValidator(_truncate(300))] | None = None
    source_type: Annotated[EvidenceSourceType, BeforeValidator(_source_type)] = "web_search"
    retrieved_at: RetrievedAt
    excerpt: Annotated[str, BeforeValidator(_truncate(1000))] | None = None


class ResultChannel(_ResultModel):
    """A published way to reach an organization or a person, with where it was found."""

    type: ResultChannelType
    value: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=2048)]
    source_url: PublicUrl
    excerpt: Annotated[str, BeforeValidator(_truncate(1000))] | None = None

    @model_validator(mode="after")
    def check_value(self) -> ResultChannel:
        excerpt = (self.excerpt or "").casefold()
        if self.type in EMAIL_CHANNEL_TYPES:
            if not is_valid_email(self.value):
                raise ValueError("Not a valid email address.")
            if is_free_mail_domain(self.value.rsplit("@", 1)[1]):
                raise ValueError("Personal mailbox providers are not collected.")
            if self.value.casefold() not in excerpt:
                raise ValueError("An email needs an excerpt from the source page that contains it.")
        elif self.type in ("application_url", "contact_form"):
            self.value = _public_url(self.value)
        elif self.type == "business_phone":
            digits = phone_digits(self.value)
            if not 7 <= len(digits) <= 15:
                raise ValueError("Not a valid phone number.")
            if digits[-7:] not in phone_digits(excerpt):
                raise ValueError(
                    "A phone number needs an excerpt from the source page that contains it."
                )
        return self


class ResultContact(_ResultModel):
    """A person listed publicly in a professional capacity."""

    full_name: ShortName
    role_title: Annotated[str, BeforeValidator(_truncate(200))] | None = None
    is_decision_maker: bool = False
    profile_url: PublicUrl | None = None
    source_url: PublicUrl
    excerpt: Annotated[str, BeforeValidator(_truncate(1000))]
    retrieved_at: RetrievedAt | None = None
    channels: Annotated[list[ResultChannel], Field(max_length=10)] = []

    @model_validator(mode="after")
    def check_contact(self) -> ResultContact:
        surname = normalize_name(self.full_name).split()[-1:]
        if not surname or surname[0] not in normalize_name(self.excerpt).split():
            raise ValueError("The excerpt must show the person's name as published.")
        if any(channel.type == "business_phone" for channel in self.channels):
            raise ValueError(
                "Phone numbers of individual people are not collected. "
                "Add a business phone to the organization instead."
            )
        return self


class ResultOrganization(_ResultModel):
    name: Name
    website: PublicUrl | None = None
    country: Country = None
    org_type: ResultOrganizationType = "company"
    description: Annotated[str, BeforeValidator(_truncate(1000))] | None = None

    @property
    def domain(self) -> str | None:
        return domain_of(self.website) if self.website else None


# The signals of a startup, and those of a professor.
GROWTH_SIGNS = (SignalType.FUNDING, SignalType.LAUNCH, SignalType.GROWING_TEAM)
RESEARCH_WORK = (SignalType.PUBLICATION, SignalType.PROJECT)


class ResultSignal(_ResultModel):
    """The published growth sign of a startup, or the publication or project of a professor."""

    type: SignalType
    title: Name
    url: PublicUrl
    # Both are optional here, so that the import can say what is missing in plain words.
    date: Annotated[dt.date | None, BeforeValidator(_day)] = None
    year: Year | None = None


class ResultGroup(_ResultModel):
    """The research group of a professor, as the university names it."""

    name: Name
    url: PublicUrl


# The fields of an item that only exist where no job is advertised.
DIRECT_ITEM_FIELDS = (
    "signal",
    "group",
    "application_policy",
    "application_policy_quote",
    "application_policy_url",
)


class ResultItem(_ResultModel):
    """One opportunity: a job posting, a client need, a research position, or a startup or
    professor to write to although no job is advertised."""

    kind: ProspectKind
    title: Name
    url: PublicUrl
    organization: ResultOrganization
    location_text: Annotated[str, BeforeValidator(_truncate(300))] | None = None
    country: Country = None
    remote_policy: RemotePolicy = RemotePolicy.UNKNOWN
    posted_at: When | None = None
    deadline_at: When | None = None
    summary: Annotated[str, BeforeValidator(_truncate(2000))] | None = None
    # Stated requirements such as work permits, languages or residence. Quoted, not judged:
    # ProspectAI compares them with the user's own answers locally.
    requirements_text: Annotated[str, BeforeValidator(_truncate(1000))] | None = None
    fit_notes: Annotated[str, BeforeValidator(_truncate(1000))] | None = None
    evidence: Annotated[list[ResultEvidence], Field(min_length=1, max_length=10)]
    contacts: Annotated[list[ResultContact], Field(max_length=10)] = []
    channels: Annotated[list[ResultChannel], Field(max_length=10)] = []
    # Only for startups and professors.
    signal: ResultSignal | None = None
    group: ResultGroup | None = None
    # What they publish about applications without an advertised job, with the sentence.
    application_policy: ApplicationPolicy | None = None
    application_policy_quote: Annotated[str, BeforeValidator(_truncate(1000))] | None = None
    application_policy_url: PublicUrl | None = None

    @model_validator(mode="before")
    @classmethod
    def _ignore_direct_fields_elsewhere(cls, data: Any) -> Any:
        """In any other item these names are unknown keys, which are ignored whatever they hold."""
        if not isinstance(data, dict):
            return data
        kind = data.get("kind")
        if isinstance(kind, str) and kind in DIRECT_KINDS:
            return data
        return {key: value for key, value in data.items() if key not in DIRECT_ITEM_FIELDS}

    @model_validator(mode="after")
    def _contact_forms_only_for_direct_kinds(self) -> ResultItem:
        channels = [*self.channels, *(c for person in self.contacts for c in person.channels)]
        if self.kind not in DIRECT_KINDS and any(c.type == "contact_form" for c in channels):
            raise ValueError("Contact forms are only collected for startups and professors.")
        return self


class ResultEnvelope(_ResultModel):
    """The outer result file. Items are validated one by one afterwards."""

    format: Literal["prospectai.research_result.v1"]
    task_id: Annotated[str, StringConstraints(pattern=TASK_ID_PATTERN)]
    items: Annotated[list[Any], Field(max_length=MAX_RESULT_ITEMS)]
    notes: Annotated[str, BeforeValidator(_truncate(2000))] | None = None


class ResearchResultDocument(ResultEnvelope):
    """Full result format, used only to publish a JSON Schema for Claude."""

    items: Annotated[list[ResultItem], Field(max_length=MAX_RESULT_ITEMS)]


# --- task format ----------------------------------------------------------------------------


class TaskProfile(BaseModel):
    """The minimum professional context a research task needs.

    Never included: name, contact details, current country, work authorization,
    CV text or free-text summary.
    """

    headline: str | None = None
    skills: list[str] = []
    target_roles: list[str] = []
    target_industries: list[str] = []
    services_offered: list[str] = []
    qualifications: list[str] = []


DIRECT_SEARCH_FIELDS = ("position", "position_id", "fields", "exclude_organizations")


class TaskSearch(BaseModel):
    kind: ProspectKind
    countries: list[str] = []
    keywords: list[str] = []
    organizations: list[str] = []
    # Already known opportunity URLs, so Claude can skip them.
    exclude_urls: list[str] = []
    # The rest is only for agents that look for people to write to without an advertised job.
    # The position in words for Claude, and its id: the import reads the id back from the stored
    # task, so the words may change without making older runs unreadable.
    position: str | None = None
    position_id: WantedPosition | None = None
    # The research fields the user chose, for professors.
    fields: list[str] = []
    # Names of organizations that are already known, so that Claude can skip them.
    exclude_organizations: list[str] = []

    @model_serializer(mode="wrap")
    def _without_unused_fields(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """Written out, a task for any other agent looks the same as before these fields."""
        data = handler(self)
        if self.kind not in DIRECT_KINDS:
            for name in DIRECT_SEARCH_FIELDS:
                data.pop(name, None)
        return data


class TaskOutput(BaseModel):
    result_file: str
    result_format: str = RESULT_FORMAT
    schema_file: str = "schemas/research_result.v1.schema.json"


class ResearchTask(BaseModel):
    format: Literal["prospectai.research_task.v1"] = TASK_FORMAT
    task_id: Annotated[str, StringConstraints(pattern=TASK_ID_PATTERN)]
    created_at: datetime
    agent: ResearchAgent
    requested_count: Annotated[int, Field(ge=1, le=MAX_RESULT_ITEMS)]
    demo: bool = False
    profile: TaskProfile
    search: TaskSearch
    rules: list[str]
    output: TaskOutput
