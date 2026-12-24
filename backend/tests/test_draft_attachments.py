"""The résumé that goes into the email file of a message to a startup or a professor."""

from __future__ import annotations

import email
from email import policy
from email.message import EmailMessage
from typing import Any

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.base import utcnow
from prospectai.db.enums import (
    ActivityKind,
    ChannelType,
    ProspectKind,
    ResumeLanguage,
    ResumeStatus,
    SnapshotMethod,
)
from prospectai.db.models import Activity, Draft, PostingSnapshot, Prospect, Resume
from prospectai.paths import AppPaths
from prospectai.services.draft_attachments import MAX_ATTACHMENT_BYTES, resume_filename
from prospectai.services.profile_service import ProfileService
from prospectai.services.resume.writer import back_to_draft
from tests.conftest import make_pdf
from tests.direct_data import add_prospect, make_professor, make_startup
from tests.research_data import approve_draft, edit_draft
from tests.test_claude_drafts import paste, result

PDF = make_pdf("Alex Example")
ONLY_EMAILS = "Résumés can be attached only to emails to startups and professors."
NOT_A_CHOICE = "Choose a built résumé of this prospect."


def add_resume(
    session: Session,
    paths: AppPaths,
    prospect: Prospect,
    *,
    version: int = 1,
    status: ResumeStatus = ResumeStatus.PREPARED,
    pdf: bytes | None = PDF,
    pages: int | None = 1,
) -> Resume:
    snapshot = PostingSnapshot(
        opportunity_id=prospect.opportunity_id,
        method=SnapshotMethod.STORED,
        text="Acme Example builds an ordering API.",
        sha256="3" * 64,
        fetched_at=utcnow(),
    )
    session.add(snapshot)
    session.flush()
    resume = Resume(
        prospect_id=prospect.id,
        snapshot_id=snapshot.id,
        version=version,
        language=ResumeLanguage.EN,
        status=status,
        pdf_pages=pages,
    )
    session.add(resume)
    session.commit()
    if pdf is not None:
        folder = paths.resume_output_dir / str(resume.id)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "resume.pdf").write_bytes(pdf)
    return resume


def channel_of(client: TestClient, prospect_id: int, channel_type: str) -> int:
    channels = client.get(f"/api/outreach/prospects/{prospect_id}/eligibility").json()["channels"]
    return next(
        c["channel_id"]
        for c in channels
        if c["channel_type"] == channel_type and c["status"] == "eligible"
    )


