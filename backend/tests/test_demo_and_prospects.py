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
    assert summary["total"] == {"job": 3, "client": 2, "research": 2, "startup": 0, "professor": 0}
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
