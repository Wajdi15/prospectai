"""Résumé lifecycle: start, edit, import Claude's result, approve, build and discard.

Every function here commits. Content, selection and language changes increment
`content_version`, which is how a writer run that started before an edit is recognised as
stale. Claude's result and the user's edits are untrusted until they pass the checks.
"""

from __future__ import annotations

import subprocess
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from pydantic import ValidationError
from sqlalchemy.orm import Session

from prospectai.db.base import utcnow
from prospectai.db.enums import (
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
    PostingSnapshot,
    Prospect,
    ResearchRun,
    Resume,
)
from prospectai.paths import AppPaths
from prospectai.schemas.resume import (
    ResumeContent,
    ResumeResult,
    ResumeSelection,
    ResumeUpdate,
)
from prospectai.services.http_client import SafeHttpClient
from prospectai.services.normalize import sha256_text
from prospectai.services.preferences import ResumePreferences
from prospectai.services.profile_service import ProfileService
from prospectai.services.research_import import mark_failed
from prospectai.services.resume import build
from prospectai.services.resume.checks import check_result, edit_flags, to_content
from prospectai.services.resume.facts import (
    approved_entries,
    approved_skills,
    approved_statements,
)
from prospectai.services.resume.latex import fill_template, render_blocks
from prospectai.services.resume.postings import PostingError, confirm_open, recheck_posting
from prospectai.services.resume.requirements import detect_language, extract_requirements
from prospectai.services.resume.review import STALE_MESSAGE, blocks_approval
from prospectai.services.resume.selection import select_facts
from prospectai.services.resume.template import check_template, read_main, template_info
from prospectai.services.resume.writer import ResumeError, _blocks, resume_task
from prospectai.services.robots import RobotsCache

