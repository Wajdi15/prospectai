"""Individual outreach drafts. ProspectAI never sends them; the user does.

A draft has two parts:

* the body, which the user edits (written from a template or by the Email Writer agent);
* a closing block added on export: the user's signature and whatever the eligibility rules
  require (an opt-out line, the postal address, where the address was found). It is built
  from current data each time, so it cannot be edited out by accident.

Every step re-runs the eligibility check: a draft is never created, approved or exported for
a channel that is not eligible at that moment. Only one open draft per prospect and channel,
and for a startup or research group only one open message in total (services/direct.py).

No message may name a person who is on the do-not-contact list. Messages to startups and
professors have their own wording, and sentences that need the user's confirmation
(services/direct_text.py).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email import policy
from email.message import EmailMessage
from enum import Enum

import sqlalchemy as sa
from sqlalchemy.orm import Session

from prospectai.db.base import local_day, utcnow
from prospectai.db.enums import (
    DIRECT_KINDS,
    ActivityKind,
    DraftOrigin,
    DraftStatus,
    EligibilityStatus,
    OutreachPurpose,
    ProspectKind,
    ProspectStatus,
)
from prospectai.db.models import (
    Activity,
    Contact,
    ContactChannel,
    Draft,
    Evidence,
    Prospect,
    UserProfile,
)
from prospectai.paths import AppPaths
from prospectai.services import direct
from prospectai.services.direct_text import (
    background_sentence,
    direct_greeting,
    direct_template,
    join_words,
    qualifications_sentence,
    text_warnings,
)
from prospectai.services.draft_attachments import (
    Attachment,
    AttachmentError,
    attachment_line,
    can_attach,
    load_attachment,
    resume_choices,
)
from prospectai.services.eligibility import (
    ChannelEligibility,
    EligibilityChecker,
    ProspectEligibility,
    recheck,
    store,
)
from prospectai.services.named_in_text import ListedInMessage
from prospectai.services.normalize import domain_of, is_valid_email, normalize_name
from prospectai.services.outreach_rules import Requirement
from prospectai.services.preferences import OutreachPreferences
from prospectai.services.profile_service import ProfileService
from prospectai.services.prospect_service import set_status
from prospectai.services.scoring import Terms

MAX_SUBJECT = 200
MAX_BODY = 8000
OPEN_STATUSES = (DraftStatus.DRAFT, DraftStatus.APPROVED, DraftStatus.EXPORTED)
OPT_OUT_LINE = (
    "If you would rather not hear from me again, just reply “no” and I will not write again."
)
AD_LINE = "This is an unsolicited commercial message offering my services."
EARLY_STATUSES = (ProspectStatus.NEW, ProspectStatus.REVIEWING, ProspectStatus.SHORTLISTED)
DRAFT_CHANGED = (
    "This draft was changed since you opened it, for example in another tab. "
    "Read its current text first."
)
CONFIRM_WARNINGS = "Check the marked sentences and confirm that they are right before approving."
NEW_WARNINGS = (
    "There is something new to check in this text. Read the marked sentences and approve it again."
)
# Two steps: who is named, and what to do about it. A result of Claude is not a draft yet.
_NAMED = "This message names {}, who is on your do-not-contact list. {}"
_GREETED = "The greeting can mean {}, who is on your do-not-contact list. {}"
_CHANGE_NAME = "Take the name out, save the text and approve it again."
_CHANGE_GREETING = "Greet somebody else or nobody by name, save the text and approve it again."
# What services/resume/contact.py and services/direct_text.py put in place of a detail.
_REMOVED = re.compile(r"\(\s*(?:address|number|name)\s+removed\s*\)", re.IGNORECASE)
_MARK_IN_TEXT = (
    "This text contains “{}”, which stands for something ProspectAI took out. "
    "Take it out, save the text and approve it again."
)
_MARK_IN_RESULT = (
    "The draft repeats “{}”, which stands for something ProspectAI took out. "
    "Start a new run, or take it out of the result and import it again."
)
_NEW_RESULT = "Start a new run, or take the name out of the result and import it again."
_LINE_BREAKS = re.compile(r"[\r\n\t\v\f\u2028\u2029]+")


class DraftError(ValueError):
    pass


class DraftNotFoundError(DraftError):
    pass


class Unset(Enum):
    """Tells "leave the résumé as it is" apart from None, which means "no résumé"."""

    UNSET = "unset"


UNSET = Unset.UNSET


def one_line(text: str, limit: int) -> str:
    """Header-safe text: no line breaks (no header injection), collapsed spaces."""
    return " ".join(_LINE_BREAKS.sub(" ", text).split())[:limit]


# --- eligibility ----------------------------------------------------------------------------


@dataclass
class DraftTarget:
    prospect: Prospect
    profile: UserProfile | None
    eligibility: ProspectEligibility
    channel: ChannelEligibility


def target(
    session: Session, preferences: OutreachPreferences, prospect_id: int, channel_id: int | None
) -> DraftTarget:
    """Check one prospect and channel now. Raises DraftError unless it is eligible."""
    prospect = session.get(Prospect, prospect_id)
    if prospect is None:
        raise DraftNotFoundError("Prospect not found.")
    profile = ProfileService(session).get()
    checker = EligibilityChecker(session, profile, preferences)
    eligibility = checker.check(prospect)
    store(prospect, eligibility, checker.now)
    channel = eligibility.for_channel(channel_id) if channel_id is not None else None
    if channel is None:
        raise DraftError("This contact channel does not belong to the prospect any more.")
    if channel.status != EligibilityStatus.ELIGIBLE:
        reasons = " ".join(channel.reasons) or "Eligibility is unknown."
        raise DraftError(f"No draft for this channel: {reasons}")
    return DraftTarget(prospect, profile, eligibility, channel)


def open_draft(session: Session, prospect_id: int, channel_id: int) -> Draft | None:
    return session.scalars(
        sa.select(Draft).where(
            Draft.prospect_id == prospect_id,
            Draft.contact_channel_id == channel_id,
            Draft.status.in_(OPEN_STATUSES),
            Draft.sent_at.is_(None),
        )
    ).first()


def ensure_no_open_draft(
    session: Session, prospect: Prospect, channel_id: int, *, exclude_run_id: int | None = None
) -> None:
    """`exclude_run_id` is the run whose result is stored now: it does not wait any more."""
    # The change by store() is flushed first and takes the write lock: two starts never both pass.
    message = direct.open_message(session, prospect, exclude_run_id=exclude_run_id)
    if message is not None:
        raise DraftError(message.reason)
    existing = open_draft(session, prospect.id, channel_id)
    if existing is not None:
        raise DraftError(
            f"There is already an open draft for this channel (draft {existing.id}). "
            "Edit it, or discard it first."
        )


def evidence_ids(session: Session, target: DraftTarget) -> list[int]:
    prospect = target.prospect
    channel = target.channel
    conditions = [direct.channel_evidence(prospect, channel.channel, channel.contact)]
    if prospect.opportunity_id is not None:
        # Without the pages of other channels, and of colleagues in a research group.
        about = (Evidence.contact_id.is_(None), Evidence.contact_channel_id.is_(None))
        conditions.append(sa.and_(Evidence.opportunity_id == prospect.opportunity_id, *about))
    return list(
        session.scalars(sa.select(Evidence.id).where(sa.or_(*conditions)).order_by(Evidence.id))
    )[:50]


# --- text -----------------------------------------------------------------------------------


def greeting(target: DraftTarget) -> str:
    if target.prospect.kind in DIRECT_KINDS:
        return direct_greeting(target)
    contact: Contact | None = target.channel.contact
    if contact is not None:
        return f"Dear {contact.full_name},"
    organization = target.prospect.organization
    if target.prospect.kind == ProspectKind.JOB:
        return "Dear Hiring Manager,"
    # An address of an unknown person is not that of the team either.
    has_team = organization is not None and not target.channel.is_anybodys
    return f"Dear {organization.name} team," if has_team else "Hello,"


def template_text(target: DraftTarget) -> tuple[str, str]:
    """Subject and body from stored facts only: the opportunity, the organization and the
    approved profile. Nothing is guessed; missing facts are simply left out."""
    prospect = target.prospect
    if prospect.kind in DIRECT_KINDS:
        subject, body = direct_template(target)
        return one_line(subject, MAX_SUBJECT), body
    profile = target.profile
    opportunity = prospect.opportunity
    organization = prospect.organization
    org_name = organization.name if organization else "your organization"
    title = opportunity.title if opportunity else org_name
    source = domain_of(opportunity.url) if opportunity and opportunity.url else None
    posting = " ".join(
        part
        for part in (
            opportunity.title if opportunity else "",
            opportunity.description if opportunity else "",
            opportunity.requirements_text if opportunity else "",
        )
        if part
    )
    skills = Terms((profile.skills if profile else None) or []).found_in(posting)[:5]
    about = background_sentence(profile)
    if target.eligibility.purpose == OutreachPurpose.CLIENT:
        services = list((profile.services_offered if profile else None) or [])[:3]
        subject = f"{services[0]} for {org_name}" if services else f"Working with {org_name}"
        where = f", published on {source}" if source else ""
        sentences = [f"I am contacting you about “{title}”{where}.", about]
        if services:
            sentences.append(f"I offer {join_words(services)}.")
        if skills:
            sentences.append(f"You mention {join_words(skills)}, which I work with.")
        ask = "If this is useful, I would be glad to send a short proposal or talk for 15 minutes."
    else:
        if prospect.kind == ProspectKind.JOB:
            subject = f"Application: {title}"
            opening = f"I am writing to apply for the {title} position at {org_name}"
        else:
            subject = f"Inquiry: {title}"
            opening = f"I am writing about “{title}” at {org_name}"
        sentences = [f"{opening}{f', as published on {source}' if source else ''}.", about]
        if skills:
            sentences.append(f"The posting mentions {join_words(skills)}, which I work with.")
        sentences.append(qualifications_sentence(profile))
        ask = "I would be glad to send my CV and to discuss how I could contribute."
    paragraph = " ".join(sentence for sentence in sentences if sentence)
    lines = [greeting(target), "", paragraph, "", ask, "", "Kind regards,"]
    return one_line(subject, MAX_SUBJECT), "\n".join(lines)


def closing_block(draft: Draft, profile: UserProfile | None, source_url: str | None) -> str:
    """Signature and the lines the rules require, rebuilt from current data."""
    requirements = set(draft.requirements or [])
    parts: list[str] = []
    signature = (profile.signature or "").strip() if profile else ""
    name = (profile.display_name or "").strip() if profile else ""
    if signature:
        parts.append(signature)
    elif name:
        parts.append(name)
    if Requirement.POSTAL_ADDRESS in requirements and profile and profile.postal_address:
        parts.append(profile.postal_address.strip())
    notices = []
    if Requirement.AD_NOTICE in requirements:
        notices.append(AD_LINE)
    if Requirement.OPT_OUT in requirements:
        notices.append(OPT_OUT_LINE)
    if Requirement.ADDRESS_SOURCE in requirements and source_url:
        notices.append(f"I found your address on {source_url}")
    text = "\n".join(parts)
    if notices:
        text += ("\n\n" if text else "") + "\n".join(notices)
    if draft.resume_id is not None:
        text += ("\n\n" if text else "") + attachment_line(draft.language)
    return text


def full_text(draft: Draft, profile: UserProfile | None, source_url: str | None) -> str:
    closing = closing_block(draft, profile, source_url)
    body = draft.body.rstrip()
    return f"{body}\n{closing}\n" if closing else f"{body}\n"


def to_eml(recipient: str, subject: str, text: str, attachment: Attachment | None = None) -> bytes:
    """An unsent message for the user's mail program (X-Unsent opens it as a new draft)."""
    if not is_valid_email(recipient):
        raise DraftError("Only email drafts can be saved as an email file.")
    message = EmailMessage(policy=policy.SMTP)
    message["To"] = one_line(recipient, 320)
    message["Subject"] = one_line(subject, MAX_SUBJECT)
    message["X-Unsent"] = "1"
    message.set_content(text)
    if attachment is not None:
        message.add_attachment(
            attachment.content,
            maintype="application",
            subtype="pdf",
            filename=attachment.filename,
        )
    return message.as_bytes()


