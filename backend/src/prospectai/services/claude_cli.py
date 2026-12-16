"""Detect the official Claude Code CLI and whether it is signed in with a subscription.

Only three fields of `claude auth status --json` are read: loggedIn, authMethod and
subscriptionType. Account details (email, organization) are ignored and never stored.
ANTHROPIC_API_KEY is removed from the child environment so that a CLI started by
ProspectAI can never fall back to pay-per-use API billing.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

TIMEOUT_SECONDS = 15


@dataclass(frozen=True)
class ClaudeCliStatus:
    installed: bool
    version: str | None = None
    logged_in: bool | None = None
    auth_method: str | None = None
    subscription_type: str | None = None
    api_key_in_environment: bool = False
    note: str = ""

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


# Variables that would switch Claude Code to pay-per-use API billing or another provider.
BILLING_ENVIRONMENT = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_BASE_URL",
    "CLAUDE_CODE_USE_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX",
    "CLAUDE_CODE_USE_FOUNDRY",
    "AWS_BEARER_TOKEN_BEDROCK",
)
NATIVE_BINARY = ("node_modules", "@anthropic-ai", "claude-code", "bin", "claude.exe")


def child_environment() -> dict[str, str]:
    env = dict(os.environ)
    for name in BILLING_ENVIRONMENT:
        env.pop(name, None)
    return env


def _is_windows() -> bool:
    return os.name == "nt"


def resolve_executable(which: Callable[[str], str | None] = shutil.which) -> str | None:
    """Path of the claude executable.

    On Windows, npm installs a .cmd wrapper. Batch files are run through cmd.exe, which
    parses arguments differently, so the native binary next to it is used instead.
    """
    found = which("claude")
    if not found:
        return None
    path = Path(found)
    if _is_windows() and path.suffix.lower() in (".cmd", ".bat", ""):
        native = path.parent.joinpath(*NATIVE_BINARY)
        if native.is_file():
            return str(native)
        if path.suffix.lower() in (".cmd", ".bat"):
            return None
    return str(path)


def detect_claude_cli(
    which: Callable[[str], str | None] = shutil.which,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> ClaudeCliStatus:
    api_key_set = bool(os.environ.get("ANTHROPIC_API_KEY"))
    executable = resolve_executable(which)
    if not executable:
        return ClaudeCliStatus(
            installed=False,
            api_key_in_environment=api_key_set,
            note="Claude Code CLI not found on PATH. Cowork and manual modes still work.",
        )

    def call(*args: str) -> subprocess.CompletedProcess[str] | None:
        try:
            return run(
                [executable, *args],
                capture_output=True,
                text=True,
                timeout=TIMEOUT_SECONDS,
                env=child_environment(),
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None

    version_result = call("--version")
    version = version_result.stdout.strip() if version_result and version_result.stdout else None

    status_result = call("auth", "status", "--json")
    logged_in = auth_method = subscription = None
    if status_result and status_result.stdout:
        try:
            data = json.loads(status_result.stdout)
            logged_in = bool(data.get("loggedIn"))
            auth_method = data.get("authMethod")
            subscription = data.get("subscriptionType")
        except (json.JSONDecodeError, AttributeError):
            pass

    if logged_in and auth_method == "claude.ai":
        note = "Signed in with a Claude subscription."
    elif logged_in:
        note = (
            "Signed in, but not with a claude.ai subscription. ProspectAI will not use API billing."
        )
    elif logged_in is False:
        note = "Installed but not signed in. Run `claude` once and sign in with your subscription."
    else:
        note = "Installed. Sign-in status could not be determined."
    return ClaudeCliStatus(
        installed=True,
        version=version,
        logged_in=logged_in,
        auth_method=auth_method,
        subscription_type=subscription,
        api_key_in_environment=api_key_set,
        note=note,
    )
