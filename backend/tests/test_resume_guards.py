"""Guards from the final review: demo isolation, stale facts, the review gate and build races."""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.enums import (
    ActivityKind,
    FactKind,
    FactSource,
    FactStatus,
    ResearchMode,
    ResearchRunStatus,
    ResumeStatus,
)
from prospectai.db.models import Activity, FactEntry, FactStatement, Resume
from prospectai.schemas.resume import ResumeContent, ResumeSelection, ResumeUpdate
from prospectai.services.preferences import ResumePreferences
from prospectai.services.resume import build
from prospectai.services.resume.resumes import (
    ResumeError,
    approve_resume,
    build_resume,
    import_writer_result,
    start_resume,
    update_resume,
)
from prospectai.services.resume.review import (
    build_review_task,
    create_review_run,
    import_review_result,
    review_task,
)
from prospectai.services.resume.template import store_template
from prospectai.services.resume.writer import build_resume_task, create_writer_run, resume_task
from prospectai.services.robots import RobotsCache
from tests.conftest import FakeWeb
from tests.test_resume_build import ENGINE, FakeRunner
from tests.test_resumes import FULL_TEMPLATE, NOW, POSTING, TEMPLATE, URL, result_for


def _demo_ids(session: Session) -> tuple[set[int], set[int]]:
    entries = set(session.scalars(sa.select(FactEntry.id).where(FactEntry.is_demo.is_(True))))
    statements = set(
        session.scalars(sa.select(FactStatement.id).where(FactStatement.is_demo.is_(True)))
    )
    return entries, statements


# --- C1: demo facts never reach a real résumé, real facts never reach a demo one -------------


def test_demo_facts_stay_out_of_real_resumes(
    resume_ready, onboarded: TestClient, session: Session, app_paths, fake_web: FakeWeb
) -> None:
    assert onboarded.post("/api/research/demo").status_code == 201
    session.expire_all()
    demo_entries, demo_statements = _demo_ids(session)
    assert demo_entries and demo_statements

    fake_web.add(URL, text=POSTING)
    http = fake_web.client()
    real = start_resume(
        session, app_paths, http, RobotsCache(http), resume_ready.prospect_id, now=NOW
    )
    assert not real.is_demo
    assert real.selection["statement_ids"]
    assert not set(real.selection["entry_ids"]) & demo_entries
    assert not set(real.selection["statement_ids"]) & demo_statements

    run = create_writer_run(session, app_paths, real, ResearchMode.MANUAL)
    task = resume_task(run)
    assert not {task.id_map[entry.id] for entry in task.entries} & demo_entries
    assert not {task.id_map[fact.id] for fact in task.facts} & demo_statements
    assert "PostgreSQL" not in task.skills  # a technology only the demo facts have
    with pytest.raises(ResumeError, match="Skill 'PostgreSQL'"):
        import_writer_result(session, run, result_for(run, skills=["PostgreSQL"]))


def test_demo_resume_uses_only_demo_facts(
    resume_ready, onboarded: TestClient, session: Session, app_paths
) -> None:
    assert onboarded.post("/api/research/demo").status_code == 201
    session.expire_all()
    demo_entries, demo_statements = _demo_ids(session)
    demo = session.scalars(sa.select(Resume).where(Resume.is_demo.is_(True))).one()
    real_statement = resume_ready.selection["statement_ids"][0]
    demo.selection = {
        "entry_ids": [*demo.selection["entry_ids"], resume_ready.selection["entry_ids"][0]],
        "statement_ids": [*demo.selection["statement_ids"], real_statement],
    }
    content = ResumeContent.model_validate(demo.content)
    content.entries[0].bullets[0].statement_ids.append(real_statement)
    demo.content = content.model_dump()
    session.commit()

    task = build_resume_task(session, app_paths, demo)
    assert {task.id_map[entry.id] for entry in task.entries} <= demo_entries
    assert {task.id_map[fact.id] for fact in task.facts} <= demo_statements
    review = build_review_task(session, demo)
    texts = [fact.text for bullet in review.bullets for fact in bullet.facts]
    assert texts and session.get(FactStatement, real_statement).text not in texts


