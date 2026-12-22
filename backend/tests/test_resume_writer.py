from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.enums import ResearchAgent, ResearchMode, ResearchRunStatus, ResumeStatus
from prospectai.db.models import FactStatement, ResearchRun
from prospectai.paths import AppPaths
from prospectai.schemas.resume import RESUME_RESULT_SCHEMA_FILE, RESUME_TASK_SCHEMA_FILE
from prospectai.services.claude_runner import build_command, structured_output_schema
from prospectai.services.exchange_files import exchange_files, install_exchange_files
from prospectai.services.preferences import ResearchPreferences
from prospectai.services.resume.writer import (
    ResumeError,
    build_resume_task,
    create_writer_run,
    render_resume_prompt,
    resume_task,
)
from prospectai.services.run_prompts import prompt_for_run
from tests.test_claude_drafts import HELP
from tests.test_profile_api import FICTIONAL_ONBOARDING


def test_task_has_no_personal_details(
    onboarded: TestClient, resume_ready, session: Session, app_paths: AppPaths
) -> None:
    task = build_resume_task(session, app_paths, resume_ready)
    prompt = render_resume_prompt(task, ResearchMode.MANUAL)
    profile = onboarded.get("/api/profile").json()
    assert "id_map" not in prompt
    assert task.id_map  # kept in the task itself
    for secret in (
        profile.get("display_name"),
        profile.get("email"),
        profile.get("country"),
        FICTIONAL_ONBOARDING.get("display_name"),
        FICTIONAL_ONBOARDING.get("email"),
        "Springfield",
        "Freedonia",
        "Alex Example",
    ):
        if secret:
            assert str(secret) not in prompt, secret
    assert task.posting.untrusted is True
    assert task.blocks == ["summary", "experience", "projects", "skills", "education"]
    assert task.content_version == 3 and task.language == "en"


def test_task_ids_are_local_and_mapped(resume_ready, session: Session, app_paths) -> None:
    task = build_resume_task(session, app_paths, resume_ready)
    assert [f.id for f in task.facts] == ["F1", "F2", "F3"]
    assert [e.id for e in task.entries] == ["E1", "E2", "E3"]
    assert [r.id for r in task.requirements] == ["R1", "R2"]
    statement = session.get(FactStatement, task.id_map["F3"])
    assert statement is not None and statement.text == task.facts[2].text
    assert task.facts[2].entry == "E2"
    assert task.id_map["R2"] == 1
    assert "Python" in task.skills and "TypeScript" in task.skills


def test_unapproved_facts_are_left_out(resume_ready, session: Session, app_paths) -> None:
    from prospectai.db.enums import FactStatus

    first = session.get(FactStatement, resume_ready.selection["statement_ids"][0])
    first.status = FactStatus.REJECTED
    session.commit()
    task = build_resume_task(session, app_paths, resume_ready)
    assert len(task.facts) == 2
    assert all("payments" not in fact.text for fact in task.facts)


def test_writer_runs_without_tools() -> None:
    preferences = ResearchPreferences(claude_max_turns=12)
    command = build_command("claude", preferences, HELP, ResearchAgent.RESUME_WRITER)
    assert command[command.index("--tools") + 1] == ""
    assert "--allowedTools" not in command
    assert command[command.index("--max-turns") + 1] == "3"
    schema = json.loads(command[command.index("--json-schema") + 1])
    assert "coverage" in schema["properties"] and "items" not in schema["properties"]
    assert structured_output_schema(ResearchAgent.RESUME_WRITER)["properties"]["entries"]


def test_create_writer_run_links_the_resume(
    resume_ready, session: Session, app_paths: AppPaths
) -> None:
    run = create_writer_run(session, app_paths, resume_ready, ResearchMode.MANUAL)
    assert run.agent == ResearchAgent.RESUME_WRITER and run.status == ResearchRunStatus.EXPORTED
    assert resume_ready.writer_run_id == run.id
    assert resume_ready.writer_task_id == run.task_uuid
    assert (app_paths.tasks_dir / f"{run.task_uuid}.json").is_file()
    stored = json.loads((app_paths.tasks_dir / f"{run.task_uuid}.json").read_text("utf-8"))
    assert stored["id_map"]["F1"] and stored["content_version"] == 3
    task = resume_task(run)
    assert task.task_id == run.task_uuid
    prompt = prompt_for_run(run, ResearchMode.MANUAL)
    assert prompt.task_id == run.task_uuid and "Résumé Writer" in prompt.text
    assert prompt.result_file == f"results/{run.task_uuid}.json"
    assert "id_map" not in (app_paths.tasks_dir / f"{run.task_uuid}.prompt.md").read_text("utf-8")


def test_second_writer_run_is_refused(resume_ready, session: Session, app_paths) -> None:
    run = create_writer_run(session, app_paths, resume_ready, ResearchMode.MANUAL)
    with pytest.raises(ResumeError, match="already writing"):
        create_writer_run(session, app_paths, resume_ready, ResearchMode.MANUAL)
    run.status = ResearchRunStatus.FAILED
    session.commit()
    again = create_writer_run(session, app_paths, resume_ready, ResearchMode.MANUAL)
    assert again.id != run.id and resume_ready.writer_run_id == again.id
    assert session.query(ResearchRun).count() == 2


def test_only_a_draft_can_be_written(resume_ready, session: Session, app_paths) -> None:
    resume_ready.status = ResumeStatus.APPROVED
    session.commit()
    with pytest.raises(ResumeError, match="draft"):
        create_writer_run(session, app_paths, resume_ready, ResearchMode.MANUAL)


def test_schema_files_are_installed(client: TestClient, app_paths: AppPaths) -> None:
    install_exchange_files(app_paths)
    for name, title in (
        (RESUME_TASK_SCHEMA_FILE, "ResumeTask"),
        (RESUME_RESULT_SCHEMA_FILE, "ResumeResult"),
    ):
        schema = json.loads((app_paths.exchange_root / name).read_text("utf-8"))
        assert schema["title"] == title
        assert name in exchange_files()
    result = json.loads((app_paths.exchange_root / RESUME_RESULT_SCHEMA_FILE).read_text("utf-8"))
    assert result["properties"]["format"]["const"] == "prospectai.resume_result.v1"
    assert result["additionalProperties"] is False


def test_task_leaves_out_other_entries(resume_ready, session: Session, app_paths: AppPaths) -> None:
    from prospectai.db.enums import FactKind
    from prospectai.db.models import FactEntry

    task = build_resume_task(session, app_paths, resume_ready)
    assert task.entries
    for entry in task.entries:
        session.get(FactEntry, task.id_map[entry.id]).kind = FactKind.OTHER
    session.flush()
    other = build_resume_task(session, app_paths, resume_ready)
    assert other.entries == [] and other.facts == []
