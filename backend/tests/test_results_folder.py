"""Importing result files from the exchange folder, by button or by the watcher."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from prospectai.paths import AppPaths
from prospectai.services.result_watcher import ResultWatcher
from tests.research_data import make_item, make_result, new_run


def write_result(paths: AppPaths, task_id: str, payload: object) -> None:
    text = payload if isinstance(payload, str) else json.dumps(payload)
    (paths.results_dir / f"{task_id}.json").write_text(text, encoding="utf-8")


def test_folder_import_imports_and_archives(onboarded: TestClient, app_paths: AppPaths) -> None:
    run = new_run(onboarded, mode="cowork")
    write_result(app_paths, run["task_id"], make_result(run["task_id"], [make_item()]))
    (app_paths.results_dir / "notes.txt").write_text("ignored", encoding="utf-8")

    outcomes = onboarded.post("/api/research/import-folder").json()
    assert [(o["status"], o["imported"]) for o in outcomes] == [("imported", 1)]
    assert onboarded.get(f"/api/research/runs/{run['id']}").json()["status"] == "imported"
    assert not (app_paths.results_dir / f"{run['task_id']}.json").exists()
    assert (app_paths.results_dir / "notes.txt").exists()
    assert len(list((app_paths.archive_dir / "imported").iterdir())) == 1
    assert onboarded.post("/api/research/import-folder").json() == []


def test_bad_or_unknown_files_are_moved_to_failed(
    onboarded: TestClient, app_paths: AppPaths
) -> None:
    run = new_run(onboarded, mode="cowork")
    write_result(app_paths, run["task_id"], "{ broken json")
    write_result(app_paths, "f" * 32, make_result("f" * 32, [make_item()]))

    outcomes = {o["file"]: o for o in onboarded.post("/api/research/import-folder").json()}
    assert outcomes[f"{run['task_id']}.json"]["status"] == "failed"
    assert outcomes[f"{'f' * 32}.json"]["message"] == "No research run has this task id."
    failed_run = onboarded.get(f"/api/research/runs/{run['id']}").json()
    assert failed_run["status"] == "failed" and failed_run["error_message"]
    assert len(list((app_paths.archive_dir / "failed").iterdir())) == 2


def test_watcher_waits_until_a_file_stops_changing(
    onboarded: TestClient, app_paths: AppPaths
) -> None:
    run = new_run(onboarded, mode="cowork")
    watcher = ResultWatcher(onboarded.app.state.session_factory, app_paths, lambda: 1)  # type: ignore[attr-defined]
    write_result(app_paths, run["task_id"], make_result(run["task_id"], [make_item()]))

    assert watcher.poll_once() == []  # first sighting: wait one interval
    outcomes = watcher.poll_once()
    assert [o.status for o in outcomes] == ["imported"]


def test_watcher_setting_is_off_by_default_and_persists(
    onboarded: TestClient, app_paths: AppPaths
) -> None:
    settings = onboarded.get("/api/research/settings").json()
    assert settings["watch_results"] is False
    settings.update(watch_results=True, watch_interval_seconds=60)
    assert onboarded.put("/api/research/settings", json=settings).status_code == 200
    assert onboarded.app.state.result_watcher.running  # type: ignore[attr-defined]
    assert json.loads(app_paths.preferences_file.read_text("utf-8"))["watch_results"] is True
    settings["watch_results"] = False
    onboarded.put("/api/research/settings", json=settings)
    assert not onboarded.app.state.result_watcher.running  # type: ignore[attr-defined]
    bad = onboarded.put("/api/research/settings", json={**settings, "claude_max_turns": 0})
    assert bad.status_code == 422