def test_fact_output_marks_demo_facts(onboarded: TestClient) -> None:
    assert onboarded.post("/api/research/demo").status_code == 201
    facts = onboarded.get("/api/facts").json()
    demo = [entry for entry in facts if entry["is_demo"]]
    assert demo and all(s["is_demo"] for entry in demo for s in entry["statements"])


# --- I1: facts that change after writing ------------------------------------------------------


def _run_with_two_bullets(session: Session, app_paths, resume):
    run = create_writer_run(session, app_paths, resume, ResearchMode.MANUAL)
    bullets = [
        {"text": "Built a payments API with Python.", "facts": ["F1"]},
        {"text": "Cut the nightly job from 40 to 25 minutes.", "facts": ["F2"]},
    ]
    return run, result_for(run, entries=[{"entry": "E1", "bullets": bullets}])


def _approvable(session: Session, app_paths, resume) -> None:
    store_template(app_paths, [("cv.tex", TEMPLATE.encode())])  # no education block
    run, result = _run_with_two_bullets(session, app_paths, resume)
    import_writer_result(session, run, result)
    update_resume(session, resume, ResumeUpdate(confirm_open=True), now=NOW)


@pytest.mark.parametrize("change", ["reject", "edit", "delete", "reject_entry"])
def test_fact_changed_while_the_run_is_open_fails_the_import(
    resume_ready, session: Session, app_paths, change: str
) -> None:
    run, result = _run_with_two_bullets(session, app_paths, resume_ready)
    statement = session.get(FactStatement, run.task_payload["id_map"]["F2"])
    if change == "reject":
        statement.status = FactStatus.REJECTED
    elif change == "edit":
        statement.text = "Cut the nightly job time from 40 to 30 minutes."
    elif change == "delete":
        session.delete(statement)
    else:
        statement.entry.status = FactStatus.REJECTED
    session.commit()
    with pytest.raises(ResumeError, match="A fact used by this run changed after it started"):
        import_writer_result(session, run, result)
    assert run.status == ResearchRunStatus.FAILED
    assert resume_ready.content is None


def test_rejected_fact_is_pruned_from_the_selection(resume_ready, session: Session) -> None:
    ids = list(resume_ready.selection["statement_ids"])
    session.get(FactStatement, ids[0]).status = FactStatus.REJECTED
    session.commit()
    selection = ResumeSelection(entry_ids=resume_ready.selection["entry_ids"], statement_ids=ids)
    update_resume(session, resume_ready, ResumeUpdate(selection=selection))
    assert resume_ready.selection["statement_ids"] == ids[1:]


def test_deleted_fact_is_flagged_and_blocks_approval(
    resume_ready, session: Session, app_paths
) -> None:
    _approvable(session, app_paths, resume_ready)
    content = ResumeContent.model_validate(resume_ready.content)
    entry_id = content.entries[0].entry_id
    cited = content.entries[0].bullets[1].statement_ids[0]
    session.delete(session.get(FactStatement, cited))
    session.commit()

    content.entries[0].bullets[0].text = "Built a payments API in Python."
    update_resume(session, resume_ready, ResumeUpdate(content=content))
    assert resume_ready.content["entries"][0]["bullets"][1]["statement_ids"] == [cited]
    stale = {"kind": "stale_fact", "entry_id": entry_id, "bullet_index": 1, "value": cited}
    assert stale in resume_ready.flags
    with pytest.raises(ResumeError, match=r"'Backend Engineer', bullet 2: a fact it cites"):
        approve_resume(session, resume_ready)
    assert resume_ready.status == ResumeStatus.DRAFT
    assert stale in resume_ready.flags