# --- lifecycle ------------------------------------------------------------------------------


def _listed_in(
    prospect: Prospect, eligibility: ProspectEligibility, channel: ChannelEligibility | None
) -> ListedInMessage:
    greeted = channel.greets if channel else None
    names = [row.name for row in direct.with_university(prospect.organization)]
    return ListedInMessage(
        eligibility.listed_names,
        eligibility.other_names,
        [*names, *(normalize_name(name, strip_legal_suffix=True) for name in names)],
        greeted.full_name if greeted else None,
    )


def warnings_for(prospect: Prospect, draft: Draft, listed: ListedInMessage) -> list[str]:
    """Sentences to confirm. Only without an advertised job must nobody say that there is one."""
    found = listed.warnings(draft.subject, draft.body)
    if prospect.kind not in DIRECT_KINDS:
        return found
    # A résumé can be chosen only where the message can carry one.
    has_file = draft.resume_id is not None
    return [*text_warnings(draft.subject, draft.body, has_file=has_file), *found]


def ensure_nobody_listed_is_named(
    target: DraftTarget, subject: str, body: str, *, is_result: bool = False
) -> None:
    """`is_result`: a text that Claude wrote and that is not stored as a draft yet."""
    listed = _listed_in(target.prospect, target.eligibility, target.channel)
    if name := listed.named(subject, body):
        raise DraftError(_NAMED.format(name, _NEW_RESULT if is_result else _CHANGE_NAME))
    if name := listed.greeted(body):
        raise DraftError(_GREETED.format(name, _NEW_RESULT if is_result else _CHANGE_GREETING))