def new_draft(
    client: TestClient, prospect: Prospect, channel_type: str | None = None
) -> dict[str, Any]:
    kind = channel_type or ChannelType.PUBLISHED_PROFESSIONAL_EMAIL.value
    body = {"prospect_id": prospect.id, "channel_id": channel_of(client, prospect.id, kind)}
    response = client.post("/api/drafts", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def approve(client: TestClient, draft: dict[str, Any]) -> str:
    url = f"/api/drafts/{draft['id']}"
    response = approve_draft(client, url)
    assert response.status_code == 200, response.text
    return url


def eml(client: TestClient, url: str) -> EmailMessage:
    response = client.post(f"{url}/export.eml")
    assert response.status_code == 200, response.text
    return email.message_from_bytes(response.content, policy=policy.default)


def status_of(client: TestClient, url: str) -> str:
    return client.get(url).json()["status"]


@pytest.fixture
def startup(onboarded: TestClient, session: Session) -> Prospect:
    return make_startup(session)


@pytest.mark.parametrize(
    ("display_name", "expected"),
    [
        ("Alex Example", "resume-Alex-Example.pdf"),
        ("Zoë Müller", "resume-Zoe-Muller.pdf"),
        ("Alex Groß-Søren Łukasz", "resume-Alex-Gross-Soren-Lukasz.pdf"),
        ('  Alex "../" O\'Example\r\n', "resume-Alex-O-Example.pdf"),
        ("Alex 例 Example", "resume-Alex-Example.pdf"),
        ("Алекс Пример", "resume.pdf"),
        ("---", "resume.pdf"),
        (None, "resume.pdf"),
    ],
)
def test_file_name_is_plain_ascii(display_name: str | None, expected: str) -> None:
    assert resume_filename(display_name) == expected


def test_newest_prepared_resume_is_preselected(
    client: TestClient, session: Session, app_paths: AppPaths, startup: Prospect
) -> None:
    old = add_resume(session, app_paths, startup, version=1)
    new = add_resume(session, app_paths, startup, version=2)
    add_resume(session, app_paths, startup, version=3, status=ResumeStatus.APPROVED)
    add_resume(session, app_paths, startup, version=4, pdf=None, pages=None)

    draft = new_draft(client, startup)

    assert draft["resume_id"] == new.id
    assert draft["resume_choices"] == [
        {"id": new.id, "version": 2, "language": "en"},
        {"id": old.id, "version": 1, "language": "en"},
    ]


def test_eml_has_pdf_and_line(
    client: TestClient, session: Session, app_paths: AppPaths, onboarded: TestClient
) -> None:
    professor = make_professor(session)
    add_resume(session, app_paths, professor)
    draft = new_draft(client, professor)
    assert draft["closing"].endswith("\n\nAttachment: résumé (PDF)")
    url = approve(client, draft)

    copied = client.post(f"{url}/export").json()["text"]
    message = eml(client, url)

    assert copied.endswith("Attachment: résumé (PDF)\n")
    assert "Attachment: résumé (PDF)" in message.get_body(("plain",)).get_content()
    parts = list(message.iter_attachments())
    assert len(parts) == 1
    assert parts[0].get_content_type() == "application/pdf"
    assert parts[0].get_content_disposition() == "attachment"
    assert parts[0]["Content-Transfer-Encoding"] == "base64"
    assert parts[0].get_filename() == "resume-Alex-Example.pdf"
    assert parts[0].get_content() == PDF
    assert message["X-Unsent"] == "1"


@pytest.mark.parametrize(
    ("language", "line"),
    [
        ("en", "Attachment: résumé (PDF)"),
        ("fr", "Pièce jointe : CV (PDF)"),
        ("de", "Anlage: Lebenslauf (PDF)"),
        ("es", "Attachment: résumé (PDF)"),
    ],
)
def test_line_follows_the_draft_language(
    client: TestClient,
    session: Session,
    app_paths: AppPaths,
    startup: Prospect,
    language: str,
    line: str,
) -> None:
    add_resume(session, app_paths, startup)
    draft = new_draft(client, startup)
    stored = session.get(Draft, draft["id"])
    stored.language = language
    session.commit()

    url = approve(client, draft)

    assert client.get(url).json()["closing"].endswith(line)
    assert client.post(f"{url}/export").json()["text"].endswith(f"{line}\n")


def test_edited_resume_stops_the_export(
    client: TestClient, session: Session, app_paths: AppPaths, startup: Prospect
) -> None:
    resume = add_resume(session, app_paths, startup, version=2)
    url = approve(client, new_draft(client, startup))
    message = (
        "Résumé version 2 changed after it was attached. Build it again, or choose another or none."
    )

    back_to_draft(resume)
    session.commit()
    for status in (ResumeStatus.DRAFT, ResumeStatus.APPROVED, ResumeStatus.DISCARDED):
        resume.status = status
        session.commit()
        for path in ("export", "export.eml"):
            response = client.post(f"{url}/{path}")
            assert response.status_code == 409
            assert response.json()["detail"] == message
        assert status_of(client, url) == "approved"

    # Built again: the new file is attached.
    resume.status, resume.pdf_pages = ResumeStatus.PREPARED, 1
    session.commit()
    rebuilt = make_pdf("Alex Example, built again")
    (app_paths.resume_output_dir / str(resume.id) / "resume.pdf").write_bytes(rebuilt)
    assert next(eml(client, url).iter_attachments()).get_content() == rebuilt


def test_missing_and_large_pdf_stop_the_export(
    client: TestClient, session: Session, app_paths: AppPaths, startup: Prospect
) -> None:
    resume = add_resume(session, app_paths, startup, version=3)
    url = approve(client, new_draft(client, startup))
    pdf = app_paths.resume_output_dir / str(resume.id) / "resume.pdf"

    pdf.unlink()
    reason = "The PDF of résumé version 3 is missing. Build it again, or choose another or none."
    for missing in (client.post(f"{url}/export.eml"), approve_draft(client, url)):
        assert (missing.status_code, missing.json()["detail"]) == (409, reason)
    assert client.get(url).json()["resume_problem"] == reason

    pdf.write_bytes(b"x" * (MAX_ATTACHMENT_BYTES + 1))
    large = client.post(f"{url}/export")
    assert large.status_code == 409
    assert large.json()["detail"] == "The PDF of résumé version 3 is larger than 5 MB."
    assert status_of(client, url) == "approved"
    assert client.get(url).json()["exported_at"] is None

    pdf.write_bytes(PDF + b" " * (MAX_ATTACHMENT_BYTES - len(PDF)))
    assert client.post(f"{url}/export").status_code == 200


@pytest.mark.parametrize(
    "content",
    [b"", PDF[: len(PDF) // 2], make_pdf("Alex Example", pages=4)],
    ids=["empty", "cut", "other page count"],
)
def test_damaged_or_outdated_pdf_stops_the_export(
    client: TestClient,
    session: Session,
    app_paths: AppPaths,
    startup: Prospect,
    content: bytes,
) -> None:
    resume = add_resume(session, app_paths, startup, version=2)
    url = approve(client, new_draft(client, startup))
    (app_paths.resume_output_dir / str(resume.id) / "resume.pdf").write_bytes(content)

    reason = (
        "The PDF of résumé version 2 is damaged or out of date. "
        "Build it again, or choose another or none."
    )
    exports = [client.post(f"{url}/{path}") for path in ("export", "export.eml")]
    for response in (*exports, approve_draft(client, url)):
        assert response.status_code == 409
        assert response.json()["detail"] == reason
    assert status_of(client, url) == "approved"
    assert client.get(url).json()["resume_problem"] == reason


def test_changing_the_resume_needs_a_new_review(
    client: TestClient, session: Session, app_paths: AppPaths, startup: Prospect
) -> None:
    old = add_resume(session, app_paths, startup, version=1)
    new = add_resume(session, app_paths, startup, version=2)
    url = approve(client, new_draft(client, startup))

    changed = edit_draft(client, url, resume_id=old.id).json()
    assert (changed["resume_id"], changed["status"]) == (old.id, "draft")
    assert changed["approved_at"] is None

    # Left out: unchanged. Null: no résumé, so no line and no file.
    assert edit_draft(client, url, subject="Hello").json()["resume_id"] == old.id
    approve(client, changed)
    removed = edit_draft(client, url, resume_id=None).json()
    assert (removed["resume_id"], removed["status"]) == (None, "draft")
    assert "Attachment" not in removed["closing"]
    assert [choice["id"] for choice in removed["resume_choices"]] == [new.id, old.id]
    approve(client, removed)
    assert not list(eml(client, url).iter_attachments())


def test_text_that_promises_a_file_needs_one(
    client: TestClient, session: Session, app_paths: AppPaths, startup: Prospect
) -> None:
    resume = add_resume(session, app_paths, startup)
    url = f"/api/drafts/{new_draft(client, startup)['id']}"
    body = "Hello,\n\nMy résumé is attached."
    warning = (
        "This sentence says that something is attached: “My résumé is attached.”. This message "
        "goes out without a file. Keep it only if you add one yourself."
    )
    saved = edit_draft(client, url, body=body).json()
    assert (saved["resume_id"], saved["warnings"]) == (resume.id, [])
    assert approve_draft(client, url).status_code == 200

    # Leaving the résumé out is enough. The line of ProspectAI itself goes with the file.
    without = edit_draft(client, url, resume_id=None).json()
    assert without["warnings"] == [warning] and "Attachment" not in without["closing"]
    assert approve_draft(client, url).status_code == 409
    assert approve_draft(client, url, confirm_warnings=True).status_code == 200
    assert edit_draft(client, url, resume_id=resume.id).json()["warnings"] == []


def test_application_page_text_that_promises_a_file(
    client: TestClient, session: Session, app_paths: AppPaths, startup: Prospect
) -> None:
    add_resume(session, app_paths, startup)
    draft = new_draft(client, startup, ChannelType.APPLICATION_URL.value)
    saved = edit_draft(client, draft["id"], body="My CV is attached.").json()
    assert len(saved["warnings"]) == 1 and "goes out without a file" in saved["warnings"][0]


def test_emails_about_jobs_have_no_such_warning(
    client: TestClient, session: Session, startup: Prospect
) -> None:
    """ProspectAI never attached anything to them: their users add the file themselves."""
    url = "https://jobs.example.com/backend-engineer"
    job = add_prospect(session, startup.organization, ProspectKind.JOB, "Engineer", url)
    draft = new_draft(client, job)
    assert edit_draft(client, draft["id"], body="My CV is attached.").json()["warnings"] == []


def test_text_can_be_saved_while_the_attached_resume_is_being_changed(
    client: TestClient, session: Session, app_paths: AppPaths, startup: Prospect
) -> None:
    resume = add_resume(session, app_paths, startup)
    url = f"/api/drafts/{new_draft(client, startup)['id']}"
    back_to_draft(resume)
    session.commit()

    response = edit_draft(client, url, subject="Hello", resume_id=resume.id)

    assert response.status_code == 200, response.text
    assert response.json()["resume_id"] == resume.id


def test_resume_of_another_prospect_is_refused(
    client: TestClient, session: Session, app_paths: AppPaths, startup: Prospect
) -> None:
    other = add_resume(session, app_paths, make_startup(session, name="Beta Example"))
    unbuilt = add_resume(session, app_paths, startup, status=ResumeStatus.APPROVED)
    draft = new_draft(client, startup)
    assert draft["resume_id"] is None
    url = approve(client, draft)

    for resume_id in (other.id, unbuilt.id, 999_999):
        response = edit_draft(client, url, subject="Changed", resume_id=resume_id)
        assert response.status_code == 409
        assert response.json()["detail"] == NOT_A_CHOICE

    after = client.get(url).json()
    assert (after["resume_id"], after["status"]) == (None, "approved")
    assert after["subject"] == draft["subject"]


def test_application_page_drafts_carry_no_file(
    client: TestClient, session: Session, app_paths: AppPaths, startup: Prospect
) -> None:
    resume = add_resume(session, app_paths, startup)
    draft = new_draft(client, startup, ChannelType.APPLICATION_URL.value)

    assert (draft["resume_id"], draft["resume_choices"]) == (None, [])
    assert "Attachment" not in draft["closing"]
    response = edit_draft(client, draft["id"], resume_id=resume.id)
    assert response.status_code == 409
    assert response.json()["detail"] == ONLY_EMAILS


@pytest.mark.parametrize(
    ("language", "line"), [("fr", "Pièce jointe : CV (PDF)"), ("de", "Anlage: Lebenslauf (PDF)")]
)
def test_email_writer_draft_gets_the_resume_and_its_language(
    client: TestClient,
    session: Session,
    app_paths: AppPaths,
    startup: Prospect,
    language: str,
    line: str,
) -> None:
    resume = add_resume(session, app_paths, startup)
    channel = channel_of(client, startup.id, ChannelType.PUBLISHED_PROFESSIONAL_EMAIL.value)
    body = {"prospect_id": startup.id, "channel_id": channel, "mode": "manual"}
    started = client.post("/api/drafts/claude", json=body)
    assert started.status_code == 201, started.text
    run = client.get(f"/api/research/runs/{started.json()['run_id']}").json()

    imported = paste(client, run, result(run["task_id"], language=language))

    assert imported.status_code == 200, imported.text
    draft = client.get(f"/api/drafts/{imported.json()['run']['draft_id']}").json()
    assert (draft["origin"], draft["language"]) == ("claude", language)
    assert draft["resume_id"] == resume.id
    assert draft["closing"].endswith(line)


def test_no_resume_and_no_tex_engine_still_export(
    client: TestClient, session: Session, app_paths: AppPaths, startup: Prospect
) -> None:
    # Without an engine a résumé counts as prepared but has no PDF and no page count.
    add_resume(session, app_paths, startup, pdf=None, pages=None)
    draft = new_draft(client, startup)
    assert (draft["resume_id"], draft["resume_choices"]) == (None, [])
    url = approve(client, draft)

    message = eml(client, url)

    assert not message.is_multipart()
    assert "Attachment" not in message.get_content()


def test_job_drafts_never_get_an_attachment(
    client: TestClient, session: Session, app_paths: AppPaths, startup: Prospect
) -> None:
    job = add_prospect(
        session,
        startup.organization,
        ProspectKind.JOB,
        "Backend Engineer",
        "https://jobs.example.com/backend-engineer",
    )
    resume = add_resume(session, app_paths, job)
    draft = new_draft(client, job)

    assert (draft["resume_id"], draft["resume_choices"]) == (None, [])
    assert "Attachment" not in draft["closing"]
    url = f"/api/drafts/{draft['id']}"
    response = edit_draft(client, url, resume_id=resume.id)
    assert response.status_code == 409
    assert response.json()["detail"] == ONLY_EMAILS
    approve(client, draft)
    assert not eml(client, url).is_multipart()


def test_sent_message_records_the_resume(
    client: TestClient, session: Session, app_paths: AppPaths, startup: Prospect
) -> None:
    profile = ProfileService(session).get()
    profile.display_name = "Alex Example"
    session.commit()
    resume = add_resume(session, app_paths, startup)
    url = approve(client, new_draft(client, startup))
    client.post(f"{url}/export.eml")

    assert client.post(f"{url}/sent", json={}).status_code == 200

    query = sa.select(Activity).where(
        Activity.prospect_id == startup.id, Activity.kind == ActivityKind.APPLICATION_SUBMITTED
    )
    activity = session.scalars(query).one()
    assert activity.resume_id == resume.id
