"""Acceptance check: a full onboarding run writes nothing inside the source repository."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from prospectai.paths import AppPaths, source_repo_root
from tests.test_profile_api import FICTIONAL_ONBOARDING


def _repo_snapshot(repo: Path) -> dict[str, float]:
    skip = {".git", "node_modules", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache", "dist"}
    snapshot = {}
    for root, dirs, files in os.walk(repo):
        dirs[:] = [d for d in dirs if d not in skip]
        for name in files:
            path = Path(root) / name
            snapshot[str(path)] = path.stat().st_mtime
    return snapshot


def test_onboarding_writes_only_outside_the_repository(
    client: TestClient, app_paths: AppPaths, fictional_pdf: bytes
) -> None:
    repo = source_repo_root()
    if repo is None:
        pytest.skip("not running from a Git checkout")
    assert not app_paths.data_root.is_relative_to(repo)
    before = _repo_snapshot(repo)
    time.sleep(0.01)

    client.post("/api/profile/cv", files={"file": ("cv.pdf", fictional_pdf)})
    client.put("/api/profile", json=FICTIONAL_ONBOARDING)
    client.post("/api/profile/complete-onboarding")
    client.post("/api/settings/backup")
    # Phase 2: research tasks, the synthetic demo and a folder import.
    assert client.post(
        "/api/research/runs", json={"agent": "job_hunter", "mode": "cowork"}
    ).is_success
    assert client.post("/api/research/demo").is_success
    client.post("/api/research/import-folder")

    assert _repo_snapshot(repo) == before
    created = {
        p.relative_to(app_paths.data_root).parts[0]
        for p in app_paths.data_root.rglob("*")
        if p.is_file()
    }
    assert {"db", "cv", "backups", "logs"} <= created
