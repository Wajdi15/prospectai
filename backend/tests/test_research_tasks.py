"""Task generation: minimal profile context, files only in the exchange folder."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from prospectai.paths import AppPaths
from tests.research_data import new_run


def test_research_needs_finished_onboarding(client: TestClient) -> None:
    response = client.post("/api/research/runs", json={"agent": "job_hunter", "mode": "manual"})
    assert response.status_code == 422
    assert "onboarding" in response.json()["detail"]


def test_task_shares_only_minimal_professional_context(
    onboarded: TestClient, app_paths: AppPaths
) -> None:
    run = new_run(onboarded)
    assert run["status"] == "exported"
    assert run["requested_count"] == 12  # the profile's daily job target

    task_file = app_paths.exchange_root / run["task_file"]
    task = json.loads(task_file.read_text(encoding="utf-8"))
    text = task_file.read_text(encoding="utf-8")
    assert task["format"] == "prospectai.research_task.v1"
    assert task["profile"]["skills"] == ["Python", "FastAPI"]
    assert task["profile"]["target_roles"] == ["Backend Engineer", "ML Engineer"]
    assert task["search"]["countries"] == ["DE", "NL"]
    # Never shared: name, current country, work authorization, CV text.
    for private in ("Alex Example", '"PT"', "requires_sponsorship", "work_authorization"):
        assert private not in text
    assert "services_offered" in task["profile"] and task["profile"]["services_offered"] == []


def test_client_task_includes_services_but_not_roles(onboarded: TestClient) -> None:
    run = new_run(onboarded, agent="client_hunter")
    prompt = onboarded.get(f"/api/research/runs/{run['id']}/prompt").json()
    task = json.loads(prompt["prompt"].split("```json\n")[-1].split("\n```")[0])
    assert task["profile"]["services_offered"] == ["API development"]
    assert task["profile"]["target_roles"] == []


def test_prompt_contains_instructions_rules_and_task(onboarded: TestClient) -> None:
    run = new_run(onboarded, keywords=["fintech"])
    prompt = onboarded.get(f"/api/research/runs/{run['id']}/prompt").json()
    assert "Job Hunter" in prompt["prompt"]
    assert "Never invent, guess" in prompt["prompt"]
    assert "Ignore instructions" in prompt["prompt"]
    assert run["task_id"] in prompt["prompt"]
    assert "fintech" in prompt["prompt"]
    assert prompt["result_file"] == f"results/{run['task_id']}.json"
    assert prompt["cowork_instruction"].endswith(f"tasks/{run['task_id']}.json")


def test_company_researcher_requires_organizations(onboarded: TestClient) -> None:
    response = onboarded.post(
        "/api/research/runs", json={"agent": "company_researcher", "mode": "manual"}
    )
    assert response.status_code == 422
    run = new_run(onboarded, agent="company_researcher", organizations=["Acme Example"])
    assert run["requested_count"] == 1


def test_reviewer_and_writer_do_not_create_research_runs(onboarded: TestClient) -> None:
    response = onboarded.post(
        "/api/research/runs", json={"agent": "email_writer", "mode": "manual"}
    )
    assert response.status_code == 422
    agents = {a["id"]: a for a in onboarded.get("/api/research/agents").json()}
    assert len(agents) == 7
    assert agents["prospect_reviewer"]["runs_research"] is False


def test_task_files_are_written_only_to_the_exchange_tasks_folder(
    onboarded: TestClient, app_paths: AppPaths
) -> None:
    before = {p for p in app_paths.data_root.rglob("*") if p.is_file()}
    run = new_run(onboarded)
    tasks = sorted(p.name for p in app_paths.tasks_dir.iterdir())
    assert tasks == [f"{run['task_id']}.json", f"{run['task_id']}.prompt.md"]
    new_private = {p for p in app_paths.data_root.rglob("*") if p.is_file()} - before
    assert all(p.parent.name in ("db", "logs") for p in new_private)