def ensure_nothing_removed(subject: str, body: str, *, is_result: bool = False) -> None:
    """No message goes out with "(number removed)", which only stands in the tasks for Claude."""
    mark = _REMOVED.search(f"{subject}\n{body}")
    if mark is not None:
        text = _MARK_IN_RESULT if is_result else _MARK_IN_TEXT
        raise DraftError(text.format(" ".join(mark[0].split())))


def _check_warnings(session: Session, target: DraftTarget, draft: Draft) -> None:
    """Refuse a text with a warning that the user cannot have seen, and show it from now on.

    Somebody can be put on the list after the text was read, or approved. The draft becomes a new
    version, so that an open page loads it again.
    """
    listed = _listed_in(target.prospect, target.eligibility, target.channel)
    known, draft.warnings = draft.warnings or [], warnings_for(target.prospect, draft, listed)
    if set(draft.warnings) <= set(known):
        return
    draft.status = DraftStatus.DRAFT
    draft.approved_at = None
    draft.updated_at = max(utcnow(), draft.updated_at + timedelta(microseconds=1))
    session.commit()
    raise DraftError(NEW_WARNINGS)


def get_draft(session: Session, draft_id: int) -> Draft:
    draft = session.get(Draft, draft_id)
    if draft is None:
        raise DraftNotFoundError("Draft not found.")
    return draft


