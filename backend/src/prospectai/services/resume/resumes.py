"""Résumé lifecycle: start, edit, import Claude's result, approve, build and discard.

Every function here commits. Content, selection and language changes increment
`content_version`, which is how a writer run that started before an edit is recognised as
stale. Claude's result and the user's edits are untrusted until they pass the checks.
"""

from __future__ import annotations

import subprocess
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from prospectai.db.base import utcnow
from prospectai.db.enums import (
    DIRECT_KINDS,
    ActivityKind,
    FactKind,
    ProspectKind,
    ResearchRunStatus,
    ResumeStatus,
    SnapshotMethod,
)
from prospectai.db.models import (
    Activity,
    FactEntry,
    FactStatement,
    PostingSnapshot,
    Prospect,
    ResearchRun,
    Resume,
    UserProfile,
)
from prospectai.logging_setup import redact
from prospectai.paths import AppPaths
from prospectai.schemas.direct import read_request, read_signal
from prospectai.schemas.resume import (
    ResumeContent,
    ResumeResult,
    ResumeSelection,
    ResumeTask,
    ResumeUpdate,
)
from prospectai.services.http_client import SafeHttpClient
from prospectai.services.normalize import sha256_text
from prospectai.services.preferences import ResumePreferences
from prospectai.services.profile_service import ProfileService
from prospectai.services.research_fields import field_terms
from prospectai.services.research_import import mark_failed
from prospectai.services.resume import build
from prospectai.services.resume.checks import (
    ContentReview,
    check_result,
    review_content,
    to_content,
)
from prospectai.services.resume.facts import (
    approved_entries,
    approved_skills,
    approved_statements,
)
from prospectai.services.resume.latex import entry_line, fill_template, render_blocks
from prospectai.services.resume.organization_copy import organization_copy
from prospectai.services.resume.postings import PostingError, confirm_open, recheck_posting
from prospectai.services.resume.requirements import (
    Requirement,
    detect_language,
    extract_requirements,
    organization_topics,
    title_terms,
)
from prospectai.services.resume.review import STALE_MESSAGE, blocks_approval
from prospectai.services.resume.selection import select_facts
from prospectai.services.resume.template import (
    TEMPLATE_BLOCKS,
    check_template,
    read_main,
    template_info,
)
from prospectai.services.resume.writer import (
    ResumeError,
    _blocks,
    back_to_draft,
    known_addresses,
    open_run,
    resume_task,
)
from prospectai.services.robots import RobotsCache

__all__ = [
    "REWORDED_MESSAGE",
    "ResumeError",
    "ResumeNotFoundError",
    "approve_resume",
    "build_resume",
    "discard_resume",
    "get_resume",
    "import_writer_result",
    "needs_confirmation",
    "outdated_facts",
    "start_resume",
    "update_resume",
]


class ResumeNotFoundError(ResumeError):
    pass


def get_resume(session: Session, resume_id: int) -> Resume:
    resume = session.get(Resume, resume_id)
    if resume is None:
        raise ResumeNotFoundError("Résumé not found.")
    return resume


def _profile(session: Session):
    profile = ProfileService(session).get()
    if profile is None:
        raise ResumeError("Finish onboarding first.")
    return profile


def _editable(resume: Resume) -> None:
    if resume.status == ResumeStatus.DISCARDED:
        raise ResumeError("This résumé was discarded.")


def needs_confirmation(prospect: Prospect | None, snapshot: PostingSnapshot) -> bool:
    """Whether the user must first say that the posting is still open.

    Startups and professors advertise no job, so there is nothing that could be closed.
    """
    if prospect is not None and prospect.kind in DIRECT_KINDS:
        return False
    return snapshot.method == SnapshotMethod.STORED and snapshot.confirmed_open_at is None


DELETED_MESSAGE = "This prospect was deleted while its pages were read."


def _refuse_deleted(session: Session, prospect_id: int, opportunity_id: int | None) -> None:
    current = sa.select(Prospect.opportunity_id).where(Prospect.id == prospect_id)
    if session.execute(current).first() != (opportunity_id,):
        raise ResumeNotFoundError(DELETED_MESSAGE)


