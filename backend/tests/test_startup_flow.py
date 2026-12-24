"""A startup from the search to the email file with a résumé, without a network."""

from __future__ import annotations

import email
from email import policy
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.enums import ResumeStatus
from prospectai.db.models import Resume
from prospectai.paths import AppPaths
from tests.conftest import FakeWeb, make_pdf
from tests.research_data import new_run
from tests.test_outreach import by_value, eligibility
from tests.test_startup_import import NO_DATE, SITE, import_into, named, person, startup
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


def add_fact(client: TestClient, title: str, text: str) -> int:
    """An approved fact about the user. Returns the id of its statement."""
    body = {"kind": "job", "title": title, "organization": "Example Labs"}
    entry = post(client, "/api/facts/entries", body, status=201).json()
    url = f"/api/facts/entries/{entry['id']}/statements"
    return post(client, url, {"text": text}, status=201).json()["id"]


def test_startup_from_search_to_email_file(
    onboarded: TestClient, session: Session, app_paths: AppPaths, fake_web: FakeWeb
) -> None:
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

    # 4. The résumé, tailored to the startup's own pages. No page was read before.
    assert fake_web.requests == []
    fact = add_fact(onboarded, "Backend Engineer", "Built a payments API with Python and FastAPI.")
    about = "<p>We are a small team and we like to work with people from everywhere.</p>" * 4
    fake_web.add(SITE, text=f'<a href="/product">Product</a>{about}')
    topic = "Our ordering API is written in Python and FastAPI."
    fake_web.add(f"{SITE}/product", text=f"<p>{topic}</p>")
    started = post(onboarded, f"/api/prospects/{prospect_id}/resumes", status=201).json()
    assert started["snapshot"]["method"] == "organization_pages"
    assert started["snapshot"]["needs_confirmation"] is False
    assert started["requirements"] == [{"kind": "topic", "text": topic}]
    assert started["selection"]["statement_ids"] == [fact]
    assert fake_web.urls() == [f"{SITE}/robots.txt", SITE, f"{SITE}/product"]
    # Writing and building it have tests of their own: here a finished file takes their place.
    pdf = make_pdf("Alex Example")
    folder = app_paths.resume_output_dir / str(started["id"])
    folder.mkdir(parents=True)
    (folder / "resume.pdf").write_bytes(pdf)
    resume = session.get(Resume, started["id"])
    assert resume is not None
    resume.status, resume.pdf_pages = ResumeStatus.PREPARED, 1
    session.commit()

    # 5. The draft, with the résumé chosen. The user adds a sentence that must be confirmed.
    body = {"prospect_id": prospect_id, "channel_id": contacts["suggested_channel_id"]}
    draft = post(onboarded, "/api/drafts", body, status=201).json()
    assert draft["warnings"] == []
    assert draft["resume_id"] == started["id"]
    url = f"/api/drafts/{draft['id']}"
    longer = draft["body"].replace("\n\nKind regards", " I read your blog.\n\nKind regards")
    # As the page does it: every answer names the version that comes next.
    changes = {"subject": draft["subject"], "body": longer, "updated_at": draft["updated_at"]}
    edited = onboarded.patch(url, json=changes).json()
    assert len(edited["warnings"]) == 1
    seen = {"updated_at": edited["updated_at"]}
    post(onboarded, f"{url}/approve", seen, status=409)
    approved = post(onboarded, f"{url}/approve", {**seen, "confirm_warnings": True}).json()
    assert approved["status"] == "approved"

    # 6. The email file.
    exported = post(onboarded, f"{url}/export.eml")
    message = email.message_from_bytes(exported.content, policy=policy.default)
    assert message["To"] == CTO
    assert message["Subject"] == "Spontaneous application: Backend Engineer"
    text = message.get_body(("plain",)).get_content()
    assert text.startswith("Dear Sam Sample,")
    assert good["signal"]["title"] in text and "I read your blog." in text
    assert "Kim Example" not in text and "Beta Example" not in text
    assert text.count(NO_OPENING) == 1
    written = f"{message['Subject']}\n{text.replace(NO_OPENING, '')}".lower()
    assert [phrase for phrase in ADVERTISED if phrase in written] == []
    (attached,) = message.iter_attachments()
    assert attached.get_filename() == "resume-Alex-Example.pdf"
    assert attached.get_content_type() == "application/pdf"
    assert attached.get_content() == pdf
    assert len(fake_web.requests) == 3  # nothing but the startup's own pages, for the résumé
