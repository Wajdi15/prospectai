"""Settings: data locations, backups and Claude CLI status. Sources: see api/sources.py."""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Request, status

from prospectai.api.deps import PathsDep
from prospectai.services.data_management import backup_database

router = APIRouter(prefix="/api/settings", tags=["settings"])
CLAUDE_STATUS_CACHE_SECONDS = 60

REMOTE_PROCESSING_NOTE = (
    "ProspectAI stores its data on this computer only. When you use Claude (Cowork, Claude "
    "Code or chat), the research task and any profile details included in it are processed "
    "by Anthropic under your Claude account terms. Share only what a task needs."
)


@router.get("/data-locations")
def data_locations(paths: PathsDep) -> dict[str, Any]:
    return {**paths.as_dict(), "remote_processing_note": REMOTE_PROCESSING_NOTE}


@router.post("/backup", status_code=status.HTTP_201_CREATED)
def create_backup(request: Request, paths: PathsDep) -> dict[str, Any]:
    target = backup_database(request.app.state.engine, paths)
    return {"file": str(target), "size_bytes": target.stat().st_size}


@router.get("/claude-cli")
def claude_cli_status(request: Request) -> dict[str, Any]:
    cache = request.app.state.claude_status_cache
    now = time.monotonic()
    if cache.get("value") is None or now - cache.get("at", 0) > CLAUDE_STATUS_CACHE_SECONDS:
        cache["value"] = request.app.state.claude_detector().as_dict()
        cache["at"] = now
    return cache["value"]
