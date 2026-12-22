"""Fact bank input models (limits from the resume tailoring design, section 1)."""

from __future__ import annotations

from typing import Annotated
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from prospectai.db.enums import FactKind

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
