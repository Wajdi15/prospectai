"""Evidence inspection."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from prospectai.api.deps import SessionDep
from prospectai.db.enums import SourceType
from prospectai.schemas.evidence import EvidencePage
from prospectai.services.evidence_queries import EvidenceQuery, list_evidence

router = APIRouter(prefix="/api/evidence", tags=["evidence"])


@router.get("", response_model=EvidencePage)
def evidence(
    session: SessionDep,
    q: Annotated[str | None, Query(max_length=200)] = None,
    source_type: SourceType | None = None,
    research_run_id: int | None = None,
    prospect_id: int | None = None,
    include_demo: bool = True,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> EvidencePage:
    query = EvidenceQuery(
        text=q,
        source_type=source_type,
        research_run_id=research_run_id,
        prospect_id=prospect_id,
        include_demo=include_demo,
    )
    return list_evidence(session, query, limit=limit, offset=offset)
