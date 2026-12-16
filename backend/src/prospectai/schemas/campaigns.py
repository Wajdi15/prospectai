"""Request and response models for campaigns and scoring."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

from prospectai.db.enums import CampaignKind, CampaignStatus
from prospectai.schemas.profile import CountryList, ShortText, ShortTextList

Weight = Annotated[int, Field(ge=0, le=100, strict=True)]


class Weights(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fit: Weight
    relevance: Weight
    evidence: Weight
    location: Weight
    freshness: Weight

    @model_validator(mode="after")
    def _adds_up(self) -> Weights:
        total = self.fit + self.relevance + self.evidence + self.location + self.freshness
        if total != 100:
            raise ValueError(f"Weights must add up to 100, not {total}.")
        return self


DailyTarget = Annotated[int, Field(ge=0, le=200)]


class CampaignCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: ShortText
    kind: CampaignKind
    daily_target: DailyTarget = 0
    target_countries: CountryList = []
    keywords: ShortTextList = []
    scoring_weights: Weights | None = None


class CampaignUpdate(BaseModel):
    """Partial update: only the fields that are sent change. Null weights mean the default."""

    model_config = ConfigDict(extra="forbid")

    name: ShortText | None = None
    kind: CampaignKind | None = None
    status: CampaignStatus | None = None
    daily_target: DailyTarget | None = None
    target_countries: CountryList | None = None
    keywords: ShortTextList | None = None
    scoring_weights: Weights | None = None

    @model_validator(mode="after")
    def _no_null_for_required(self) -> CampaignUpdate:
        for field in ("name", "kind", "status", "daily_target"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be empty.")
        return self


class CampaignOut(BaseModel):
    id: int
    name: str
    kind: CampaignKind
    status: CampaignStatus
    daily_target: int
    target_countries: list[str]
    keywords: list[str]
    scoring_weights: Weights
    uses_default_weights: bool
    is_demo: bool
    created_at: datetime
    prospect_count: int
    new_today: int
    average_score: float | None
    by_status: dict[str, int]
    run_count: int
    last_run_at: datetime | None


class CriterionInfo(BaseModel):
    key: str
    label: str
    default_weight: int


class RescoreOut(BaseModel):
    scored: int
