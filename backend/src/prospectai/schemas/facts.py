"""Fact bank input models (limits from the resume tailoring design, section 1)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from prospectai.db.enums import FactKind, FactSource, FactStatus

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Organization = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
Location = Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]
DatesText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)]
StatementText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]
Technology = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


def _check_url(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    if len(value) > 2048:
        raise ValueError("URL is too long.")
    try:
        parts = urlsplit(value)
    except ValueError as exc:
        raise ValueError("Not a valid URL.") from exc
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("Only http and https URLs are accepted.")
    return value


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EntryIn(_Strict):
    kind: FactKind
    title: Title
    organization: Organization | None = None
    location: Location | None = None
    dates_text: DatesText | None = None
    url: str | None = None
    technologies: list[Technology] | None = Field(default=None, max_length=30)

    _url = field_validator("url")(_check_url)


class EntryUpdate(_Strict):
    kind: FactKind | None = None
    title: Title | None = None
    organization: Organization | None = None
    location: Location | None = None
    dates_text: DatesText | None = None
    url: str | None = None
    technologies: list[Technology] | None = Field(default=None, max_length=30)
    sort_order: int | None = None

    _url = field_validator("url")(_check_url)


class StatementIn(_Strict):
    text: StatementText
    technologies: list[Technology] | None = Field(default=None, max_length=30)


class StatementUpdate(_Strict):
    text: StatementText | None = None
    technologies: list[Technology] | None = Field(default=None, max_length=30)
    sort_order: int | None = None


class FactStatementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    entry_id: int
    text: str
    technologies: list[str]
    source: FactSource
    source_ref: str | None
    source_excerpt: str | None
    status: FactStatus
    edited: bool
    sort_order: int
    is_demo: bool
    created_at: datetime
    updated_at: datetime


class FactEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: FactKind
    title: str
    organization: str | None
    location: str | None
    dates_text: str | None
    url: str | None
    technologies: list[str]
    source: FactSource
    source_ref: str | None
    status: FactStatus
    edited: bool
    sort_order: int
    is_demo: bool
    created_at: datetime
    updated_at: datetime
    statements: list[FactStatementOut]


class GithubListIn(_Strict):
    username: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class GithubImportIn(GithubListIn):
    repos: list[Annotated[str, StringConstraints(min_length=1, max_length=200)]] = Field(
        max_length=100
    )


class PortfolioImportIn(_Strict):
    url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2048)]
    text: str


class ImportOut(BaseModel):
    entries_added: int
    statements_added: int
    skipped: int
    stopped_at_limit: bool = False
    reset_at: datetime | None = None


class GithubRepoOut(BaseModel):
    name: str
    description: str | None
    url: str
    language: str | None
    fork: bool
    archived: bool
    pushed_at: datetime


class AllowanceOut(BaseModel):
    remaining: int | None
    reset_at: datetime | None


class GithubListOut(BaseModel):
    repos: list[GithubRepoOut]
    allowance: AllowanceOut