def _topic_terms(prospect: Prospect) -> list[str]:
    """What to look for on a group's pages: many of them name no technology at all."""
    if prospect.kind != ProspectKind.PROFESSOR or prospect.opportunity is None:
        return []
    request, work = read_request(prospect), read_signal(prospect.opportunity)
    title = work.title if work else prospect.opportunity.title
    return [*field_terms(request.fields if request else []), *title_terms(title)]


def _read_source(
    session: Session, http: SafeHttpClient, robots: RobotsCache, prospect: Prospect, now: datetime
) -> tuple[PostingSnapshot, list[Requirement]]:
    """The text the résumé is tailored to, and what it asks for or is about.

    Reading pages takes seconds. Nothing may be changed before, or the database would be locked
    for that long, and the prospect may be gone afterwards.
    """
    prospect_id, opportunity_id = prospect.id, prospect.opportunity_id
    try:
        if prospect.kind in DIRECT_KINDS:
            terms, known = _topic_terms(prospect), known_addresses(session, prospect)
            snapshot = organization_copy(session, http, robots, prospect, now=now)
            found = organization_topics(snapshot.text, terms, known)
        else:
            if prospect.opportunity is None:
                raise ResumeError("This prospect has no posting to tailor a résumé to.")
            snapshot = recheck_posting(
                session, http, robots, prospect.opportunity, now=now
            ).snapshot
            found = extract_requirements(snapshot.text)
    except PostingError as exc:
        raise ResumeError(str(exc)) from exc
    except (IntegrityError, StaleDataError):
        session.rollback()
        _refuse_deleted(session, prospect_id, opportunity_id)
        raise
    _refuse_deleted(session, prospect_id, opportunity_id)
    return snapshot, found


def start_resume(
    session: Session,
    paths: AppPaths,
    http: SafeHttpClient,
    robots: RobotsCache,
    prospect_id: int,
    *,
    now: datetime,
) -> Resume:
    prospect = session.get(Prospect, prospect_id)
    if prospect is None:
        raise ResumeNotFoundError("Prospect not found.")
    if prospect.kind == ProspectKind.CLIENT:
        raise ResumeError(
            "Résumés are only written for job, research, startup and professor prospects."
        )
    profile = _profile(session)
    snapshot, requirements = _read_source(session, http, robots, prospect, now)
    language = detect_language(snapshot.text)
    snapshot.language = language
    # A demo résumé uses only demo facts, a real one only real facts.
    is_demo = prospect.is_demo or snapshot.is_demo

    education: list[FactEntry] = []
    if "education" in _blocks(paths):
        education = [
            entry
            for entry in approved_entries(session, profile.id, demo=is_demo).values()
            if entry.kind in (FactKind.EDUCATION, FactKind.CERTIFICATION)
        ]
    chosen = select_facts(
        approved_statements(session, profile.id, demo=is_demo),
        requirements,
        education_entries=education,
    )
    latest = session.scalar(
        sa.select(sa.func.max(Resume.version)).where(Resume.prospect_id == prospect.id)
    )
    resume = Resume(
        prospect_id=prospect.id,
        snapshot_id=snapshot.id,
        version=(latest or 0) + 1,
        language=language,
        status=ResumeStatus.DRAFT,
        selection={"entry_ids": chosen.entry_ids, "statement_ids": chosen.statement_ids},
        requirements=[{"kind": item.kind, "text": item.text} for item in requirements],
        content_version=0,
        flags=[],
        is_demo=is_demo,
    )
    session.add(resume)
    session.commit()
    return resume


# --- editing --------------------------------------------------------------------------------


@dataclass
class _Facts:
    """The approved facts a résumé may use now (same profile, demo or real like the résumé)."""

    entries: dict[int, FactEntry]
    statements: dict[int, FactStatement]


