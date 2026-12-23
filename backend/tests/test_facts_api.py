from datetime import UTC, datetime

import sqlalchemy as sa
from fastapi.testclient import TestClient

from prospectai.db.base import utcnow
from prospectai.db.enums import ProspectKind, SnapshotMethod
from prospectai.db.models import (
    FactEntry,
    FactStatement,
    Opportunity,
    PostingSnapshot,
    Resume,
)
from prospectai.services.resume.import_github import GITHUB_API
from tests.conftest import FakeWeb

CV = """Alex Example
alex@example.com

Experience
Backend Engineer at Example Labs  2021 - Present
- Built the billing API in Python and FastAPI.

Education
BSc Computer Science | Example University  2015 - 2018
* Graduated with first-class honours.
"""
REPOS_URL = GITHUB_API + "/" + "users" + "/alex-example/repos"
RESET = "1767225600"


def _upload_cv(client: TestClient) -> None:
    response = client.post("/api/profile/cv", files={"file": ("cv.txt", CV.encode(), "text/plain")})
    assert response.status_code == 201, response.text


def _repo(name: str) -> dict:
    return {
        "name": name,
        "description": f"The {name} tool",
        "html_url": f"https://github.com/alex-example/{name}",
        "language": "Python",
        "topics": [],
        "fork": False,
        "archived": False,
        "created_at": "2022-03-01T10:00:00Z",
        "pushed_at": "2023-01-01T00:00:00Z",
    }


def test_cv_import_needs_a_cv(onboarded: TestClient) -> None:
    response = onboarded.post("/api/facts/import/cv")
    assert response.status_code == 422
    assert response.json()["detail"] == "Upload a CV first."


def test_import_then_approve_and_edit(onboarded: TestClient) -> None:
    _upload_cv(onboarded)
    report = onboarded.post("/api/facts/import/cv").json()
    assert report["entries_added"] == 2 and report["statements_added"] == 2
    assert report["stopped_at_limit"] is False and report["reset_at"] is None

    entries = onboarded.get("/api/facts").json()
    assert [e["kind"] for e in entries] == sorted(e["kind"] for e in entries)
    job = next(e for e in entries if e["kind"] == "job")
    assert job["status"] == "suggested" and job["statements"][0]["status"] == "suggested"

    entry_path = f"/api/facts/entries/{job['id']}"
    statement = job["statements"][0]
    approved = onboarded.post(f"/api/facts/entries/{job['id']}/approve")
    assert approved.status_code == 200 and approved.json()["status"] == "approved"
    approved = onboarded.post(f"/api/facts/statements/{statement['id']}/approve")
    assert approved.json()["status"] == "approved"
    rejected = onboarded.post(f"/api/facts/statements/{statement['id']}/reject")
    assert rejected.json()["status"] == "rejected"

    edited = onboarded.patch(entry_path, json={"title": "Senior Backend Engineer"})
    assert edited.status_code == 200
    assert edited.json()["title"] == "Senior Backend Engineer" and edited.json()["edited"]
    patched = onboarded.patch(
        f"/api/facts/statements/{statement['id']}", json={"text": "Shipped the billing API."}
    )
    assert patched.json()["text"] == "Shipped the billing API."

    added = onboarded.post(f"{entry_path}/statements", json={"text": "Mentored two juniors."})
    assert added.status_code == 201 and added.json()["status"] == "approved"
    duplicate = onboarded.post(f"{entry_path}/statements", json={"text": "Mentored two juniors."})
    assert duplicate.status_code == 422

    manual = onboarded.post(
        "/api/facts/entries", json={"kind": "project", "title": "Side tool", "url": "x"}
    )
    assert manual.status_code == 422
    manual = onboarded.post("/api/facts/entries", json={"kind": "project", "title": "Side tool"})
    assert manual.status_code == 201 and manual.json()["status"] == "approved"

    assert onboarded.delete(f"/api/facts/statements/{statement['id']}").status_code == 204
    assert onboarded.delete(entry_path).status_code == 204
    assert onboarded.patch(entry_path, json={"title": "Gone"}).status_code == 404
    assert onboarded.post("/api/facts/entries/9999/approve").status_code == 404
    assert onboarded.post("/api/facts/other/1/approve").status_code == 422


def test_portfolio_and_github_listing(onboarded: TestClient, fake_web: FakeWeb) -> None:
    text = "Tiny Tool\nA small command line helper in Python.\n"
    response = onboarded.post(
        "/api/facts/import/portfolio", json={"url": "https://example.com/me", "text": text}
    )
    assert response.status_code == 200 and response.json()["entries_added"] == 1
    bad = onboarded.post("/api/facts/import/portfolio", json={"url": "ftp://x", "text": text})
    assert bad.status_code == 422

    fake_web.add(
        REPOS_URL,
        json_body=[_repo("demo")],
        headers={"X-RateLimit-Remaining": "58", "X-RateLimit-Reset": RESET},
    )
    listed = onboarded.post("/api/facts/import/github/list", json={"username": "alex-example"})
    body = listed.json()
    assert body["repos"][0]["name"] == "demo" and body["repos"][0]["fork"] is False
    assert body["allowance"]["remaining"] == 58
    missing = onboarded.post("/api/facts/import/github/list", json={"username": "sam-sample"})
    assert missing.status_code == 422


