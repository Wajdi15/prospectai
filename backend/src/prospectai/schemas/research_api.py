"""Request and response models for the research and prospect API."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from prospectai.db.enums import (
    ActivityKind,
    ApplicationPolicy,
    ChannelType,
    EligibilityStatus,
    OrganizationType,
    ProspectKind,
    ProspectStatus,
    RemotePolicy,
    ResearchAgent,
    ResearchRunStatus,
    SourceType,
    VerificationStatus,
    WantedPosition,
)
from prospectai.schemas.direct import DirectSignal
from prospectai.schemas.profile import CountryList, ShortTextList
from prospectai.schemas.research import MAX_RESULT_BYTES

RunMode = Literal["cowork", "claude_code", "manual"]
OrganizationName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)
]


class PositionOut(BaseModel):
    id: WantedPosition
    label: str


class AgentOut(BaseModel):
    id: str
    title: str
    description: str
    kind: ProspectKind | None
    runs_research: bool
    # What the user must choose from before a run. Empty: the agent does not ask for it.
    positions: list[PositionOut]
    fields: list[str]
    max_count: int
    # What a run gets when the user chooses no campaign or number: see RunDefaults in
    # services/research_tasks.py.
    default_campaign_id: int | None
    default_count: int | None
    campaign_counts: dict[int, int]


class RunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent: ResearchAgent
    mode: RunMode
    # The upper limit depends on the agent, so services/research_tasks.py checks it.
    count: Annotated[int, Field(ge=1)] | None = None
    keywords: ShortTextList = []
    countries: CountryList = []
    organizations: Annotated[list[OrganizationName], Field(max_length=20)] = []
    campaign_id: int | None = None
    position: WantedPosition | None = None
    fields: ShortTextList = []


class ItemReport(BaseModel):
    index: int
    title: str | None
    outcome: Literal["imported", "duplicate", "rejected"]
    reason: str | None = None
    prospect_id: int | None = None
    warnings: list[str] = []


class RunOut(BaseModel):
    id: int
    agent: ResearchAgent
    mode: str
    status: ResearchRunStatus
    campaign_id: int | None
    campaign_name: str | None = None
    task_id: str | None
    task_file: str | None
    result_file: str | None
    # What the user looked for, in words. Only for the agents that ask for it.
    position: str | None
    fields: list[str]
    requested_count: int
    imported_count: int
    duplicate_count: int
    rejected_count: int
    error_message: str | None
    is_demo: bool
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    import_report: list[ItemReport] | None = None
    draft_id: int | None = None
    resume_id: int | None = None


class PromptOut(BaseModel):
    prompt: str
    task_file: str
    result_file: str
    exchange_root: str
    cowork_instruction: str


class ImportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: Annotated[str, StringConstraints(min_length=2, max_length=MAX_RESULT_BYTES)]


class ImportOut(BaseModel):
    run: RunOut
    notes: str | None


class FolderImportOut(BaseModel):
    file: str
    run_id: int | None
    status: Literal["imported", "failed", "skipped"]
    message: str
    imported: int
    duplicates: int
    rejected: int


class KindCounts(BaseModel):
    job: int = 0
    client: int = 0
    research: int = 0
    startup: int = 0
    professor: int = 0


class SummaryOut(BaseModel):
    today: KindCounts
    total: KindCounts
    demo_prospects: int
    runs_waiting: int
    claude_code_running: int | None


class EvidenceOut(BaseModel):
    id: int
    source_url: str
    source_title: str | None
    source_type: SourceType
    retrieved_at: datetime
    excerpt: str | None
    is_demo: bool


class ChannelOut(BaseModel):
    id: int
    type: ChannelType
    value: str
    source_url: str
    verification_status: VerificationStatus
    verified_at: datetime | None
    verification_method: str | None
    verification_detail: str | None
    is_demo: bool
    evidence: list[EvidenceOut]


class ContactOut(BaseModel):
    id: int
    full_name: str
    role_title: str | None
    is_decision_maker: bool
    profile_url: str | None
    is_demo: bool
    channels: list[ChannelOut]
    evidence: list[EvidenceOut]


class OrganizationOut(BaseModel):
    id: int
    name: str
    # The university of a research group. The register data and its evidence are the university's.
    parent_name: str | None = None
    org_type: OrganizationType
    country: str | None
    domain: str | None
    website_url: str | None
    description: str | None
    registry_source: str | None
    registry_id: str | None
    registry_status: str | None
    is_demo: bool
    evidence: list[EvidenceOut] = []


class ProspectRow(BaseModel):
    id: int
    kind: ProspectKind
    status: ProspectStatus
    title: str | None
    organization_name: str | None
    country: str | None
    remote_policy: RemotePolicy | None
    url: str | None
    source_name: str | None
    evidence_count: int
    contact_count: int
    score_total: int | None
    eligibility_status: EligibilityStatus
    campaign_id: int
    campaign_name: str
    research_run_id: int | None
    posted_at: datetime | None
    deadline_at: datetime | None
    is_demo: bool
    created_at: datetime


class ProspectPage(BaseModel):
    items: list[ProspectRow]
    total: int


ProspectSort = Literal["newest", "score", "deadline", "posted", "organization"]


class ProspectFilters(BaseModel):
    """Values that exist in the data, for the filter menus."""

    countries: list[str]
    sources: list[str]


class CriterionOut(BaseModel):
    key: str
    label: str
    weight: int
    fraction: float
    points: int
    reasons: list[str]


class ScoreOut(BaseModel):
    total: int
    weights: dict[str, int]
    criteria: list[CriterionOut]
    scored_at: datetime


class ActivityOut(BaseModel):
    id: int
    kind: ActivityKind
    description: str | None
    occurred_at: datetime
    # The résumé recorded with the entry (prepared, or sent with an application), if any.
    resume_id: int | None = None
    resume_version: int | None = None


class ProspectDetail(ProspectRow):
    eligibility_reasons: list[str] = []
    follow_up_at: datetime | None = None
    summary: str | None
    location_text: str | None
    requirements_text: str | None
    agent_notes: str | None
    notes: str | None
    first_seen_at: datetime | None
    last_seen_at: datetime | None
    score: ScoreOut | None
    activities: list[ActivityOut]
    organization: OrganizationOut | None
    evidence: list[EvidenceOut]
    contacts: list[ContactOut]
    channels: list[ChannelOut]
    # The rest is for startups and professors, where no job is advertised. None and empty for
    # others, and when the stored value cannot be read.
    signal: DirectSignal | None = None
    # What the user looks for there, as a label.
    position: str | None = None
    fields: list[str] = []
    application_policy: ApplicationPolicy | None = None
    application_policy_quote: str | None = None
    application_policy_url: str | None = None


Notes = Annotated[str, StringConstraints(max_length=4000)]


class ProspectUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: ProspectStatus | None = None
    notes: Notes | None = None


class BulkStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ids: Annotated[list[int], Field(min_length=1, max_length=500)]
    status: ProspectStatus


class BulkResult(BaseModel):
    updated: int
