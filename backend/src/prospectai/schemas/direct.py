"""The JSON stored for direct applications. The columns are read only through these models."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Self, TypeVar

from pydantic import BaseModel, ConfigDict, StringConstraints, ValidationError, model_validator

from prospectai.db.enums import SignalType, WantedPosition
from prospectai.db.models import Opportunity, Prospect
from prospectai.schemas.research import PublicUrl, Year


class DirectSignal(BaseModel):
    """A published growth sign (startup) or research work (professor)."""

    model_config = ConfigDict(extra="forbid")

    type: SignalType
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    # The page that reports it, which is not necessarily the organization's own.
    url: PublicUrl
    # For a growing team whose page shows no date, the day it was read (see published_on).
    date: dt.date | None = None
    year: Year | None = None

    @model_validator(mode="after")
    def _when_it_happened(self) -> Self:
        # Without either, nobody can tell whether it is still recent enough to mention.
        if self.date is None and self.year is None:
            raise ValueError("A date or a year is required.")
        return self

    @property
    def known_year(self) -> int | None:
        """The year, also when only the day is stored."""
        return self.year or (self.date.year if self.date else None)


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


def is_undated(signal: DirectSignal, posted_at: dt.datetime | None) -> bool:
    """Whether the date of the signal is only the day on which its page was read.

    The import accepts a page about a growing team without a date and stores the day it was
    read. `posted_at` stays empty then, and nothing may call that day the date of publication.
    """
    return signal.type is SignalType.GROWING_TEAM and posted_at is None


def published_on(opportunity: Opportunity) -> dt.date | None:
    """The day the signal was published, if its page says so."""
    signal = read_signal(opportunity)
    if signal is None or is_undated(signal, opportunity.posted_at):
        return None
    return signal.date


def read_request(prospect: Prospect) -> DirectRequest | None:
    return _read(DirectRequest, prospect.direct_request)
