"""Downloads of the prospect list as CSV or JSON."""

from __future__ import annotations

import json

from fastapi import APIRouter
from fastapi.responses import Response

from prospectai.api.deps import SessionDep
from prospectai.api.prospects import QueryDep
from prospectai.services import exports

router = APIRouter(prefix="/api/exports", tags=["exports"])
NO_STORE = {"Cache-Control": "no-store"}


def _download(content: str, media_type: str, extension: str) -> Response:
    headers = {
        **NO_STORE,
        "Content-Disposition": f'attachment; filename="{exports.filename(extension)}"',
    }
    return Response(content=content.encode("utf-8"), media_type=media_type, headers=headers)


@router.get("/prospects.csv")
def prospects_csv(session: SessionDep, query: QueryDep) -> Response:
    return _download(exports.export_csv(session, query), "text/csv; charset=utf-8", "csv")


@router.get("/prospects.json")
def prospects_json(session: SessionDep, query: QueryDep) -> Response:
    content = json.dumps(exports.export_json(session, query), ensure_ascii=False, indent=2)
    return _download(content, "application/json", "json")
