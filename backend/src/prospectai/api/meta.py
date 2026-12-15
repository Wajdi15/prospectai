"""Health check and static reference data for the UI."""

from __future__ import annotations

import unicodedata
from typing import Any

from fastapi import APIRouter

from prospectai import __version__
from prospectai.countries import COUNTRIES
from prospectai.db.enums import ClaudeMode, QualificationKind, WorkAuthorization

router = APIRouter(prefix="/api", tags=["meta"])


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


def _sort_key(name: str) -> str:
    # "Åland Islands" sorts with A, "Türkiye" with T.
    return unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().casefold()


@router.get("/meta/options")
def options() -> dict[str, Any]:
    by_name = sorted(COUNTRIES.items(), key=lambda item: _sort_key(item[1]))
    return {
        "countries": [{"code": code, "name": name} for code, name in by_name],
        "claude_modes": [mode.value for mode in ClaudeMode],
        "work_authorization": [status.value for status in WorkAuthorization],
        "qualification_kinds": [kind.value for kind in QualificationKind],
    }
