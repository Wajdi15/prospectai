from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from prospectai.db.enums import (
    ProspectKind,
    ResearchAgent,
    ResearchMode,
    ResearchRunStatus,
    ResumeStatus,
    SnapshotMethod,
)
from prospectai.db.models import FactEntry, FactStatement, PostingSnapshot, Prospect
from prospectai.schemas.resume import ResumeContent, ResumeSelection, ResumeUpdate
from prospectai.services.preferences import ResumePreferences
from prospectai.services.research_import import ResultFileError, import_run_result
from prospectai.services.resume import build
from prospectai.services.resume.resumes import (
    ResumeError,
    ResumeNotFoundError,
    approve_resume,
    build_resume,
    discard_resume,
    import_writer_result,
    start_resume,
    update_resume,
)
from prospectai.services.resume.template import STARTER_SNIPPET, store_template
from prospectai.services.resume.writer import create_writer_run
from prospectai.services.robots import RobotsCache
from tests.conftest import FakeWeb
from tests.test_resume_build import ENGINE, FakeRunner

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
URL = "https://jobs.example.com/backend-engineer"
POSTING = (
    "<html><body><main><h2>Requirements</h2><ul>"
    "<li>You must have experience with Python and FastAPI services.</li>"
    "<li>Knowledge of PostgreSQL databases is required for this role.</li></ul>"
    "<p>We build payment software at Example Labs for customers across the world. "
    "You will join a small team and own services from design to production.</p>"
    "</main></body></html>"
)
TEMPLATE = (
    "\\documentclass{article}\n" + STARTER_SNIPPET + "\\begin{document}\n"
    "% prospectai:begin summary\n\\paSection{Summary}\n% prospectai:end summary\n"
    "% prospectai:begin experience\n\\paSection{Experience}\n% prospectai:end experience\n"
    "\\end{document}\n"
)
# A template with every block, as when no template is stored yet.
FULL_TEMPLATE = (
    "\\documentclass{article}\n"
    + STARTER_SNIPPET
    + "\\begin{document}\n"
    + "".join(
        f"% prospectai:begin {block}\n% prospectai:end {block}\n"
        for block in ("summary", "experience", "projects", "skills", "education")
    )
    + "\\end{document}\n"
)


def result_for(run, **changes):
    task = run.task_payload
    data = {
        "format": "prospectai.resume_result.v1",
        "task_id": task["task_id"],
        "status": "ok",
        "summary": {"text": "Backend engineer who builds Python APIs.", "facts": ["F1"]},
        "entries": [
            {
                "entry": "E1",
                "bullets": [{"text": "Built a payments API with Python.", "facts": ["F1"]}],
            }
        ],
        "skills": ["Python"] if "skills" in task["blocks"] else [],
        "coverage": [
            {"requirement": "R1", "facts": ["F1"], "status": "covered"},
            {"requirement": "R2", "facts": [], "status": "gap"},
        ],
    }
    data.update(changes)
    return data


def written(session, paths, resume):
    run = create_writer_run(session, paths, resume, ResearchMode.MANUAL)
    import_writer_result(session, run, result_for(run))
    return run


def facts(session, resume):
    ids = resume.selection["statement_ids"]
    return [session.get(FactStatement, i) for i in ids]