def _facts(session: Session, profile_id: int, *, demo: bool) -> _Facts:
    return _Facts(
        approved_entries(session, profile_id, demo=demo),
        {s.id: s for s in approved_statements(session, profile_id, demo=demo)},
    )


def _pruned(facts: _Facts, selection: ResumeSelection) -> dict[str, list[int]]:
    """The selection without facts that are no longer approved (they are dropped silently)."""
    return {
        "entry_ids": list(dict.fromkeys(i for i in selection.entry_ids if i in facts.entries)),
        "statement_ids": list(
            dict.fromkeys(i for i in selection.statement_ids if i in facts.statements)
        ),
    }


def _cited(content: ResumeContent | None) -> tuple[set[int], set[int]]:
    """Entry ids and statement ids the content uses."""
    if content is None:
        return set(), set()
    statements = set(content.summary.statement_ids) if content.summary else set()
    for item in content.entries:
        for bullet in item.bullets:
            statements.update(bullet.statement_ids)
    return {item.entry_id for item in content.entries}, statements


def _user_content(
    session: Session, facts: _Facts, new: ResumeContent, previous: ResumeContent | None
) -> ResumeContent:
    """Check the user's content. Raises on structural errors.

    A fact that was cited before and is no longer approved (rejected, deleted, its entry
    rejected) stays and is flagged as stale, so the rest of the résumé can still be edited.
    A new citation must be an approved fact of the bullet's own entry.
    """
    entries, statements = facts.entries, facts.statements
    old_entries, old_statements = _cited(previous)
    known: set[tuple[str, tuple[int, ...]]] = set()
    origins: dict[tuple[str, tuple[int, ...]], str] = {}
    if previous is not None:
        for item in previous.entries:
            for bullet in item.bullets:
                key = (bullet.text, tuple(bullet.statement_ids))
                known.add(key)
                origins[key] = bullet.origin
    summary_origin: tuple[str, tuple[int, ...], str] | None = None
    if previous is not None and previous.summary is not None:
        old = previous.summary
        summary_origin = (old.text, tuple(old.statement_ids), old.origin)

    content = new.model_copy(deep=True)
    if content.summary is not None:
        summary = content.summary
        if not summary.statement_ids:
            raise ResumeError("The summary must cite at least one fact.")
        for statement_id in summary.statement_ids:
            if statement_id not in statements and statement_id not in old_statements:
                raise ResumeError(
                    f"The summary cites statement {statement_id}, which is not approved."
                )
        same = summary_origin is not None and summary_origin[:2] == (
            summary.text,
            tuple(summary.statement_ids),
        )
        summary.origin = summary_origin[2] if same and summary_origin else "user"  # type: ignore[assignment]
        if not same and not any(i in statements for i in summary.statement_ids):
            raise ResumeError("The summary must cite at least one approved fact.")
    for item in content.entries:
        if item.entry_id not in entries and item.entry_id not in old_entries:
            raise ResumeError(f"Entry {item.entry_id} is not an approved fact.")
        for number, bullet in enumerate(item.bullets, 1):
            if not bullet.statement_ids:
                raise ResumeError(f"Entry {item.entry_id}, bullet {number} cites no fact.")
            for statement_id in bullet.statement_ids:
                statement = statements.get(statement_id)
                if statement is not None and statement.entry_id == item.entry_id:
                    continue
                stale = statement is None and statement_id in old_statements
                current = session.get(FactStatement, statement_id) if stale else None
                if not stale or (current is not None and current.entry_id != item.entry_id):
                    raise ResumeError(
                        f"Entry {item.entry_id}, bullet {number} cites statement "
                        f"{statement_id}, which is not an approved fact of this entry."
                    )
            key = (bullet.text, tuple(bullet.statement_ids))
            bullet.origin = origins[key] if key in known else "user"  # type: ignore[assignment]
    return content


