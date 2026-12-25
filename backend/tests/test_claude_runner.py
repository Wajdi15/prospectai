"""Claude Code runner, with a fake process. No real CLI is started in tests."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from prospectai.config import Settings
from prospectai.db.enums import ResearchAgent, ResearchMode, ResearchRunStatus
from prospectai.db.models import ResearchRun
from prospectai.main import create_app
from prospectai.paths import AppPaths
from prospectai.services import claude_cli, claude_runner
from prospectai.services.claude_cli import ClaudeCliStatus
from prospectai.services.claude_runner import (
    ClaudeRunner,
    build_command,
    extract_result,
    structured_output_schema,
)
from prospectai.services.preferences import ResearchPreferences, save_preferences
from tests.conftest import API_HEADERS, BASE_URL
from tests.research_data import make_item, make_result, new_run

HELP = "--print --output-format --tools --permission-mode --restricted --json-schema"
SUBSCRIPTION = ClaudeCliStatus(installed=True, logged_in=True, auth_method="claude.ai")


class FakeProcess:
    def __init__(self, stdout: str, returncode: int = 0, hang: bool = False) -> None:
        self.stdout_text = stdout
        self.returncode = returncode
        self.hang = hang
        self.killed = False
        self.prompt: str | None = None

    def communicate(self, prompt: str | None = None, timeout: float | None = None):
        if prompt is not None:
            self.prompt = prompt
        if self.hang and not self.killed:
            raise subprocess.TimeoutExpired("claude", timeout or 0)
        return self.stdout_text, ""

    def poll(self) -> int | None:
        return None

    def kill(self) -> None:
        self.killed = True


def make_runner(
    client: TestClient, paths: AppPaths, process: FakeProcess, calls: list, *, status=SUBSCRIPTION
) -> ClaudeRunner:
    exe = paths.data_root.parent / "claude-bin"
    exe.write_text("fake", encoding="utf-8")

    def popen(command: list[str], **kwargs: Any) -> FakeProcess:
        calls.append((command, kwargs))
        return process

    runner = ClaudeRunner(
        client.app.state.session_factory,  # type: ignore[attr-defined]
        paths,
        lambda: status,
        which=lambda name: str(exe),
        popen=popen,
        help_text=lambda exe: HELP,
        spawn=lambda target: target(),
    )
    client.app.state.claude_runner = runner  # type: ignore[attr-defined]
    return runner


def cli_output(result: dict[str, Any]) -> str:
    return json.dumps(
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "structured_output": result,
            "session_id": "x",
            "total_cost_usd": 0.1,
        }
    )


def test_command_is_restricted() -> None:
    command = build_command("claude", ResearchPreferences(claude_max_turns=7), HELP)
    joined = " ".join(command)
    assert command[command.index("--tools") + 1] == "WebSearch,WebFetch"
    assert command[command.index("--permission-mode") + 1] == "dontAsk"
    assert command[command.index("--max-turns") + 1] == "7"
    assert "WebFetch(domain:localhost)" in joined and "mcp__*" in joined
    for flag in ("--strict-mcp-config", "--no-session-persistence", "--restricted"):
        assert flag in command
    for dangerous in ("--dangerously-skip-permissions", "bypassPermissions", "Bash", "--api-key"):
        assert dangerous not in joined


def test_structured_output_schema_drops_unsupported_constraints() -> None:
    text = json.dumps(structured_output_schema())
    for keyword in ("maxLength", "minLength", "maxItems", "$defs", '"pattern"'):
        assert keyword not in text
    assert "draft-07" in text and "#/definitions/" in text


def assert_no_unused_definitions(schema: str) -> None:
    used = set(re.findall(r"#/definitions/(\w+)", schema))
    assert used == set(json.loads(schema)["definitions"])


def test_startup_hunter_is_not_offered_what_belongs_to_professors() -> None:
    schema = structured_output_schema(ResearchAgent.STARTUP_HUNTER)
    definitions = schema["definitions"]
    assert definitions["SignalType"]["enum"] == ["funding", "launch", "growing_team"]
    assert set(definitions["ResultSignal"]["properties"]) == {"type", "title", "url", "date"}
    assert "group" not in definitions["ResultItem"]["properties"]
    text = json.dumps(schema)
    for word in ("publication", "ResultGroup", "of a professor", "or professor"):
        assert word not in text
    assert_no_unused_definitions(text)


def test_professor_hunter_is_not_offered_what_belongs_to_startups() -> None:
    schema = structured_output_schema(ResearchAgent.PROFESSOR_HUNTER)
    definitions = schema["definitions"]
    assert definitions["SignalType"]["enum"] == ["publication", "project"]
    assert set(definitions["ResultSignal"]["properties"]) == {"type", "title", "url", "year"}
    assert set(definitions["ResultGroup"]["properties"]) == {"name", "url"}
    assert "group" in definitions["ResultItem"]["properties"]
    text = json.dumps(schema)
    for word in ("of the startup", "a startup", "growth", "funding", "job posting"):
        assert word not in text
    assert_no_unused_definitions(text)


def test_only_direct_agents_are_offered_the_fields_of_direct_applications() -> None:
    direct = ("signal", "application_policy", "contact_form")
    for agent in (ResearchAgent.STARTUP_HUNTER, ResearchAgent.PROFESSOR_HUNTER):
        text = json.dumps(structured_output_schema(agent))
        assert all(f'"{name}"' in text for name in direct)
    for agent in ("job_hunter", "client_hunter", "research_hunter", "company_researcher"):
        text = json.dumps(structured_output_schema(ResearchAgent(agent)))
        assert not [name for name in (*direct, "ResultGroup") if name in text]
        assert "to write to" not in text and "growth" not in text
        assert_no_unused_definitions(text)


def test_billing_variables_are_removed(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in claude_cli.BILLING_ENVIRONMENT:
        monkeypatch.setenv(name, "set")
    env = claude_cli.child_environment()
    assert not set(claude_cli.BILLING_ENVIRONMENT) & set(env)


def test_extract_result_reads_structured_output_or_text() -> None:
    result = make_result("a" * 32, [])
    assert extract_result(cli_output(result)) == result
    text_only = json.dumps(
        {
            "type": "result",
            "subtype": "success",
            "result": "```json\n" + json.dumps(result) + "\n```",
        }
    )
    assert extract_result(text_only) == result
    with pytest.raises(Exception, match="turn limit"):
        extract_result(
            json.dumps({"type": "result", "subtype": "error_max_turns", "is_error": True})
        )


def test_successful_run_imports_the_result(onboarded: TestClient, app_paths: AppPaths) -> None:
    run = new_run(onboarded, mode="claude_code")
    process = FakeProcess(cli_output(make_result(run["task_id"], [make_item()])))
    calls: list = []
    make_runner(onboarded, app_paths, process, calls)

    response = onboarded.post(f"/api/research/runs/{run['id']}/claude")
    assert response.status_code == 202, response.text
    final = onboarded.get(f"/api/research/runs/{run['id']}").json()
    assert final["status"] == "imported" and final["imported_count"] == 1

    command, kwargs = calls[0]
    assert run["task_id"] in (process.prompt or "")  # prompt via stdin, not argv
    assert all(run["task_id"] not in part for part in command)
    assert "ANTHROPIC_API_KEY" not in kwargs["env"]
    workdir = Path(kwargs["cwd"])
    assert not workdir.exists()  # temporary, removed afterwards
    assert not workdir.is_relative_to(app_paths.data_root)
    assert list(app_paths.results_dir.glob("*.json")) == []
    assert len(list((app_paths.archive_dir / "imported").glob("*.json"))) == 1


def test_run_requires_subscription_login(onboarded: TestClient, app_paths: AppPaths) -> None:
    run = new_run(onboarded, mode="claude_code")
    api_login = ClaudeCliStatus(installed=True, logged_in=True, auth_method="api_key")
    make_runner(onboarded, app_paths, FakeProcess(""), [], status=api_login)
    response = onboarded.post(f"/api/research/runs/{run['id']}/claude")
    assert response.status_code == 409
    assert "subscription" in response.json()["detail"]


def test_timeout_marks_the_run_failed(onboarded: TestClient, app_paths: AppPaths) -> None:
    run = new_run(onboarded, mode="claude_code")
    process = FakeProcess("", hang=True)
    make_runner(onboarded, app_paths, process, [])
    onboarded.post(f"/api/research/runs/{run['id']}/claude")
    final = onboarded.get(f"/api/research/runs/{run['id']}").json()
    assert process.killed
    assert final["status"] == "failed" and "did not finish" in final["error_message"]


def test_invalid_output_marks_the_run_failed(onboarded: TestClient, app_paths: AppPaths) -> None:
    run = new_run(onboarded, mode="claude_code")
    make_runner(onboarded, app_paths, FakeProcess("not json", returncode=0), [])
    onboarded.post(f"/api/research/runs/{run['id']}/claude")
    final = onboarded.get(f"/api/research/runs/{run['id']}").json()
    assert final["status"] == "failed" and "JSON" in final["error_message"]


def test_daily_limit(onboarded: TestClient, app_paths: AppPaths) -> None:
    save_preferences(app_paths, ResearchPreferences(claude_max_runs_per_day=1))
    first = new_run(onboarded, mode="claude_code")
    make_runner(
        onboarded, app_paths, FakeProcess(cli_output(make_result(first["task_id"], []))), []
    )
    assert onboarded.post(f"/api/research/runs/{first['id']}/claude").status_code == 202
    second = new_run(onboarded, mode="claude_code")
    response = onboarded.post(f"/api/research/runs/{second['id']}/claude")
    assert response.status_code == 409 and "Daily limit" in response.json()["detail"]


def test_windows_cmd_wrapper_is_never_executed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Patching os.name itself would make pathlib build Windows paths on Linux and macOS.
    monkeypatch.setattr(claude_cli, "_is_windows", lambda: True)
    wrapper = tmp_path / "claude.cmd"
    wrapper.write_text("@echo off", encoding="utf-8")
    assert claude_cli.resolve_executable(lambda name: str(wrapper)) is None
    native = tmp_path.joinpath(*claude_cli.NATIVE_BINARY)
    native.parent.mkdir(parents=True)
    native.write_text("exe", encoding="utf-8")
    assert claude_cli.resolve_executable(lambda name: str(wrapper)) == str(native)


def test_cli_error_reported_on_stdout_is_shown(onboarded: TestClient, app_paths: AppPaths) -> None:
    run = new_run(onboarded, mode="claude_code")
    stdout = json.dumps(
        {"type": "result", "subtype": "error_max_turns", "is_error": True, "num_turns": 21}
    )
    make_runner(onboarded, app_paths, FakeProcess(stdout, returncode=1), [])
    onboarded.post(f"/api/research/runs/{run['id']}/claude")
    final = onboarded.get(f"/api/research/runs/{run['id']}").json()
    assert final["status"] == "failed"
    assert "turn limit (21 turns)" in final["error_message"]


def test_restarting_a_failed_run_counts_against_the_daily_limit(
    onboarded: TestClient, app_paths: AppPaths
) -> None:
    save_preferences(app_paths, ResearchPreferences(claude_max_runs_per_day=1))
    run = new_run(onboarded, mode="claude_code")
    make_runner(onboarded, app_paths, FakeProcess("not json", returncode=0), [])
    assert onboarded.post(f"/api/research/runs/{run['id']}/claude").status_code == 202
    assert onboarded.get(f"/api/research/runs/{run['id']}").json()["status"] == "failed"
    response = onboarded.post(f"/api/research/runs/{run['id']}/claude")
    assert response.status_code == 409 and "Daily limit" in response.json()["detail"]


def test_web_fetch_is_denied_for_local_and_metadata_hosts() -> None:
    for host in ("localhost", "127.0.0.1", "[::1]", "169.254.169.254", "*.internal"):
        assert f"WebFetch(domain:{host})" in claude_runner.DENIED_TOOLS


def test_linux_runs_never_use_the_shared_tmp_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(claude_runner.sys, "platform", "linux")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    assert claude_runner.private_temp_root() == tmp_path
    monkeypatch.setattr(claude_runner.sys, "platform", "win32")
    assert claude_runner.private_temp_root() is None


# --- runs left "running" when the app closed ------------------------------------------------


def _leave_running(client: TestClient, run_id: int, mode: ResearchMode) -> None:
    """The state a closed or crashed app leaves behind: running, with no process."""
    with client.app.state.session_factory() as session:  # type: ignore[attr-defined]
        run = session.get(ResearchRun, run_id)
        run.status = ResearchRunStatus.RUNNING
        run.mode = mode
        session.commit()


@pytest.mark.parametrize("mode", [ResearchMode.CLAUDE_CODE, ResearchMode.ADAPTER])
def test_interrupted_run_is_failed_at_the_next_start(
    onboarded: TestClient, settings: Settings, app_paths: AppPaths, mode: ResearchMode
) -> None:
    run = new_run(onboarded, mode="claude_code")
    waiting = new_run(onboarded, mode="manual")
    _leave_running(onboarded, run["id"], mode)

    with TestClient(create_app(settings, paths=app_paths), base_url=BASE_URL, headers=API_HEADERS):
        pass  # the app starts again on the same data

    final = onboarded.get(f"/api/research/runs/{run['id']}").json()
    assert final["status"] == "failed" and final["finished_at"]
    assert "ProspectAI was closed before this run finished" in final["error_message"]
    untouched = onboarded.get(f"/api/research/runs/{waiting['id']}").json()
    assert untouched["status"] == "exported" and untouched["error_message"] is None


def test_interrupted_run_can_be_started_again(onboarded: TestClient, app_paths: AppPaths) -> None:
    run = new_run(onboarded, mode="claude_code")
    _leave_running(onboarded, run["id"], ResearchMode.CLAUDE_CODE)
    process = FakeProcess(cli_output(make_result(run["task_id"], [make_item()])))
    runner = make_runner(onboarded, app_paths, process, [])
    assert runner.fail_interrupted_runs() == 1
    assert onboarded.post(f"/api/research/runs/{run['id']}/claude").status_code == 202
    assert onboarded.get(f"/api/research/runs/{run['id']}").json()["status"] == "imported"


def test_running_run_without_a_process_can_be_cancelled(onboarded: TestClient) -> None:
    run = new_run(onboarded, mode="claude_code")
    _leave_running(onboarded, run["id"], ResearchMode.CLAUDE_CODE)
    response = onboarded.post(f"/api/research/runs/{run['id']}/cancel")
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "cancelled"


def test_public_source_import_in_progress_cannot_be_cancelled(onboarded: TestClient) -> None:
    run = new_run(onboarded, mode="claude_code")
    _leave_running(onboarded, run["id"], ResearchMode.ADAPTER)
    assert onboarded.post(f"/api/research/runs/{run['id']}/cancel").status_code == 409


def test_cancel_never_overwrites_a_run_that_just_finished(
    onboarded: TestClient, app_paths: AppPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = new_run(onboarded, mode="claude_code")
    _leave_running(onboarded, run["id"], ResearchMode.CLAUDE_CODE)
    runner = make_runner(onboarded, app_paths, FakeProcess(""), [])

    def finished_meanwhile(run_id: int) -> bool:
        with runner.session_factory() as session:
            session.get(ResearchRun, run_id).status = ResearchRunStatus.IMPORTED
            session.commit()
        return False

    monkeypatch.setattr(runner, "cancel", finished_meanwhile)
    assert onboarded.post(f"/api/research/runs/{run['id']}/cancel").status_code == 409
    assert onboarded.get(f"/api/research/runs/{run['id']}").json()["status"] == "imported"


def test_cancelling_a_live_run_is_left_to_its_process(
    onboarded: TestClient, app_paths: AppPaths
) -> None:
    run = new_run(onboarded, mode="claude_code")
    runner = make_runner(onboarded, app_paths, FakeProcess("{}"), [])
    pending: list = []
    runner.spawn = pending.append
    onboarded.post(f"/api/research/runs/{run['id']}/claude")
    assert onboarded.post(f"/api/research/runs/{run['id']}/cancel").json()["status"] == "running"
    pending[0]()  # the process ends after the kill
    final = onboarded.get(f"/api/research/runs/{run['id']}").json()
    assert final["status"] == "cancelled" and runner.active_run_id is None