def test_lifecycle(resume_ready, session: Session, app_paths, fake_web: FakeWeb, monkeypatch):
    fake_web.add(URL, text=POSTING)
    http = fake_web.client()
    started = start_resume(
        session, app_paths, http, RobotsCache(http), resume_ready.prospect_id, now=NOW
    )
    assert started.version == 2 and started.status == ResumeStatus.DRAFT
    assert started.snapshot_id != resume_ready.snapshot_id
    snapshot = session.get(PostingSnapshot, started.snapshot_id)
    assert snapshot.method == SnapshotMethod.PAGE and snapshot.language == started.language
    assert started.requirements and set(started.requirements[0]) == {"kind", "text"}
    assert set(started.selection) == {"entry_ids", "statement_ids"}
    assert started.selection["statement_ids"] and started.content is None

    # a writer result in manual mode, for a template without an education block
    store_template(app_paths, [("cv.tex", TEMPLATE.encode())])
    run = create_writer_run(session, app_paths, started, ResearchMode.MANUAL)
    summary = import_run_result(session, run, result_for(run))
    assert "résumé" in summary.notes
    session.refresh(started)
    assert run.status == ResearchRunStatus.IMPORTED
    assert started.content_version == 1 and started.flags == []
    assert started.content["entries"][0]["bullets"][0]["origin"] == "claude"

    # an edit: new bullet becomes user content, the old one keeps its origin
    content = ResumeContent.model_validate(started.content)
    entry = content.entries[0]
    statement = entry.bullets[0].statement_ids
    entry.bullets.append(entry.bullets[0].model_copy(update={"text": "Led a team of 9 engineers."}))
    update_resume(session, started, ResumeUpdate(content=content))
    assert started.content_version == 2
    origins = [b["origin"] for b in started.content["entries"][0]["bullets"]]
    assert origins == ["claude", "user"]
    assert {(f["kind"], f["value"]) for f in started.flags} == {("number", "9")}
    assert statement

    # approve needs confirmation of a stored snapshot (this one is a page copy)
    approved = approve_resume(session, started)
    assert approved.status == ResumeStatus.APPROVED

    # build with a fake engine
    monkeypatch.setattr(build, "find_engine", lambda prefs: ENGINE)
    prepared = build_resume(
        session, app_paths, ResumePreferences(), approved, runner=FakeRunner(pages=1)
    )
    assert prepared.status == ResumeStatus.PREPARED
    assert prepared.pdf_pages == 1 and prepared.tex_sha256 and prepared.prepared_at
    assert (app_paths.resume_output_dir / str(prepared.id) / "resume.pdf").is_file()

    # editing returns to draft and clears the build
    update_resume(session, prepared, ResumeUpdate(language="de"))
    assert prepared.status == ResumeStatus.DRAFT
    assert prepared.tex_sha256 is None and prepared.pdf_pages is None
    assert prepared.prepared_at is None and prepared.content_version == 3

    discarded = discard_resume(session, prepared)
    assert discarded.status == ResumeStatus.DISCARDED
    for action in (
        lambda: update_resume(session, discarded, ResumeUpdate(language="en")),
        lambda: approve_resume(session, discarded),
        lambda: discard_resume(session, discarded),
    ):
        with pytest.raises(ResumeError, match="discarded"):
            action()


def test_deadline_refused(resume_ready, session, app_paths, fake_web: FakeWeb) -> None:
    prospect = session.get(Prospect, resume_ready.prospect_id)
    prospect.opportunity.deadline_at = NOW - timedelta(days=1)
    session.commit()
    http = fake_web.client()
    with pytest.raises(ResumeError, match="deadline"):
        start_resume(session, app_paths, http, RobotsCache(http), prospect.id, now=NOW)


def test_client_prospect_refused(resume_ready, session, app_paths, fake_web: FakeWeb) -> None:
    prospect = session.get(Prospect, resume_ready.prospect_id)
    prospect.kind = ProspectKind.CLIENT
    session.commit()
    http = fake_web.client()
    with pytest.raises(ResumeError):
        start_resume(session, app_paths, http, RobotsCache(http), prospect.id, now=NOW)
    with pytest.raises(ResumeNotFoundError):
        start_resume(session, app_paths, http, RobotsCache(http), 9999, now=NOW)


