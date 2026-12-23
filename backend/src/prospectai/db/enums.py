"""Enumerations shared by models, schemas and services."""

from enum import StrEnum


class ClaudeMode(StrEnum):
    COWORK = "cowork"
    CLAUDE_CODE = "claude_code"
    MANUAL = "manual"


class ProspectKind(StrEnum):
    JOB = "job"
    CLIENT = "client"
    RESEARCH = "research"
    STARTUP = "startup"
    PROFESSOR = "professor"


# Written to without an advertised job: there is a growth sign or research work instead.
DIRECT_KINDS = frozenset({ProspectKind.STARTUP, ProspectKind.PROFESSOR})


class CampaignKind(StrEnum):
    JOB = "job"
    CLIENT = "client"
    RESEARCH = "research"
    STARTUP = "startup"
    PROFESSOR = "professor"
    MIXED = "mixed"


class CampaignStatus(StrEnum):
    ACTIVE = "active"
    PAUSED = "paused"
    ARCHIVED = "archived"


class OrganizationType(StrEnum):
    COMPANY = "company"
    UNIVERSITY = "university"
    RESEARCH_INSTITUTE = "research_institute"
    PUBLIC_BODY = "public_body"
    NONPROFIT = "nonprofit"
    # A research group or chair inside a university (see Organization.parent_id).
    RESEARCH_GROUP = "research_group"
    OTHER = "other"


class ChannelType(StrEnum):
    """How a contact channel is known. Never guessed: every channel has a source URL."""

    PUBLISHED_PROFESSIONAL_EMAIL = "published_professional_email"
    PUBLISHED_ORGANIZATIONAL_EMAIL = "published_organizational_email"
    VERIFIED_EMAIL = "verified_email"
    UNVERIFIED_EMAIL = "unverified_email"
    APPLICATION_URL = "application_url"
    BUSINESS_PHONE = "business_phone"
    CONTACT_FORM = "contact_form"


class VerificationStatus(StrEnum):
    """Result of the last deliverability check of an email address.

    A check says whether a mail server accepts the address. It never proves who reads it,
    and an MX record alone is never treated as proof that a mailbox exists.
    """

    NOT_CHECKED = "not_checked"
    DELIVERABLE = "deliverable"
    RISKY = "risky"  # accept-all / catch-all domains, temporary failures
    UNDELIVERABLE = "undeliverable"
    UNKNOWN = "unknown"


class RemotePolicy(StrEnum):
    ONSITE = "onsite"
    HYBRID = "hybrid"
    REMOTE = "remote"
    UNKNOWN = "unknown"


class ProspectStatus(StrEnum):
    NEW = "new"
    REVIEWING = "reviewing"
    SHORTLISTED = "shortlisted"
    CONTACTED = "contacted"
    APPLIED = "applied"
    INTERVIEWING = "interviewing"
    OFFER = "offer"
    REJECTED = "rejected"
    ARCHIVED = "archived"


class EligibilityStatus(StrEnum):
    UNKNOWN = "unknown"
    ELIGIBLE = "eligible"
    INELIGIBLE = "ineligible"


class SourceType(StrEnum):
    OFFICIAL_WEBSITE = "official_website"
    JOB_BOARD_API = "job_board_api"
    COMPANY_REGISTRY = "company_registry"
    RESEARCH_DATABASE = "research_database"
    PUBLIC_DATASET = "public_dataset"
    WEB_SEARCH = "web_search"
    CONTACT_PROVIDER = "contact_provider"
    MANUAL = "manual"


class ResearchMode(StrEnum):
    COWORK = "cowork"
    CLAUDE_CODE = "claude_code"
    MANUAL = "manual"
    ADAPTER = "adapter"


class ResearchAgent(StrEnum):
    JOB_HUNTER = "job_hunter"
    CLIENT_HUNTER = "client_hunter"
    RESEARCH_HUNTER = "research_hunter"
    COMPANY_RESEARCHER = "company_researcher"
    PROSPECT_REVIEWER = "prospect_reviewer"
    EMAIL_WRITER = "email_writer"
    RESUME_WRITER = "resume_writer"
    RESUME_REVIEWER = "resume_reviewer"
    STARTUP_HUNTER = "startup_hunter"
    PROFESSOR_HUNTER = "professor_hunter"


