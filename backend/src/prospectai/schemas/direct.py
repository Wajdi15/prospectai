"""The JSON stored for direct applications. The columns are read only through these models."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Self, TypeVar

from pydantic import BaseModel, ConfigDict, StringConstraints, ValidationError, model_validator

from prospectai.db.enums import SignalType, WantedPosition
from prospectai.db.models import Opportunity, Prospect


class DirectSignal(BaseModel):
    """A published growth sign (startup) or research work (professor)."""

    model_config = ConfigDict(extra="forbid")

    type: SignalType
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    # The page that reports it, which is not necessarily the organization's own.
    url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    date: dt.date | None = None
    year: int | None = None

    @model_validator(mode="after")
    def _when_it_happened(self) -> Self:
        # Without either, nobody can tell whether it is still recent enough to mention.
        if self.date is None and self.year is None:
            raise ValueError("A date or a year is required.")
        return self


class DirectRequest(BaseModel):
    """What the user was looking for when the prospect was found."""

    model_config = ConfigDict(extra="forbid")

    position: WantedPosition
    fields: list[str] = []


_Model = TypeVar("_Model", bound=BaseModel)


def _read(model: type[_Model], stored: object) -> _Model | None:
    try:
        return model.model_validate(stored)
    except ValidationError:
        return None


def read_signal(opportunity: Opportunity) -> DirectSignal | None:
    return _read(DirectSignal, opportunity.signal)


def read_request(prospect: Prospect) -> DirectRequest | None:
    return _read(DirectRequest, prospect.direct_request)
