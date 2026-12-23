"""Local data locations.

Two roots, both outside the source repository:

* data root: private (database, CVs, logs, backups, drafts, reports).
* exchange root: the only folder Claude is given access to (task and result files).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import platformdirs

from prospectai.config import Settings

APP_NAME = "ProspectAI"
EXCHANGE_NAME = "ProspectAI-Exchange"
DATA_SUBDIRS = (
    "db", "cv", "campaigns", "drafts", "reports", "backups", "logs", "config", "cache", "imports",
    "resume",
)  # fmt: skip
EXCHANGE_SUBDIRS = ("tasks", "results", "archive", "agents", "schemas")
DATABASE_FILENAME = "prospectai.sqlite3"

EXCHANGE_README = """# ProspectAI exchange folder

ProspectAI writes research task files to `tasks/`.
Claude (Cowork, Claude Code or a manual chat) writes JSON results to `results/`.
Imported results are moved to `archive/`.

Instructions for Claude are in `COWORK.md`, `CLAUDE.md` and `agents/`. The result format
is in `schemas/`. ProspectAI rewrites those files when it starts.

This folder contains only what is needed for research tasks. Your database, CV and
private notes are stored in a separate folder that Claude is never given.
"""


class UnsafeLocationError(RuntimeError):
    """Raised when a data directory would end up somewhere unsafe."""


def is_within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
    except ValueError:
        return False
    return True


def source_repo_root() -> Path | None:
    """Root of the Git checkout that contains this package, if any."""
    for parent in Path(__file__).resolve().parents:
        if (parent / ".git").exists():
            return parent
    return None


def validate_locations(data_root: Path, exchange_root: Path, repo_root: Path | None) -> None:
    if repo_root is not None:
        for label, root in (("data", data_root), ("exchange", exchange_root)):
            if is_within(root, repo_root):
                raise UnsafeLocationError(
                    f"The {label} directory must be outside the source repository. "
                    "Set PROSPECTAI_DATA_DIR / PROSPECTAI_EXCHANGE_DIR to another folder."
                )
    if is_within(data_root, exchange_root) or is_within(exchange_root, data_root):
        raise UnsafeLocationError(
            "The data and exchange directories must be separate (neither inside the other), "
            "so that Claude never gets access to private data."
        )


@dataclass(frozen=True)
class AppPaths:
    data_root: Path
    exchange_root: Path

    @property
    def db_dir(self) -> Path:
        return self.data_root / "db"

    @property
    def database_file(self) -> Path:
        return self.db_dir / DATABASE_FILENAME

    @property
    def cv_dir(self) -> Path:
        return self.data_root / "cv"

    @property
    def backups_dir(self) -> Path:
        return self.data_root / "backups"

    @property
    def logs_dir(self) -> Path:
        return self.data_root / "logs"

    @property
    def config_dir(self) -> Path:
        return self.data_root / "config"

    @property
    def tasks_dir(self) -> Path:
        return self.exchange_root / "tasks"

    @property
    def results_dir(self) -> Path:
        return self.exchange_root / "results"

    @property
    def archive_dir(self) -> Path:
        return self.exchange_root / "archive"

    @property
    def cache_dir(self) -> Path:
        return self.data_root / "cache"

    @property
    def imports_dir(self) -> Path:
        """Files the user downloads in a browser for ProspectAI to read (e.g. CORDIS data)."""
        return self.data_root / "imports"

    @property
    def resume_dir(self) -> Path:
        return self.data_root / "resume"

    @property
    def resume_template_dir(self) -> Path:
        return self.resume_dir / "template"

    @property
    def resume_output_dir(self) -> Path:
        return self.resume_dir / "output"

    @property
    def preferences_file(self) -> Path:
        return self.config_dir / "preferences.json"

    def ensure(self) -> None:
        """Create every directory. On POSIX systems they are readable by the owner only."""
        for root, subdirs in (
            (self.data_root, DATA_SUBDIRS),
            (self.exchange_root, EXCHANGE_SUBDIRS),
        ):
            for directory in (root, *(root / name for name in subdirs)):
                directory.mkdir(parents=True, exist_ok=True)
                if os.name == "posix":
                    directory.chmod(0o700)
        readme = self.exchange_root / "README.md"
        if not readme.exists():
            readme.write_text(EXCHANGE_README, encoding="utf-8")

    def as_dict(self) -> dict[str, str]:
        return {
            "data_root": str(self.data_root),
            "exchange_root": str(self.exchange_root),
            "database_file": str(self.database_file),
            "cv_dir": str(self.cv_dir),
            "backups_dir": str(self.backups_dir),
            "logs_dir": str(self.logs_dir),
        }


def default_data_root() -> Path:
    return Path(platformdirs.user_data_dir(APP_NAME, appauthor=False, roaming=False))


def default_exchange_root() -> Path:
    return Path(platformdirs.user_data_dir(EXCHANGE_NAME, appauthor=False, roaming=False))


def resolve_paths(settings: Settings, repo_root: Path | None = None) -> AppPaths:
    data_root = (settings.data_dir or default_data_root()).expanduser().resolve()
    exchange_root = (settings.exchange_dir or default_exchange_root()).expanduser().resolve()
    validate_locations(data_root, exchange_root, repo_root or source_repo_root())
    return AppPaths(data_root=data_root, exchange_root=exchange_root)