def test_stale_result_does_not_overwrite_edits(resume_ready, session, app_paths) -> None:
    run = create_writer_run(session, app_paths, resume_ready, ResearchMode.MANUAL)
    update_resume(session, resume_ready, ResumeUpdate(language="fr"))
    before = resume_ready.content_version
    with pytest.raises(ResumeError, match="changed after this run started"):
        import_writer_result(session, run, result_for(run))
    assert run.status == ResearchRunStatus.FAILED
    assert run.error_message == "The résumé changed after this run started."
    assert resume_ready.content is None and resume_ready.content_version == before


def test_other_task_is_stale(resume_ready, session, app_paths) -> None:
    run = create_writer_run(session, app_paths, resume_ready, ResearchMode.MANUAL)
    run.status = ResearchRunStatus.FAILED
    session.commit()
    second = create_writer_run(session, app_paths, resume_ready, ResearchMode.MANUAL)
    assert second.id != run.id
    with pytest.raises(ResumeError, match="changed after"):
        import_writer_result(session, run, result_for(run))
    assert resume_ready.content is None


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"summary": {"text": "x"}}, "Invalid"),
        ({"skills": ["Haskell"]}, "Haskell"),
        (
            {
                "entries": [
                    {"entry": "E1", "bullets": [{"text": "Saved 90 hours.", "facts": ["F1"]}]}
                ]
            },
            "90",
        ),
        ({"status": "declined", "decline_reason": "Too thin."}, "Too thin."),
    ],
)
def test_bad_results_fail_the_run(resume_ready, session, app_paths, changes, message) -> None:
    run = create_writer_run(session, app_paths, resume_ready, ResearchMode.MANUAL)
    with pytest.raises(ResumeError, match=message):
        import_writer_result(session, run, result_for(run, **changes))
    assert run.status == ResearchRunStatus.FAILED and message in run.error_message
    assert resume_ready.content is None


def test_import_refuses_imported_and_cancelled(resume_ready, session, app_paths) -> None:
    run = written(session, app_paths, resume_ready)
    with pytest.raises(ResumeError, match="already imported"):
        import_writer_result(session, run, result_for(run))
    with pytest.raises(ResultFileError, match="already imported"):
        import_run_result(session, run, result_for(run))
    other = create_writer_run(session, app_paths, resume_ready, ResearchMode.MANUAL)
    other.status = ResearchRunStatus.CANCELLED
    with pytest.raises(ResumeError, match="cancelled"):
        import_writer_result(session, other, result_for(other))
    assert other.status == ResearchRunStatus.CANCELLED


def test_import_dispatch_wraps_errors(resume_ready, session, app_paths) -> None:
    run = create_writer_run(session, app_paths, resume_ready, ResearchMode.MANUAL)
    assert run.agent == ResearchAgent.RESUME_WRITER
    with pytest.raises(ResultFileError, match="Haskell"):
        import_run_result(session, run, result_for(run, skills=["Haskell"]))


def test_approve_needs_content_and_confirmation(resume_ready, session, app_paths) -> None:
    with pytest.raises(ResumeError, match="content"):
        approve_resume(session, resume_ready)
    written(session, app_paths, resume_ready)
    snapshot = session.get(PostingSnapshot, resume_ready.snapshot_id)
    assert snapshot.method == SnapshotMethod.STORED
    with pytest.raises(ResumeError, match="still open"):
        approve_resume(session, resume_ready)
    update_resume(session, resume_ready, ResumeUpdate(confirm_open=True), now=NOW)
    assert snapshot.confirmed_open_at == NOW
    assert approve_resume(session, resume_ready).status == ResumeStatus.APPROVED


def test_approve_refused_with_unsupported_review(resume_ready, session, app_paths) -> None:
    written(session, app_paths, resume_ready)
    update_resume(session, resume_ready, ResumeUpdate(confirm_open=True), now=NOW)
    resume_ready.review = {
        "verdicts": [{"bullet": "x", "verdict": "unsupported", "reason": "No fact says so."}]
    }
    session.commit()
    with pytest.raises(ResumeError, match="unsupported"):
        approve_resume(session, resume_ready)
    resume_ready.review["verdicts"][0]["verdict"] = "supported"
    assert approve_resume(session, resume_ready).status == ResumeStatus.APPROVED


