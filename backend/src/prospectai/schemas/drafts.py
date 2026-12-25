"""Email Writer task and result formats (exchanged with Claude), plus the draft API models.

The task carries only what one message needs: the opportunity, its evidence, who the
message is for (name and role, never the address) and the professional profile without the
user's name, contact details or location. The result is untrusted model output and is
checked locally before a draft is stored (services/draft_tasks.py).

Tasks for startups and professors, where no job is advertised, say so in `approach` and carry a
few more fields.
"""

from __future__ import annotations

import datetime as dt
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    StringConstraints,
    model_serializer,
)

from prospectai.db.enums import (
    ChannelType,
    DraftOrigin,
    DraftStatus,
    EligibilityStatus,
    OutreachPurpose,
    ProspectKind,
    ResumeLanguage,
    SignalType,
    SuppressionKind,
)
from prospectai.schemas.research import TASK_ID_PATTERN
from prospectai.services.outreach_rules import CountryRule, Requirement, RuleOutcome

DRAFT_TASK_FORMAT = "prospectai.draft_task.v1"
DRAFT_RESULT_FORMAT = "prospectai.draft_result.v1"
DRAFT_RESULT_SCHEMA_FILE = "schemas/draft_result.v1.schema.json"
MAX_RESULT_BODY = 4000

# --- task (sent to Claude) ------------------------------------------------------------------


class DraftTaskRecipient(BaseModel):
    kind: Literal["organization_address", "person_address", "application_page", "contact_form"]
    # With an `approach`: the person to greet, who need not be the owner of the address.
    name: str | None = None
    role: str | None = None
    # With an `approach`: the first line of the message, in the language of the task.
    greeting: str | None = None


class DraftTaskOpportunity(BaseModel):
    kind: ProspectKind
    title: str
    organization: str | None = None
    organization_description: str | None = None
    country: str | None = None
    description: str | None = None
    requirements: str | None = None
    url: str | None = None


class DraftTaskSignal(BaseModel):
    """The published growth sign of a startup, or the research work of a professor."""

    type: SignalType
    title: str
    # None when the link contains an address, a phone number or a person who must not be
    # contacted: half a link would lead nowhere.
    url: str | None = None
    date: dt.date | None = None
    year: int | None = None


class DraftTaskEvidence(BaseModel):
    id: int
    # None as for a signal.
    url: str | None = None
    title: str | None = None
    excerpt: str | None = None


class DraftTaskProfile(BaseModel):
    """Never included: name, contact details, country, work authorization, CV text."""

    headline: str | None = None
    skills: list[str] = []
    qualifications: list[str] = []
    services_offered: list[str] = []
    target_roles: list[str] = []


class DraftTaskOutput(BaseModel):
    result_file: str
    result_format: str = DRAFT_RESULT_FORMAT
    schema_file: str = DRAFT_RESULT_SCHEMA_FILE


DIRECT_FIELDS = ("approach", "position", "fields", "signal", "language")