def update_resume(
    session: Session, resume: Resume, data: ResumeUpdate, *, now: datetime | None = None
) -> Resume:
    _editable(resume)
    profile = _profile(session)
    facts = _facts(session, profile.id, demo=resume.is_demo)
    # Validate everything first; nothing is touched when a check fails.
    content: ResumeContent | None = None
    if data.content is not None:
        previous = ResumeContent.model_validate(resume.content) if resume.content else None
        content = _user_content(session, facts, data.content, previous)

    changed = False
    if data.language is not None and data.language != resume.language:
        resume.language = data.language
        snapshot = session.get(PostingSnapshot, resume.snapshot_id)
        if snapshot is not None:
            snapshot.language = data.language
        changed = True
    if data.selection is not None:
        resume.selection = _pruned(facts, data.selection)
        changed = True
    if content is not None:
        resume.content = content.model_dump()
        resume.flags = _review(
            session, profile, resume, content, facts, list(TEMPLATE_BLOCKS)
        ).flags
        resume.review = None
        changed = True
    if data.confirm_open:
        snapshot = session.get(PostingSnapshot, resume.snapshot_id)
        if snapshot is not None:
            confirm_open(session, snapshot, now or utcnow())

    if changed:
        resume.content_version += 1
        back_to_draft(resume)
    session.commit()
    return resume


def _compared(
    session: Session, content: ResumeContent, facts: _Facts, blocks: list[str]
) -> ContentReview:
    ids = [item.entry_id for item in content.entries]
    names = {
        entry.id: entry.title
        for entry in session.scalars(sa.select(FactEntry).where(FactEntry.id.in_(ids)))
    }
    return review_content(content, facts.entries, facts.statements, names=names, blocks=blocks)


def _review(
    session: Session,
    profile: UserProfile,
    resume: Resume,
    content: ResumeContent,
    facts: _Facts,
    blocks: list[str],
) -> ContentReview:
    """Content checked against the current facts; flags include skills that are not known."""
    review = _compared(session, content, facts, blocks)
    known = approved_skills(session, profile, demo=resume.is_demo)
    review.flags += [
        {"kind": "skill", "value": skill}
        for skill in content.skills
        if skill.casefold() not in known
    ]
    return review


# --- Claude's result ------------------------------------------------------------------------

FACT_CHANGED_MESSAGE = "A fact used by this run changed after it started. Start a new writer run."


def _facts_changed(task: ResumeTask, result: ResumeResult, facts: _Facts) -> bool:
    """True when a fact or entry the result cites is no longer what the task showed Claude."""
    ids = task.id_map
    task_entries = {entry.id: entry for entry in task.entries}
    task_facts = {fact.id: fact for fact in task.facts}
    cited: set[str] = set(result.summary.facts) if result.summary else set()
    for item in result.entries:
        entry = facts.entries.get(ids[item.entry])
        if entry is None or str(entry.kind) != task_entries[item.entry].kind:
            return True
        for bullet in item.bullets:
            cited.update(bullet.facts)
    for row in result.coverage:
        cited.update(row.facts)
    for local in cited:
        fact = task_facts[local]
        statement = facts.statements.get(ids[local])
        if (
            statement is None
            or statement.text != fact.text
            or statement.entry_id != ids[fact.entry]
        ):
            return True
    return False


def _fail_run(session: Session, run: ResearchRun, message: str) -> ResumeError:
    mark_failed(session, run, message)
    return ResumeError(message)


