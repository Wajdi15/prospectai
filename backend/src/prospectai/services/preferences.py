"""Local research preferences, stored as JSON in the private config folder."""

from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from prospectai.db.enums import ResumeLanguage
from prospectai.paths import AppPaths
from prospectai.services.outreach_rules import CountryRule, valid_country

logger = logging.getLogger(__name__)


class SourceSetting(BaseModel):
    """Per source or provider. Everything is off until the user turns it on."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    # Optional local cap on calls per quota period, on top of the provider's own quota.
    max_requests_per_period: int | None = Field(None, ge=0, le=100_000)


class OutreachPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Your own country rules, by ISO code. Each replaces the default for that country.
    rules: dict[str, CountryRule] = Field(default_factory=dict)
    # No new client draft to an organization you contacted within this many days.
    client_cooldown_days: int = Field(90, ge=0, le=3650)
    # No new message to a startup or research group you wrote to within this many days.
    direct_cooldown_days: int = Field(90, ge=0, le=3650)

    @field_validator("rules")
    @classmethod
    def _countries(cls, value: dict[str, CountryRule]) -> dict[str, CountryRule]:
        return {valid_country(code): rule for code, rule in value.items()}


DEFAULT_SECTION_TITLES: dict[str, dict[str, str]] = {
    "en": {
        "summary": "Summary",
        "experience": "Experience",
        "projects": "Projects",
        "skills": "Skills",
        "education": "Education",
    },
    "fr": {
        "summary": "Profil",
        "experience": "Expérience professionnelle",
        "projects": "Projets",
        "skills": "Compétences",
        "education": "Formation",
    },
    "de": {
        "summary": "Profil",
        "experience": "Berufserfahrung",
        "projects": "Projekte",
        "skills": "Kenntnisse",
        "education": "Ausbildung",
    },
}


def _default_section_titles() -> dict[ResumeLanguage, dict[str, str]]:
    return {
        ResumeLanguage(language): dict(titles)
        for language, titles in DEFAULT_SECTION_TITLES.items()
    }


class ResumePreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")

    engine: Literal["pdflatex", "xelatex", "lualatex"] = "pdflatex"
    engine_path: str | None = None
    page_limit: int = Field(1, ge=1, le=3)
    # One title per block and language.
    section_titles: dict[ResumeLanguage, dict[str, str]] = Field(
        default_factory=_default_section_titles
    )


class ResearchPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Import new result files from <exchange>/results automatically. Off by default.
    watch_results: bool = False
    watch_interval_seconds: int = Field(10, ge=2, le=3600)
    # Claude Code runner limits. Runs only start when the user clicks "Run".
    claude_timeout_minutes: int = Field(20, ge=1, le=120)
    claude_max_turns: int = Field(40, ge=1, le=200)
    claude_max_runs_per_day: int = Field(5, ge=0, le=50)
    # Public sources and optional providers, keyed by source id. Missing means off.
    sources: dict[str, SourceSetting] = Field(default_factory=dict)
    outreach: OutreachPreferences = Field(default_factory=OutreachPreferences)
    resume: ResumePreferences = Field(default_factory=ResumePreferences)

    def source(self, source_id: str) -> SourceSetting:
        return self.sources.get(source_id) or SourceSetting()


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
