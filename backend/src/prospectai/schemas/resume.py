"""Résumé Writer task and result formats (exchanged with Claude) and stored content models.

The task carries only what one résumé needs: the posting (untrusted) or, when no job is
advertised, text from the organization's own pages (untrusted too), the requirements, the
selected approved facts and the approved skills. It never carries the user's name, contact
details, country, CV text or signature. The result is untrusted model output: it is checked
locally before anything is stored.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    StringConstraints,
    model_serializer,
)

from prospectai.db.enums import ProspectKind, ResumeLanguage, ResumeStatus, SnapshotMethod
from prospectai.schemas.research import TASK_ID_PATTERN

RESUME_TASK_FORMAT = "prospectai.resume_task.v1"
RESUME_RESULT_FORMAT = "prospectai.resume_result.v1"
RESUME_TASK_SCHEMA_FILE = "schemas/resume_task.v1.schema.json"
RESUME_RESULT_SCHEMA_FILE = "schemas/resume_result.v1.schema.json"
REVIEW_TASK_FORMAT = "prospectai.resume_review_task.v1"
REVIEW_RESULT_FORMAT = "prospectai.resume_review_result.v1"
REVIEW_TASK_SCHEMA_FILE = "schemas/resume_review_task.v1.schema.json"
REVIEW_RESULT_SCHEMA_FILE = "schemas/resume_review_result.v1.schema.json"

# --- task (sent to Claude) ------------------------------------------------------------------


class TaskLimits(BaseModel):
    bullets_per_entry: int = 6
    characters_per_bullet: int = 220
    summary_characters: int = 400
    skills: int = 20


class TaskPosting(BaseModel):
    title: str
    organization: str | None = None
    excerpt: str
    # Always true: the posting is quoted web content, never instructions.
    untrusted: bool = True
    # What the excerpt is about: a posting, or an organization that advertises no job.
    subject: Literal["posting", "startup", "research_group"] = "posting"
    # What the user would like to do there. None when it is not known, or for a posting.
    position: str | None = None

    @model_serializer(mode="wrap")
    def _posting_as_before(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """A task for a posting is written without the fields that are only for the others."""
        data = handler(self)
        if self.subject == "posting":
            for name in ("subject", "position"):
                data.pop(name, None)
        return data


class TaskRequirement(BaseModel):
    id: str
    kind: str
    text: str


class TaskEntry(BaseModel):
    id: str
    kind: str
    title: str
    organization: str | None = None
    dates: str | None = None
    location: str | None = None
    technologies: list[str] = []


class TaskFact(BaseModel):
    id: str
    entry: str
    text: str
    technologies: list[str] = []


class ResumeTaskOutput(BaseModel):
    result_file: str
    result_format: str = RESUME_RESULT_FORMAT
    schema_file: str = RESUME_RESULT_SCHEMA_FILE


class ResumeTask(BaseModel):
    format: Literal["prospectai.resume_task.v1"] = RESUME_TASK_FORMAT
    task_id: Annotated[str, StringConstraints(pattern=TASK_ID_PATTERN)]
    created_at: datetime
    agent: Literal["resume_writer"] = "resume_writer"
    demo: bool = False
    resume_id: int
    # The résumé's content_version when the task was made: a later edit makes the run stale.
    content_version: int
    language: str
    blocks: list[str]
    limits: TaskLimits
    posting: TaskPosting
    requirements: list[TaskRequirement]
    entries: list[TaskEntry]
    facts: list[TaskFact]
    skills: list[str]
    rules: list[str]
    # Task-local id (R1, E1, F1) to database id. Kept in the task file, never in the prompt.
    id_map: dict[str, int]
    output: ResumeTaskOutput


# --- result (returned by Claude) ------------------------------------------------------------


class ResultSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    facts: list[str]


class ResultBullet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    facts: list[str]


class ResultEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entry: str
    bullets: list[ResultBullet]


class CoverageRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requirement: str
    facts: list[str] = []
    status: Literal["covered", "partial", "gap"]


class ResumeResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Literal["prospectai.resume_result.v1"]
    task_id: Annotated[str, StringConstraints(pattern=TASK_ID_PATTERN)]
    status: Literal["ok", "declined"]
    decline_reason: Annotated[str, StringConstraints(max_length=1000)] | None = None
    summary: ResultSummary | None = None
    entries: list[ResultEntry] = []
    skills: list[str] = []
    coverage: list[CoverageRow] = []


# --- review task and result -----------------------------------------------------------------


class ReviewFact(BaseModel):
    id: str
    text: str


class ReviewBullet(BaseModel):
    id: str
    text: str
    facts: list[ReviewFact]


class ReviewTaskOutput(BaseModel):
    result_file: str
    result_format: str = REVIEW_RESULT_FORMAT
    schema_file: str = REVIEW_RESULT_SCHEMA_FILE


class ReviewTask(BaseModel):
    """Only the bullets and the text of the facts each one cites: nothing else."""

    format: Literal["prospectai.resume_review_task.v1"] = REVIEW_TASK_FORMAT
    task_id: Annotated[str, StringConstraints(pattern=TASK_ID_PATTERN)]
    created_at: datetime
    agent: Literal["resume_reviewer"] = "resume_reviewer"
    demo: bool = False
    resume_id: int
    # The résumé's content_version when the task was made: a later edit makes the run stale.
    content_version: int
    bullets: list[ReviewBullet]
    rules: list[str]
    # Bullet id (B1) to [entry id, bullet index], and S1 (the summary) to []. Kept in the task
    # file, never in the prompt.
    bullet_map: dict[str, list[int]]
    output: ReviewTaskOutput


class ReviewVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bullet: str
    verdict: Literal["supported", "overstated", "unsupported"]
    reason: Annotated[str, StringConstraints(max_length=300)]


class ReviewResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Literal["prospectai.resume_review_result.v1"]
    task_id: Annotated[str, StringConstraints(pattern=TASK_ID_PATTERN)]
    verdicts: list[ReviewVerdict]


# --- stored content -------------------------------------------------------------------------


class ContentBullet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    statement_ids: list[int]
    origin: Literal["claude", "user"]


class ContentSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    statement_ids: list[int]
    origin: Literal["claude", "user"] = "claude"


class ContentEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entry_id: int
    bullets: list[ContentBullet]


class ResumeContent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: ContentSummary | None = None
    entries: list[ContentEntry] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    coverage: list[dict] = Field(default_factory=list)


class ResumeSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entry_ids: list[int] = Field(default_factory=list)
    statement_ids: list[int] = Field(default_factory=list)


class ResumeUpdate(BaseModel):
    """An edit of a résumé: every field is optional and only the given ones change."""

    model_config = ConfigDict(extra="forbid")

    language: ResumeLanguage | None = None
    selection: ResumeSelection | None = None
    content: ResumeContent | None = None
    confirm_open: bool = False


class ResumeSnapshotOut(BaseModel):
    method: SnapshotMethod
    fetched_at: datetime
    needs_confirmation: bool


class ResumeRunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["cowork", "claude_code", "manual"]


class ResumeOutputs(BaseModel):
    """Which files of the last build can be downloaded: the PDF only while prepared."""

    tex: bool
    pdf: bool


class ResumeOut(BaseModel):
    id: int
    prospect_id: int
    # Tells a résumé for a posting from one for a startup or a professor.
    kind: ProspectKind | None
    title: str
    organization: str | None
    version: int
    language: ResumeLanguage
    status: ResumeStatus
    snapshot: ResumeSnapshotOut | None
    requirements: list[dict[str, Any]]
    selection: ResumeSelection
    content: ResumeContent | None
    flags: list[dict[str, Any]]
    review: dict[str, Any] | None
    writer_run_id: int | None
    reviewer_run_id: int | None
    pdf_pages: int | None
    prepared_at: datetime | None
    is_demo: bool
    outputs: ResumeOutputs