def test_content_edit_validation(resume_ready, session, app_paths) -> None:
    written(session, app_paths, resume_ready)
    good = ResumeContent.model_validate(resume_ready.content)
    other_entry_statement = facts(session, resume_ready)[2].id

    bad = good.model_copy(deep=True)
    bad.entries[0].bullets[0].statement_ids = [other_entry_statement]
    with pytest.raises(ResumeError, match="not an approved fact of this entry"):
        update_resume(session, resume_ready, ResumeUpdate(content=bad))
    bad = good.model_copy(deep=True)
    bad.entries[0].bullets[0].statement_ids = []
    with pytest.raises(ResumeError, match="cites no fact"):
        update_resume(session, resume_ready, ResumeUpdate(content=bad))
    bad = good.model_copy(deep=True)
    bad.summary.statement_ids = []
    with pytest.raises(ResumeError, match="summary"):
        update_resume(session, resume_ready, ResumeUpdate(content=bad))
    bad = good.model_copy(deep=True)
    bad.entries[0].entry_id = 9999
    with pytest.raises(ResumeError, match="not an approved fact"):
        update_resume(session, resume_ready, ResumeUpdate(content=bad))
    assert resume_ready.content_version == 4

    # unchanged content keeps every origin
    update_resume(session, resume_ready, ResumeUpdate(content=good))
    assert resume_ready.content["summary"]["origin"] == "claude"
    assert resume_ready.content["entries"][0]["bullets"][0]["origin"] == "claude"
    assert resume_ready.content_version == 5


def test_selection_keeps_only_approved_facts(resume_ready, session) -> None:
    entry = session.get(FactEntry, resume_ready.selection["entry_ids"][0])
    ids = resume_ready.selection["statement_ids"]
    update_resume(
        session,
        resume_ready,
        ResumeUpdate(selection=ResumeSelection(entry_ids=[entry.id, 9999], statement_ids=[9999])),
    )
    assert resume_ready.selection == {"entry_ids": [entry.id], "statement_ids": []}
    update_resume(
        session,
        resume_ready,
        ResumeUpdate(selection=ResumeSelection(entry_ids=[entry.id], statement_ids=ids[:1])),
    )
    assert resume_ready.selection == {"entry_ids": [entry.id], "statement_ids": ids[:1]}
    assert resume_ready.content_version == 5


def _approved(session, app_paths, resume, *, template: bool = False):
    if template:  # stored first, so the writer task has only the template's blocks
        store_template(app_paths, [("cv.tex", TEMPLATE.encode())])
    written(session, app_paths, resume)
    update_resume(session, resume, ResumeUpdate(confirm_open=True), now=NOW)
    return approve_resume(session, resume)


def test_build_without_template_is_refused(resume_ready, session, app_paths) -> None:
    resume = _approved(session, app_paths, resume_ready)
    with pytest.raises(ResumeError, match="template"):
        build_resume(session, app_paths, ResumePreferences(), resume)


def test_build_draft_is_refused(resume_ready, session, app_paths) -> None:
    with pytest.raises(ResumeError, match="Approve"):
        build_resume(session, app_paths, ResumePreferences(), resume_ready)


def test_build_too_many_pages_stays_approved(resume_ready, session, app_paths, monkeypatch) -> None:
    resume = _approved(session, app_paths, resume_ready, template=True)
    monkeypatch.setattr(build, "find_engine", lambda prefs: ENGINE)
    done = build_resume(session, app_paths, ResumePreferences(), resume, runner=FakeRunner(pages=2))
    assert done.status == ResumeStatus.APPROVED and done.tex_sha256 is None
    assert done.flags == [
        {"kind": "build", "message": "The résumé has 2 pages; the limit is 1.", "log": "all fine"}
    ]
    ok = build_resume(session, app_paths, ResumePreferences(), done, runner=FakeRunner(pages=1))
    assert ok.status == ResumeStatus.PREPARED and ok.flags == []