def new_draft(
    session: Session,
    paths: AppPaths,
    target: DraftTarget,
    subject: str,
    body: str,
    *,
    origin: DraftOrigin,
    language: str = "en",
    evidence: list[int] | None = None,
    research_run_id: int | None = None,
) -> Draft:
    channel = target.channel
    choices = []
    if can_attach(target.prospect, channel.channel.value):
        choices = resume_choices(session, paths, target.prospect.id)
    subject, body = one_line(subject, MAX_SUBJECT), body.strip()[:MAX_BODY]
    draft = Draft(
        prospect_id=target.prospect.id,
        contact_channel_id=channel.channel.id,
        research_run_id=research_run_id,
        origin=origin,
        purpose=target.eligibility.purpose,
        recipient=channel.channel.value,
        recipient_name=channel.contact.full_name if channel.contact else None,
        subject=subject,
        body=body,
        language=language,
        resume_id=choices[0].id if choices else None,
        evidence_ids=evidence if evidence is not None else evidence_ids(session, target),
        requirements=[r.value for r in channel.requirements],
        is_demo=target.prospect.is_demo,
    )
    listed = _listed_in(target.prospect, target.eligibility, channel)
    draft.warnings = warnings_for(target.prospect, draft, listed)
    session.add(draft)
    session.flush()
    return draft


def create_template_draft(
    session: Session,
    paths: AppPaths,
    preferences: OutreachPreferences,
    prospect_id: int,
    channel_id: int,
) -> Draft:
    found = target(session, preferences, prospect_id, channel_id)
    ensure_no_open_draft(session, found.prospect, channel_id)
    subject, body = template_text(found)
    draft = new_draft(session, paths, found, subject, body, origin=DraftOrigin.TEMPLATE)
    session.commit()
    return draft