class ResearchRunStatus(StrEnum):
    PENDING = "pending"
    EXPORTED = "exported"
    RUNNING = "running"
    IMPORTED = "imported"
    FAILED = "failed"
    CANCELLED = "cancelled"


class QuotaPeriod(StrEnum):
    DAY = "day"
    MONTH = "month"
    TOTAL = "total"


class DraftStatus(StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"
    EXPORTED = "exported"
    DISCARDED = "discarded"


class DraftOrigin(StrEnum):
    TEMPLATE = "template"  # filled in locally from stored facts only
    CLAUDE = "claude"  # written by the Email Writer agent, then checked locally


class OutreachPurpose(StrEnum):
    APPLICATION = "application"  # job or research application or inquiry
    CLIENT = "client"  # unsolicited commercial message offering services


class ActivityKind(StrEnum):
    CREATED = "created"
    STATUS_CHANGE = "status_change"
    NOTE = "note"
    APPLICATION_SUBMITTED = "application_submitted"
    MESSAGE_SENT_MANUALLY = "message_sent_manually"
    REPLY_RECEIVED = "reply_received"
    INTERVIEW = "interview"
    FOLLOW_UP_DUE = "follow_up_due"
    RESUME_PREPARED = "resume_prepared"


class SuppressionKind(StrEnum):
    EMAIL = "email"
    DOMAIN = "domain"
    ORGANIZATION = "organization"
    CONTACT = "contact"


class WorkAuthorization(StrEnum):
    """Entered by the user per country. Never inferred: the default is UNKNOWN."""

    CITIZEN = "citizen"
    PERMANENT_RESIDENT = "permanent_resident"
    WORK_PERMIT = "work_permit"
    REQUIRES_SPONSORSHIP = "requires_sponsorship"
    NOT_AUTHORIZED = "not_authorized"
    UNKNOWN = "unknown"


class QualificationKind(StrEnum):
    EDUCATION = "education"
    CERTIFICATION = "certification"
    LANGUAGE = "language"
    EXPERIENCE = "experience"


class FactKind(StrEnum):
    JOB = "job"
    PROJECT = "project"
    EDUCATION = "education"
    CERTIFICATION = "certification"
    OTHER = "other"


class FactSource(StrEnum):
    CV = "cv"
    GITHUB = "github"
    PORTFOLIO = "portfolio"
    MANUAL = "manual"


class FactStatus(StrEnum):
    SUGGESTED = "suggested"
    APPROVED = "approved"
    REJECTED = "rejected"


class ResumeStatus(StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"
    PREPARED = "prepared"
    DISCARDED = "discarded"


class SnapshotMethod(StrEnum):
    PAGE = "page"
    STORED = "stored"
    ORGANIZATION_PAGES = "organization_pages"


class ResumeLanguage(StrEnum):
    EN = "en"
    FR = "fr"
    DE = "de"


class ApplicationPolicy(StrEnum):
    """What a page says about unsolicited applications. Empty when it says nothing."""

    EMAIL_OK = "email_ok"
    PAGE_ONLY = "page_only"
    NO_UNSOLICITED = "no_unsolicited"


class SignalType(StrEnum):
    """Why a startup or a group is worth writing to now."""

    FUNDING = "funding"
    LAUNCH = "launch"
    GROWING_TEAM = "growing_team"
    PUBLICATION = "publication"
    PROJECT = "project"


class WantedPosition(StrEnum):
    """What the user asks for in a message that answers no advertisement."""

    JUNIOR_JOB = "junior_job"
    ANY_SOFTWARE = "any_software"
    INTERNSHIP = "internship"
    DOCTORATE = "doctorate"
    RESEARCH_JOB = "research_job"
    RESEARCH_STAY = "research_stay"
