from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from prospectai.db.base import utcnow
from prospectai.db.enums import (
    FactStatus,
    ResearchAgent,
    ResearchMode,
    ResearchRunStatus,
    ResumeStatus,
)
from prospectai.db.models import FactStatement, PostingSnapshot, ResearchRun
from prospectai.paths import AppPaths
from prospectai.schemas.resume import (
    REVIEW_RESULT_SCHEMA_FILE,
    REVIEW_TASK_SCHEMA_FILE,
    ResumeContent,
    ResumeUpdate,
)
from prospectai.services.claude_runner import build_command, structured_output_schema
from prospectai.services.exchange_files import exchange_files
from prospectai.services.preferences import ResearchPreferences
from prospectai.services.research_import import ResultFileError, import_run_result
from prospectai.services.resume.resumes import (
    ResumeError,
    approve_resume,
    import_writer_result,
    update_resume,
)
from prospectai.services.resume.review import (
    blocks_approval,
    build_review_task,
    create_review_run,
    import_review_result,
    render_review_prompt,
    review_task,
)
from prospectai.services.resume.writer import create_writer_run
from prospectai.services.run_prompts import prompt_for_run
from tests.test_claude_drafts import HELP
from tests.test_resumes import result_for


def written(session: Session, paths, resume):
    run = create_writer_run(session, paths, resume, ResearchMode.MANUAL)
    import_writer_result(session, run, result_for(run))
    return run


def verdicts(task, *kinds: str) -> dict:
    """One verdict per bullet, in order (S1 first); the last kind is used for the rest."""
    chosen = [kinds[min(i, len(kinds) - 1)] for i in range(len(task.bullet_map))]
    return {
        "format": "prospectai.resume_review_result.v1",
        "task_id": task.task_id,
        "verdicts": [
            {"bullet": bullet, "verdict": kind, "reason": f"Because {kind}."}
            for bullet, kind in zip(task.bullet_map, chosen, strict=True)
        ],
    }


@pytest.fixture
def reviewed(resume_ready, session: Session, app_paths):
    written(session, app_paths, resume_ready)
    session.get(PostingSnapshot, resume_ready.snapshot_id).confirmed_open_at = utcnow()
    run = create_review_run(session, app_paths, resume_ready, ResearchMode.MANUAL)
    return resume_ready, run, review_task(run)


def test_task_holds_only_bullets_and_facts(
    resume_ready, session: Session, app_paths, onboarded
) -> None:
    written(session, app_paths, resume_ready)
    task = build_review_task(session, resume_ready)
    # The summary is reviewed too, as S1, with the text of the facts it cites.
    assert [b.id for b in task.bullets] == ["S1", "B1"]
    assert task.bullets[0].text == "Backend engineer who builds Python APIs."
    assert task.bullets[1].text == "Built a payments API with Python."
    for bullet in task.bullets:
        assert [f.text for f in bullet.facts] == ["Built a payments API with Python and FastAPI."]
    assert task.bullet_map == {
        "S1": [],
        "B1": [resume_ready.content["entries"][0]["entry_id"], 0],
    }
    prompt = render_review_prompt(task, ResearchMode.MANUAL)
    for hidden in ("bullet_map", "Springfield", "Alex Example"):
        assert hidden not in prompt
    assert "Backend Engineer at Example Labs" not in prompt
    for absent in ("summary", "entries", "posting", "skills", "requirements"):
        assert absent not in task.model_dump()
    assert task.content_version == resume_ready.content_version


def test_create_run_rules(resume_ready, session: Session, app_paths) -> None:
    with pytest.raises(ResumeError, match="no bullets"):
        create_review_run(session, app_paths, resume_ready, ResearchMode.MANUAL)
    written(session, app_paths, resume_ready)
    run = create_review_run(session, app_paths, resume_ready, ResearchMode.MANUAL)
    assert run.agent == ResearchAgent.RESUME_REVIEWER and resume_ready.reviewer_run_id == run.id
    assert (app_paths.tasks_dir / f"{run.task_uuid}.prompt.md").is_file()
    assert prompt_for_run(run, ResearchMode.MANUAL).task_id == run.task_uuid
    with pytest.raises(ResumeError, match="already reviewing"):
        create_review_run(session, app_paths, resume_ready, ResearchMode.MANUAL)
    run.status = ResearchRunStatus.CANCELLED
    session.commit()
    create_review_run(session, app_paths, resume_ready, ResearchMode.MANUAL)
    resume_ready.status = ResumeStatus.APPROVED
    with pytest.raises(ResumeError, match="draft"):
        create_review_run(session, app_paths, resume_ready, ResearchMode.MANUAL)


def test_import_stores_verdicts_and_unsupported_blocks_approval(reviewed, session: Session) -> None:
    resume, run, task = reviewed
    version = resume.content_version
    message = import_review_result(session, run, verdicts(task, "supported", "unsupported"))
    assert message[0] == resume.id
    assert run.status == ResearchRunStatus.IMPORTED
    assert resume.content_version == version
    entry_id = resume.content["entries"][0]["entry_id"]
    assert resume.review == {
        "content_version": version,
        "verdicts": [
            {
                "entry_id": None,
                "bullet_index": None,
                "verdict": "supported",
                "reason": "Because supported.",
            },
            {
                "entry_id": entry_id,
                "bullet_index": 0,
                "verdict": "unsupported",
                "reason": "Because unsupported.",
            },
        ],
    }
    assert blocks_approval(resume)
    with pytest.raises(ResumeError, match="unsupported"):
        approve_resume(session, resume)