def _ensure_open(draft: Draft) -> None:
    if draft.status == DraftStatus.DISCARDED:
        raise DraftError("This draft was discarded.")
    if draft.sent_at is not None:
        raise DraftError("This draft was already sent.")


def _claim(session: Session, draft: Draft, seen: datetime) -> None:
    """Go on only with the version that the user saw: another tab may have changed it since.

    The comparison is part of the update, so of two requests at the same time one is refused. The
    next version is always a later one, also within the same tick of the clock.
    """
    if draft.updated_at != seen:
        raise DraftError(DRAFT_CHANGED)
    version = max(utcnow(), seen + timedelta(microseconds=1))
    claimed = session.execute(
        sa.update(Draft)
        .where(Draft.id == draft.id, Draft.updated_at == seen)
        .values(updated_at=version)
        .execution_options(synchronize_session=False)
    )
    if claimed.rowcount != 1:
        raise DraftError(DRAFT_CHANGED)
    draft.updated_at = version


def _recheck(session: Session, preferences: OutreachPreferences, draft: Draft) -> DraftTarget:
    _ensure_open(draft)
    found = target(session, preferences, draft.prospect_id, draft.contact_channel_id)
    message = direct.open_message(session, found.prospect, exclude_draft_id=draft.id)
    if message is not None:
        raise DraftError(message.reason)
    ensure_nobody_listed_is_named(found, draft.subject, draft.body)
    ensure_nothing_removed(draft.subject, draft.body)
    # Rules or the profile may have changed since the draft was written.
    draft.requirements = [r.value for r in found.channel.requirements]
    return found


def _check_choice(session: Session, paths: AppPaths, draft: Draft, resume_id: int) -> None:
    prospect = session.get(Prospect, draft.prospect_id)
    if prospect is None or not can_attach(prospect, draft.recipient):
        raise DraftError("Résumés can be attached only to emails to startups and professors.")
    if resume_id not in {resume.id for resume in resume_choices(session, paths, prospect.id)}:
        raise DraftError("Choose a built résumé of this prospect.")


def update_draft(
    session: Session,
    paths: AppPaths,
    draft: Draft,
    seen: datetime,
    subject: str | None = None,
    body: str | None = None,
    resume_id: int | Unset | None = UNSET,
) -> Draft:
    """Save changes to the version that the user saw: `seen` is its `updated_at`."""
    if draft.status == DraftStatus.DISCARDED or draft.sent_at is not None:
        raise DraftError("Sent and discarded drafts cannot be changed.")
    _claim(session, draft, seen)
    if resume_id is not UNSET:
        # Saving the résumé that is already chosen is not a choice: the approval checks it.
        if resume_id is not None and resume_id != draft.resume_id:
            _check_choice(session, paths, draft, resume_id)
        draft.resume_id = resume_id
    if subject is not None:
        cleaned = one_line(subject, MAX_SUBJECT)
        if not cleaned:
            raise DraftError("The subject cannot be empty.")
        draft.subject = cleaned
    if body is not None:
        if not body.strip():
            raise DraftError("The message cannot be empty.")
        draft.body = body.strip()[:MAX_BODY]
    prospect = session.get(Prospect, draft.prospect_id)
    if prospect is not None:
        # The limits of the user's settings do not matter for who is named.
        checker = EligibilityChecker(session, None, OutreachPreferences())
        found = checker.check(prospect)
        channel = found.for_channel(draft.contact_channel_id or -1)
        draft.warnings = warnings_for(prospect, draft, _listed_in(prospect, found, channel))
    # Any change needs a new review before it can be exported.
    draft.status = DraftStatus.DRAFT
    draft.approved_at = None
    session.commit()
    return draft


def _attachment(session: Session, paths: AppPaths, draft: Draft) -> Attachment | None:
    try:
        return load_attachment(session, paths, draft)
    except AttachmentError as exc:
        raise DraftError(str(exc)) from exc


