"""Optional Claude Code runner (mode B).

Runs the official `claude` CLI in print mode for one research run, only when the user
clicks "Run", and only when the CLI is signed in with a Claude subscription. Limits:

* tools: WebSearch and WebFetch only (no shell, no file access, no MCP servers);
* permission mode dontAsk: anything not pre-approved is denied, nothing prompts;
* a turn limit, a timeout, one run at a time and a daily cap (all configurable);
* an empty temporary working directory, outside both ProspectAI folders;
* billing-related environment variables removed, so it never falls back to API billing.

The prompt goes to stdin, so no profile text ends up on a command line. The CLI's JSON
output is read for `structured_output` or `result` only; the result is then validated and
imported exactly like a file from Cowork or a manual chat.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import platformdirs
import sqlalchemy as sa
from pydantic import BaseModel
from sqlalchemy.orm import Session, sessionmaker

from prospectai.db.base import utcnow
from prospectai.db.enums import (
    DIRECT_KINDS,
    ProspectKind,
    QuotaPeriod,
    ResearchAgent,
    ResearchMode,
    ResearchRunStatus,
)
from prospectai.db.models import ResearchRun
from prospectai.logging_setup import redact
from prospectai.paths import AppPaths
from prospectai.schemas.drafts import DraftResult
from prospectai.schemas.research import (
    AGENT_KIND,
    DIRECT_ITEM_FIELDS,
    GROWTH_SIGNS,
    RESEARCH_WORK,
    ResearchResultDocument,
)
from prospectai.schemas.resume import ResumeResult, ReviewResult
from prospectai.services.claude_cli import ClaudeCliStatus, child_environment, resolve_executable
from prospectai.services.draft_tasks import DraftTaskError, ensure_startable
from prospectai.services.drafts import DraftError
from prospectai.services.preferences import ResearchPreferences, load_preferences
from prospectai.services.research_import import (
    ResultFileError,
    import_result_file,
    mark_failed,
    parse_result_text,
)
from prospectai.services.run_prompts import RunPromptError, prompt_for_run
from prospectai.services.sources.quota import QuotaGuard

logger = logging.getLogger(__name__)

ALLOWED_TOOLS = "WebSearch,WebFetch"
INTERRUPTED_MESSAGE = "ProspectAI was closed before this run finished. Start it again."
# Local and cloud-metadata hosts. Permission rules match host names, not address ranges,
# so private IP ranges cannot be listed here; see SECURITY.md.
DENIED_HOSTS = (
    "localhost",
    "*.localhost",
    "127.0.0.1",
    "[::1]",
    "0.0.0.0",  # noqa: S104 - a host to deny, not a bind address
    "169.254.169.254",
    "metadata.google.internal",
    "*.internal",
    "*.local",
    "*.home.arpa",
)
DENIED_TOOLS = ",".join([*(f"WebFetch(domain:{h})" for h in DENIED_HOSTS), "mcp__*"])
# Every start counts against the daily cap, including restarts of a failed run.
USAGE_ID = "claude_code"
# Documented flags. Optional ones are used only when `claude --help` lists them.
OPTIONAL_FLAGS = ("--restricted", "--json-schema")
REQUIRED_FLAGS = ("--print", "--output-format", "--tools", "--permission-mode")
UNSUPPORTED_SCHEMA_KEYS = frozenset(
    {
        "minLength",
        "maxLength",
        "maxItems",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "multipleOf",
        "pattern",
        "default",
    }
)


def private_temp_root() -> Path | None:
    """Parent folder for run working directories; None means the system temp folder.

    The working directory is never inside the data root, so Claude cannot reach the
    database or CV. Claude Code also reads CLAUDE.md files from parent folders, so the
    parent must not be writable by other users: the system temp folder is per-user on
    Windows and macOS, but /tmp is shared on Linux.
    """
    if not sys.platform.startswith("linux"):
        return None
    runtime = os.environ.get("XDG_RUNTIME_DIR", "")
    if runtime and Path(runtime).is_dir():
        return Path(runtime)
    root = Path(platformdirs.user_cache_dir("ProspectAI-Claude", appauthor=False))
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    return root


class ClaudeRunnerError(RuntimeError):
    """The run cannot start, or Claude Code did not return a usable result."""


# The writers and the reviewer only handle text: no tools at all, and a few turns are enough.
DRAFT_MAX_TURNS = 3
TOOLLESS_AGENTS = frozenset(
    {ResearchAgent.EMAIL_WRITER, ResearchAgent.RESUME_WRITER, ResearchAgent.RESUME_REVIEWER}
)
RESULT_MODELS: dict[ResearchAgent, type[BaseModel]] = {
    ResearchAgent.EMAIL_WRITER: DraftResult,
    ResearchAgent.RESUME_WRITER: ResumeResult,
    ResearchAgent.RESUME_REVIEWER: ReviewResult,
}


def _fit_to_kind(schema: dict[str, Any], kind: ProspectKind) -> None:
    """Offer an agent only what its results can have.

    A contact form rejects a job, for example, and a publication is no growth sign of a startup.
    The descriptions are replaced too: in the models they are written for all kinds.
    """
    definitions = schema["definitions"]
    item = definitions["ResultItem"]
    if kind not in DIRECT_KINDS:
        item["description"] = (
            "One opportunity: a job posting, a client need or a research position."
        )
        for name in DIRECT_ITEM_FIELDS:
            del item["properties"][name]
        for name in ("ResultSignal", "SignalType", "ResultGroup", "ApplicationPolicy"):
            del definitions[name]
        definitions["ResultChannel"]["properties"]["type"]["enum"].remove("contact_form")
    elif kind == ProspectKind.STARTUP:
        item["description"] = "One startup to write to although no job is advertised."
        del item["properties"]["group"]
        del definitions["ResultGroup"]
        signal = definitions["ResultSignal"]
        signal["description"] = "The published growth sign of the startup."
        del signal["properties"]["year"]
        definitions["SignalType"]["enum"] = [sign.value for sign in GROWTH_SIGNS]
    elif kind == ProspectKind.PROFESSOR:
        item["description"] = "One professor to write to although no job is advertised."
        signal = definitions["ResultSignal"]
        signal["description"] = "One publication or funded project of the professor."
        del signal["properties"]["date"]
        definitions["SignalType"]["description"] = "What kind of work it is."
        definitions["SignalType"]["enum"] = [work.value for work in RESEARCH_WORK]


def structured_output_schema(agent: ResearchAgent = ResearchAgent.JOB_HUNTER) -> dict[str, Any]:
    """A draft-07 version of the result schema without constraints Claude does not support.

    Strict validation still happens locally after the run.
    """

    def simplify(node: Any) -> Any:
        if isinstance(node, dict):
            result = {}
            for key, value in node.items():
                if key in UNSUPPORTED_SCHEMA_KEYS:
                    continue
                if key == "minItems":
                    value = min(int(value), 1)
                if key == "$ref" and isinstance(value, str):
                    value = value.replace("#/$defs/", "#/definitions/")
                result["definitions" if key == "$defs" else key] = simplify(value)
            return result
        if isinstance(node, list):
            return [simplify(item) for item in node]
        return node

    model = RESULT_MODELS.get(agent, ResearchResultDocument)
    schema = simplify(model.model_json_schema())
    if agent in AGENT_KIND:
        _fit_to_kind(schema, AGENT_KIND[agent])
    return {"$schema": "http://json-schema.org/draft-07/schema#", **schema}


def build_command(
    executable: str,
    preferences: ResearchPreferences,
    help_text: str,
    agent: ResearchAgent = ResearchAgent.JOB_HUNTER,
) -> list[str]:
    writer = agent in TOOLLESS_AGENTS
    command = [executable, "--print", "--output-format", "json", "--permission-mode", "dontAsk"]
    if writer:
        command += ["--tools", ""]
    else:
        command += ["--tools", ALLOWED_TOOLS, "--allowedTools", ALLOWED_TOOLS]
    command += [
        "--disallowedTools",
        DENIED_TOOLS,
        "--strict-mcp-config",
        "--no-session-persistence",
        "--disable-slash-commands",
        "--max-turns",
        str(
            min(preferences.claude_max_turns, DRAFT_MAX_TURNS)
            if writer
            else preferences.claude_max_turns
        ),
    ]
    if "--restricted" in help_text:
        command.append("--restricted")
    if "--json-schema" in help_text:
        schema = structured_output_schema(agent)
        command += ["--json-schema", json.dumps(schema, separators=(",", ":"))]
    return command


def extract_result(stdout: str) -> dict[str, Any]:
    """Read the result from `claude --print --output-format json`."""
    try:
        data = json.loads(stdout)
    except ValueError as exc:
        raise ClaudeRunnerError("Claude Code did not return JSON output.") from exc
    if isinstance(data, list):
        data = next(
            (m for m in reversed(data) if isinstance(m, dict) and m.get("type") == "result"), {}
        )
    if not isinstance(data, dict):
        raise ClaudeRunnerError("Unexpected output from Claude Code.")
    logger.info(
        "Claude Code finished: subtype=%s, turns=%s", data.get("subtype"), data.get("num_turns")
    )
    if data.get("is_error") or data.get("subtype") not in (None, "success"):
        reason = str(data.get("subtype") or "error")
        if reason == "error_max_turns":
            raise ClaudeRunnerError(
                f"Claude Code reached the turn limit ({data.get('num_turns')} turns) before "
                "finishing. Raise the turn limit in Settings or ask for fewer items."
            )
        errors = data.get("errors")
        detail = f": {redact(str(errors[0]))[:300]}" if isinstance(errors, list) and errors else ""
        raise ClaudeRunnerError(f"Claude Code stopped ({reason}){detail}")
    structured = data.get("structured_output")
    if isinstance(structured, dict):
        return structured
    text = data.get("result")
    if isinstance(text, str) and text.strip():
        try:
            return parse_result_text(text)
        except ResultFileError as exc:
            raise ClaudeRunnerError(str(exc)) from exc
    raise ClaudeRunnerError("Claude Code returned no result.")


@dataclass
class _Active:
    run_id: int
    process: subprocess.Popen[str] | None = None
    cancelled: bool = False


class ClaudeRunner:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        paths: AppPaths,
        detector: Callable[[], ClaudeCliStatus],
        *,
        which: Callable[[str], str | None] = shutil.which,
        popen: Callable[..., subprocess.Popen[str]] = subprocess.Popen,
        help_text: Callable[[str], str] | None = None,
        spawn: Callable[[Callable[[], None]], None] | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.paths = paths
        self.detector = detector
        self.which = which
        self.popen = popen
        self.help_text = help_text or _cli_help
        self.spawn = spawn or _spawn_thread
        self._lock = threading.Lock()
        self._active: _Active | None = None

    @property
    def active_run_id(self) -> int | None:
        active = self._active
        return active.run_id if active else None

    def start(self, run_id: int) -> None:
        with self._lock:
            if self._active is not None:
                raise ClaudeRunnerError("Another Claude Code run is in progress.")
            preferences = load_preferences(self.paths)
            executable = self._check_cli()
            help_text = self.help_text(executable)
            missing = [flag for flag in REQUIRED_FLAGS if flag not in help_text]
            if missing:
                raise ClaudeRunnerError(
                    "This Claude Code version lacks required options. Update Claude Code."
                )
            with self.session_factory() as session:
                run = self._startable_run(session, run_id, preferences)
                try:
                    prompt = prompt_for_run(run, ResearchMode.CLAUDE_CODE).text
                except RunPromptError as exc:
                    raise ClaudeRunnerError(str(exc)) from exc
                agent = run.agent
                run.status = ResearchRunStatus.RUNNING
                run.started_at = utcnow()
                run.finished_at = None
                run.error_message = None
                session.commit()
                task_id = run.task_uuid or ""
            command = build_command(executable, preferences, help_text, agent)
            self._active = _Active(run_id)
        timeout = preferences.claude_timeout_minutes * 60
        self.spawn(lambda: self._execute(run_id, task_id, command, prompt, timeout))

    def fail_interrupted_runs(self) -> int:
        """Fail the runs that were still running when the app closed. Call it at startup.

        Nothing else ends them, and an open run blocks other work, such as approving a résumé.
        A failed run can be started again, and a result that still arrives can be imported.
        """
        with self.session_factory() as session:
            runs = session.scalars(
                sa.select(ResearchRun).where(ResearchRun.status == ResearchRunStatus.RUNNING)
            ).all()
            for run in runs:
                logger.warning("Run %s was interrupted when the app closed", run.id)
                mark_failed(session, run, INTERRUPTED_MESSAGE)
            return len(runs)

    def cancel(self, run_id: int) -> bool:
        """Stop the active run. False when this runner is not running it."""
        with self._lock:  # start() holds it until the run it marked running is active
            active = self._active
        if active is None or active.run_id != run_id:
            return False
        active.cancelled = True
        if active.process is not None and active.process.poll() is None:
            active.process.kill()
        return True

    # --- internals -----------------------------------------------------------------------

    def _check_cli(self) -> str:
        status = self.detector()
        if not status.installed:
            raise ClaudeRunnerError("Claude Code is not installed. Use Cowork or manual mode.")
        if not status.logged_in or status.auth_method != "claude.ai":
            raise ClaudeRunnerError(
                "Claude Code must be signed in with a Claude subscription (run `claude` and "
                "sign in). ProspectAI never uses API keys."
            )
        executable = resolve_executable(self.which)
        if executable is None:
            raise ClaudeRunnerError(
                "Could not find the Claude Code program. On Windows, reinstall Claude Code "
                "so that claude.exe is available."
            )
        return executable

    def _startable_run(
        self, session: Session, run_id: int, preferences: ResearchPreferences
    ) -> ResearchRun:
        run = session.get(ResearchRun, run_id)
        if run is None:
            raise ClaudeRunnerError("Research run not found.")
        if run.mode == ResearchMode.ADAPTER:
            raise ClaudeRunnerError("This run came from a public source, not from Claude.")
        if run.status not in (ResearchRunStatus.EXPORTED, ResearchRunStatus.FAILED):
            raise ClaudeRunnerError(f"A run with status '{run.status.value}' cannot be started.")
        if run.agent == ResearchAgent.EMAIL_WRITER:
            try:
                ensure_startable(session, preferences.outreach, run)
            except (DraftTaskError, DraftError) as exc:
                raise ClaudeRunnerError(str(exc)) from exc
        usage = QuotaGuard(session, USAGE_ID, QuotaPeriod.DAY).usage()
        if usage.request_count >= preferences.claude_max_runs_per_day:
            raise ClaudeRunnerError(
                f"Daily limit of {preferences.claude_max_runs_per_day} Claude Code runs reached. "
                "Change it in Settings, or use Cowork or manual mode."
            )
        usage.request_count += 1
        usage.last_request_at = utcnow()
        run.mode = ResearchMode.CLAUDE_CODE
        return run

    def _execute(
        self, run_id: int, task_id: str, command: list[str], prompt: str, timeout: int
    ) -> None:
        workdir = Path(tempfile.mkdtemp(prefix="prospectai-claude-", dir=private_temp_root()))
        try:
            stdout = self._run_process(command, prompt, timeout, workdir)
            if stdout is None:
                return
            result = extract_result(stdout)
            self._deliver(task_id, result)
        except ClaudeRunnerError as exc:
            self._fail(run_id, str(exc))
        except Exception:
            logger.exception("Claude Code run %s failed", run_id)
            self._fail(run_id, "The Claude Code run failed unexpectedly; see the log file.")
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
            with self._lock:
                self._active = None

    def _run_process(
        self, command: list[str], prompt: str, timeout: int, workdir: Path
    ) -> str | None:
        active = self._active
        if active is None:  # pragma: no cover - set by start()
            raise ClaudeRunnerError("No active run.")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        process = self.popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=workdir,
            env=child_environment(),
            creationflags=flags,
        )
        active.process = process
        try:
            stdout, stderr = process.communicate(prompt, timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            raise ClaudeRunnerError(
                f"Claude Code did not finish within {timeout // 60} minutes and was stopped."
            ) from None
        if active.cancelled:
            self._set_status(active.run_id, ResearchRunStatus.CANCELLED, "Cancelled by the user.")
            return None
        if process.returncode != 0:
            # The CLI reports errors such as error_max_turns as JSON on stdout.
            if (stdout or "").lstrip().startswith(("{", "[")):
                extract_result(stdout)  # raises with the CLI's own reason
                return stdout
            detail = redact((stderr or "").strip())[-300:]
            raise ClaudeRunnerError(
                f"Claude Code exited with code {process.returncode}."
                + (f" {detail}" if detail else "")
            )
        return stdout

    def _deliver(self, task_id: str, result: dict[str, Any]) -> None:
        """Place the result in results/ (atomically) and import it like any other file."""
        results = self.paths.results_dir
        results.mkdir(parents=True, exist_ok=True)
        target = results / f"{task_id}.json"
        fd, tmp = tempfile.mkstemp(dir=results, prefix=".tmp-", suffix=".part")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(result, handle, ensure_ascii=False, indent=2)
        Path(tmp).replace(target)
        with self.session_factory() as session:
            outcome = import_result_file(session, self.paths, target)
        logger.info("Claude Code run imported: %s", outcome.status)

    def _fail(self, run_id: int, message: str) -> None:
        with self.session_factory() as session:
            run = session.get(ResearchRun, run_id)
            if run is not None and run.status == ResearchRunStatus.RUNNING:
                mark_failed(session, run, message)

    def _set_status(self, run_id: int, status: ResearchRunStatus, message: str) -> None:
        with self.session_factory() as session:
            run = session.get(ResearchRun, run_id)
            if run is not None:
                run.status = status
                run.error_message = message
                run.finished_at = utcnow()
                session.commit()


def _spawn_thread(target: Callable[[], None]) -> None:
    threading.Thread(target=target, name="claude-code-run", daemon=True).start()


def _cli_help(executable: str) -> str:
    try:
        completed = subprocess.run(
            [executable, "--help"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            env=child_environment(),
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return completed.stdout or ""