def test_unsupported_summary_blocks_approval(reviewed, session: Session) -> None:
    resume, run, task = reviewed
    import_review_result(session, run, verdicts(task, "unsupported", "supported"))
    assert resume.review["verdicts"][0]["entry_id"] is None
    assert blocks_approval(resume)
    with pytest.raises(ResumeError, match="unsupported"):
        approve_resume(session, resume)


def test_user_summary_is_flagged_and_must_cite_an_approved_fact(
    resume_ready, session: Session, app_paths
) -> None:
    written(session, app_paths, resume_ready)
    content = ResumeContent.model_validate(resume_ready.content)
    content.summary.text = "Backend engineer with 7 years of Python and Go."
    update_resume(session, resume_ready, ResumeUpdate(content=content))
    assert resume_ready.content["summary"]["origin"] == "user"
    summary_flags = [f for f in resume_ready.flags if f["entry_id"] is None]
    assert summary_flags == [
        {"entry_id": None, "bullet_index": None, "kind": "number", "value": "7"},
        {"entry_id": None, "bullet_index": None, "kind": "technology", "value": "Go"},
    ]

    cited = content.summary.statement_ids[0]
    session.get(FactStatement, cited).status = FactStatus.REJECTED
    session.commit()
    content.summary.text = "Backend engineer."
    with pytest.raises(ResumeError, match="at least one approved fact"):
        update_resume(session, resume_ready, ResumeUpdate(content=content))
    content.summary = None
    update_resume(session, resume_ready, ResumeUpdate(content=content))
    assert resume_ready.content["summary"] is None


def test_overstated_does_not_block(reviewed, session: Session) -> None:
    resume, run, task = reviewed
    import_review_result(session, run, verdicts(task, "overstated", "overstated"))
    assert not blocks_approval(resume)
    assert approve_resume(session, resume).status == ResumeStatus.APPROVED


@pytest.mark.parametrize(
    "change",
    ["missing", "unknown", "repeated", "bad_verdict", "long_reason", "wrong_task"],
)
def test_invalid_results_fail_the_run(reviewed, session: Session, change: str) -> None:
    resume, run, task = reviewed
    data = verdicts(task, "supported")
    if change == "missing":
        data["verdicts"] = []
    elif change == "unknown":
        data["verdicts"].append({"bullet": "B9", "verdict": "supported", "reason": "x"})
    elif change == "repeated":
        data["verdicts"].append(dict(data["verdicts"][0]))
    elif change == "bad_verdict":
        data["verdicts"][0]["verdict"] = "great"
    elif change == "long_reason":
        data["verdicts"][0]["reason"] = "x" * 301
    else:
        data["task_id"] = "0" * 32
    with pytest.raises(ResumeError):
        import_review_result(session, run, data)
    assert run.status == ResearchRunStatus.FAILED and run.error_message
    assert resume.review is None


def test_edit_makes_the_run_stale_and_clears_review(reviewed, session: Session) -> None:
    resume, run, task = reviewed
    update_resume(session, resume, ResumeUpdate(language="de"))
    with pytest.raises(ResumeError, match="changed after this run started"):
        import_review_result(session, run, verdicts(task, "supported"))
    assert run.status == ResearchRunStatus.FAILED and resume.review is None


def test_old_run_is_stale_and_edit_clears_stored_review(
    resume_ready, session: Session, app_paths
) -> None:
    written(session, app_paths, resume_ready)
    first = create_review_run(session, app_paths, resume_ready, ResearchMode.MANUAL)
    first_task = review_task(first)
    first.status = ResearchRunStatus.CANCELLED
    session.commit()
    second = create_review_run(session, app_paths, resume_ready, ResearchMode.MANUAL)
    first.status = ResearchRunStatus.EXPORTED
    with pytest.raises(ResumeError, match="changed after"):
        import_review_result(session, first, verdicts(first_task, "supported"))
    import_review_result(session, second, verdicts(review_task(second), "unsupported"))
    assert resume_ready.review
    content = ResumeContent.model_validate(resume_ready.content)
    content.entries[0].bullets[0].text = "Built a payments API."
    update_resume(session, resume_ready, ResumeUpdate(content=content))
    assert resume_ready.review is None


def test_import_refusals_and_routing(reviewed, session: Session, app_paths: AppPaths) -> None:
    resume, run, task = reviewed
    with pytest.raises(ResultFileError):
        import_run_result(session, app_paths, run, {"format": "nope"})
    run = session.get(ResearchRun, run.id)
    assert run.status == ResearchRunStatus.FAILED
    resume.reviewer_run_id = None  # failed run is not importable as current any more
    run.status = ResearchRunStatus.CANCELLED
    with pytest.raises(ResumeError, match="cancelled"):
        import_review_result(session, run, verdicts(task, "supported"))


def test_import_through_the_router(reviewed, session: Session, app_paths: AppPaths) -> None:
    resume, run, task = reviewed
    summary = import_run_result(session, app_paths, run, verdicts(task, "supported"))
    assert "Review saved" in summary.notes and resume.review is not None


def test_reviewer_runs_without_tools_and_has_schemas() -> None:
    command = build_command(
        "claude", ResearchPreferences(claude_max_turns=12), HELP, ResearchAgent.RESUME_REVIEWER
    )
    assert command[command.index("--tools") + 1] == ""
    assert "--allowedTools" not in command
    schema = structured_output_schema(ResearchAgent.RESUME_REVIEWER)
    assert "verdicts" in schema["properties"]
    files = exchange_files()
    assert REVIEW_TASK_SCHEMA_FILE in files and REVIEW_RESULT_SCHEMA_FILE in files
    assert "resume_reviewer.md" not in "".join(files)
