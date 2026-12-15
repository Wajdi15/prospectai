"""Synthetic demo workflow and the prospect API."""

from __future__ import annotations

import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.models import (
    ContactChannel,
    Evidence,
    Opportunity,
    Organization,
    Prospect,
    ResearchRun,
)
from prospectai.paths import AppPaths


def test_demo_runs_the_whole_workflow_with_fictional_data(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    response = onboarded.post("/api/research/demo")
    assert response.status_code == 201, response.text
    outcomes = response.json()
    assert [o["status"] for o in outcomes] == ["imported"] * 3
    assert [(o["imported"], o["duplicates"], o["rejected"]) for o in outcomes] == [
        (3, 1, 2),
        (2, 0, 1),
        (2, 0, 0),
    ]
    for model in (Organization, Opportunity, Prospect, Evidence, ContactChannel, ResearchRun):
        rows = session.scalars(sa.select(model)).all()
        assert rows and all(row.is_demo for row in rows), model.__name__
    for org in session.scalars(sa.select(Organization)):
        assert org.domain and org.domain.endswith(("example.com", "example.org", "example.net"))

    page = onboarded.get("/api/prospects").json()
    assert page["total"] == 7 and all(row["is_demo"] for row in page["items"])
    assert onboarded.get("/api/prospects", params={"include_demo": False}).json()["total"] == 0
    summary = onboarded.get("/api/research/summary").json()
    assert summary["total"] == {"job": 3, "client": 2, "research": 2}
    assert summary["demo_prospects"] == 7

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
