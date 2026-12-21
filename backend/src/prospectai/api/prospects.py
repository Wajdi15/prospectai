"""Prospect list with filters, details with evidence and score, status and notes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from prospectai.api.deps import SessionDep
from prospectai.db.enums import EligibilityStatus, ProspectKind, ProspectStatus, RemotePolicy
from prospectai.db.models import Prospect
from prospectai.schemas.research_api import (
    BulkResult,
    BulkStatus,
    ProspectDetail,
    ProspectFilters,
    ProspectPage,
    ProspectSort,
    ProspectUpdate,
)
from prospectai.services import prospect_queries, prospect_service
from prospectai.services.prospect_queries import ProspectQuery

router = APIRouter(prefix="/api/prospects", tags=["prospects"])


def prospect_query(
    campaign_id: int | None = None,
    kind: ProspectKind | None = None,
    status_: Annotated[list[ProspectStatus] | None, Query(alias="status")] = None,
    country: Annotated[str | None, Query(pattern=r"^[A-Za-z]{2}$")] = None,
    source: Annotated[str | None, Query(max_length=60)] = None,
    remote_policy: RemotePolicy | None = None,
    min_score: Annotated[int | None, Query(ge=0, le=100)] = None,
    has_contact: bool | None = None,
    eligibility: EligibilityStatus | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    include_demo: bool = True,
    sort: ProspectSort = "newest",
) -> ProspectQuery:
    return ProspectQuery(
        campaign_id=campaign_id,
        kind=kind,
        statuses=list(status_ or []),
        country=country,
        source=source,
        remote_policy=remote_policy,
        min_score=min_score,
        has_contact=has_contact,
        eligibility=eligibility,
        text=q,
        include_demo=include_demo,
        sort=sort,
    )


QueryDep = Annotated[ProspectQuery, Depends(prospect_query)]


@router.get("", response_model=ProspectPage)
def list_prospects(
    session: SessionDep,
    query: QueryDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ProspectPage:
    return prospect_queries.list_prospects(session, query, limit=limit, offset=offset)


@router.get("/filters", response_model=ProspectFilters)
def filter_options(session: SessionDep) -> ProspectFilters:
    return prospect_queries.filter_options(session)


@router.post("/bulk-status", response_model=BulkResult)
def bulk_status(body: BulkStatus, session: SessionDep) -> BulkResult:
    return BulkResult(updated=prospect_service.bulk_status(session, body.ids, body.status))


@router.get("/{prospect_id}", response_model=ProspectDetail)
def get_prospect(prospect_id: int, session: SessionDep) -> ProspectDetail:
    detail = prospect_queries.prospect_detail(session, prospect_id)
    if detail is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Prospect not found.")
    return detail


@router.patch("/{prospect_id}", response_model=ProspectDetail)
def update_prospect(prospect_id: int, body: ProspectUpdate, session: SessionDep) -> ProspectDetail:
    prospect = session.get(Prospect, prospect_id)
    if prospect is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Prospect not found.")
    prospect_service.update_prospect(session, prospect, body.model_dump(exclude_unset=True))
    return get_prospect(prospect_id, session)
