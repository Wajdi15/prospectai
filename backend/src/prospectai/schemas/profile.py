"""Request and response models for the profile and onboarding API."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from prospectai.countries import normalize_country
from prospectai.db.enums import ClaudeMode, QualificationKind, WorkAuthorization

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _no_control_chars(value: str) -> str:
    if _CONTROL_CHARS.search(value):
        raise ValueError("Control characters are not allowed.")
    return value


CountryCode = Annotated[str, AfterValidator(normalize_country)]
ShortText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=120),
    AfterValidator(_no_control_chars),
]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result = []
    for value in values:
        key = value.casefold()
        if key not in seen:
            seen.add(key)
            result.append(value)
    return result


ShortTextList = Annotated[list[ShortText], Field(max_length=60), AfterValidator(_dedupe)]
CountryList = Annotated[list[CountryCode], Field(max_length=60), AfterValidator(_dedupe)]


class DailyTargets(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job: int = Field(15, ge=0, le=200)
    client: int = Field(10, ge=0, le=200)
    research: int = Field(5, ge=0, le=200)
    startup: int = Field(5, ge=0, le=200)
    professor: int = Field(5, ge=0, le=200)


class Qualification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: QualificationKind
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    source: Literal["cv", "manual"] = "manual"


class ProfileUpdate(BaseModel):
    """Partial update: only the fields that are sent are changed."""

    model_config = ConfigDict(extra="forbid")

    display_name: ShortText | None = None
    headline: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None = None
    summary: LongText | None = None
    current_country: CountryCode | None = None
    target_countries: CountryList | None = None
    work_authorization: dict[CountryCode, WorkAuthorization] | None = None
    target_roles: ShortTextList | None = None
    target_industries: ShortTextList | None = None
    services_offered: ShortTextList | None = None
    skills: ShortTextList | None = None
    qualifications: Annotated[list[Qualification], Field(max_length=60)] | None = None
    daily_targets: DailyTargets | None = None
    claude_mode: ClaudeMode | None = None
    # Outreach: added to drafts exactly as written.
    signature: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = (
        None
    )
    postal_address: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] | None
    ) = None


class CvInfo(BaseModel):
    original_name: str
    size_bytes: int
    sha256: str
    uploaded_at: datetime
    text_characters: int


class ProfileOut(BaseModel):
    id: int
    display_name: str | None
    headline: str | None
    summary: str | None
    current_country: str | None
    target_countries: list[str]
    work_authorization: dict[str, WorkAuthorization]
    target_roles: list[str]
    target_industries: list[str]
    services_offered: list[str]
    skills: list[str]
    qualifications: list[Qualification]
    daily_targets: DailyTargets
    claude_mode: ClaudeMode
    signature: str | None = None
    postal_address: str | None = None
    cv: CvInfo | None
    onboarding_completed: bool
    onboarding_completed_at: datetime | None
    is_demo: bool
    created_at: datetime
    updated_at: datetime


class Suggestion(BaseModel):
    kind: Literal["skill", "education", "certification", "language"]
    text: str
    source_line: str


class CvUploadResult(BaseModel):
    cv: CvInfo
    suggestions: list[Suggestion]


class OnboardingIncomplete(BaseModel):
    missing: list[str]