def approve_draft(
    session: Session,
    paths: AppPaths,
    preferences: OutreachPreferences,
    draft: Draft,
    seen: datetime,
    confirm_warnings: bool = False,
) -> Draft:
    """Approve the text and the résumé as they are now, also when they were approved before.

    `seen` is the `updated_at` of the version that the user read. Nothing else is approved.
    The confirmation is not stored: it is for this text, and an edit asks for it again.
    """
    _ensure_open(draft)
    _claim(session, draft, seen)
    found = _recheck(session, preferences, draft)
    _check_warnings(session, found, draft)
    if draft.warnings and not confirm_warnings:
        raise DraftError(CONFIRM_WARNINGS)
    draft.status = DraftStatus.APPROVED
    draft.approved_at = utcnow()
    _attachment(session, paths, draft)
    session.commit()
    return draft


@dataclass
class ExportedDraft:
    recipient: str
    subject: str
    text: str
    is_email: bool
    attachment: Attachment | None = None


def export_draft(
    session: Session, paths: AppPaths, preferences: OutreachPreferences, draft: Draft
) -> ExportedDraft:
    """The final text for copying or an email file. Only for reviewed, eligible drafts."""
    if draft.status not in (DraftStatus.APPROVED, DraftStatus.EXPORTED):
        raise DraftError("Review and approve the draft first.")
    found = _recheck(session, preferences, draft)
    _check_warnings(session, found, draft)
    channel = found.channel.channel
    # Before the status changes: a résumé that cannot be attached leaves the draft as it was.
    attachment = _attachment(session, paths, draft)
    text = full_text(draft, found.profile, channel.source_url)
    draft.status = DraftStatus.EXPORTED
    draft.exported_at = utcnow()
    session.commit()
    return ExportedDraft(
        channel.value, draft.subject, text, found.channel.form == "email", attachment
    )


def mark_sent(
    session: Session,
    preferences: OutreachPreferences,
    draft: Draft,
    sent_at: datetime | None = None,
) -> Draft:
    """Record that the user sent the message themselves.

    They choose a day, not a time, so days are compared. The time of day is only what the page
    fills in: it is moved to between the writing of the draft and now.
    """
    if draft.status != DraftStatus.EXPORTED:
        raise DraftError("Copy or download the draft before marking it as sent.")
    if draft.sent_at is not None:
        raise DraftError("This draft is already marked as sent.")
    when = now = utcnow()
    if sent_at is not None:
        # Windows knows no local time for years like 0202, which a date field can send.
        near = timedelta(days=2)
        day = local_day(min(max(sent_at, draft.created_at - near), now + near))
        if day > local_day(now):
            raise DraftError("The sent date cannot be in the future.")
        if day < local_day(draft.created_at):
            raise DraftError("The sent date cannot be before the draft was written.")
        when = min(max(sent_at, draft.created_at), now).astimezone(UTC)
    prospect = session.get(Prospect, draft.prospect_id)
    if prospect is None:  # pragma: no cover - drafts are deleted with their prospect
        raise DraftNotFoundError("Prospect not found.")
    draft.sent_at = when
    channel = session.get(ContactChannel, draft.contact_channel_id or -1)
    application = draft.purpose == OutreachPurpose.APPLICATION
    session.add(
        Activity(
            prospect_id=prospect.id,
            campaign_id=prospect.campaign_id,
            kind=ActivityKind.APPLICATION_SUBMITTED
            if application
            else ActivityKind.MESSAGE_SENT_MANUALLY,
            description=f"Sent by you: “{draft.subject}”"
            + (f" to {channel.value}" if channel else ""),
            occurred_at=when,
            resume_id=draft.resume_id,
        )
    )
    if prospect.status in EARLY_STATUSES:
        set_status(
            session,
            prospect,
            ProspectStatus.APPLIED if application else ProspectStatus.CONTACTED,
        )
    profile = ProfileService(session).get()
    session.flush()
    # The waiting period starts for every prospect of the organization, not only for this one.
    # At a university other groups can show the address of the same professor.
    organization = prospect.organization
    if organization is not None:
        place = organization.parent_id or organization.id
        recheck(session, profile, preferences, organization_id=place)
    else:
        recheck(session, profile, preferences, prospect_ids=[prospect.id])
    session.commit()
    return draft


def discard_draft(session: Session, draft: Draft) -> Draft:
    if draft.sent_at is not None:
        raise DraftError("A sent draft is kept as a record and cannot be discarded.")
    draft.status = DraftStatus.DISCARDED
    session.commit()
    return draft
