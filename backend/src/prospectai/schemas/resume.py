"""Stored résumé content models."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ContentBullet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    statement_ids: list[int]
    origin: Literal["claude", "user"]


class ContentSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    statement_ids: list[int]
    origin: Literal["claude", "user"] = "claude"


class ContentEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entry_id: int
    bullets: list[ContentBullet]


class ResumeContent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: ContentSummary | None = None
    entries: list[ContentEntry] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    coverage: list[dict] = Field(default_factory=list)