def import_writer_result(
    session: Session, run: ResearchRun, data: dict[str, Any]
) -> tuple[int, str]:
    """Store Claude's résumé. Returns (résumé id, message). Commits."""
    if run.status == ResearchRunStatus.IMPORTED:
        raise ResumeError("This run was already imported. Start a new writer run instead.")
    if run.status == ResearchRunStatus.CANCELLED:
        raise ResumeError("This run was cancelled.")
    task = resume_task(run)
    resume = session.get(Resume, task.resume_id)
    if resume is None:
        raise _fail_run(session, run, "The résumé of this run no longer exists.")
    if resume.status == ResumeStatus.DISCARDED:
        raise _fail_run(session, run, "This résumé was discarded.")
    if task.task_id != resume.writer_task_id or task.content_version != resume.content_version:
        raise _fail_run(session, run, STALE_MESSAGE)
    try:
        result = ResumeResult.model_validate(data)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(part) for part in first.get("loc", ()))
        raise _fail_run(
            session, run, f"Invalid résumé result: {where}: {first.get('msg')}"
        ) from exc

    profile = _profile(session)
    reasons = check_result(result, task, approved_skills(session, profile, demo=resume.is_demo))
    if reasons:
        raise _fail_run(session, run, " ".join(reasons))
    if result.status == "declined":
        reason = result.decline_reason or "no reason given"
        raise _fail_run(session, run, f"Claude declined: {reason}")
    facts = _facts(session, profile.id, demo=resume.is_demo)
    if _facts_changed(task, result, facts):
        raise _fail_run(session, run, FACT_CHANGED_MESSAGE)

    resume.content = to_content(result, task, facts.entries).model_dump()
    resume.flags = []
    resume.review = None
    resume.content_version += 1
    back_to_draft(resume)
    run.status = ResearchRunStatus.IMPORTED
    run.imported_count = 1
    run.duplicate_count = 0
    run.rejected_count = 0
    run.import_report = [
        {
            "index": 0,
            "title": f"Résumé {resume.id}",
            "outcome": "imported",
            "reason": None,
            "warnings": [],
        }
    ]
    run.error_message = None
    run.finished_at = utcnow()
    session.commit()
    return resume.id, "Résumé saved. Review it before you approve it."


# --- approve, build, discard ----------------------------------------------------------------


def _refuse_problems(session: Session, resume: Resume, review: ContentReview, verb: str) -> None:
    """Store the recomputed flags; refuse when a bullet rests on facts that changed."""
    if review.problems:
        session.commit()
        raise ResumeError(f"Fix these before you {verb}: " + " ".join(review.problems))


BUILD_CHANGED_MESSAGE = "The résumé changed while it was being built. Build it again."
REWORDED_MESSAGE = (
    "A fact used in this résumé changed after it was built. Check the résumé and build it again."
)
FILES_NOT_SAVED_MESSAGE = (
    "The résumé files could not be saved. Close any program that has them open and build again."
)


def _refuse_open_run(session: Session, resume: Resume, verb: str) -> None:
    waiting = open_run(session, resume)
    if waiting is not None:
        raise ResumeError(
            f"Wait for research run {waiting.id} to finish, or cancel it, before you {verb}."
        )


def approve_resume(session: Session, resume: Resume, *, paths: AppPaths | None = None) -> Resume:
    """Approve a draft after checking it against the facts as they are now.

    `paths` gives the template whose blocks must show every entry (all blocks without one).
    """
    _editable(resume)
    if resume.status != ResumeStatus.DRAFT:
        raise ResumeError("Only a draft résumé can be approved.")
    if not resume.content:
        raise ResumeError("There is no content to approve yet. Write the résumé first.")
    snapshot = session.get(PostingSnapshot, resume.snapshot_id)
    if snapshot is not None and needs_confirmation(
        session.get(Prospect, resume.prospect_id), snapshot
    ):
        raise ResumeError("Confirm that the posting is still open before you approve.")
    _refuse_open_run(session, resume, "approve")
    if blocks_approval(resume):
        raise ResumeError("The review found unsupported claims. Fix or remove them first.")
    profile = _profile(session)
    content = ResumeContent.model_validate(resume.content)
    blocks = _blocks(paths) if paths is not None else list(TEMPLATE_BLOCKS)
    review = _review(
        session, profile, resume, content, _facts(session, profile.id, demo=resume.is_demo), blocks
    )
    resume.flags = review.flags
    _refuse_problems(session, resume, review, "approve")
    resume.status = ResumeStatus.APPROVED
    session.commit()
    return resume


def _set_build_flags(resume: Resume, messages: list[str], kept: list[dict] | None = None) -> None:
    if kept is None:
        kept = [flag for flag in resume.flags or [] if flag.get("kind") != "build"]
    resume.flags = [*kept, *({"kind": "build", "message": text} for text in messages)]