def test_new_citation_of_an_unapproved_fact_is_still_refused(
    resume_ready, session: Session, app_paths
) -> None:
    _approvable(session, app_paths, resume_ready)
    content = ResumeContent.model_validate(resume_ready.content)
    suggested = FactStatement(
        entry_id=content.entries[0].entry_id,
        text="Mentored two new engineers.",
        technologies=[],
        source=FactSource.MANUAL,
        status=FactStatus.SUGGESTED,
        sort_order=9,
        key="mentored two new engineers",
    )
    session.add(suggested)
    session.commit()
    content.entries[0].bullets[1].statement_ids = [suggested.id]
    with pytest.raises(ResumeError, match="not an approved fact of this entry"):
        update_resume(session, resume_ready, ResumeUpdate(content=content))


def test_edited_fact_number_blocks_approval_of_claude_text(
    resume_ready, session: Session, app_paths
) -> None:
    _approvable(session, app_paths, resume_ready)
    cited = resume_ready.content["entries"][0]["bullets"][1]["statement_ids"][0]
    session.get(FactStatement, cited).text = "Cut the nightly job time from 40 to 30 minutes."
    session.commit()
    with pytest.raises(ResumeError, match=r"'Backend Engineer', bullet 2: .*25"):
        approve_resume(session, resume_ready)
    assert resume_ready.status == ResumeStatus.DRAFT
    entry_id = resume_ready.content["entries"][0]["entry_id"]
    assert {"entry_id": entry_id, "bullet_index": 1, "kind": "number", "value": "25"} in (
        resume_ready.flags
    )


def test_user_text_mismatch_stays_a_flag(resume_ready, session: Session, app_paths) -> None:
    _approvable(session, app_paths, resume_ready)
    content = ResumeContent.model_validate(resume_ready.content)
    content.entries[0].bullets[0].text = "Built 3 payments APIs with Python."
    update_resume(session, resume_ready, ResumeUpdate(content=content))
    assert approve_resume(session, resume_ready).status == ResumeStatus.APPROVED
    assert [f["value"] for f in resume_ready.flags if f["kind"] == "number"] == ["3"]


def test_build_refuses_stale_facts_and_entries_it_cannot_render(
    resume_ready, session: Session, app_paths, monkeypatch
) -> None:
    _approvable(session, app_paths, resume_ready)
    approve_resume(session, resume_ready)
    store_template(app_paths, [("cv.tex", TEMPLATE.encode())])
    monkeypatch.setattr(build, "find_engine", lambda prefs: ENGINE)
    entry = session.get(FactEntry, resume_ready.content["entries"][0]["entry_id"])

    entry.kind = FactKind.PROJECT  # the template has no projects block
    session.commit()
    runner = FakeRunner(pages=1)
    with pytest.raises(ResumeError, match=r"'Backend Engineer' .*no block in your template"):
        build_resume(session, app_paths, ResumePreferences(), resume_ready, runner=runner)
    assert runner.engine_calls == []

    entry.kind = FactKind.JOB
    cited = resume_ready.content["entries"][0]["bullets"][0]["statement_ids"][0]
    session.get(FactStatement, cited).status = FactStatus.REJECTED
    session.commit()
    with pytest.raises(
        ResumeError, match=r"Fix these before you build: .*'Backend Engineer', bullet 1: a fact"
    ):
        build_resume(session, app_paths, ResumePreferences(), resume_ready, runner=runner)
    assert runner.engine_calls == [] and resume_ready.status == ResumeStatus.APPROVED


# --- I2: the review gate ----------------------------------------------------------------------


