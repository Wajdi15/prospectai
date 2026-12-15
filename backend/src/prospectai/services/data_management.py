"""Local backups of the SQLite database."""

from __future__ import annotations

import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import sqlalchemy as sa

from prospectai.paths import AppPaths


def backup_database(engine: sa.Engine, paths: AppPaths) -> Path:
    """Consistent online copy using SQLite's backup API (safe while the app runs)."""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    target = paths.backups_dir / f"prospectai-{stamp}.sqlite3"
    raw = engine.raw_connection()
    try:
        destination = sqlite3.connect(target)
        try:
            raw.driver_connection.backup(destination)  # type: ignore[union-attr]
        finally:
            destination.close()
    finally:
        raw.close()
    if os.name == "posix":
        target.chmod(0o600)
    return target


def list_backups(paths: AppPaths) -> list[Path]:
    return sorted(paths.backups_dir.glob("prospectai-*.sqlite3"), reverse=True)
