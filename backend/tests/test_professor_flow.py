"""Two professors of one university, from the search to an email file, without a network."""

from __future__ import annotations

import email
from email import policy

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.enums import ResumeStatus
from prospectai.db.models import Resume
from prospectai.paths import AppPaths
from tests.conftest import FakeWeb, make_pdf
from tests.test_outreach import by_value, eligibility
from tests.test_professor_import import (
    GROUP,
    NO_PROFILE,
    OFFICE,
    PROOF,
    ROBIN,
    ROBOTICS,
    SAM,
    WORK,
    YEAR,
    other_professor,
    professor,
    professor_run,
)
from tests.test_startup_flow import ADVERTISED, add_fact, post
from tests.test_startup_import import import_into


def test_professors_from_search_to_email_file(
    onboarded: TestClient, session: Session, app_paths: AppPaths, fake_web: FakeWeb
) -> None:
    # 1. The search.
    run = professor_run(onboarded)
    assert (run["requested_count"], run["position"]) == (5, "Doctorate")

    # 2. The result: two professors of one university, and one without an official page.
    unproven = professor(title="Something else", evidence=PROOF[:1])
    first, second, rejected = import_into(onboarded, run, professor(), other_professor(), unproven)
    assert [first["outcome"], second["outcome"]] == ["imported", "imported"]
    assert (rejected["outcome"], rejected["reason"]) == ("rejected", NO_PROFILE)
    stored = onboarded.get(f"/api/research/runs/{run['id']}").json()
    assert (stored["status"], stored["imported_count"], stored["rejected_count"]) == (
        "imported", 2, 1,
    )  # fmt: skip
    listed = onboarded.get("/api/prospects", params={"kind": "professor"}).json()["items"]
    assert {row["id"]: row["organization_name"] for row in listed} == {
        first["prospect_id"]: "Data Systems Group, Example University",
        second["prospect_id"]: "Robotics Group, Example University",
    }

    # 3. Who to write to: each group has its own professor, and both have the office.
    for report, address, name in ((first, SAM, "Sam Sample"), (second, ROBIN, "Robin Sample")):
        contacts = eligibility(onboarded, report["prospect_id"])
        assert contacts["status"] == "eligible" and contacts["greets"] == name
        channels = by_value(contacts)
        assert list(channels) == [address, OFFICE]
        assert contacts["suggested_channel_id"] == channels[address]["channel_id"]

    # 4. The résumé, tailored to the pages of Robin's group only.
    prospect_id = second["prospect_id"]
    fact = add_fact(onboarded, "Engineer", "Built the control of a robot in Rust.")
    topic = "Our robots are controlled by software written in Rust."
    filler = "<p>We like to work with people from everywhere, and we are a small group.</p>" * 4
    fake_web.add(ROBOTICS, text=f"<p>{topic}</p>{filler}")
    fake_web.add(GROUP, text=f"<p>Our databases are written in Python.</p>{filler}")
    started = post(onboarded, f"/api/prospects/{prospect_id}/resumes", status=201).json()
    assert started["snapshot"]["method"] == "organization_pages"
    assert started["selection"]["statement_ids"] == [fact]
    assert GROUP not in fake_web.urls()
    # Writing and building it have tests of their own: here a finished file takes their place.
    pdf = make_pdf("Alex Example")
    folder = app_paths.resume_output_dir / str(started["id"])
    folder.mkdir(parents=True)
    (folder / "resume.pdf").write_bytes(pdf)
    resume = session.get(Resume, started["id"])
    assert resume is not None
    resume.status, resume.pdf_pages = ResumeStatus.PREPARED, 1
    session.commit()

    # 5. The draft, with the résumé chosen.
    channel = eligibility(onboarded, prospect_id)["suggested_channel_id"]
    body = {"prospect_id": prospect_id, "channel_id": channel}
    draft = post(onboarded, "/api/drafts", body, status=201).json()
    assert (draft["warnings"], draft["resume_id"]) == ([], started["id"])
    assert draft["body"].startswith("Dear Professor Robin Sample,")
    url = f"/api/drafts/{draft['id']}"
    approved = post(onboarded, f"{url}/approve", {"updated_at": draft["updated_at"]})
    assert approved.json()["status"] == "approved"

    # 6. The email file.
    exported = post(onboarded, f"{url}/export.eml")
    message = email.message_from_bytes(exported.content, policy=policy.default)
    assert message["To"] == ROBIN
    assert (message["Cc"], message["Bcc"]) == (None, None)
    text = message.get_body(("plain",)).get_content()
    assert "I am writing to ask about a doctorate in your group." in text
    assert f"“Walking robots” ({YEAR}) on publisher.example.com" in text
    for wrong in ("Sam Sample", "Learned query plans", "Python", "Data Systems", WORK):
        assert wrong not in text
    written = f"{message['Subject']}\n{text}".lower()
    assert [phrase for phrase in ADVERTISED if phrase in written] == []
    (attached,) = message.iter_attachments()
    assert attached.get_filename() == "resume-Alex-Example.pdf"
    assert attached.get_content() == pdf