@pytest.mark.parametrize("agent", ["writer", "reviewer"])
def test_approve_waits_for_open_runs(resume_ready, session: Session, app_paths, agent) -> None:
    _approvable(session, app_paths, resume_ready)
    if agent == "writer":
        run = create_writer_run(session, app_paths, resume_ready, ResearchMode.MANUAL)
    else:
        run = create_review_run(session, app_paths, resume_ready, ResearchMode.MANUAL)
    for status in (ResearchRunStatus.EXPORTED, ResearchRunStatus.RUNNING):
        run.status = status
        session.commit()
        with pytest.raises(ResumeError, match=f"research run {run.id}"):
            approve_resume(session, resume_ready)
        assert resume_ready.status == ResumeStatus.DRAFT
    run.status = ResearchRunStatus.CANCELLED
    session.commit()
    assert approve_resume(session, resume_ready).status == ResumeStatus.APPROVED


def test_run_interrupted_by_a_restart_stops_blocking_approval(
    resume_ready, session: Session, app_paths, client
) -> None:
    _approvable(session, app_paths, resume_ready)
    run = create_review_run(session, app_paths, resume_ready, ResearchMode.CLAUDE_CODE)
    run.status = ResearchRunStatus.RUNNING
    session.commit()
    client.app.state.claude_runner.fail_interrupted_runs()  # what the app does when it starts
    session.expire_all()
    assert approve_resume(session, resume_ready).status == ResumeStatus.APPROVED


def test_unsupported_review_returns_a_prepared_resume_to_draft(
    resume_ready, session: Session, app_paths, monkeypatch
) -> None:
    _approvable(session, app_paths, resume_ready)
    run = create_review_run(session, app_paths, resume_ready, ResearchMode.MANUAL)
    task = review_task(run)
    run.status = ResearchRunStatus.FAILED  # e.g. a timeout; its result can still be imported
    session.commit()
    approve_resume(session, resume_ready)
    store_template(app_paths, [("cv.tex", TEMPLATE.encode())])
    monkeypatch.setattr(build, "find_engine", lambda prefs: ENGINE)
    build_resume(session, app_paths, ResumePreferences(), resume_ready, runner=FakeRunner())
    assert resume_ready.status == ResumeStatus.PREPARED

    verdicts = [
        {"bullet": bullet, "verdict": "unsupported", "reason": "No fact says so."}
        for bullet in task.bullet_map
    ]
    data = {
        "format": "prospectai.resume_review_result.v1",
        "task_id": task.task_id,
        "verdicts": verdicts,
    }
    import_review_result(session, run, data)
    assert resume_ready.status == ResumeStatus.DRAFT
    assert resume_ready.tex_sha256 is None and resume_ready.pdf_pages is None
    assert resume_ready.prepared_at is None


def test_build_refuses_while_the_review_blocks_approval(
    resume_ready, session: Session, app_paths, monkeypatch
) -> None:
    _approvable(session, app_paths, resume_ready)
    approve_resume(session, resume_ready)
    entry_id = resume_ready.content["entries"][0]["entry_id"]
    resume_ready.review = {
        "content_version": resume_ready.content_version,
        "verdicts": [
            {"entry_id": entry_id, "bullet_index": 0, "verdict": "unsupported", "reason": "No."}
        ],
    }
    session.commit()
    store_template(app_paths, [("cv.tex", TEMPLATE.encode())])
    monkeypatch.setattr(build, "find_engine", lambda prefs: ENGINE)
    runner = FakeRunner()
    with pytest.raises(ResumeError, match="unsupported"):
        build_resume(session, app_paths, ResumePreferences(), resume_ready, runner=runner)
    assert runner.engine_calls == [] and resume_ready.status == ResumeStatus.APPROVED


# --- I3: a build never marks newer content prepared ---------------------------------------------


class EditingRunner(FakeRunner):
    """A fake engine during whose run another tab edits the résumé."""

    def __init__(self, factory, resume_id: int, **kwargs) -> None:
        super().__init__(**kwargs)
        self.factory, self.resume_id, self.edited = factory, resume_id, False

    def __call__(self, args, **kwargs):
        if args[-1] != "--version" and not self.edited:
            self.edited = True
            with self.factory() as other:
                resume = other.get(Resume, self.resume_id)
                update_resume(other, resume, ResumeUpdate(language="de"))
        return super().__call__(args, **kwargs)