__all__ = [
    "ResumeError",
    "ResumeNotFoundError",
    "approve_resume",
    "build_resume",
    "discard_resume",
    "get_resume",
    "import_writer_result",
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
        raise ResumeError("Résumés are only written for job and research prospects.")
    opportunity = prospect.opportunity
    if opportunity is None:
        raise ResumeError("This prospect has no posting to tailor a résumé to.")
    profile = _profile(session)

    try:
        check = recheck_posting(session, http, robots, opportunity, now=now)
    except PostingError as exc:
        raise ResumeError(str(exc)) from exc
    snapshot = check.snapshot
    requirements = extract_requirements(snapshot.text)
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


def _check_selection(
    session: Session, profile_id: int, selection: ResumeSelection, *, demo: bool
) -> None:
    entries = approved_entries(session, profile_id, demo=demo)
    statements = {s.id: s for s in approved_statements(session, profile_id, demo=demo)}
    for entry_id in selection.entry_ids:
        if entry_id not in entries:
            raise ResumeError(f"Entry {entry_id} is not an approved fact.")
    for statement_id in selection.statement_ids:
        if statement_id not in statements:
            raise ResumeError(f"Statement {statement_id} is not an approved fact.")


def _user_content(
    session: Session,
    profile_id: int,
    new: ResumeContent,
    previous: ResumeContent | None,
    *,
    demo: bool,
) -> ResumeContent:
    entries = approved_entries(session, profile_id, demo=demo)
    statements = {s.id: s for s in approved_statements(session, profile_id, demo=demo)}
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
            if statement_id not in statements:
                raise ResumeError(
                    f"The summary cites statement {statement_id}, which is not approved."
                )
        same = summary_origin is not None and summary_origin[:2] == (
            summary.text,
            tuple(summary.statement_ids),
        )
        summary.origin = summary_origin[2] if same and summary_origin else "user"  # type: ignore[assignment]
    for item in content.entries:
        if item.entry_id not in entries:
            raise ResumeError(f"Entry {item.entry_id} is not an approved fact.")
        for number, bullet in enumerate(item.bullets, 1):
            if not bullet.statement_ids:
                raise ResumeError(f"Entry {item.entry_id}, bullet {number} cites no fact.")
            for statement_id in bullet.statement_ids:
                statement = statements.get(statement_id)
                if statement is None or statement.entry_id != item.entry_id:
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
    # Validate everything first; nothing is touched when a check fails.
    if data.selection is not None:
        _check_selection(session, profile.id, data.selection, demo=resume.is_demo)
    content: ResumeContent | None = None
    if data.content is not None:
        previous = ResumeContent.model_validate(resume.content) if resume.content else None
        content = _user_content(session, profile.id, data.content, previous, demo=resume.is_demo)

    changed = False
    if data.language is not None and data.language != resume.language:
        resume.language = data.language
        snapshot = session.get(PostingSnapshot, resume.snapshot_id)
        if snapshot is not None:
            snapshot.language = data.language
        changed = True
    if data.selection is not None:
        resume.selection = {
            "entry_ids": list(data.selection.entry_ids),
            "statement_ids": list(data.selection.statement_ids),
        }
        changed = True
    if content is not None:
        statements = {
            s.id: s for s in approved_statements(session, profile.id, demo=resume.is_demo)
        }
        known = approved_skills(session, profile, demo=resume.is_demo)
        flags = edit_flags(content, statements)
        flags += [
            {"kind": "skill", "value": skill}
            for skill in content.skills
            if skill.casefold() not in known
        ]
        resume.content = content.model_dump()
        resume.flags = flags
        resume.review = None
        changed = True
    if data.confirm_open:
        snapshot = session.get(PostingSnapshot, resume.snapshot_id)
        if snapshot is not None:
            confirm_open(session, snapshot, now or utcnow())

    if changed:
        resume.content_version += 1
        _back_to_draft(resume)
    session.commit()
    return resume


def _back_to_draft(resume: Resume) -> None:
    resume.status = ResumeStatus.DRAFT
    resume.tex_sha256 = None
    resume.pdf_pages = None
    resume.prepared_at = None


# --- Claude's result ------------------------------------------------------------------------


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

    resume.content = to_content(result, task).model_dump()
    resume.flags = []
    resume.review = None
    resume.content_version += 1
    _back_to_draft(resume)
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


def approve_resume(session: Session, resume: Resume) -> Resume:
    _editable(resume)
    if resume.status != ResumeStatus.DRAFT:
        raise ResumeError("Only a draft résumé can be approved.")
    if not resume.content:
        raise ResumeError("There is no content to approve yet. Write the résumé first.")
    snapshot = session.get(PostingSnapshot, resume.snapshot_id)
    if (
        snapshot is not None
        and snapshot.method == SnapshotMethod.STORED
        and snapshot.confirmed_open_at is None
    ):
        raise ResumeError("Confirm that the posting is still open before you approve.")
    if blocks_approval(resume):
        raise ResumeError("The review found unsupported claims. Fix or remove them first.")
    resume.status = ResumeStatus.APPROVED
    session.commit()
    return resume


def _set_build_flags(resume: Resume, messages: list[str]) -> None:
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

    def not_built(messages: list[str]) -> Resume:
        _set_build_flags(resume, messages)
        resume.status = ResumeStatus.APPROVED
        resume.tex_sha256 = None
        resume.pdf_pages = None
        resume.prepared_at = None
        session.commit()
        return resume

    checked = check_template(paths)
    if not checked.ok:
        return not_built([problem.message for problem in checked.problems])

    content = ResumeContent.model_validate(resume.content)
    entries = {
        entry.id: entry
        for entry in session.scalars(
            sa.select(FactEntry).where(FactEntry.id.in_([e.entry_id for e in content.entries]))
        )
    }
    titles = prefs.section_titles.get(resume.language, {})
    filled = render_blocks(content, entries, resume.language, titles, checked.blocks)
    tex = fill_template(read_main(paths), filled)

    result = build.compile_tex(paths, tex, prefs, runner=runner)
    build.write_output(paths, resume.id, result)
    no_engine = not result.ok and result.message == build.NO_ENGINE_MESSAGE
    if not no_engine and not result.ok:
        return not_built([result.message])
    if result.ok and (result.pages or 0) > prefs.page_limit:
        return not_built([f"The résumé has {result.pages} pages; the limit is {prefs.page_limit}."])
    _set_build_flags(resume, [])
    newly_prepared = resume.status != ResumeStatus.PREPARED
    resume.status = ResumeStatus.PREPARED
    resume.tex_sha256 = sha256_text(tex)
    resume.pdf_pages = result.pages
    resume.prepared_at = utcnow()
    if newly_prepared:
        prospect = session.get(Prospect, resume.prospect_id)
        session.add(
            Activity(
                prospect_id=resume.prospect_id,
                campaign_id=prospect.campaign_id if prospect else None,
                resume_id=resume.id,
                kind=ActivityKind.RESUME_PREPARED,
                description=f"Version {resume.version}, {resume.language.value.upper()}",
            )
        )
    session.commit()
    return resume


def discard_resume(session: Session, resume: Resume) -> Resume:
    _editable(resume)
    resume.status = ResumeStatus.DISCARDED
    session.commit()
    return resume
