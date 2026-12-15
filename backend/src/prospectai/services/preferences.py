"""Local research preferences, stored as JSON in the private config folder."""

from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from prospectai.paths import AppPaths

logger = logging.getLogger(__name__)


class ResearchPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Import new result files from <exchange>/results automatically. Off by default.
    watch_results: bool = False
    watch_interval_seconds: int = Field(10, ge=2, le=3600)
    # Claude Code runner limits. Runs only start when the user clicks "Run".
    claude_timeout_minutes: int = Field(20, ge=1, le=120)
    claude_max_turns: int = Field(40, ge=1, le=200)
    claude_max_runs_per_day: int = Field(5, ge=0, le=50)


def load_preferences(paths: AppPaths) -> ResearchPreferences:
    file = paths.preferences_file
    if not file.is_file():
        return ResearchPreferences()
    try:
        return ResearchPreferences.model_validate(json.loads(file.read_text(encoding="utf-8")))
    except (OSError, ValueError, ValidationError):
        logger.warning("Preferences file is unreadable; using defaults.")
        return ResearchPreferences()


def save_preferences(paths: AppPaths, preferences: ResearchPreferences) -> None:
    file = paths.preferences_file
    file.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=file.parent, prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(preferences.model_dump_json(indent=2))
        Path(tmp).replace(file)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
