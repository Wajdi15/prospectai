"""Application tracker, timeline entries, follow-up reminders and analytics."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from tests.research_data import make_item
from tests.test_outreach import import_items


def test_timeline_entries_move_the_status(onboarded: TestClient) -> None:
    prospect = import_items(onboarded, [make_item()])[0]
    url = f"/api/prospects/{prospect}/activities"
    assert onboarded.get("/api/tracker").json() == []

    sent = onboarded.post(url, json={"kind": "application_submitted", "description": "Portal"})
    assert sent.status_code == 201, sent.text
    assert onboarded.get(f"/api/prospects/{prospect}").json()["status"] == "applied"
    reply = onboarded.post(url, json={"kind": "reply_received", "description": "Call next week"})
    assert reply.status_code == 201
    onboarded.post(url, json={"kind": "interview"})
    assert onboarded.get(f"/api/prospects/{prospect}").json()["status"] == "interviewing"

    rows = onboarded.get("/api/tracker").json()
    assert [row["prospect_id"] for row in rows] == [prospect]
    assert rows[0]["last_activity"]["kind"] == "interview"

    # Only things that happened, recorded by the user.
    future = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    for body in (
        {"kind": "status_change"},
        {"kind": "follow_up_due"},
        {"kind": "note"},
        {"kind": "note", "description": "Later", "occurred_at": future},
        {"kind": "note", "description": "No zone", "occurred_at": "2026-01-01T10:00:00"},
    ):
        assert onboarded.post(url, json=body).status_code == 422, body
    assert (
        onboarded.post("/api/prospects/999999/activities", json={"kind": "interview"}).status_code
        == 404
    )


def test_follow_up_reminders(onboarded: TestClient) -> None:
    first, second = import_items(
        onboarded,
        [
            make_item(),
            make_item(url="https://jobs.example.com/acme/data-engineer", title="Data Engineer"),
        ],
    )[:2]
    yesterday = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    soon = (datetime.now(UTC) + timedelta(days=3)).isoformat()
    for prospect, when in ((first, soon), (second, yesterday)):
        response = onboarded.put(
            f"/api/prospects/{prospect}/follow-up", json={"follow_up_at": when}
        )
        assert response.status_code == 204
    rows = onboarded.get("/api/tracker").json()
    assert [row["prospect_id"] for row in rows] == [second, first]  # earliest reminder first
    assert [row["overdue"] for row in rows] == [True, False]
    assert onboarded.get("/api/analytics").json()["follow_ups_due"] == 1

    onboarded.put(f"/api/prospects/{second}/follow-up", json={"follow_up_at": None})
    assert [row["prospect_id"] for row in onboarded.get("/api/tracker").json()] == [first]


def test_analytics_counts_each_stage_once(onboarded: TestClient) -> None:
    ids = import_items(
        onboarded,
        [
            make_item(),
            make_item(url="https://jobs.example.com/acme/data-engineer", title="Data Engineer"),
            make_item(url="https://jobs.example.com/acme/ml-engineer", title="ML Engineer"),
        ],
    )
    applied, interviewed, untouched = ids[:3]
    onboarded.post(f"/api/prospects/{applied}/activities", json={"kind": "application_submitted"})
    onboarded.post(
        f"/api/prospects/{interviewed}/activities", json={"kind": "application_submitted"}
    )
    onboarded.post(f"/api/prospects/{interviewed}/activities", json={"kind": "reply_received"})
    onboarded.post(f"/api/prospects/{interviewed}/activities", json={"kind": "reply_received"})
    onboarded.post(f"/api/prospects/{interviewed}/activities", json={"kind": "interview"})

    data = onboarded.get("/api/analytics").json()
    assert data["total"] == {
        "found": 3,
        "shortlisted": 2,
        "reached": 2,
        "replied": 1,
        "interviewed": 1,
        "offers": 0,
    }
    assert data["by_campaign"][0]["found"] == 3 and data["by_source"][0]["found"] == 3
    assert data["by_status"] == {"New": 1, "Applied": 1, "Interviewing": 1}
    assert sum(week["sent"] for week in data["weekly"]) == 2
    assert sum(week["replies"] for week in data["weekly"]) == 2
    assert len(data["weekly"]) == 8
    assert untouched


def test_demo_data_is_left_out_unless_asked(onboarded: TestClient) -> None:
    assert onboarded.post("/api/research/demo").status_code == 201
    assert onboarded.get("/api/analytics").json()["total"]["found"] == 0
    assert (
        onboarded.get("/api/analytics", params={"include_demo": True}).json()["total"]["found"] == 7
    )

    # Removing the demo also removes its drafts and do-not-contact entries.
    demo = onboarded.get("/api/prospects").json()["items"]
    job = next(
        row for row in demo if row["kind"] == "job" and row["eligibility_status"] == "eligible"
    )
    channels = onboarded.get(f"/api/outreach/prospects/{job['id']}/eligibility").json()["channels"]
    usable = next(c for c in channels if c["status"] == "eligible")
    draft = onboarded.post(
        "/api/drafts", json={"prospect_id": job["id"], "channel_id": usable["channel_id"]}
    )
    assert draft.status_code == 201, draft.text
    assert onboarded.get("/api/drafts").json() == []  # demo drafts are hidden by default
    assert len(onboarded.get("/api/drafts", params={"include_demo": True}).json()) == 1
    org_id = onboarded.get(f"/api/prospects/{job['id']}").json()["organization"]["id"]
    entry = onboarded.post(
        "/api/outreach/suppression", json={"kind": "organization", "value": str(org_id)}
    )
    assert entry.status_code == 201
    removed = onboarded.delete("/api/research/demo", params={"confirm": "DELETE"})
    assert removed.status_code == 200
    assert onboarded.get("/api/drafts", params={"include_demo": True}).json() == []
    assert onboarded.get("/api/outreach/suppression").json() == []


def test_application_can_record_the_resume_sent(
    onboarded: TestClient, resume_ready, session
) -> None:
    from prospectai.db.enums import ResumeStatus
    from prospectai.db.models import Activity

    other = import_items(onboarded, [make_item()])[0]
    mine = resume_ready.prospect_id
    url = f"/api/prospects/{mine}/activities"
    body = {"kind": "application_submitted", "resume_id": resume_ready.id}

    assert onboarded.post(f"/api/prospects/{other}/activities", json=body).status_code == 422
    assert (
        onboarded.post(url, json={"kind": "note", "description": "x", "resume_id": 1}).status_code
        == 422
    )
    assert onboarded.post(url, json={**body, "resume_id": 99999}).status_code == 422
    resume_ready.status = ResumeStatus.DISCARDED
    session.commit()
    assert onboarded.post(url, json=body).status_code == 422
    resume_ready.status = ResumeStatus.PREPARED
    session.commit()
    created = onboarded.post(url, json=body)
    assert created.status_code == 201
    assert created.json()["resume_id"] == resume_ready.id
    assert created.json()["resume_version"] == resume_ready.version
    timeline = onboarded.get(f"/api/prospects/{mine}").json()["activities"]
    (sent,) = [a for a in timeline if a["kind"] == "application_submitted"]
    assert (sent["resume_id"], sent["resume_version"]) == (resume_ready.id, resume_ready.version)
    note = onboarded.post(url, json={"kind": "note", "description": "Called them."}).json()
    assert (note["resume_id"], note["resume_version"]) == (None, None)
    session.expire_all()
    kinds = [
        (a.kind.value, a.resume_id) for a in session.query(Activity).filter_by(prospect_id=mine)
    ]
    assert ("application_submitted", resume_ready.id) in kinds
