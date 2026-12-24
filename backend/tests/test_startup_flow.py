"""A startup from the search to the email file, through the API only and without a network."""

from __future__ import annotations

import email
from email import policy
from typing import Any

from fastapi.testclient import TestClient

from tests.conftest import FakeWeb
from tests.research_data import new_run
from tests.test_outreach import by_value, eligibility
from tests.test_startup_import import NO_DATE, import_into, named, person, startup
from tests.test_startup_import import email as address

CTO = "sam.sample@acme.example.com"
# The template says openly that it answers no advertisement. Nothing else may be about one.
NO_OPENING = "I am writing although you may not have an opening right now"
ADVERTISED = (
    "opening", "posting", "posted", "advertise", "vacancy", "vacancies", "job ad",
    "apply for the", "applying for the", "hiring manager", "as published on",
)  # fmt: skip


def post(client: TestClient, url: str, body: dict[str, Any] | None = None, status: int = 200):
    response = client.post(url, json=body)
    assert response.status_code == status, response.text
    return response


def test_startup_from_search_to_email_file(onboarded: TestClient, fake_web: FakeWeb) -> None:
    # 1. The search.
    run = new_run(onboarded, "startup_hunter", position="junior_job")
    assert (run["requested_count"], run["position"]) == (5, "Junior full-time job")

    # 2. The result: a good startup with a contact from LinkedIn, and one without a dated sign.
    linkedin = "https://www.linkedin.com/in/kim-example"
    good = startup(
        contacts=[
            person("Kim Example", "Head of Engineering", source_url=linkedin),
            person("Robin Sample", "CEO"),
            person("Sam Sample", "CTO", channels=[address(CTO)]),
        ]
    )
    launch = {"type": "launch", "title": "Beta Example launches", "url": good["signal"]["url"]}
    undated = named("Beta Example", signal=launch)
    imported, rejected = import_into(onboarded, run, good, undated)
    assert imported["outcome"] == "imported"
    assert imported["warnings"] == [
        "Kim Example was left out: pages on linkedin.com are not accepted as a source."
    ]
    assert (rejected["outcome"], rejected["reason"]) == ("rejected", NO_DATE)
    stored = onboarded.get(f"/api/research/runs/{run['id']}").json()
    assert (stored["status"], stored["requested_count"]) == ("imported", 5)
    assert (stored["imported_count"], stored["rejected_count"]) == (1, 1)
    listed = onboarded.get("/api/prospects", params={"kind": "startup"}).json()["items"]
    assert [row["id"] for row in listed] == [imported["prospect_id"]]

    # 3. Who to write to.
    prospect_id = imported["prospect_id"]
    contacts = eligibility(onboarded, prospect_id)
    assert contacts["status"] == "eligible"
    channels = by_value(contacts)
    assert list(channels) == [CTO, "jobs@acme.example.com"]
    assert contacts["suggested_channel_id"] == channels[CTO]["channel_id"]
    assert [p["name"] for p in contacts["people"]] == ["Robin Sample"]

    # 4. The draft. The user adds a sentence that must be confirmed.
    body = {"prospect_id": prospect_id, "channel_id": contacts["suggested_channel_id"]}
    draft = post(onboarded, "/api/drafts", body, status=201).json()
    assert draft["warnings"] == []
    url = f"/api/drafts/{draft['id']}"
    longer = draft["body"].replace("\n\nKind regards", " I read your blog.\n\nKind regards")
    edited = onboarded.patch(url, json={"subject": draft["subject"], "body": longer}).json()
    assert len(edited["warnings"]) == 1
    post(onboarded, f"{url}/approve", status=409)
    approved = post(onboarded, f"{url}/approve", {"confirm_warnings": True}).json()
    assert approved["status"] == "approved"

    # 5. The email file.
    exported = post(onboarded, f"{url}/export.eml")
    message = email.message_from_bytes(exported.content, policy=policy.default)
    assert message["To"] == CTO
    assert message["Subject"] == "Spontaneous application: Backend Engineer"
    text = message.get_content()
    assert text.startswith("Dear Sam Sample,")
    assert good["signal"]["title"] in text and "I read your blog." in text
    assert "Kim Example" not in text and "Beta Example" not in text
    assert text.count(NO_OPENING) == 1
    written = f"{message['Subject']}\n{text.replace(NO_OPENING, '')}".lower()
    assert [phrase for phrase in ADVERTISED if phrase in written] == []
    assert fake_web.requests == []