def build_resume(
    session: Session,
    paths: AppPaths,
    prefs: ResumePreferences,
    resume: Resume,
    *,
    runner: Any = subprocess.run,
) -> Resume:
    _editable(resume)
    if resume.status not in (ResumeStatus.APPROVED, ResumeStatus.PREPARED):
        raise ResumeError("Approve the résumé before you build it.")
    if not resume.content:
        raise ResumeError("There is no content to build.")
    if template_info(paths) is None:
        raise ResumeError("Upload a résumé template first.")
    _refuse_open_run(session, resume, "build")
    if blocks_approval(resume):
        raise ResumeError("The review found unsupported claims. Fix or remove them first.")

    content_flags: list[dict] | None = None

    def not_built(messages: list[str]) -> Resume:
        _set_build_flags(resume, messages, content_flags)
        resume.status = ResumeStatus.APPROVED
        resume.tex_sha256 = None
        resume.pdf_pages = None
        resume.prepared_at = None
        session.commit()
        return resume

    checked = check_template(paths)
    if not checked.ok:
        return not_built([problem.message for problem in checked.problems])

    # Every entry and citation is checked against the facts as they are now, and nothing is
    # dropped while rendering: an entry the template cannot show stops the build.
    profile = _profile(session)
    content = ResumeContent.model_validate(resume.content)
    facts = _facts(session, profile.id, demo=resume.is_demo)
    review = _review(session, profile, resume, content, facts, checked.blocks)
    content_flags = review.flags
    last_build = [flag for flag in resume.flags or [] if flag.get("kind") == "build"]
    resume.flags = content_flags
    _refuse_problems(session, resume, review, "build")

    titles = prefs.section_titles.get(resume.language, {})
    filled = render_blocks(content, facts.entries, resume.language, titles, checked.blocks)
    tex = fill_template(read_main(paths), filled)

    # The engine can run for a minute. Hold no write lock meanwhile, and afterwards store the
    # outcome only if nobody edited, approved or discarded the résumé in the meantime.
    # The problems of the last build stay until this one is stored.
    resume.flags = [*content_flags, *last_build]
    seen = (resume.id, resume.content_version, resume.status)
    version, language = resume.version, resume.language
    # As they were checked above: one that changes from here on makes the PDF outdated.
    _, cited = _cited(content)
    texts = {id_: facts.statements[id_].text for id_ in sorted(cited)}
    session.commit()
    result = build.compile_tex(paths, tex, prefs, runner=runner)

    no_engine = not result.ok and result.message == build.NO_ENGINE_MESSAGE
    problems: list[str] = []
    if not no_engine and not result.ok:
        problems = [result.message]
    elif result.ok and (result.pages or 0) > prefs.page_limit:
        problems = [f"The résumé has {result.pages} pages; the limit is {prefs.page_limit}."]
    # The engine's log is shown with the problem; it was redacted when it was read.
    log = redact(result.log_excerpt.strip())
    flags = [
        *content_flags,
        *({"kind": "build", "message": text, "log": log} for text in problems),
    ]
    if problems:
        values: dict[str, Any] = {"status": ResumeStatus.APPROVED, "prepared_at": None}
        values |= {"tex_sha256": None, "pdf_pages": None}
    else:
        values = {"status": ResumeStatus.PREPARED, "prepared_at": utcnow()}
        values |= {"tex_sha256": sha256_text(tex), "pdf_pages": result.pages}
    stored_tex = session.scalar(sa.select(Resume.tex_sha256).where(Resume.id == seen[0]))
    stored = session.execute(
        sa.update(Resume)
        .where(Resume.id == seen[0], Resume.content_version == seen[1], Resume.status == seen[2])
        .values(flags=flags, **values)
        .execution_options(synchronize_session=False)
    )
    if stored.rowcount != 1:
        session.rollback()
        session.refresh(resume)
        raise ResumeError(BUILD_CHANGED_MESSAGE)

    def store() -> None:
        if not problems and seen[2] != ResumeStatus.PREPARED:
            prospect = session.get(Prospect, resume.prospect_id)
            session.add(
                Activity(
                    prospect_id=resume.prospect_id,
                    campaign_id=prospect.campaign_id if prospect else None,
                    resume_id=seen[0],
                    kind=ActivityKind.RESUME_PREPARED,
                    description=f"Version {version}, {language.value.upper()}",
                )
            )
        session.commit()

    try:
        # The row stays locked until the commit, so the files match what is stored.
        build.write_output(paths, seen[0], result, store, stored_tex, texts)
    except OSError as exc:
        # On Windows a PDF that is open in a viewer cannot be replaced.
        session.rollback()
        raise ResumeError(FILES_NOT_SAVED_MESSAGE) from exc
    except Exception:
        session.rollback()
        raise
    session.refresh(resume)
    return resume