def test_build_engine_failure_flag_replaced(resume_ready, session, app_paths, monkeypatch) -> None:
    resume = _approved(session, app_paths, resume_ready, template=True)
    monkeypatch.setattr(build, "find_engine", lambda prefs: ENGINE)
    runner = FakeRunner(exit_code=1)
    first = build_resume(session, app_paths, ResumePreferences(), resume, runner=runner)
    second = build_resume(session, app_paths, ResumePreferences(), first, runner=runner)
    assert second.status == ResumeStatus.APPROVED
    assert [f["kind"] for f in second.flags] == ["build"]


def test_build_template_problem_goes_to_flags(resume_ready, session, app_paths) -> None:
    resume = _approved(session, app_paths, resume_ready)
    broken = "\\documentclass{article}\n\\begin{document}\n"
    broken += "% prospectai:begin summary\n% prospectai:end summary\n\\end{document}\n"
    store_template(app_paths, [("cv.tex", broken.encode())])
    done = build_resume(session, app_paths, ResumePreferences(), resume)
    assert done.status == ResumeStatus.APPROVED
    assert done.flags and done.flags[0]["kind"] == "build"
    assert "paSection" in done.flags[0]["message"]


def test_build_without_engine_exports_tex(resume_ready, session, app_paths, monkeypatch) -> None:
    resume = _approved(session, app_paths, resume_ready, template=True)
    monkeypatch.setattr(build, "find_engine", lambda prefs: None)
    done = build_resume(session, app_paths, ResumePreferences(), resume)
    assert done.status == ResumeStatus.PREPARED
    assert done.pdf_pages is None and done.tex_sha256 and done.flags == []
    folder = app_paths.resume_output_dir / str(done.id)
    assert (folder / "resume.tex").is_file() and not (folder / "resume.pdf").exists()
    assert "Built a payments API" in (folder / "resume.tex").read_text(encoding="utf-8")


def test_failed_edit_changes_nothing(resume_ready, session, app_paths) -> None:
    written(session, app_paths, resume_ready)
    good = ResumeContent.model_validate(resume_ready.content)
    bad = good.model_copy(deep=True)
    bad.entries[0].entry_id = 9999
    before = (resume_ready.language, dict(resume_ready.selection), resume_ready.content_version)
    snapshot = session.get(PostingSnapshot, resume_ready.snapshot_id)
    snapshot_language = snapshot.language
    selection = ResumeSelection(entry_ids=[], statement_ids=[])
    with pytest.raises(ResumeError):
        update_resume(
            session, resume_ready, ResumeUpdate(language="de", selection=selection, content=bad)
        )
    session.commit()
    session.refresh(resume_ready)
    assert (resume_ready.language, resume_ready.selection, resume_ready.content_version) == before
    assert snapshot.language == snapshot_language


def test_unbacked_skill_is_flagged(resume_ready, session, app_paths) -> None:
    written(session, app_paths, resume_ready)
    content = ResumeContent.model_validate(resume_ready.content)
    content.skills = ["python", "Haskell"]
    update_resume(session, resume_ready, ResumeUpdate(content=content))
    assert [f for f in resume_ready.flags if f["kind"] == "skill"] == [
        {"kind": "skill", "value": "Haskell"}
    ]
    content.skills = ["Python"]
    update_resume(session, resume_ready, ResumeUpdate(content=content))
    assert resume_ready.flags == []