@pytest.mark.parametrize("pages", [1, 2])
def test_build_does_not_overwrite_an_edit_made_while_compiling(
    resume_ready, onboarded: TestClient, session: Session, app_paths, monkeypatch, pages: int
) -> None:
    _approvable(session, app_paths, resume_ready)
    approve_resume(session, resume_ready)
    version = resume_ready.content_version
    store_template(app_paths, [("cv.tex", TEMPLATE.encode())])
    monkeypatch.setattr(build, "find_engine", lambda prefs: ENGINE)
    factory = onboarded.app.state.session_factory  # type: ignore[attr-defined]
    runner = EditingRunner(factory, resume_ready.id, pages=pages)

    with pytest.raises(ResumeError, match=r"changed while it was being built\. Build it again\."):
        build_resume(session, app_paths, ResumePreferences(), resume_ready, runner=runner)
    session.expire_all()
    stored = session.get(Resume, resume_ready.id)
    assert runner.edited
    assert stored.status == ResumeStatus.DRAFT and stored.content_version == version + 1
    assert stored.language == "de" and stored.tex_sha256 is None and stored.prepared_at is None
    assert not [flag for flag in stored.flags if flag["kind"] == "build"]
    prepared = session.query(Activity).filter_by(kind=ActivityKind.RESUME_PREPARED).all()
    assert prepared == []
    assert not (app_paths.resume_output_dir / str(resume_ready.id) / "resume.pdf").exists()


# --- I4: education entries -----------------------------------------------------------------------


def test_education_entries_are_kept_and_rendered(
    resume_ready, session: Session, app_paths, monkeypatch
) -> None:
    store_template(app_paths, [("cv.tex", FULL_TEMPLATE.encode())])
    run = create_writer_run(session, app_paths, resume_ready, ResearchMode.MANUAL)
    task = resume_task(run)
    assert "education" in task.blocks
    assert any("education" in rule for rule in task.rules)
    school = next(entry for entry in task.entries if entry.kind == "education")
    import_writer_result(session, run, result_for(run))  # the result leaves the degree out

    entries = resume_ready.content["entries"]
    assert {"entry_id": task.id_map[school.id], "bullets": []} in entries
    update_resume(session, resume_ready, ResumeUpdate(confirm_open=True), now=NOW)
    approve_resume(session, resume_ready, paths=app_paths)
    monkeypatch.setattr(build, "find_engine", lambda prefs: ENGINE)
    build_resume(session, app_paths, ResumePreferences(), resume_ready, runner=FakeRunner())
    tex = (app_paths.resume_output_dir / str(resume_ready.id) / "resume.tex").read_text("utf-8")
    assert "\\paEntry{MSc Computer Science}{Example University}{2020 - 2023}{Remote}" in tex

    # Removing the degree by hand sticks: content saves never add entries.
    content = ResumeContent.model_validate(resume_ready.content)
    content.entries = [e for e in content.entries if e.entry_id != task.id_map[school.id]]
    update_resume(session, resume_ready, ResumeUpdate(content=content))
    kept = [e["entry_id"] for e in resume_ready.content["entries"]]
    assert task.id_map[school.id] not in kept


def test_education_left_out_when_the_template_has_no_block(
    resume_ready, session: Session, app_paths
) -> None:
    store_template(app_paths, [("cv.tex", TEMPLATE.encode())])
    run = create_writer_run(session, app_paths, resume_ready, ResearchMode.MANUAL)
    import_writer_result(session, run, result_for(run, skills=[]))
    kinds = {session.get(FactEntry, e["entry_id"]).kind for e in resume_ready.content["entries"]}
    assert kinds == {FactKind.JOB}


# --- I6: contact details never reach Claude -------------------------------------------------------


