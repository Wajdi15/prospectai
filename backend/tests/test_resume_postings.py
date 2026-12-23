"""Posting copies: fetch, fall back to stored text, reuse by hash."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from prospectai.db.enums import ProspectKind, SnapshotMethod
from prospectai.db.models import Opportunity, PostingSnapshot
from prospectai.services.normalize import sha256_text
from prospectai.services.resume.postings import PostingError, _utc, confirm_open, recheck_posting
from prospectai.services.robots import RobotsCache
from tests.conftest import FakeWeb
from tests.source_data import add_organization

URL = "https://jobs.example.com/openings/data-engineer"
NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
BODY = "We are looking for a data engineer to build pipelines in Python. " * 6


def page(body: str = BODY) -> str:
    head = "<head><title>Data Engineer</title></head>"
    return f"<html>{head}<body><main><p>{body}</p></main></body></html>"


def make_opportunity(session: Session, **values: object) -> Opportunity:
    organization_id = add_organization(session)
    fields: dict[str, object] = {
        "organization_id": organization_id,
        "kind": ProspectKind.JOB,
        "title": "Data Engineer",
        "description": "Build and run data pipelines.",
        "requirements_text": "Python and SQL.",
        "url": URL,
        "source_name": "manual",
        "fingerprint": "f" * 64,
        "is_demo": False,
    }
    fields.update(values)
    opportunity = Opportunity(**fields)
    session.add(opportunity)
    session.commit()
    return opportunity


def run(session: Session, fake_web: FakeWeb, opportunity: Opportunity, now: datetime = NOW):
    http = fake_web.client()
    return recheck_posting(session, http, RobotsCache(http), opportunity, now=now)


def test_page_snapshot(session: Session, fake_web: FakeWeb) -> None:
    fake_web.add(URL, text=page())
    opportunity = make_opportunity(session)
    check = run(session, fake_web, opportunity)
    snapshot = check.snapshot
    assert snapshot.method == SnapshotMethod.PAGE
    assert check.needs_confirmation is False
    assert snapshot.id is not None
    assert snapshot.is_demo is False
    assert snapshot.fetched_at == NOW
    lines = snapshot.text.split("\n")
    assert lines[:3] == ["Title: Data Engineer", "Organization: Acme Example GmbH", f"URL: {URL}"]
    assert lines[3] == ""
    assert "build pipelines in Python" in snapshot.text
    assert snapshot.sha256 == sha256_text(snapshot.text)


def test_stored_fallback_needs_confirmation(session: Session, fake_web: FakeWeb) -> None:
    fake_web.add(URL, text=page("Too short."))
    opportunity = make_opportunity(session)
    check = run(session, fake_web, opportunity)
    assert check.snapshot.method == SnapshotMethod.STORED
    assert check.needs_confirmation is True
    assert "Build and run data pipelines." in check.snapshot.text
    assert "Python and SQL." in check.snapshot.text
    assert "Too short." not in check.snapshot.text


def test_http_error_and_non_html_fall_back(session: Session, fake_web: FakeWeb) -> None:
    fake_web.add(URL, text=BODY, content_type="application/pdf")
    opportunity = make_opportunity(session)
    assert run(session, fake_web, opportunity).snapshot.method == SnapshotMethod.STORED
    fake_web.add(URL, text=page(), status=500)
    assert run(session, fake_web, opportunity).snapshot.method == SnapshotMethod.STORED


def test_deadline_refusal(session: Session, fake_web: FakeWeb) -> None:
    fake_web.add(URL, text=page())
    opportunity = make_opportunity(session, deadline_at=NOW - timedelta(days=1))
    with pytest.raises(PostingError, match=r"The deadline for this posting has passed\."):
        run(session, fake_web, opportunity)
    assert fake_web.requests == []


def test_naive_datetime_counts_as_utc() -> None:
    naive = datetime(2026, 12, 23, 12, 0)
    assert _utc(naive) == datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
    assert _utc(naive) > NOW


def test_unchanged_hash_reuses_snapshot(session: Session, fake_web: FakeWeb) -> None:
    fake_web.add(URL, text=page())
    opportunity = make_opportunity(session)
    first = run(session, fake_web, opportunity).snapshot
    confirm_open(session, first, NOW)
    second = run(session, fake_web, opportunity, NOW + timedelta(hours=1))
    assert second.snapshot.id == first.id
    assert second.snapshot.confirmed_open_at is not None
    assert second.needs_confirmation is False
    assert session.query(PostingSnapshot).count() == 1


def test_reused_stored_snapshot_needs_confirmation_until_confirmed(
    session: Session, fake_web: FakeWeb
) -> None:
    fake_web.add(URL, text=page(), status=503)
    opportunity = make_opportunity(session)
    first = run(session, fake_web, opportunity)
    assert first.needs_confirmation is True
    again = run(session, fake_web, opportunity)
    assert again.snapshot.id == first.snapshot.id
    assert again.needs_confirmation is True
    confirm_open(session, again.snapshot, NOW)
    assert run(session, fake_web, opportunity).needs_confirmation is False


def test_changed_hash_creates_new_snapshot(session: Session, fake_web: FakeWeb) -> None:
    fake_web.add(URL, text=page())
    opportunity = make_opportunity(session)
    first = run(session, fake_web, opportunity).snapshot
    fake_web.add(URL, text=page(BODY + " Remote work is possible."))
    second = run(session, fake_web, opportunity, NOW + timedelta(hours=1)).snapshot
    assert second.id != first.id
    assert second.sha256 != first.sha256
    assert session.query(PostingSnapshot).count() == 2


def test_robots_disallowed_falls_back_to_stored(session: Session, fake_web: FakeWeb) -> None:
    fake_web.add("https://jobs.example.com/robots.txt", text="User-agent: *\nDisallow: /openings/",
                 content_type="text/plain")  # fmt: skip
    fake_web.add(URL, text=page())
    opportunity = make_opportunity(session)
    check = run(session, fake_web, opportunity)
    assert check.snapshot.method == SnapshotMethod.STORED
    assert check.needs_confirmation is True
    assert URL not in fake_web.urls()


@pytest.mark.parametrize("status", [404, 410])
def test_posting_that_is_gone_refuses_the_resume(
    session: Session, fake_web: FakeWeb, status: int
) -> None:
    fake_web.add(URL, text=page(), status=status)
    opportunity = make_opportunity(session)
    with pytest.raises(PostingError) as refused:
        run(session, fake_web, opportunity)
    assert str(refused.value) == (
        f"The posting is no longer online (HTTP {status}). ProspectAI does not write résumés "
        "for postings that are gone."
    )
    assert session.query(PostingSnapshot).count() == 0


def test_posting_gone_after_a_redirect_refuses_the_resume(
    session: Session, fake_web: FakeWeb
) -> None:
    moved = "https://jobs.example.com/openings/closed"
    fake_web.add(URL, text="", status=301, headers={"location": moved})
    fake_web.add(moved, text=page(), status=410)
    with pytest.raises(PostingError, match=r"HTTP 410"):
        run(session, fake_web, make_opportunity(session))


def test_demo_posting_is_never_fetched(session: Session, fake_web: FakeWeb) -> None:
    fake_web.add(URL, text=page())
    check = run(session, fake_web, make_opportunity(session, is_demo=True))
    assert fake_web.urls() == []
    assert check.snapshot.method == SnapshotMethod.STORED and check.snapshot.is_demo is True
    assert "Build and run data pipelines." in check.snapshot.text