def resume_outputs(paths: AppPaths, resume: Resume) -> dict[str, bool]:
    """The .tex of the last build, kept also when it failed, and the PDF while prepared."""
    folder = paths.resume_output_dir / str(resume.id)
    return {
        "tex": (folder / build.TEX_NAME).is_file(),
        "pdf": resume.status == ResumeStatus.PREPARED and (folder / build.PDF_NAME).is_file(),
    }


def _changed_headings(
    paths: AppPaths, resume: Resume, content: ResumeContent, facts: _Facts
) -> list[str]:
    """Entries that the built résumé shows with another title, organization, date or place.

    They are not part of the content. A new build would take them from the facts, so this
    concerns only a PDF that exists already.
    """
    try:
        file = paths.resume_output_dir / str(int(resume.id)) / build.TEX_NAME
        printed = file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    entries = (facts.entries.get(item.entry_id) for item in content.entries)
    return [
        f"'{entry.title}': its title, organization, dates or place changed after the build."
        for entry in entries
        if entry is not None and entry_line(entry) not in printed
    ]


def _is_reworded(paths: AppPaths, resume: Resume, content: ResumeContent, facts: _Facts) -> bool:
    """Whether the text of a cited fact is not the one that the PDF was built from.

    A PDF from before the texts were kept goes by the times. The time of a fact also changes with
    its order or status, so this can ask for a build that was not needed.
    """
    built_from = build.built_from(paths, resume.id)
    for id_ in _cited(content)[1]:
        statement = facts.statements.get(id_)
        if statement is None:
            continue  # removed or rejected, which the shared check says
        kept = built_from.get(str(id_))
        if isinstance(kept, str):
            if kept != sha256_text(statement.text):
                return True
        elif resume.prepared_at is not None and statement.updated_at > resume.prepared_at:
            return True
    return False


def outdated_facts(
    session: Session, paths: AppPaths, resumes: Iterable[Resume]
) -> dict[int, list[str]]:
    """What each of these built résumés says that the facts do not say any more, by its id.

    The same check as before an approval or a build. It compares only numbers and technologies, so
    a PDF is outdated as well when the text of a cited fact has changed since. The template does
    not matter here: it may have changed, but the PDF was made with the blocks it had then.
    """
    profile = ProfileService(session).get()
    facts: dict[bool, _Facts] = {}
    found: dict[int, list[str]] = {}
    for resume in resumes:
        if not resume.content:
            continue
        if resume.is_demo not in facts:
            facts[resume.is_demo] = (
                _facts(session, profile.id, demo=resume.is_demo) if profile else _Facts({}, {})
            )
        now, content = facts[resume.is_demo], ResumeContent.model_validate(resume.content)
        problems = _compared(session, content, now, list(TEMPLATE_BLOCKS)).problems
        problems += _changed_headings(paths, resume, content, now)
        if not problems and _is_reworded(paths, resume, content, now):
            problems = [REWORDED_MESSAGE]
        if problems:
            found[resume.id] = problems
    return found


def discard_resume(session: Session, resume: Resume) -> Resume:
    _editable(resume)
    resume.status = ResumeStatus.DISCARDED
    session.commit()
    return resume