def test_preparing_logs_one_timeline_entry(resume_ready, session, app_paths, monkeypatch) -> None:
    from prospectai.db.enums import ActivityKind
    from prospectai.db.models import Activity

    resume = _approved(session, app_paths, resume_ready, template=True)
    monkeypatch.setattr(build, "find_engine", lambda prefs: ENGINE)

    def entries():
        session.expire_all()
        return session.query(Activity).filter_by(kind=ActivityKind.RESUME_PREPARED).all()

    too_long = build_resume(
        session, app_paths, ResumePreferences(), resume, runner=FakeRunner(pages=2)
    )
    assert too_long.status == ResumeStatus.APPROVED and entries() == []
    done = build_resume(session, app_paths, ResumePreferences(), resume, runner=FakeRunner(pages=1))
    (entry,) = entries()
    assert entry.description == f"Version {done.version}, {done.language.value.upper()}"
    assert entry.resume_id == done.id and entry.prospect_id == done.prospect_id
    build_resume(session, app_paths, ResumePreferences(), done, runner=FakeRunner(pages=1))
    assert len(entries()) == 1


# --- French and German, from the writer's result to a prepared résumé ---------------------------

LOCALIZED = {
    "fr": {
        "summary": "Ingénieure backend spécialisée en API Python.",
        "first": "A conçu une API de paiement avec Python et FastAPI.",
        # Not "Réduit ...": a capital R before an accented letter is read as the R language.
        "second": "A réduit la durée du traitement nocturne de 40 à 25 minutes (37,5 % plus "
        "rapide) sur 1 200 tâches & rapports.",
        "tex": "A réduit la durée du traitement nocturne de 40 à 25 minutes (37,5 \\% plus "
        "rapide) sur 1 200 tâches \\& rapports.",
        "section": "\\paSection{Expérience professionnelle}",
    },
    "de": {
        "summary": "Backend-Entwicklerin für Python-APIs.",
        "first": "Zahlungs-API mit Python und FastAPI entwickelt.",
        "second": "Nächtliche Laufzeit von 40 auf 25 Minuten gesenkt (37,5 % schneller) für "
        "1.200 Jobs & Berichte.",
        "tex": "Nächtliche Laufzeit von 40 auf 25 Minuten gesenkt (37,5 \\% schneller) für "
        "1.200 Jobs \\& Berichte.",
        "section": "\\paSection{Berufserfahrung}",
    },
}


@pytest.mark.parametrize("language", ["fr", "de"])
def test_localized_resume_is_written_approved_and_built(
    resume_ready, session, app_paths, monkeypatch, language: str
) -> None:
    text = LOCALIZED[language]
    statement = session.get(FactStatement, resume_ready.selection["statement_ids"][1])
    statement.text = (
        "Cut the nightly job time from 40 to 25 minutes (37.5% faster) over 1,200 jobs."
    )
    session.commit()
    update_resume(session, resume_ready, ResumeUpdate(language=language))
    store_template(app_paths, [("cv.tex", TEMPLATE.encode())])

    run = create_writer_run(session, app_paths, resume_ready, ResearchMode.MANUAL)
    assert run.task_payload["language"] == language
    bullets = [
        {"text": text["first"], "facts": ["F1"]},
        {"text": text["second"], "facts": ["F2"]},
    ]
    result = result_for(
        run,
        summary={"text": text["summary"], "facts": ["F1"]},
        entries=[{"entry": "E1", "bullets": bullets}],
    )
    import_writer_result(session, run, result)
    assert run.status == ResearchRunStatus.IMPORTED
    assert resume_ready.flags == []

    update_resume(session, resume_ready, ResumeUpdate(confirm_open=True), now=NOW)
    approve_resume(session, resume_ready, paths=app_paths)
    monkeypatch.setattr(build, "find_engine", lambda prefs: ENGINE)
    build_resume(session, app_paths, ResumePreferences(), resume_ready, runner=FakeRunner())
    assert resume_ready.status == ResumeStatus.PREPARED

    tex = (app_paths.resume_output_dir / str(resume_ready.id) / "resume.tex").read_text("utf-8")
    assert text["tex"] in tex
    assert text["summary"] in tex and text["first"] in tex
    assert text["section"] in tex
