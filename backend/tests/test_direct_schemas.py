"""Data of direct applications: the JSON columns, the new defaults and what stays refused."""

from __future__ import annotations

import datetime as dt

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.orm import Session

from prospectai.db.enums import DIRECT_KINDS, ProspectKind, SignalType, WantedPosition
from prospectai.db.models import Opportunity, Prospect, UserProfile
from prospectai.paths import AppPaths
from prospectai.schemas.direct import (
    DirectRequest,
    DirectSignal,
    published_on,
    read_request,
    read_signal,
)
from prospectai.schemas.research_api import KindCounts
from prospectai.services.campaigns import DEFAULT_CAMPAIGN_NAMES
from prospectai.services.contact_intel import ContactIntel
from prospectai.services.secrets import MemorySecretStore
from prospectai.services.sources.quota import SourceError
from tests.source_data import enable

SIGNAL = {
    "type": "funding",
    "title": "Example Robotics raises a seed round",
    "url": "https://news.example.com/seed",
}


def test_signal_needs_a_date_or_a_year() -> None:
    with pytest.raises(ValidationError):
        DirectSignal.model_validate(SIGNAL)
    dated = DirectSignal.model_validate({**SIGNAL, "date": "2026-11-02"})
    assert dated.date == dt.date(2026, 11, 2)
    assert dated.type is SignalType.FUNDING
    assert DirectSignal.model_validate({**SIGNAL, "year": 2025}).year == 2025


@pytest.mark.parametrize(
    "wrong",
    [
        {"title": "x" * 301},
        {"year": 1899},
        {"year": 2101},
        {"url": "not a url"},
        {"url": "javascript:alert(1)"},
        {"url": "http://127.0.0.1/news"},
        {"url": f"https://example.com/{'x' * 2048}"},
    ],
)
def test_signal_values_are_limited(wrong: dict[str, object]) -> None:
    values = {**SIGNAL, "year": 2026, **wrong}
    with pytest.raises(ValidationError):
        DirectSignal.model_validate(values)
    # A row that was stored before the limit counts as no signal.
    assert read_signal(Opportunity(signal=values)) is None


def test_stored_values_are_read_back() -> None:
    stored = DirectSignal.model_validate({**SIGNAL, "date": "2026-11-02"})
    assert read_signal(Opportunity(signal=stored.model_dump(mode="json"))) == stored
    request = DirectRequest(position=WantedPosition.DOCTORATE, fields=["robotics"])
    assert read_request(Prospect(direct_request=request.model_dump(mode="json"))) == request


@pytest.mark.parametrize("stored", [None, {}, {"type": "rumour"}, ["funding"], "funding"])
def test_unreadable_signal_is_none(stored: object) -> None:
    assert read_signal(Opportunity(signal=stored)) is None


@pytest.mark.parametrize("stored", [None, {}, {"position": "boss"}, "internship"])
def test_unreadable_request_is_none(stored: object) -> None:
    assert read_request(Prospect(direct_request=stored)) is None


def test_published_date_of_a_signal() -> None:
    posted = dt.datetime(2026, 11, 2, tzinfo=dt.UTC)

    def published(posted_at: dt.datetime | None, **values: object) -> dt.date | None:
        signal = {**SIGNAL, **values}
        return published_on(Opportunity(signal=signal, posted_at=posted_at))

    assert published(posted, date="2026-11-02") == dt.date(2026, 11, 2)
    assert published(posted, date="2026-11-02", type="growing_team") == dt.date(2026, 11, 2)
    # The page showed no date: the stored one says when it was read.
    assert published(None, date="2026-11-02", type="growing_team") is None
    # The work of a professor never has a posting date.
    assert published(None, date="2026-11-02", type="project") == dt.date(2026, 11, 2)
    assert published(None, year=2026, type="publication") is None
    assert published(None) is None  # not readable


def test_direct_kinds_have_names_and_counts() -> None:
    assert {ProspectKind.STARTUP, ProspectKind.PROFESSOR} == DIRECT_KINDS
    assert DEFAULT_CAMPAIGN_NAMES[ProspectKind.STARTUP] == "Startups"
    assert DEFAULT_CAMPAIGN_NAMES[ProspectKind.PROFESSOR] == "Professors"
    assert set(KindCounts().model_dump()) == {kind.value for kind in ProspectKind}


def test_old_profile_targets_get_defaults(client: TestClient, session: Session) -> None:
    old = {"job": 12, "client": 6, "research": 3}
    sent = client.put("/api/profile", json={"daily_targets": old})
    assert sent.status_code == 200, sent.text
    profile = session.scalars(sa.select(UserProfile)).one()
    profile.daily_targets = dict(old)  # as stored before these kinds existed
    session.commit()
    targets = client.get("/api/profile").json()["daily_targets"]
    assert targets == {**old, "startup": 5, "professor": 5}


@pytest.mark.parametrize("kind", [ProspectKind.STARTUP, ProspectKind.PROFESSOR, ProspectKind.JOB])
def test_cordis_refuses_startups(
    onboarded: TestClient, session: Session, app_paths: AppPaths, kind: ProspectKind
) -> None:
    enable(onboarded, "cordis")
    state = onboarded.app.state  # type: ignore[attr-defined]
    service = ContactIntel(
        session, app_paths, MemorySecretStore(), state.http_client, state.robots_cache
    )
    with pytest.raises(SourceError, match="research or client leads"):
        service.import_cordis(["machine learning"], kind)