def test_github_limit_keeps_partial_import(onboarded: TestClient, fake_web: FakeWeb) -> None:
    fake_web.add(REPOS_URL, json_body=[_repo("one"), _repo("two")])
    fake_web.add(
        f"{GITHUB_API}/repos/alex-example/one/readme",
        text="Hello there.",
        headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": RESET},
    )
    response = onboarded.post(
        "/api/facts/import/github", json={"username": "alex-example", "repos": ["one", "two"]}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["stopped_at_limit"] is True and body["entries_added"] == 1
    assert datetime.fromisoformat(body["reset_at"]) == datetime(2026, 1, 1, tzinfo=UTC)
    assert [e["title"] for e in onboarded.get("/api/facts").json()] == ["one"]

    fake_web.add(
        REPOS_URL,
        status=403,
        json_body={"message": "rate limit"},
        headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": RESET},
    )
    listed = onboarded.post("/api/facts/import/github/list", json={"username": "alex-example"})
    assert listed.status_code == 429
    assert listed.json()["detail"].startswith(
        "GitHub's hourly allowance is used up. Try again after"
    )
    too_many = onboarded.post(
        "/api/facts/import/github",
        json={"username": "alex-example", "repos": [f"r{i}" for i in range(101)]},
    )
    assert too_many.status_code == 422


def test_profile_deletion_removes_facts(onboarded: TestClient, session) -> None:
    _upload_cv(onboarded)
    assert onboarded.post("/api/facts/import/cv").status_code == 200
    opportunity = Opportunity(
        kind=ProspectKind.JOB,
        title="Role",
        url="https://example.com/job",
        url_normalized="https://example.com/job",
        source_name="test",
        fingerprint="0" * 64,
    )
    session.add(opportunity)
    session.flush()
    snapshot = PostingSnapshot(
        opportunity_id=opportunity.id,
        method=next(iter(SnapshotMethod)),
        text="Posting text",
        sha256="0" * 64,
        fetched_at=utcnow(),
    )
    session.add(snapshot)
    session.commit()
    assert session.scalar(sa.select(sa.func.count()).select_from(FactStatement)) == 2

    assert onboarded.delete("/api/profile", params={"confirm": "DELETE"}).status_code == 204
    session.expire_all()
    for model in (FactEntry, FactStatement, PostingSnapshot, Resume):
        assert session.scalar(sa.select(sa.func.count()).select_from(model)) == 0


def test_requests_need_the_header(client: TestClient) -> None:
    for method, path in (
        ("get", "/api/facts"),
        ("post", "/api/facts/import/cv"),
        ("delete", "/api/facts/entries/1"),
    ):
        response = getattr(client, method)(path, headers={"X-ProspectAI-Request": ""})
        assert response.status_code == 403, (method, path)


def test_rejected_fact_is_not_added_again_by_hand(onboarded: TestClient) -> None:
    entry = onboarded.post(
        "/api/facts/entries", json={"kind": "job", "title": "Engineer", "organization": "Example"}
    ).json()
    statement = onboarded.post(
        f"/api/facts/entries/{entry['id']}/statements", json={"text": "Built a tool."}
    ).json()
    assert onboarded.post(f"/api/facts/statements/{statement['id']}/reject").status_code == 200
    again = onboarded.post(
        f"/api/facts/entries/{entry['id']}/statements", json={"text": "built a tool"}
    )
    assert again.status_code == 422
    assert again.json()["detail"] == (
        "This statement was rejected earlier. Restore it from 'Show rejected'."
    )

    assert onboarded.post(f"/api/facts/entries/{entry['id']}/reject").status_code == 200
    duplicate = onboarded.post(
        "/api/facts/entries", json={"kind": "job", "title": "engineer", "organization": "Example"}
    )
    assert duplicate.status_code == 422
    assert "rejected earlier. Restore it from 'Show rejected'" in duplicate.json()["detail"]

    # Restoring is approving again; edits and deletes stay available.
    assert onboarded.post(f"/api/facts/entries/{entry['id']}/approve").json()["status"] == (
        "approved"
    )
    edited = onboarded.patch(
        f"/api/facts/statements/{statement['id']}",
        json={"text": "Built a small tool.", "technologies": ["Python"]},
    ).json()
    assert (edited["text"], edited["technologies"]) == ("Built a small tool.", ["Python"])
    assert onboarded.delete(f"/api/facts/statements/{statement['id']}").status_code == 204
