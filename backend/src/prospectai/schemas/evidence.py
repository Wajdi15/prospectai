"""Response models for evidence inspection."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from prospectai.db.enums import SourceType


class SupportedRecord(BaseModel):
    kind: Literal["opportunity", "organization", "contact", "channel", "none"]
    label: str
    prospect_id: int | None


class EvidenceRow(BaseModel):
    id: int
    source_url: str
    source_title: str | None
    source_type: SourceType
    retrieved_at: datetime
    excerpt: str | None
    research_run_id: int | None
    is_demo: bool
    supports: SupportedRecord


class EvidencePage(BaseModel):
    items: list[EvidenceRow]
    total: int
