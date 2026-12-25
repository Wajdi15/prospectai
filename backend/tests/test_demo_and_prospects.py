"""Synthetic demo workflow and the prospect API."""

from __future__ import annotations

import email
import socket
import sys
from datetime import UTC, datetime
from email import policy
from typing import Any

import httpx
import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.base import Base, utcnow
from prospectai.db.models import (
    Campaign,
    ContactChannel,
    Evidence,
    Opportunity,
    Organization,
    Prospect,
    ResearchRun,
    UserProfile,
)
from prospectai.paths import AppPaths
from prospectai.services.normalize import domain_of
from tests.conftest import FakeWeb
from tests.research_data import approve_draft
from tests.test_outreach import eligibility

RESERVED = ("example.com", "example.org", "example.net")
CTO = "avery.sample@sampleshelf.example.com"
PROFESSOR = "morgan.sample@sample-university.example.org"


def remove(client: TestClient) -> None:
    response = client.delete("/api/research/demo", params={"confirm": "DELETE"})
    assert response.status_code == 200, response.text


def row_counts(session: Session) -> dict[str, int]:
    """The rows of every table, so that a new one cannot be forgotten."""
    session.expire_all()
    return {
        table.name: session.scalar(sa.select(sa.func.count()).select_from(table))
        for table in Base.metadata.sorted_tables
    }


def stored_files(paths: AppPaths) -> set[str]:
    """Every file outside the database and the log."""
    return {
        file.as_posix()
        for root in (paths.data_root, paths.exchange_root)
        for file in root.rglob("*")
        if file.is_file()
        and paths.db_dir not in file.parents
        and paths.logs_dir not in file.parents
    }


def demo_detail(client: TestClient, kind: str) -> dict[str, Any]:
    (row,) = client.get("/api/prospects", params={"kind": kind}).json()["items"]
    return client.get(f"/api/prospects/{row['id']}").json()