class DraftTask(BaseModel):
    format: Literal["prospectai.draft_task.v1"] = DRAFT_TASK_FORMAT
    task_id: Annotated[str, StringConstraints(pattern=TASK_ID_PATTERN)]
    created_at: datetime
    agent: Literal["email_writer"] = "email_writer"
    purpose: OutreachPurpose
    demo: bool = False
    # Local record numbers, so the result can be matched to the right prospect and channel.
    prospect_id: int
    channel_id: int
    recipient: DraftTaskRecipient
    opportunity: DraftTaskOpportunity
    evidence: list[DraftTaskEvidence]
    profile: DraftTaskProfile
    # Set when no job is advertised, and then the next four belong to it.
    approach: Literal["startup", "professor"] | None = None
    position: str | None = None
    # The research fields the user chose, for a professor.
    fields: list[str] = []
    signal: DraftTaskSignal | None = None
    language: str | None = None
    rules: list[str]
    output: DraftTaskOutput

    @model_serializer(mode="wrap")
    def _without_unused_fields(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """Written out, a task for any other prospect looks the same as before these fields."""
        data = handler(self)
        if self.approach is None:
            for name in DIRECT_FIELDS:
                data.pop(name, None)
            data["recipient"].pop("greeting", None)
        return data


# --- result (returned by Claude) ------------------------------------------------------------


class DraftResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Literal["prospectai.draft_result.v1"]
    task_id: Annotated[str, StringConstraints(pattern=TASK_ID_PATTERN)]
    status: Literal["drafted", "declined"]
    subject: Annotated[str, StringConstraints(max_length=150)] | None = None
    body: Annotated[str, StringConstraints(max_length=MAX_RESULT_BODY)] | None = None
    language: Annotated[str, StringConstraints(pattern=r"^[a-z]{2}$")] | None = None
    evidence_ids: Annotated[list[int], Field(max_length=50)] = []
    reason: Annotated[str, StringConstraints(max_length=1000)] | None = None
    notes: Annotated[str, StringConstraints(max_length=1000)] | None = None


# --- API ------------------------------------------------------------------------------------


class ChannelEligibilityOut(BaseModel):
    channel_id: int
    # Whose channel it is. Two people can have the same name.
    contact_id: int | None
    contact_name: str | None
    contact_role: str | None
    # This person counts as on the do-not-contact list. The reasons say so only where a draft is
    # possible. The second is set when the entry is on somebody they can be.
    do_not_contact: bool
    do_not_contact_reason: str | None
    channel_type: ChannelType
    value: str
    source_url: str
    # Order in which to write. 99 is "Other": listed last and never suggested.
    rank: int
    rank_label: str
    status: EligibilityStatus
    form: Literal["email", "application_page", "none"]
    reasons: list[str]
    requirements: list[Requirement]
    open_draft_id: int | None
    is_demo: bool


class PersonOut(BaseModel):
    """Somebody who was found without a published way to reach them."""

    name: str
    role: str | None
    source_url: str | None
    # The same scale as for channels, so that both can be shown in one list.
    rank: int
    rank_label: str
    # On the do-not-contact list, as above: still shown, but never greeted.
    do_not_contact: bool
    do_not_contact_reason: str | None


class OpenMessageOut(BaseModel):
    """The draft or the waiting run that must be finished before another message is written."""

    model_config = ConfigDict(from_attributes=True)

    reason: str
    draft_id: int | None
    run_id: int | None


class EligibilityOut(BaseModel):
    prospect_id: int
    purpose: OutreachPurpose
    status: EligibilityStatus
    reasons: list[str]
    checked_at: datetime
    channels: list[ChannelEligibilityOut]
    suggested_channel_id: int | None
    # The name in the greeting of a message to the suggested channel.
    greets: str | None
    people: list[PersonOut]
    # Only for startups and professors, where one message at a time is allowed.
    open_message: OpenMessageOut | None


class DraftCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prospect_id: int
    channel_id: int


class DraftRunCreate(DraftCreate):
    mode: Literal["cowork", "claude_code", "manual"]


class DraftUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The version that the user edited, as the answer before gave it.
    updated_at: AwareDatetime
    subject: Annotated[str, StringConstraints(max_length=300)] | None = None
    body: Annotated[str, StringConstraints(max_length=8000)] | None = None
    # Left out: unchanged. Null: no résumé.
    resume_id: int | None = None


class DraftApprove(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The version that the user read, as the answer before gave it.
    updated_at: AwareDatetime
    # The user checked the sentences in `warnings`.
    confirm_warnings: bool = False


class DraftSent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sent_at: AwareDatetime | None = None


class ResumeChoiceOut(BaseModel):
    id: int
    version: int
    language: ResumeLanguage


class DraftOut(BaseModel):
    id: int
    prospect_id: int
    prospect_kind: ProspectKind
    prospect_title: str
    organization_name: str | None
    campaign_id: int
    campaign_name: str
    contact_channel_id: int | None
    research_run_id: int | None
    origin: DraftOrigin
    purpose: OutreachPurpose
    recipient: str
    recipient_name: str | None
    subject: str
    body: str
    closing: str
    resume_id: int | None
    # Empty unless a résumé can be attached to this draft, and in lists.
    resume_choices: list[ResumeChoiceOut]
    # Why the chosen résumé cannot go out as it is. Not in lists.
    resume_problem: str | None
    # For the page of a startup or professor the user adds this file by hand. Not in lists.
    pdf_to_add: ResumeChoiceOut | None
    status: DraftStatus
    language: str
    evidence_ids: list[int]
    requirements: list[Requirement]
    # Sentences the user must confirm before approving.
    warnings: list[str]
    created_at: datetime
    updated_at: datetime
    approved_at: datetime | None
    exported_at: datetime | None
    sent_at: datetime | None
    is_demo: bool


class DraftExport(BaseModel):
    recipient: str
    subject: str
    text: str
    is_email: bool


# --- rules and do-not-contact list ----------------------------------------------------------


class RuleRow(BaseModel):
    country: str
    country_name: str
    default: CountryRule | None
    sources: list[str]
    override: CountryRule | None
    effective: CountryRule | None


class RulesOut(BaseModel):
    reviewed: str
    client_cooldown_days: int
    direct_cooldown_days: int
    outcomes: dict[RuleOutcome, str]
    requirements: dict[Requirement, str]
    rules: list[RuleRow]


class OutreachSettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_cooldown_days: int = Field(ge=0, le=3650)
    # Left as it is when missing.
    direct_cooldown_days: int | None = Field(None, ge=0, le=3650)


class SuppressionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: SuppressionKind
    value: Annotated[str, StringConstraints(min_length=1, max_length=320)]
    reason: Annotated[str, StringConstraints(max_length=300)] | None = None
    expires_at: AwareDatetime | None = None


class SuppressionOut(BaseModel):
    id: int
    kind: SuppressionKind
    value: str
    label: str
    reason: str | None
    expires_at: datetime | None
    created_at: datetime
