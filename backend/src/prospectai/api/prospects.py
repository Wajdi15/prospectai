"""Prospect list and details with evidence. Full management arrives in Phase 4."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from prospectai.api.deps import SessionDep
from prospectai.db.enums import ProspectKind
from prospectai.schemas.research_api import ProspectDetail, ProspectPage
from prospectai.services import prospect_queries

router = APIRouter(prefix="/api/prospects", tags=["prospects"])


@router.get("", response_model=ProspectPage)
def list_prospects(
    session: SessionDep,
    kind: ProspectKind | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    include_demo: bool = True,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ProspectPage:
    return prospect_queries.list_prospects(
        session, kind=kind, query=q, include_demo=include_demo, limit=limit, offset=offset
    )


@router.get("/{prospect_id}", response_model=ProspectDetail)
def get_prospect(prospect_id: int, session: SessionDep) -> ProspectDetail:
    detail = prospect_queries.prospect_detail(session, prospect_id)
    if detail is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Prospect not found.")
    return detail
