"""Settings: data locations, backups, Claude CLI status and optional provider keys."""

from __future__ import annotations

import time
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Path, Request, status
from pydantic import BaseModel, ConfigDict, StringConstraints

from prospectai.api.deps import PathsDep, SecretStoreDep
from prospectai.services.data_management import backup_database
from prospectai.services.secrets import (
    PROVIDERS,
    SecretStoreUnavailableError,
    provider_secret_name,
)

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


class ProviderStatus(BaseModel):
    id: str
    name: str
    purpose: str
    website: str
    configured: bool
    enabled: bool
    implemented: bool
    note: str


class ProviderKeyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    api_key: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=512)]


ProviderId = Annotated[str, Path(pattern=r"^[a-z_]{2,40}$")]


def _secret_name(provider_id: str) -> str:
    try:
        return provider_secret_name(provider_id)
    except KeyError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown provider.") from exc


@router.get("/providers", response_model=list[ProviderStatus])
def list_providers(store: SecretStoreDep) -> list[ProviderStatus]:
    result = []
    for provider in PROVIDERS.values():
        try:
            configured = store.get(provider_secret_name(provider.id)) is not None
            note = "Adapter arrives in Phase 3. The provider stays disabled until then."
        except SecretStoreUnavailableError as exc:
            configured, note = False, str(exc)
        result.append(
            ProviderStatus(
                id=provider.id,
                name=provider.name,
                purpose=provider.purpose,
                website=provider.website,
                configured=configured,
                enabled=False,
                implemented=False,
                note=note,
            )
        )
    return result


@router.put("/providers/{provider_id}/key", status_code=status.HTTP_204_NO_CONTENT)
def set_provider_key(provider_id: ProviderId, body: ProviderKeyIn, store: SecretStoreDep) -> None:
    name = _secret_name(provider_id)
    try:
        store.set(name, body.api_key)
    except SecretStoreUnavailableError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc


@router.delete("/providers/{provider_id}/key", status_code=status.HTTP_204_NO_CONTENT)
def delete_provider_key(provider_id: ProviderId, store: SecretStoreDep) -> None:
    name = _secret_name(provider_id)
    try:
        store.delete(name)
    except SecretStoreUnavailableError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