def test_fact_with_a_phone_number_blocks_the_writer_run(
    resume_ready, session: Session, app_paths
) -> None:
    statement = session.get(FactStatement, resume_ready.selection["statement_ids"][1])
    statement.text = "Cut the job time; call 020 7946 0123 for details."
    session.commit()
    with pytest.raises(
        ResumeError,
        match=r"^Fact 'Cut the job time; call 020 7946 0123 for details\.' contains an email "
        r"address or phone number\. Edit it before writing\.$",
    ):
        create_writer_run(session, app_paths, resume_ready, ResearchMode.MANUAL)
    assert resume_ready.writer_run_id is None


def test_entry_with_an_email_blocks_the_writer_run(
    resume_ready, session: Session, app_paths
) -> None:
    entry = session.get(FactEntry, resume_ready.selection["entry_ids"][0])
    entry.location = "Remote, alex@example.com"
    session.commit()
    with pytest.raises(ResumeError, match=r"^Fact 'Backend Engineer' contains an email address"):
        build_resume_task(session, app_paths, resume_ready)
    entry.location = "https://example.com/team"  # links are not refused here
    session.commit()
    assert build_resume_task(session, app_paths, resume_ready).entries


def test_fact_with_an_email_blocks_the_review_run(
    resume_ready, session: Session, app_paths
) -> None:
    _approvable(session, app_paths, resume_ready)
    cited = resume_ready.content["entries"][0]["bullets"][0]["statement_ids"][0]
    session.get(FactStatement, cited).text = "Built a payments API; ask alex@example.com."
    session.commit()
    with pytest.raises(ResumeError, match="contains an email address or phone number"):
        create_review_run(session, app_paths, resume_ready, ResearchMode.MANUAL)


# --- I8: the build log and outputs ------------------------------------------------------------


def test_failed_build_shows_its_log_and_offers_only_the_tex(
    resume_ready, client: TestClient, session: Session, app_paths, monkeypatch
) -> None:
    _approvable(session, app_paths, resume_ready)
    approve_resume(session, resume_ready)
    monkeypatch.setattr(build, "find_engine", lambda prefs: ENGINE)
    log = "! Undefined control sequence.\nl.12 \\paFoo{} sent to alex@example.com\n"
    build_resume(
        session,
        app_paths,
        ResumePreferences(),
        resume_ready,
        runner=FakeRunner(exit_code=1, log=log),
    )
    (flag,) = [f for f in resume_ready.flags if f["kind"] == "build"]
    assert "Undefined control sequence" in flag["log"] and "\\paFoo" in flag["log"]
    assert "alex@example.com" not in flag["log"]

    url = f"/api/resumes/{resume_ready.id}"
    body = client.get(url).json()
    assert body["status"] == "approved" and body["outputs"] == {"tex": True, "pdf": False}
    assert client.get(f"{url}/resume.tex").status_code == 200
    assert client.get(f"{url}/resume.zip").status_code == 200
    refused = client.get(f"{url}/resume.pdf")
    assert refused.status_code == 409 and "prepared" in refused.json()["detail"]

    build_resume(session, app_paths, ResumePreferences(), resume_ready, runner=FakeRunner())
    body = client.get(url).json()
    assert body["status"] == "prepared" and body["outputs"] == {"tex": True, "pdf": True}
    assert not [f for f in body["flags"] if f["kind"] == "build"]
    assert client.get(f"{url}/resume.pdf").status_code == 200

    # An edit returns the résumé to draft: its old PDF is no longer offered.
    update_resume(session, resume_ready, ResumeUpdate(language="de"))
    assert client.get(url).json()["outputs"] == {"tex": True, "pdf": False}
    assert client.get(f"{url}/resume.pdf").status_code == 409


def test_new_resume_has_no_outputs(resume_ready, client: TestClient) -> None:
    body = client.get(f"/api/resumes/{resume_ready.id}").json()
    assert body["outputs"] == {"tex": False, "pdf": False}
    assert client.get(f"/api/resumes/{resume_ready.id}/resume.tex").status_code == 404
