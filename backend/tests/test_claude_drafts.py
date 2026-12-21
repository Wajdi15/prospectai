"""Email Writer runs: the task Claude sees, the checks on its answer and the Claude Code path."""

from __future__ import annotations

import json
from typing import Any

from fastapi.testclient import TestClient

from prospectai.db.enums import ResearchAgent
from prospectai.paths import AppPaths
from prospectai.services.claude_runner import build_command, structured_output_schema
from prospectai.services.preferences import ResearchPreferences
from tests.research_data import make_item
from tests.test_claude_runner import HELP, FakeProcess, cli_output, make_runner
from tests.test_outreach import by_value, eligibility, import_items

ADDRESS = "sam.sample@acme.example.com"


def start(client: TestClient, mode: str = "manual") -> tuple[int, dict[str, Any], int]:
    prospect = import_items(client, [make_item()])[0]
    channel = by_value(eligibility(client, prospect))[ADDRESS]["channel_id"]
    response = client.post(
        "/api/drafts/claude", json={"prospect_id": prospect, "channel_id": channel, "mode": mode}
    )
    assert response.status_code == 201, response.text
    run = client.get(f"/api/research/runs/{response.json()['run_id']}").json()
    return prospect, run, channel


def result(task_id: str, **overrides: Any) -> dict[str, Any]:
    return {
        "format": "prospectai.draft_result.v1",
        "task_id": task_id,
        "status": "drafted",
        "subject": "Senior Backend Engineer: payments API experience",
        "body": "Dear Sam Sample,\n\nYour posting describes a payments API built with Python "
        "and FastAPI, which is the stack I use every day.\n\nKind regards,",
        "language": "en",
        "evidence_ids": [],
        **overrides,
    }


def paste(client: TestClient, run: dict[str, Any], data: dict[str, Any]):
    return client.post(f"/api/research/runs/{run['id']}/import", json={"content": json.dumps(data)})


def test_task_carries_no_addresses_or_personal_details(
    onboarded: TestClient, app_paths: AppPaths
) -> None:
    _, run, _ = start(onboarded)
    assert run["agent"] == "email_writer" and run["requested_count"] == 1
    prompt = onboarded.get(f"/api/research/runs/{run['id']}/prompt").json()
    text = prompt["prompt"]
    assert prompt["result_file"] == f"results/{run['task_id']}.json"
    assert "prospectai.draft_result.v1" in text and "Email Writer" in text
    for private in (ADDRESS, "jobs@acme.example.com", "Alex Example", "Portugal"):
        assert private not in text
    assert "(address removed)" in text  # the channel's evidence excerpt quoted the address
    task = json.loads((app_paths.tasks_dir / f"{run['task_id']}.json").read_text("utf-8"))
    assert (
        task["format"] == "prospectai.draft_task.v1" and task["recipient"]["name"] == "Sam Sample"
    )
    assert (app_paths.tasks_dir / f"{run['task_id']}.prompt.md").is_file()
    # Schemas for Cowork are in the exchange folder.
    assert (app_paths.exchange_root / "schemas" / "draft_result.v1.schema.json").is_file()


def test_pasted_draft_is_checked_and_stored(onboarded: TestClient) -> None:
    prospect, run, channel = start(onboarded)
    # A second run for the same channel waits for the first.
    again = onboarded.post(
        "/api/drafts/claude",
        json={"prospect_id": prospect, "channel_id": channel, "mode": "manual"},
    )
    assert again.status_code == 409

    task_id = run["task_id"]
    rejected = {
        "email address": result(task_id, body=result(task_id)["body"] + f"\nWrite to {ADDRESS}"),
        "placeholder": result(task_id, body="Dear [Name],\n\n" + "I build APIs. " * 5),
        "unknown link": result(task_id, body=result(task_id)["body"] + " https://evil.example.net"),
        "unknown evidence": result(task_id, evidence_ids=[999999]),
        "wrong task": result("0" * 32),
        "declined": {**result(task_id), "status": "declined", "reason": "Too few facts."},
        "extra field": {**result(task_id), "send": True},
    }
    for name, data in rejected.items():
        response = paste(onboarded, run, data)
        assert response.status_code == 422, (name, response.text)
    assert onboarded.get("/api/drafts").json() == []

    response = paste(onboarded, run, result(task_id))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["run"]["status"] == "imported" and body["run"]["draft_id"]
    draft = onboarded.get(f"/api/drafts/{body['run']['draft_id']}").json()
    assert draft["origin"] == "claude" and draft["status"] == "draft"
    assert draft["recipient"] == ADDRESS and draft["closing"] == "Alex Example"
    assert draft["evidence_ids"]  # filled from the task when Claude cites none

    assert paste(onboarded, run, result(task_id)).status_code == 409  # already imported


def test_email_writer_runs_without_tools() -> None:
    preferences = ResearchPreferences(claude_max_turns=12)
    command = build_command("claude", preferences, HELP, ResearchAgent.EMAIL_WRITER)
    assert command[command.index("--tools") + 1] == ""
    assert "--allowedTools" not in command
    assert command[command.index("--max-turns") + 1] == "3"
    schema = json.loads(command[command.index("--json-schema") + 1])
    assert "subject" in schema["properties"] and "items" not in schema["properties"]
    assert "maxLength" not in json.dumps(structured_output_schema(ResearchAgent.EMAIL_WRITER))


def test_claude_code_draft_run(onboarded: TestClient, app_paths: AppPaths) -> None:
    _, run, _ = start(onboarded, mode="claude_code")
    process = FakeProcess(cli_output(result(run["task_id"])))
    calls: list = []
    make_runner(onboarded, app_paths, process, calls)
    response = onboarded.post(f"/api/research/runs/{run['id']}/claude")
    assert response.status_code == 202, response.text
    final = onboarded.get(f"/api/research/runs/{run['id']}").json()
    assert final["status"] == "imported" and final["draft_id"]
    command, _ = calls[0]
    assert command[command.index("--tools") + 1] == ""
    assert ADDRESS not in (process.prompt or "")
