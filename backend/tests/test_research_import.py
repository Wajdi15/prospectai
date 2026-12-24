"""Transactional import with evidence and deduplication."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.models import (
    Contact,
    ContactChannel,
    Evidence,
    Opportunity,
    Organization,
    Prospect,
)
from prospectai.services import research_import
from tests.research_data import PERSONAL_DOMAIN, make_item, make_result, new_run


def count(session: Session, model: Any) -> int:
    session.expire_all()
    return session.scalar(sa.select(sa.func.count()).select_from(model)) or 0


def paste(client: TestClient, run: dict[str, Any], result: dict[str, Any] | str):
    content = result if isinstance(result, str) else json.dumps(result)
    return client.post(f"/api/research/runs/{run['id']}/import", json={"content": content})


def test_import_creates_records_with_evidence(onboarded: TestClient, session: Session) -> None:
    run = new_run(onboarded)
    response = paste(onboarded, run, make_result(run["task_id"], [make_item()]))
    assert response.status_code == 200, response.text
    body = response.json()["run"]
    assert body["status"] == "imported"
    assert (body["imported_count"], body["duplicate_count"], body["rejected_count"]) == (1, 0, 0)

    org = session.scalars(sa.select(Organization)).one()
    assert org.domain == "acme.example.com"
    assert org.normalized_name == "acme example"
    opportunity = session.scalars(sa.select(Opportunity)).one()
    assert opportunity.url_normalized == "https://jobs.example.com/acme/senior-backend-engineer"
    assert opportunity.requirements_text
    prospect = session.scalars(sa.select(Prospect)).one()
    assert prospect.contact_id is not None  # the decision-maker
    assert prospect.score_total is not None  # scored on import (tests/test_scoring.py)
    # Checked on import: a job with a published application channel (tests/test_outreach.py).
    assert prospect.eligibility_status.value == "eligible"
    assert prospect.eligibility_checked_at is not None
    assert prospect.agent_notes == "Python and FastAPI match."

    # Every opportunity, organization, contact and channel has evidence with a source URL.
    for column in ("opportunity_id", "organization_id", "contact_id"):
        assert session.scalar(
            sa.select(sa.func.count()).where(getattr(Evidence, column).is_not(None))
        )
    for channel in session.scalars(sa.select(ContactChannel)):
        assert channel.source_url and channel.verified_at is None
        assert session.scalar(
            sa.select(sa.func.count()).where(Evidence.contact_channel_id == channel.id)
        )


def test_reimport_counts_duplicates_and_creates_nothing_new(
    onboarded: TestClient, session: Session
) -> None:
    first = new_run(onboarded)
    paste(onboarded, first, make_result(first["task_id"], [make_item()]))
    totals = [
        count(session, m)
        for m in (Organization, Opportunity, Prospect, Contact, ContactChannel, Evidence)
    ]

    second = new_run(onboarded)
    # Same posting under a different URL format, with a renamed legal form.
    item = make_item(url="http://www.jobs.example.com/acme/senior-backend-engineer/#top")
    item["organization"]["name"] = "ACME Example"
    body = paste(onboarded, second, make_result(second["task_id"], [item])).json()["run"]
    assert body["duplicate_count"] == 1 and body["imported_count"] == 0
    assert body["import_report"][0]["reason"] == "Already a prospect in this campaign."
    assert [
        count(session, m)
        for m in (Organization, Opportunity, Prospect, Contact, ContactChannel, Evidence)
    ] == totals


def test_same_opening_under_a_new_url_is_matched_by_fingerprint(
    onboarded: TestClient, session: Session
) -> None:
    first = new_run(onboarded)
    paste(onboarded, first, make_result(first["task_id"], [make_item()]))
    second = new_run(onboarded)
    item = make_item(url="https://boards.example.org/acme/12345")
    body = paste(onboarded, second, make_result(second["task_id"], [item])).json()["run"]
    assert body["duplicate_count"] == 1
    assert count(session, Opportunity) == 1


def test_invalid_items_are_rejected_with_reasons_and_valid_ones_kept(
    onboarded: TestClient, session: Session
) -> None:
    run = new_run(onboarded)
    gmail = make_item(title="Other role", url="https://jobs.example.com/acme/other")
    personal = f"jobs.acme@{PERSONAL_DOMAIN}"
    gmail["channels"][1].update(value=personal, excerpt=personal)
    items = [
        make_item(),
        make_item(evidence=[], url="https://jobs.example.com/acme/x"),
        gmail,
        make_item(kind="client", url="https://jobs.example.com/acme/y"),
        make_item(),  # listed twice
        "not an object",
    ]
    body = paste(onboarded, run, make_result(run["task_id"], items)).json()["run"]
    outcomes = [(r["outcome"], r["reason"] or "") for r in body["import_report"]]
    assert outcomes[0] == ("imported", "")
    assert outcomes[1][0] == "rejected" and "evidence" in outcomes[1][1]
    assert outcomes[2][0] == "rejected" and "Personal mailbox" in outcomes[2][1]
    assert outcomes[3] == ("rejected", "Expected kind 'job'.")
    assert outcomes[4] == ("duplicate", "Listed twice in this result.")
    assert outcomes[5][0] == "rejected"
    assert (body["imported_count"], body["duplicate_count"], body["rejected_count"]) == (1, 1, 4)
    assert count(session, Prospect) == 1
    assert PERSONAL_DOMAIN not in json.dumps(body)  # rejected values are not echoed back


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("this is not json", "No JSON object"),
        ('{"format": "other", "task_id": "x", "items": []}', "Invalid result file"),
    ],
)
def test_file_level_errors_import_nothing_and_keep_the_run_open(
    onboarded: TestClient, session: Session, content: str, message: str
) -> None:
    run = new_run(onboarded)
    response = paste(onboarded, run, content)
    assert response.status_code == 422
    assert message in response.json()["detail"]
    assert count(session, Prospect) == 0
    assert onboarded.get(f"/api/research/runs/{run['id']}").json()["status"] == "exported"


def test_result_for_another_task_is_refused(onboarded: TestClient) -> None:
    run = new_run(onboarded)
    response = paste(onboarded, run, make_result("0" * 32, [make_item()]))
    assert response.status_code == 422
    assert "does not match" in response.json()["detail"]


def test_pasted_chat_reply_with_code_block_is_accepted(onboarded: TestClient) -> None:
    run = new_run(onboarded)
    reply = (
        "Here are the results:\n```json\n"
        + json.dumps(make_result(run["task_id"], [make_item()]))
        + "\n```\nGood luck!"
    )
    assert paste(onboarded, run, reply).json()["run"]["imported_count"] == 1


def test_second_import_of_the_same_run_is_refused(onboarded: TestClient) -> None:
    run = new_run(onboarded)
    result = make_result(run["task_id"], [make_item()])
    assert paste(onboarded, run, result).status_code == 200
    assert paste(onboarded, run, result).status_code == 409


def test_unexpected_error_rolls_back_the_whole_file(
    onboarded: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = new_run(onboarded)
    original = research_import.ResearchImporter._store_item
    calls = {"n": 0}

    def fail_on_second(self, index, item, run_row):  # type: ignore[no-untyped-def]
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("disk full")
        return original(self, index, item, run_row)

    monkeypatch.setattr(research_import.ResearchImporter, "_store_item", fail_on_second)
    items = [make_item(), make_item(url="https://jobs.example.com/acme/other", title="Other")]
    with pytest.raises(RuntimeError):
        paste(onboarded, run, make_result(run["task_id"], items))
    for model in (Organization, Opportunity, Prospect, Evidence, ContactChannel):
        assert count(session, model) == 0


@pytest.mark.parametrize(
    ("agent", "kind"),
    [("job_hunter", "job"), ("client_hunter", "client"), ("research_hunter", "research")],
)
def test_times_without_a_zone_are_utc(
    onboarded: TestClient, session: Session, agent: str, kind: str
) -> None:
    item = make_item(kind=kind, posted_at="2026-12-01T10:00:00", deadline_at="2027-01-31 23:59")
    item["evidence"][0]["retrieved_at"] = "2026-12-20T10:00:00"
    item["contacts"][0]["retrieved_at"] = "2026-12-21T10:00:00"
    run = new_run(onboarded, agent)
    response = paste(onboarded, run, make_result(run["task_id"], [item]))
    assert response.status_code == 200, response.text
    assert response.json()["run"]["imported_count"] == 1
    opportunity = session.scalars(sa.select(Opportunity)).one()
    assert opportunity.posted_at == datetime(2026, 12, 1, 10, tzinfo=UTC)
    assert opportunity.deadline_at == datetime(2027, 1, 31, 23, 59, tzinfo=UTC)
    read = {
        evidence.retrieved_at
        for evidence in session.scalars(sa.select(Evidence))
        if evidence.opportunity_id or evidence.contact_id
    }
    assert read >= {
        datetime(2026, 12, 20, 10, tzinfo=UTC),
        datetime(2026, 12, 21, 10, tzinfo=UTC),
    }


@pytest.mark.parametrize("time", ["0001-01-01T00:00:00+14:00", "9999-12-31T23:59:59-14:00"])
def test_an_impossible_time_refuses_only_its_item(
    onboarded: TestClient, session: Session, time: str
) -> None:
    run = new_run(onboarded)
    other = make_item(url="https://jobs.example.com/acme/other", title="Other", deadline_at=time)
    response = paste(onboarded, run, make_result(run["task_id"], [other, make_item()]))
    assert response.status_code == 200, response.text
    refused, stored = response.json()["run"]["import_report"]
    assert (refused["outcome"], stored["outcome"]) == ("rejected", "imported")
    assert refused["reason"] == "deadline_at: This time is outside the calendar."
    assert count(session, Prospect) == 1


def test_channel_owned_by_someone_else_is_not_relinked(
    onboarded: TestClient, session: Session
) -> None:
    first = new_run(onboarded)
    paste(onboarded, first, make_result(first["task_id"], [make_item()]))
    second = new_run(onboarded)
    other = make_item(
        title="Data Engineer",
        url="https://jobs.example.org/other/data-engineer",
        organization={"name": "Other Example", "website": "https://other.example.org"},
    )
    other["contacts"] = []
    other["channels"] = [
        {
            "type": "published_organizational_email",
            "value": "JOBS@acme.example.com",
            "source_url": "https://other.example.org/jobs",
            "excerpt": "Apply via jobs@acme.example.com",
        }
    ]
    body = paste(onboarded, second, make_result(second["task_id"], [other])).json()["run"]
    assert body["imported_count"] == 1
    assert "already recorded for someone else" in body["import_report"][0]["warnings"][0]
    assert count(session, ContactChannel) == 3