def test_demo_runs_the_whole_workflow_with_fictional_data(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    response = onboarded.post("/api/research/demo")
    assert response.status_code == 201, response.text
    outcomes = response.json()
    assert [o["status"] for o in outcomes] == ["imported"] * 5
    assert [(o["imported"], o["duplicates"], o["rejected"]) for o in outcomes] == [
        (3, 1, 2),
        (2, 0, 1),
        (2, 0, 0),
        (1, 0, 1),
        (1, 0, 1),
    ]
    for model in (Organization, Opportunity, Prospect, Evidence, ContactChannel, ResearchRun):
        rows = session.scalars(sa.select(model)).all()
        assert rows and all(row.is_demo for row in rows), model.__name__
    for org in session.scalars(sa.select(Organization)):
        # A research group has no domain of its own, only a page at its university.
        domain = org.domain or (org.parent_id and domain_of(org.website_url or ""))
        assert domain and domain.endswith(RESERVED)

    page = onboarded.get("/api/prospects").json()
    assert page["total"] == 9 and all(row["is_demo"] for row in page["items"])
    assert onboarded.get("/api/prospects", params={"include_demo": False}).json()["total"] == 0
    summary = onboarded.get("/api/research/summary").json()
    assert summary["total"] == {"job": 3, "client": 2, "research": 2, "startup": 1, "professor": 1}
    assert summary["demo_prospects"] == 9

    removed = onboarded.delete("/api/research/demo", params={"confirm": "DELETE"})
    assert removed.status_code == 200 and removed.json()["removed"] > 0
    session.expire_all()
    for model in (Organization, Opportunity, Prospect, Evidence, ContactChannel, ResearchRun):
        assert session.scalar(sa.select(sa.func.count()).select_from(model)) == 0
    assert list(app_paths.tasks_dir.iterdir()) == []


def test_demo_removal_needs_confirmation(onboarded: TestClient) -> None:
    assert onboarded.delete("/api/research/demo").status_code == 422


def test_prospect_detail_shows_evidence_contacts_and_channels(onboarded: TestClient) -> None:
    onboarded.post("/api/research/demo")
    page = onboarded.get("/api/prospects", params={"kind": "research"}).json()
    phd = next(r for r in page["items"] if r["title"].startswith("Funded PhD"))
    detail = onboarded.get(f"/api/prospects/{phd['id']}").json()
    assert detail["organization"]["name"] == "Example University"
    assert detail["evidence"][0]["source_url"].startswith("https://uni.example.org/")
    contact = detail["contacts"][0]
    assert contact["full_name"] == "Dr. Riley Example"
    assert contact["evidence"] and contact["channels"][0]["type"] == "published_professional_email"
    assert contact["channels"][0]["verified_at"] is None
    assert contact["channels"][0]["evidence"][0]["excerpt"]
    assert detail["channels"][0]["type"] == "application_url"
    assert onboarded.get("/api/prospects/99999").status_code == 404


def test_prospect_search(onboarded: TestClient) -> None:
    onboarded.post("/api/research/demo")
    hits = onboarded.get("/api/prospects", params={"q": "northwind"}).json()
    assert hits["total"] == 1 and hits["items"][0]["organization_name"] == "Northwind Example GmbH"


def test_demo_resume_data_is_loaded_and_leaves_nothing_behind(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    from prospectai.db.models import FactEntry, FactStatement, PostingSnapshot, Resume
    from prospectai.services.resume.template import check_template, template_info

    assert onboarded.post("/api/research/demo").status_code == 201
    models = (FactEntry, FactStatement, PostingSnapshot, Resume)
    for model in models:
        rows = session.scalars(sa.select(model)).all()
        assert rows and all(row.is_demo for row in rows), model.__name__
    check = check_template(app_paths)
    assert check.ok and len(check.blocks) == 5
    resume = session.scalars(sa.select(Resume)).one()
    assert resume.status.value == "draft" and resume.content
    folder = app_paths.resume_output_dir / str(resume.id)
    folder.mkdir(parents=True)
    (folder / "resume.tex").write_text("x", encoding="utf-8")

    assert onboarded.delete("/api/research/demo", params={"confirm": "DELETE"}).status_code == 200
    session.expire_all()
    for model in models:
        assert session.scalar(sa.select(sa.func.count()).select_from(model)) == 0
    assert template_info(app_paths) is None
    assert not folder.exists()


def test_demo_keeps_the_users_own_template(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    from prospectai.services.resume.template import store_template, template_info

    store_template(app_paths, [("mine.tex", b"\\documentclass{article}\n")])
    onboarded.post("/api/research/demo")
    assert template_info(app_paths).main == "mine.tex"
    onboarded.delete("/api/research/demo", params={"confirm": "DELETE"})
    assert template_info(app_paths).main == "mine.tex"


def test_demo_loads_twice_and_removal_keeps_the_users_facts(
    onboarded: TestClient, session: Session
) -> None:
    from prospectai.db.enums import FactKind, FactSource, FactStatus
    from prospectai.db.models import FactEntry, FactStatement, Resume, UserProfile
    from prospectai.services.demo import remove_demo

    profile = session.scalars(sa.select(UserProfile)).first()
    mine = FactEntry(
        profile_id=profile.id,
        kind=FactKind.JOB,
        title="Own Job",
        organization="Own Org",
        source=FactSource.MANUAL,
        status=FactStatus.APPROVED,
        key="job|own job|own org",
    )
    session.add(mine)
    session.flush()
    session.add(
        FactStatement(
            entry_id=mine.id,
            text="My own approved statement.",
            source=FactSource.MANUAL,
            status=FactStatus.APPROVED,
            key="my own approved statement.",
        )
    )
    session.commit()

    assert onboarded.post("/api/research/demo").status_code == 201
    assert onboarded.post("/api/research/demo").status_code == 201
    session.expire_all()
    demo_entries = FactEntry.is_demo.is_(True)
    assert session.scalar(sa.select(sa.func.count()).select_from(Resume)) == 1
    assert (
        session.scalar(sa.select(sa.func.count()).select_from(FactEntry).where(demo_entries)) == 3
    )

    remove_demo(session, onboarded.app.state.paths)
    session.expire_all()
    assert [e.title for e in session.scalars(sa.select(FactEntry))] == ["Own Job"]
    assert session.scalar(sa.select(sa.func.count()).select_from(FactStatement)) == 1
    assert session.scalar(sa.select(sa.func.count()).select_from(Resume)) == 0


def test_demo_has_a_startup_and_a_professor(onboarded: TestClient) -> None:
    outcomes = onboarded.post("/api/research/demo").json()
    reports = [
        onboarded.get(f"/api/research/runs/{outcome['run_id']}").json() for outcome in outcomes[3:]
    ]
    assert [(r["agent"], r["position"], bool(r["fields"])) for r in reports] == [
        ("startup_hunter", "Junior full-time job", False),
        ("professor_hunter", "Doctorate", True),
    ]
    # The rule at work in each set, with the reason the user reads.
    reasons = [
        [i["reason"] for i in r["import_report"] if i["outcome"] == "rejected"] for r in reports
    ]
    assert reasons == [
        ["The growth sign is older than 6 months."],
        ["No professor or group leader is named."],
    ]
    assert not any(item["warnings"] for report in reports for item in report["import_report"])

    startup = demo_detail(onboarded, "startup")
    assert startup["signal"]["type"] == "funding"
    assert startup["position"] == "Junior full-time job"
    contacts = eligibility(onboarded, startup["id"])
    listed = [(c["contact_role"] or c["value"], c["rank"]) for c in contacts["channels"]]
    assert listed == [
        ("CTO", 1),
        ("Founder and CEO", 2),
        ("Head of Product", 3),
        ("jobs@sampleshelf.example.com", 4),
        ("Software Engineer", 99),
    ]
    assert {c["status"] for c in contacts["channels"]} == {"eligible"}
    assert contacts["suggested_channel_id"] == contacts["channels"][0]["channel_id"]

    professor = demo_detail(onboarded, "professor")
    assert professor["organization"]["name"] == "Example Data Systems Group"
    assert professor["organization"]["parent_name"] == "Sample University"
    assert professor["signal"]["type"] == "publication"
    assert professor["signal"]["year"] == utcnow().year
    assert professor["fields"] == ["Data and databases"]
    assert professor["application_policy"] == "email_ok"
    quote = professor["application_policy_quote"]
    assert quote and quote in {row["excerpt"] for row in professor["evidence"]}
    assert professor["application_policy_url"] in {
        row["source_url"] for row in professor["evidence"] if row["excerpt"] == quote
    }
    contacts = eligibility(onboarded, professor["id"])
    listed = [(c["contact_role"] or c["value"], c["rank"]) for c in contacts["channels"]]
    assert listed == [
        ("Professor of Data Systems", 1),
        ("Contact for PhD applications", 2),
        ("office@cs.sample-university.example.org", 3),
    ]
    assert contacts["suggested_channel_id"] == contacts["channels"][0]["channel_id"]


def test_nothing_is_fetched_for_a_demo_startup_or_professor(
    onboarded: TestClient,
    session: Session,
    app_paths: AppPaths,
    fake_web: FakeWeb,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts: list[str] = []

    def refuse(request: httpx.Request) -> httpx.Response:
        attempts.append(str(request.url))
        raise httpx.ConnectError("no network in this test", request=request)

    def no_lookup(host: Any, *_args: Any, **_kwargs: Any) -> Any:
        attempts.append(str(host))
        raise socket.gaierror("no network in this test")

    fake_web.routes.clear()
    monkeypatch.setattr(httpx.MockTransport, "handle_request", lambda _self, r: refuse(r))
    monkeypatch.setattr(socket, "getaddrinfo", no_lookup)
    before, files = row_counts(session), stored_files(app_paths)

    assert onboarded.post("/api/research/demo").status_code == 201
    recipients = {}
    for kind, address in (("startup", CTO), ("professor", PROFESSOR)):
        prospect_id = demo_detail(onboarded, kind)["id"]
        resume = onboarded.post(f"/api/prospects/{prospect_id}/resumes")
        assert resume.status_code == 201, resume.text
        started = resume.json()
        assert started["snapshot"]["method"] == "stored" and started["is_demo"]
        # Enough is stored to choose facts by.
        assert len(started["requirements"]) >= 3
        assert {row["kind"] for row in started["requirements"]} == {"topic"}
        assert started["selection"]["statement_ids"]

        channel_id = eligibility(onboarded, prospect_id)["suggested_channel_id"]
        body = {"prospect_id": prospect_id, "channel_id": channel_id}
        written = onboarded.post("/api/drafts/claude", json={**body, "mode": "manual"})
        assert written.status_code == 201, written.text
        run_id = written.json()["run_id"]
        assert onboarded.post(f"/api/research/runs/{run_id}/cancel").status_code == 200

        draft = onboarded.post("/api/drafts", json=body)
        assert draft.status_code == 201, draft.text
        assert draft.json()["warnings"] == [] and draft.json()["is_demo"]
        url = f"/api/drafts/{draft.json()['id']}"
        assert approve_draft(onboarded, url).status_code == 200
        exported = onboarded.post(f"{url}/export.eml")
        assert exported.status_code == 200
        message = email.message_from_bytes(exported.content, policy=policy.default)
        assert message["To"] == address
        recipients[kind] = message["Subject"]
        assert onboarded.post(f"{url}/sent", json={}).status_code == 200
    assert recipients == {
        "startup": "Spontaneous application: Backend Engineer",
        "professor": "PhD inquiry: Data and databases",
    }
    assert attempts == []

    remove(onboarded)
    assert row_counts(session) == before
    assert stored_files(app_paths) == files


def test_demo_loads_without_a_target_role(onboarded: TestClient, session: Session) -> None:
    profile = session.scalars(sa.select(UserProfile)).one()
    profile.target_roles = []
    session.commit()

    outcomes = onboarded.post("/api/research/demo")
    assert outcomes.status_code == 201, outcomes.text
    assert [o["status"] for o in outcomes.json()] == ["imported"] * 5
    prospect_id = demo_detail(onboarded, "startup")["id"]
    channel_id = eligibility(onboarded, prospect_id)["suggested_channel_id"]
    body = {"prospect_id": prospect_id, "channel_id": channel_id}
    draft = onboarded.post("/api/drafts", json=body).json()
    assert draft["subject"] == "Spontaneous application to Sampleshelf Example GmbH"
    assert "I am looking for a junior full-time software position" in draft["body"]

    # A real search still needs one: its task goes to Claude.
    search = {"agent": "startup_hunter", "mode": "manual", "position": "junior_job"}
    refused = onboarded.post("/api/research/runs", json=search)
    assert refused.status_code == 422
    assert refused.json()["detail"] == "Add at least one target role in Profile first."


def test_demo_loads_on_the_first_day_of_a_year(
    onboarded: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The work is of the new year, and a sign of last year is still recent."""
    new_year = datetime(utcnow().year, 1, 1, 0, 30, tzinfo=UTC)
    for name, module in list(sys.modules.items()):
        if name.startswith("prospectai.") and hasattr(module, "utcnow"):
            monkeypatch.setattr(module, "utcnow", lambda: new_year)

    outcomes = onboarded.post("/api/research/demo").json()
    assert [(o["imported"], o["rejected"]) for o in outcomes[3:]] == [(1, 1), (1, 1)]
    signal = demo_detail(onboarded, "startup")["signal"]
    assert signal["date"] < new_year.date().isoformat()
    professor = demo_detail(onboarded, "professor")
    assert professor["signal"]["year"] == new_year.year
    assert professor["signal"]["date"] is None
    read = session.scalars(sa.select(Evidence.retrieved_at)).all()
    assert max(read) <= new_year


def test_removing_the_demo_keeps_a_campaign_the_user_works_with(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    """The first search of a kind makes its campaign, also when that is the demo."""
    before = row_counts(session)
    onboarded.post("/api/research/demo")
    onboarded.post("/api/research/demo")
    remove(onboarded)
    assert row_counts(session) == before

    onboarded.post("/api/research/demo")
    campaigns = {c["kind"]: c["id"] for c in onboarded.get("/api/campaigns").json()}
    search = {"agent": "job_hunter", "mode": "manual"}
    run = onboarded.post("/api/research/runs", json=search).json()
    assert run["campaign_id"] == campaigns["job"]
    edited = onboarded.patch(f"/api/campaigns/{campaigns['client']}", json={"keywords": ["api"]})
    assert edited.status_code == 200, edited.text
    remove(onboarded)
    session.expire_all()
    kept = session.scalars(sa.select(Campaign).order_by(Campaign.id)).all()
    assert {c.kind.value: c.is_demo for c in kept} == {"job": False, "client": False}
    assert onboarded.get(f"/api/research/runs/{run['id']}").json()["campaign_name"] == "Jobs"
