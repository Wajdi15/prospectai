"""SQLAlchemy models. See docs/DATABASE.md for the entity overview.

Rules enforced here (not only in services):
* every Evidence row and every ContactChannel has a source URL;
* scores stay within 0..100;
* prospects, organizations, contact channels and suppression entries are deduplicated
  with unique constraints.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column, relationship

from prospectai.db.base import Base, TimestampMixin, enum_type, utcnow
from prospectai.db.enums import (
    ActivityKind,
    ApplicationPolicy,
    CampaignKind,
    CampaignStatus,
    ChannelType,
    ClaudeMode,
    DraftOrigin,
    DraftStatus,
    EligibilityStatus,
    FactKind,
    FactSource,
    FactStatus,
    OrganizationType,
    OutreachPurpose,
    ProspectKind,
    ProspectStatus,
    QuotaPeriod,
    RemotePolicy,
    ResearchAgent,
    ResearchMode,
    ResearchRunStatus,
    ResumeLanguage,
    ResumeStatus,
    SnapshotMethod,
    SourceType,
    SuppressionKind,
    VerificationStatus,
)

URL_LENGTH = 2048


def _fk(target: str, ondelete: str = "CASCADE") -> sa.ForeignKey:
    return sa.ForeignKey(target, ondelete=ondelete)


class UserProfile(TimestampMixin, Base):
    __tablename__ = "user_profiles"

    id: Mapped[int] = mapped_column(primary_key=True)
    display_name: Mapped[str | None] = mapped_column(sa.String(120))
    headline: Mapped[str | None] = mapped_column(sa.String(200))
    summary: Mapped[str | None] = mapped_column(sa.Text)
    # Entered by the user. Never inferred from the CV, IP address or anything else.
    current_country: Mapped[str | None] = mapped_column(sa.String(2))
    target_countries: Mapped[list[str]] = mapped_column(sa.JSON, default=list)
    work_authorization: Mapped[dict[str, str]] = mapped_column(sa.JSON, default=dict)
    target_roles: Mapped[list[str]] = mapped_column(sa.JSON, default=list)
    target_industries: Mapped[list[str]] = mapped_column(sa.JSON, default=list)
    services_offered: Mapped[list[str]] = mapped_column(sa.JSON, default=list)
    skills: Mapped[list[str]] = mapped_column(sa.JSON, default=list)
    qualifications: Mapped[list[dict[str, Any]]] = mapped_column(sa.JSON, default=list)
    daily_targets: Mapped[dict[str, int]] = mapped_column(sa.JSON, default=dict)
    claude_mode: Mapped[ClaudeMode] = mapped_column(
        enum_type(ClaudeMode, "claude_mode"), default=ClaudeMode.MANUAL
    )
    cv_storage_name: Mapped[str | None] = mapped_column(sa.String(64))
    cv_original_name: Mapped[str | None] = mapped_column(sa.String(160))
    cv_sha256: Mapped[str | None] = mapped_column(sa.String(64))
    cv_size_bytes: Mapped[int | None]
    cv_text: Mapped[str | None] = mapped_column(sa.Text)
    cv_uploaded_at: Mapped[datetime | None]
    onboarding_completed_at: Mapped[datetime | None]
    # Outreach: added to drafts as written by the user. Never inferred.
    signature: Mapped[str | None] = mapped_column(sa.Text)
    postal_address: Mapped[str | None] = mapped_column(sa.String(300))
    is_demo: Mapped[bool] = mapped_column(default=False)

    campaigns: Mapped[list[Campaign]] = relationship(
        back_populates="profile", cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (
        sa.CheckConstraint(
            "current_country IS NULL OR length(current_country) = 2", name="country_code"
        ),
    )


class Campaign(TimestampMixin, Base):
    __tablename__ = "campaigns"

    id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[int] = mapped_column(_fk("user_profiles.id"), index=True)
    name: Mapped[str] = mapped_column(sa.String(120))
    kind: Mapped[CampaignKind] = mapped_column(enum_type(CampaignKind, "campaign_kind"))
    status: Mapped[CampaignStatus] = mapped_column(
        enum_type(CampaignStatus, "campaign_status"), default=CampaignStatus.ACTIVE
    )
    daily_target: Mapped[int] = mapped_column(default=0)
    target_countries: Mapped[list[str]] = mapped_column(sa.JSON, default=list)
    keywords: Mapped[list[str]] = mapped_column(sa.JSON, default=list)
    # None means "use the default weights" (fit 35, relevance 25, evidence 15, location 15,
    # freshness 10).
    scoring_weights: Mapped[dict[str, int] | None] = mapped_column(sa.JSON)
    eligibility_rules: Mapped[dict[str, Any] | None] = mapped_column(sa.JSON)
    is_demo: Mapped[bool] = mapped_column(default=False)

    profile: Mapped[UserProfile] = relationship(back_populates="campaigns")
    prospects: Mapped[list[Prospect]] = relationship(
        back_populates="campaign", cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (
        sa.UniqueConstraint("profile_id", "name"),
        sa.CheckConstraint("daily_target >= 0", name="daily_target_non_negative"),
    )


class Organization(TimestampMixin, Base):
    __tablename__ = "organizations"

    id: Mapped[int] = mapped_column(primary_key=True)
    # The university a research group belongs to.
    parent_id: Mapped[int | None] = mapped_column(_fk("organizations.id", "SET NULL"))
    name: Mapped[str] = mapped_column(sa.String(300))
    normalized_name: Mapped[str] = mapped_column(sa.String(300), index=True)
    org_type: Mapped[OrganizationType] = mapped_column(
        enum_type(OrganizationType, "organization_type"), default=OrganizationType.COMPANY
    )
    country: Mapped[str | None] = mapped_column(sa.String(2), index=True)
    # Registrable domain (e.g. example.com). NULLs do not collide in SQLite unique constraints.
    domain: Mapped[str | None] = mapped_column(sa.String(255), unique=True)
    website_url: Mapped[str | None] = mapped_column(sa.String(URL_LENGTH))
    registry_source: Mapped[str | None] = mapped_column(sa.String(40))
    registry_id: Mapped[str | None] = mapped_column(sa.String(80))
    # Status reported by the registry (for example "active"), with its evidence.
    registry_status: Mapped[str | None] = mapped_column(sa.String(40))
    description: Mapped[str | None] = mapped_column(sa.Text)
    is_demo: Mapped[bool] = mapped_column(default=False)

    parent: Mapped[Organization | None] = relationship(remote_side=[id])
    contacts: Mapped[list[Contact]] = relationship(back_populates="organization")
    channels: Mapped[list[ContactChannel]] = relationship(
        back_populates="organization", cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (
        sa.UniqueConstraint("registry_source", "registry_id"),
        sa.UniqueConstraint("parent_id", "normalized_name"),
    )


class Contact(TimestampMixin, Base):
    """A person, only when they are publicly listed in a professional capacity."""

    __tablename__ = "contacts"

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int | None] = mapped_column(
        _fk("organizations.id", "SET NULL"), index=True
    )
    full_name: Mapped[str] = mapped_column(sa.String(200))
    normalized_name: Mapped[str] = mapped_column(sa.String(200), index=True)
    role_title: Mapped[str | None] = mapped_column(sa.String(200))
    is_decision_maker: Mapped[bool] = mapped_column(default=False)
    profile_url: Mapped[str | None] = mapped_column(sa.String(URL_LENGTH))
    is_demo: Mapped[bool] = mapped_column(default=False)

    organization: Mapped[Organization | None] = relationship(back_populates="contacts")
    channels: Mapped[list[ContactChannel]] = relationship(
        back_populates="contact", cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (sa.UniqueConstraint("organization_id", "normalized_name"),)


class ContactChannel(TimestampMixin, Base):
    """An email, application URL or business phone, always with its source URL."""

    __tablename__ = "contact_channels"

    id: Mapped[int] = mapped_column(primary_key=True)
    contact_id: Mapped[int | None] = mapped_column(_fk("contacts.id"), index=True)
    organization_id: Mapped[int | None] = mapped_column(_fk("organizations.id"), index=True)
    channel_type: Mapped[ChannelType] = mapped_column(enum_type(ChannelType, "channel_type"))
    value: Mapped[str] = mapped_column(sa.String(URL_LENGTH))
    value_normalized: Mapped[str] = mapped_column(sa.String(URL_LENGTH), unique=True)
    source_url: Mapped[str] = mapped_column(sa.String(URL_LENGTH))
    # Last deliverability check (emails only). See VerificationStatus.
    verification_status: Mapped[VerificationStatus] = mapped_column(
        enum_type(VerificationStatus, "verification_status"),
        default=VerificationStatus.NOT_CHECKED,
        server_default=VerificationStatus.NOT_CHECKED.value,
    )
    verified_at: Mapped[datetime | None]
    verification_method: Mapped[str | None] = mapped_column(sa.String(200))
    verification_detail: Mapped[str | None] = mapped_column(sa.String(300))
    is_demo: Mapped[bool] = mapped_column(default=False)

    contact: Mapped[Contact | None] = relationship(back_populates="channels")
    organization: Mapped[Organization | None] = relationship(back_populates="channels")

    __table_args__ = (
        sa.CheckConstraint(
            "contact_id IS NOT NULL OR organization_id IS NOT NULL", name="has_owner"
        ),
        sa.CheckConstraint("length(source_url) > 0", name="source_url_present"),
    )


class Opportunity(TimestampMixin, Base):
    """A job posting, a client need or a research position."""

    __tablename__ = "opportunities"

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int | None] = mapped_column(
        _fk("organizations.id", "SET NULL"), index=True
    )
    kind: Mapped[ProspectKind] = mapped_column(enum_type(ProspectKind, "prospect_kind"))
    title: Mapped[str] = mapped_column(sa.String(300))
    description: Mapped[str | None] = mapped_column(sa.Text)
    location_text: Mapped[str | None] = mapped_column(sa.String(300))
    country: Mapped[str | None] = mapped_column(sa.String(2), index=True)
    remote_policy: Mapped[RemotePolicy] = mapped_column(
        enum_type(RemotePolicy, "remote_policy"), default=RemotePolicy.UNKNOWN
    )
    url: Mapped[str | None] = mapped_column(sa.String(URL_LENGTH))
    url_normalized: Mapped[str | None] = mapped_column(sa.String(URL_LENGTH), unique=True)
    source_name: Mapped[str] = mapped_column(sa.String(60))
    external_id: Mapped[str | None] = mapped_column(sa.String(200))
    # sha256 of kind + organization + title + country, used to catch the same opening
    # published under different URLs.
    fingerprint: Mapped[str] = mapped_column(sa.String(64), index=True)
    # Stated requirements (work permit, language, residence), quoted from the source.
    requirements_text: Mapped[str | None] = mapped_column(sa.Text)
    # Startups and groups: why to write now. Read with schemas.direct.read_signal.
    signal: Mapped[dict[str, Any] | None] = mapped_column(sa.JSON)
    application_policy: Mapped[ApplicationPolicy | None] = mapped_column(
        enum_type(ApplicationPolicy, "application_policy")
    )
    # The published sentence behind the policy.
    application_policy_quote: Mapped[str | None] = mapped_column(sa.Text)
    posted_at: Mapped[datetime | None]
    deadline_at: Mapped[datetime | None]
    first_seen_at: Mapped[datetime] = mapped_column(default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(default=utcnow)
    is_demo: Mapped[bool] = mapped_column(default=False)

    organization: Mapped[Organization | None] = relationship()

    __table_args__ = (sa.UniqueConstraint("source_name", "external_id"),)


class ResearchRun(TimestampMixin, Base):
    __tablename__ = "research_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    campaign_id: Mapped[int | None] = mapped_column(_fk("campaigns.id", "SET NULL"), index=True)
    mode: Mapped[ResearchMode] = mapped_column(enum_type(ResearchMode, "research_mode"))
    agent: Mapped[ResearchAgent] = mapped_column(enum_type(ResearchAgent, "research_agent"))
    status: Mapped[ResearchRunStatus] = mapped_column(
        enum_type(ResearchRunStatus, "research_run_status"),
        default=ResearchRunStatus.PENDING,
        index=True,
    )
    # Random id shared with the task and result files.
    task_uuid: Mapped[str | None] = mapped_column(sa.String(32), unique=True)
    # The task as sent to Claude (minimal profile context only), kept to re-render prompts.
    task_payload: Mapped[dict[str, Any] | None] = mapped_column(sa.JSON)
    # File names relative to the exchange root, never absolute paths.
    task_file: Mapped[str | None] = mapped_column(sa.String(255))
    result_file: Mapped[str | None] = mapped_column(sa.String(255))
    requested_count: Mapped[int] = mapped_column(default=0)
    imported_count: Mapped[int] = mapped_column(default=0)
    duplicate_count: Mapped[int] = mapped_column(default=0)
    rejected_count: Mapped[int] = mapped_column(default=0)
    error_message: Mapped[str | None] = mapped_column(sa.Text)
    # Per-item outcome of the last import: [{"index", "title", "outcome", "reason"}].
    import_report: Mapped[list[dict[str, Any]] | None] = mapped_column(sa.JSON)
    is_demo: Mapped[bool] = mapped_column(default=False)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]

    __table_args__ = (
        sa.CheckConstraint(
            "requested_count >= 0 AND imported_count >= 0 AND duplicate_count >= 0 "
            "AND rejected_count >= 0",
            name="counts_non_negative",
        ),
    )


class Prospect(TimestampMixin, Base):
    """An opportunity, organization or contact evaluated within one campaign."""

    __tablename__ = "prospects"

    id: Mapped[int] = mapped_column(primary_key=True)
    campaign_id: Mapped[int] = mapped_column(_fk("campaigns.id"), index=True)
    kind: Mapped[ProspectKind] = mapped_column(enum_type(ProspectKind, "prospect_kind"))
    opportunity_id: Mapped[int | None] = mapped_column(
        _fk("opportunities.id", "SET NULL"), index=True
    )
    organization_id: Mapped[int | None] = mapped_column(
        _fk("organizations.id", "SET NULL"), index=True
    )
    contact_id: Mapped[int | None] = mapped_column(_fk("contacts.id", "SET NULL"), index=True)
    research_run_id: Mapped[int | None] = mapped_column(
        _fk("research_runs.id", "SET NULL"), index=True
    )
    dedupe_key: Mapped[str] = mapped_column(sa.String(128))
    # Startups and professors: what the user asks for. Read with schemas.direct.read_request.
    direct_request: Mapped[dict[str, Any] | None] = mapped_column(sa.JSON)
    status: Mapped[ProspectStatus] = mapped_column(
        enum_type(ProspectStatus, "prospect_status"), default=ProspectStatus.NEW, index=True
    )
    score_total: Mapped[int | None]
    score_breakdown: Mapped[dict[str, Any] | None] = mapped_column(sa.JSON)
    # Separate mandatory gate: a high score never overrides an ineligible or unknown result.
    eligibility_status: Mapped[EligibilityStatus] = mapped_column(
        enum_type(EligibilityStatus, "eligibility_status"), default=EligibilityStatus.UNKNOWN
    )
    eligibility_reasons: Mapped[list[str]] = mapped_column(sa.JSON, default=list)
    eligibility_checked_at: Mapped[datetime | None]
    # A reminder for the user. ProspectAI never follows up by itself.
    follow_up_at: Mapped[datetime | None] = mapped_column(index=True)
    # Why the research agent thought this matches. Model output: shown as unverified.
    agent_notes: Mapped[str | None] = mapped_column(sa.Text)
    notes: Mapped[str | None] = mapped_column(sa.Text)
    is_demo: Mapped[bool] = mapped_column(default=False)

    campaign: Mapped[Campaign] = relationship(back_populates="prospects")
    opportunity: Mapped[Opportunity | None] = relationship()
    organization: Mapped[Organization | None] = relationship()
    contact: Mapped[Contact | None] = relationship()
    drafts: Mapped[list[Draft]] = relationship(
        back_populates="prospect", cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (
        sa.UniqueConstraint("campaign_id", "dedupe_key"),
        sa.CheckConstraint(
            "score_total IS NULL OR (score_total >= 0 AND score_total <= 100)", name="score_range"
        ),
    )


class Evidence(TimestampMixin, Base):
    """Where a fact came from. Linked to at least one subject."""

    __tablename__ = "evidence"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_url: Mapped[str] = mapped_column(sa.String(URL_LENGTH))
    source_title: Mapped[str | None] = mapped_column(sa.String(300))
    source_type: Mapped[SourceType] = mapped_column(enum_type(SourceType, "source_type"))
    retrieved_at: Mapped[datetime]
    excerpt: Mapped[str | None] = mapped_column(sa.Text)
    content_sha256: Mapped[str | None] = mapped_column(sa.String(64))
    research_run_id: Mapped[int | None] = mapped_column(
        _fk("research_runs.id", "SET NULL"), index=True
    )
    opportunity_id: Mapped[int | None] = mapped_column(_fk("opportunities.id"), index=True)
    organization_id: Mapped[int | None] = mapped_column(_fk("organizations.id"), index=True)
    contact_id: Mapped[int | None] = mapped_column(_fk("contacts.id"), index=True)
    contact_channel_id: Mapped[int | None] = mapped_column(_fk("contact_channels.id"), index=True)
    prospect_id: Mapped[int | None] = mapped_column(_fk("prospects.id"), index=True)
    is_demo: Mapped[bool] = mapped_column(default=False)

    __table_args__ = (
        sa.CheckConstraint("length(source_url) > 0", name="source_url_present"),
        sa.CheckConstraint(
            "opportunity_id IS NOT NULL OR organization_id IS NOT NULL OR contact_id IS NOT NULL "
            "OR contact_channel_id IS NOT NULL OR prospect_id IS NOT NULL",
            name="has_subject",
        ),
    )


class ProviderUsage(TimestampMixin, Base):
    """Request and credit counters per optional provider and quota period."""

    __tablename__ = "provider_usage"

    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(sa.String(40))
    period: Mapped[QuotaPeriod] = mapped_column(enum_type(QuotaPeriod, "quota_period"))
    period_start: Mapped[date]
    request_count: Mapped[int] = mapped_column(default=0)
    units_used: Mapped[int] = mapped_column(default=0)
    # Configured by the user from the provider's current documentation, never hardcoded.
    quota_limit: Mapped[int | None]
    exhausted_at: Mapped[datetime | None]
    # When the provider said its quota resets (if it said so). Calls stay blocked until then.
    resets_at: Mapped[datetime | None]
    last_request_at: Mapped[datetime | None]

    __table_args__ = (
        sa.UniqueConstraint("provider", "period", "period_start"),
        sa.CheckConstraint("request_count >= 0 AND units_used >= 0", name="usage_non_negative"),
    )


class Draft(TimestampMixin, Base):
    """An outreach draft. ProspectAI never sends it; the user does."""

    __tablename__ = "drafts"

    id: Mapped[int] = mapped_column(primary_key=True)
    prospect_id: Mapped[int] = mapped_column(_fk("prospects.id"), index=True)
    contact_channel_id: Mapped[int | None] = mapped_column(
        _fk("contact_channels.id", "SET NULL"), index=True
    )
    research_run_id: Mapped[int | None] = mapped_column(
        _fk("research_runs.id", "SET NULL"), index=True
    )
    origin: Mapped[DraftOrigin] = mapped_column(
        enum_type(DraftOrigin, "draft_origin"), default=DraftOrigin.TEMPLATE
    )
    purpose: Mapped[OutreachPurpose] = mapped_column(
        enum_type(OutreachPurpose, "outreach_purpose"), default=OutreachPurpose.APPLICATION
    )
    # Copy of the channel value when the draft was made (email address or application page).
    recipient: Mapped[str] = mapped_column(sa.String(URL_LENGTH), default="")
    recipient_name: Mapped[str | None] = mapped_column(sa.String(200))
    subject: Mapped[str] = mapped_column(sa.String(300))
    body: Mapped[str] = mapped_column(sa.Text)
    status: Mapped[DraftStatus] = mapped_column(
        enum_type(DraftStatus, "draft_status"), default=DraftStatus.DRAFT
    )
    language: Mapped[str] = mapped_column(sa.String(10), default="en")
    evidence_ids: Mapped[list[int]] = mapped_column(sa.JSON, default=list)
    # What the eligibility rules required this message to contain (see services/outreach_rules).
    requirements: Mapped[list[str]] = mapped_column(sa.JSON, default=list)
    # The résumé attached to the email file.
    resume_id: Mapped[int | None] = mapped_column(_fk("resumes.id", "SET NULL"), index=True)
    warnings: Mapped[list[str]] = mapped_column(sa.JSON, default=list, server_default="[]")
    approved_at: Mapped[datetime | None]
    exported_at: Mapped[datetime | None]
    # Set when the user says they sent it themselves.
    sent_at: Mapped[datetime | None] = mapped_column(index=True)
    is_demo: Mapped[bool] = mapped_column(default=False)

    prospect: Mapped[Prospect] = relationship(back_populates="drafts")


class Activity(TimestampMixin, Base):
    """Application tracking timeline."""

    __tablename__ = "activities"

    id: Mapped[int] = mapped_column(primary_key=True)
    prospect_id: Mapped[int | None] = mapped_column(_fk("prospects.id"), index=True)
    campaign_id: Mapped[int | None] = mapped_column(_fk("campaigns.id"), index=True)
    resume_id: Mapped[int | None] = mapped_column(_fk("resumes.id", "SET NULL"), index=True)
    kind: Mapped[ActivityKind] = mapped_column(enum_type(ActivityKind, "activity_kind"))
    description: Mapped[str | None] = mapped_column(sa.Text)
    occurred_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)


class SuppressionEntry(TimestampMixin, Base):
    """Never contact these addresses, domains, organizations or people."""

    __tablename__ = "suppression_entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[SuppressionKind] = mapped_column(enum_type(SuppressionKind, "suppression_kind"))
    value_normalized: Mapped[str] = mapped_column(sa.String(320))
    reason: Mapped[str | None] = mapped_column(sa.String(300))
    expires_at: Mapped[datetime | None]

    __table_args__ = (sa.UniqueConstraint("kind", "value_normalized"),)


class FactEntry(TimestampMixin, Base):
    """A job, project, degree or similar item of the user's history that resumes can draw on."""

    __tablename__ = "fact_entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[int] = mapped_column(_fk("user_profiles.id"), index=True)
    kind: Mapped[FactKind] = mapped_column(enum_type(FactKind, "fact_kind"))
    title: Mapped[str] = mapped_column(sa.String(200))
    organization: Mapped[str | None] = mapped_column(sa.String(200))
    location: Mapped[str | None] = mapped_column(sa.String(120))
    dates_text: Mapped[str | None] = mapped_column(sa.String(80))
    url: Mapped[str | None] = mapped_column(sa.String(URL_LENGTH))
    technologies: Mapped[list[str]] = mapped_column(sa.JSON, default=list)
    source: Mapped[FactSource] = mapped_column(enum_type(FactSource, "fact_source"))
    source_ref: Mapped[str | None] = mapped_column(sa.String(URL_LENGTH))
    status: Mapped[FactStatus] = mapped_column(
        enum_type(FactStatus, "fact_status"), default=FactStatus.SUGGESTED
    )
    edited: Mapped[bool] = mapped_column(default=False)
    sort_order: Mapped[int] = mapped_column(default=0)
    # Normalized kind, title and organization: the same item is never stored twice.
    key: Mapped[str] = mapped_column(sa.String(500))
    is_demo: Mapped[bool] = mapped_column(default=False)

    statements: Mapped[list[FactStatement]] = relationship(
        back_populates="entry", cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (sa.UniqueConstraint("profile_id", "key"),)


class FactStatement(TimestampMixin, Base):
    """One claim about a fact entry (a bullet), with where it came from."""

    __tablename__ = "fact_statements"

    id: Mapped[int] = mapped_column(primary_key=True)
    entry_id: Mapped[int] = mapped_column(_fk("fact_entries.id"), index=True)
    text: Mapped[str] = mapped_column(sa.String(500))
    technologies: Mapped[list[str]] = mapped_column(sa.JSON, default=list)
    source: Mapped[FactSource] = mapped_column(enum_type(FactSource, "fact_source"))
    source_ref: Mapped[str | None] = mapped_column(sa.String(URL_LENGTH))
    source_excerpt: Mapped[str | None] = mapped_column(sa.String(500))
    status: Mapped[FactStatus] = mapped_column(
        enum_type(FactStatus, "fact_status"), default=FactStatus.SUGGESTED
    )
    edited: Mapped[bool] = mapped_column(default=False)
    sort_order: Mapped[int] = mapped_column(default=0)
    # Normalized text: the same statement is never stored twice in one entry.
    key: Mapped[str] = mapped_column(sa.String(500))
    is_demo: Mapped[bool] = mapped_column(default=False)

    entry: Mapped[FactEntry] = relationship(back_populates="statements")

    __table_args__ = (sa.UniqueConstraint("entry_id", "key"),)


class PostingSnapshot(TimestampMixin, Base):
    """The posting text a resume was tailored to, as it was when fetched or pasted."""

    __tablename__ = "posting_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    opportunity_id: Mapped[int] = mapped_column(_fk("opportunities.id"), index=True)
    method: Mapped[SnapshotMethod] = mapped_column(enum_type(SnapshotMethod, "snapshot_method"))
    text: Mapped[str] = mapped_column(sa.Text)
    sha256: Mapped[str] = mapped_column(sa.String(64))
    fetched_at: Mapped[datetime]
    confirmed_open_at: Mapped[datetime | None]
    language: Mapped[ResumeLanguage | None] = mapped_column(
        enum_type(ResumeLanguage, "resume_language")
    )
    is_demo: Mapped[bool] = mapped_column(default=False)


class Resume(TimestampMixin, Base):
    """A resume tailored to one prospect's posting. Versions are numbered per prospect."""

    __tablename__ = "resumes"

    id: Mapped[int] = mapped_column(primary_key=True)
    prospect_id: Mapped[int] = mapped_column(_fk("prospects.id"), index=True)
    snapshot_id: Mapped[int] = mapped_column(_fk("posting_snapshots.id"), index=True)
    version: Mapped[int]
    language: Mapped[ResumeLanguage] = mapped_column(enum_type(ResumeLanguage, "resume_language"))
    status: Mapped[ResumeStatus] = mapped_column(
        enum_type(ResumeStatus, "resume_status"), default=ResumeStatus.DRAFT
    )
    selection: Mapped[dict[str, Any]] = mapped_column(sa.JSON, default=dict)
    requirements: Mapped[list[Any]] = mapped_column(sa.JSON, default=list)
    content: Mapped[dict[str, Any] | None] = mapped_column(sa.JSON)
    writer_run_id: Mapped[int | None] = mapped_column(
        _fk("research_runs.id", "SET NULL"), index=True
    )
    reviewer_run_id: Mapped[int | None] = mapped_column(
        _fk("research_runs.id", "SET NULL"), index=True
    )
    writer_task_id: Mapped[str | None] = mapped_column(sa.String(32))
    # Incremented on every change to content or selection.
    content_version: Mapped[int] = mapped_column(default=0)
    review: Mapped[dict[str, Any] | None] = mapped_column(sa.JSON)
    flags: Mapped[list[Any]] = mapped_column(sa.JSON, default=list)
    tex_sha256: Mapped[str | None] = mapped_column(sa.String(64))
    pdf_pages: Mapped[int | None]
    prepared_at: Mapped[datetime | None]
    is_demo: Mapped[bool] = mapped_column(default=False)

    __table_args__ = (sa.UniqueConstraint("prospect_id", "version"),)


ALL_MODELS = (
    UserProfile,
    Campaign,
    Organization,
    Contact,
    ContactChannel,
    Opportunity,
    Prospect,
    Evidence,
    ResearchRun,
    ProviderUsage,
    Draft,
    Activity,
    SuppressionEntry,
    FactEntry,
    FactStatement,
    PostingSnapshot,
    Resume,
)
