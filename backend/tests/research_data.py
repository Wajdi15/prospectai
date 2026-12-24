"""Fictional research results for tests. Every domain is reserved for documentation."""

from __future__ import annotations

import copy
from datetime import UTC, datetime
from typing import Any

from fastapi.testclient import TestClient
from httpx import Response

from tests.test_profile_api import FICTIONAL_ONBOARDING

# A personal webmail address (rejected by design), built so no such address is stored.
PERSONAL_DOMAIN = "mail.com"
TODAY = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

JOB_ITEM: dict[str, Any] = {
    "kind": "job",
    "title": "Senior Backend Engineer (Python)",
    "url": "https://jobs.example.com/acme/senior-backend-engineer?utm_source=newsletter",
    "organization": {
        "name": "Acme Example GmbH",
        "website": "https://www.acme.example.com",
        "country": "DE",
        "org_type": "company",
    },
    "location_text": "Berlin, Germany (hybrid)",
    "country": "DE",
    "remote_policy": "hybrid",
    "posted_at": "2026-12-01",
    "summary": "Builds the payments API with Python and FastAPI.",
    "requirements_text": '"Applicants must already have the right to work in the EU."',
    "fit_notes": "Python and FastAPI match.",
    "evidence": [
        {
            "source_url": "https://jobs.example.com/acme/senior-backend-engineer",
            "source_title": "Senior Backend Engineer - Acme Example",
            "source_type": "official_website",
            "retrieved_at": TODAY,
            "excerpt": "We are hiring a Senior Backend Engineer to build our payments API.",
        }
    ],
    "channels": [
        {
            "type": "application_url",
            "value": "https://jobs.example.com/acme/senior-backend-engineer/apply",
            "source_url": "https://jobs.example.com/acme/senior-backend-engineer",
        },
        {
            "type": "published_organizational_email",
            "value": "jobs@acme.example.com",
            "source_url": "https://acme.example.com/careers",
            "excerpt": "Questions? Contact jobs@acme.example.com.",
        },
    ],
    "contacts": [
        {
            "full_name": "Sam Sample",
            "role_title": "Engineering Manager",
            "is_decision_maker": True,
            "source_url": "https://acme.example.com/team",
            "excerpt": "Sam Sample, Engineering Manager, leads the platform team.",
            "channels": [
                {
                    "type": "published_professional_email",
                    "value": "sam.sample@acme.example.com",
                    "source_url": "https://acme.example.com/team",
                    "excerpt": "Write to sam.sample@acme.example.com about the role.",
                }
            ],
        }
    ],
}


def make_item(**overrides: Any) -> dict[str, Any]:
    item = copy.deepcopy(JOB_ITEM)
    item.update(overrides)
    return item


def make_result(task_id: str, items: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    return {"format": "prospectai.research_result.v1", "task_id": task_id, "items": items, **extra}


def onboard(client: TestClient) -> None:
    assert client.put("/api/profile", json=FICTIONAL_ONBOARDING).status_code == 200
    assert client.post("/api/profile/complete-onboarding").status_code == 200


def _draft_url(draft: str | int) -> str:
    return draft if isinstance(draft, str) else f"/api/drafts/{draft}"


def approve_draft(client: TestClient, draft: str | int, **body: Any) -> Response:
    """Approve the text as it is now: the API asks which version the user saw."""
    url = _draft_url(draft)
    seen = client.get(url).json()["updated_at"]
    return client.post(f"{url}/approve", json={"updated_at": seen, **body})


def edit_draft(client: TestClient, draft: str | int, **changes: Any) -> Response:
    url = _draft_url(draft)
    seen = client.get(url).json()["updated_at"]
    return client.patch(url, json={"updated_at": seen, **changes})


def new_run(client: TestClient, agent: str = "job_hunter", mode: str = "manual", **extra: Any):
    response = client.post("/api/research/runs", json={"agent": agent, "mode": mode, **extra})
    assert response.status_code == 201, response.text
    return response.json()
