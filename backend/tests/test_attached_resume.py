"""The whole way of an attached résumé: build, attach, approve, change something, export."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.enums import ChannelType, ProspectKind, ResumeStatus
from prospectai.db.models import FactEntry, FactStatement, PostingSnapshot, Prospect, Resume
from prospectai.paths import AppPaths
from prospectai.schemas.resume import ResumeContent, ResumeUpdate
from prospectai.services.preferences import ResumePreferences
from prospectai.services.resume import build
from prospectai.services.resume.resumes import approve_resume, build_resume, update_resume
from prospectai.services.resume.template import store_template
from tests.direct_data import add_prospect, make_startup
from tests.test_draft_attachments import approve, eml, new_draft, status_of
from tests.test_resume_build import ENGINE, FakeRunner
from tests.test_resumes import NOW, TEMPLATE, written

WHAT_TO_DO = "Correct it and build it again, or choose another or none."
BULLET = "'Backend Engineer', bullet 1"
SUMMARY = "The summary"
REMOVED = "a fact it cites was removed or rejected."
REBUILT = "Résumé version 1 was built again after you approved this email. Review the email again."


def outdated(*problems: str) -> str:
    return f"Résumé version 1 no longer fits your facts. {' '.join(problems)} {WHAT_TO_DO}"


@pytest.fixture
def startup(resume_ready: Resume, session: Session, app_paths: AppPaths) -> Prospect:
    """Acme Example, for which `resume_ready` was written and approved."""
    startup = make_startup(session)
    resume_ready.prospect_id = startup.id
    snapshot = session.get(PostingSnapshot, resume_ready.snapshot_id)
    assert snapshot is not None
    snapshot.opportunity_id, snapshot.confirmed_open_at = startup.opportunity_id, NOW
    session.commit()
    store_template(app_paths, [("cv.tex", TEMPLATE.encode())])
    written(session, app_paths, resume_ready)
    approve_resume(session, resume_ready, paths=app_paths)
    return startup


@pytest.fixture
def make_pdf_again(
    startup: Prospect,
    resume_ready: Resume,
    session: Session,
    app_paths: AppPaths,
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[..., Resume]:
    monkeypatch.setattr(build, "find_engine", lambda prefs: ENGINE)

    def run(**runner: Any) -> Resume:
        return build_resume(
            session, app_paths, ResumePreferences(), resume_ready, runner=FakeRunner(**runner)
        )

    return run


@pytest.fixture
def resume(make_pdf_again: Callable[..., Resume]) -> Resume:
    built = make_pdf_again()
    assert built.status == ResumeStatus.PREPARED and built.pdf_pages == 1
    return built


def cited(session: Session, resume: Resume) -> FactStatement:
    (id_,) = resume.content["entries"][0]["bullets"][0]["statement_ids"]
    statement = session.get(FactStatement, id_)
    assert statement is not None
    return statement


def refusals(client: TestClient, url: str) -> set[str]:
    """Why each kind of export is refused."""
    found = set()
    for path in ("export", "export.eml"):
        response = client.post(f"{url}/{path}")
        assert response.status_code == 409, response.text
        found.add(response.json()["detail"])
    return found


def files(client: TestClient, url: str) -> list[str | None]:
    return [part.get_filename() for part in eml(client, url).iter_attachments()]


# --- facts that no longer hold ----------------------------------------------------------------


def change_fact(client: TestClient, statement: FactStatement, how: str) -> None:
    facts, entry = "/api/facts/statements", f"/api/facts/entries/{statement.entry_id}"
    response = {
        "rejected": lambda: client.post(f"{facts}/{statement.id}/reject"),
        "deleted": lambda: client.delete(f"{facts}/{statement.id}"),
        "corrected": lambda: client.patch(
            f"{facts}/{statement.id}", json={"text": "Built a payments API with Go."}
        ),
        "entry rejected": lambda: client.post(f"{entry}/reject"),
        "entry corrected": lambda: client.patch(entry, json={"dates_text": "2021 - 2022"}),
    }[how]()
    assert response.status_code in (200, 204), response.text


CHANGES = {
    "rejected": outdated(f"{SUMMARY}: {REMOVED}", f"{BULLET}: {REMOVED}"),
    "deleted": outdated(f"{SUMMARY}: {REMOVED}", f"{BULLET}: {REMOVED}"),
    "corrected": outdated(
        f"{SUMMARY}: its facts no longer contain Python.",
        f"{BULLET}: its facts no longer contain Python.",
    ),
    "entry rejected": outdated(
        f"{SUMMARY}: {REMOVED}",
        "'Backend Engineer': this fact was removed or rejected.",
        f"{BULLET}: {REMOVED}",
    ),
    "entry corrected": outdated(
        "'Backend Engineer': its title, organization, dates or place changed after the build."
    ),
}


@pytest.mark.parametrize("how", CHANGES)
def test_resume_with_a_changed_fact_is_not_preselected(
    client: TestClient, session: Session, startup: Prospect, resume: Resume, how: str
) -> None:
    change_fact(client, cited(session, resume), how)

    draft = new_draft(client, startup)

    assert (draft["resume_id"], draft["resume_choices"], draft["resume_problem"]) == (
        None,
        [],
        None,
    )
    refused = client.patch(f"/api/drafts/{draft['id']}", json={"resume_id": resume.id})
    assert refused.status_code == 409
    assert refused.json()["detail"] == "Choose a built résumé of this prospect."
    assert files(client, approve(client, draft)) == []


@pytest.mark.parametrize("how", CHANGES)
def test_chosen_resume_with_a_changed_fact_stops_approval_and_export(
    client: TestClient, session: Session, startup: Prospect, resume: Resume, how: str
) -> None:
    draft = new_draft(client, startup)
    assert (draft["resume_id"], draft["resume_problem"]) == (resume.id, None)
    url = f"/api/drafts/{draft['id']}"
    statement = cited(session, resume)

    # Approved before the change: the export stops.
    approve(client, draft)
    change_fact(client, statement, how)
    assert refusals(client, url) == {CHANGES[how]}
    shown = client.get(url).json()
    assert (shown["status"], shown["exported_at"]) == ("approved", None)
    assert (shown["resume_id"], shown["resume_choices"]) == (resume.id, [])
    assert shown["resume_problem"] == CHANGES[how]

    # Not approved yet: the approval stops. The text can still be saved.
    saved = client.patch(url, json={"subject": "Hello", "resume_id": resume.id})
    assert saved.status_code == 200 and saved.json()["resume_problem"] == CHANGES[how]
    refused = client.post(f"{url}/approve")
    assert (refused.status_code, refused.json()["detail"]) == (409, CHANGES[how])
    assert status_of(client, url) == "draft"

    # Without the résumé the message goes out.
    without = client.patch(url, json={"resume_id": None}).json()
    assert without["resume_problem"] is None
    assert files(client, approve(client, without)) == []


@pytest.mark.parametrize("kind", ["statements", "entries"])
def test_restored_fact_brings_the_resume_back(
    client: TestClient, session: Session, startup: Prospect, resume: Resume, kind: str
) -> None:
    url = approve(client, new_draft(client, startup))
    statement = cited(session, resume)
    fact = f"/api/facts/{kind}/{statement.id if kind == 'statements' else statement.entry_id}"

    assert client.post(f"{fact}/reject").status_code == 200
    assert len(refusals(client, url)) == 1
    assert client.post(f"{fact}/approve").status_code == 200

    shown = client.get(url).json()
    assert [choice["id"] for choice in shown["resume_choices"]] == [resume.id]
    assert shown["resume_problem"] is None
    assert files(client, url) == ["resume-Alex-Example.pdf"]


def test_fact_that_the_resume_does_not_use_changes_nothing(
    client: TestClient, session: Session, startup: Prospect, resume: Resume
) -> None:
    url = approve(client, new_draft(client, startup))
    used = cited(session, resume)
    others = session.scalars(sa.select(FactStatement).where(FactStatement.id != used.id)).all()
    assert others
    for other in others:
        assert client.post(f"/api/facts/statements/{other.id}/reject").status_code == 200
    # Neither printed nor claimed anywhere.
    entry = f"/api/facts/entries/{used.entry_id}"
    assert client.patch(entry, json={"sort_order": 7, "url": None}).status_code == 200

    assert client.get(url).json()["resume_problem"] is None
    assert files(client, url) == ["resume-Alex-Example.pdf"]


def test_other_version_is_preselected_instead(
    client: TestClient, session: Session, app_paths: AppPaths, startup: Prospect, resume: Resume
) -> None:
    """The newest version rests on a rejected fact, the older one does not."""
    newer = Resume(
        prospect_id=startup.id,
        snapshot_id=resume.snapshot_id,
        version=2,
        language=resume.language,
        status=ResumeStatus.PREPARED,
        pdf_pages=1,
        content=ResumeContent().model_dump(),
    )
    other = session.scalars(sa.select(FactEntry).where(FactEntry.title == "Developer")).one()
    newer.content = {**newer.content, "entries": [{"entry_id": other.id, "bullets": []}]}
    session.add(newer)
    session.commit()
    assert client.post(f"/api/facts/entries/{other.id}/reject").status_code == 200

    draft = new_draft(client, startup)

    assert draft["resume_id"] == resume.id
    assert [choice["id"] for choice in draft["resume_choices"]] == [resume.id]


def test_lists_of_drafts_do_not_check_the_resumes(
    client: TestClient, startup: Prospect, resume: Resume
) -> None:
    draft = new_draft(client, startup)
    engine = client.app.state.engine
    statements: list[str] = []

    def count(_conn, _cursor, statement, *_rest) -> None:
        statements.append(statement)

    sa.event.listen(engine, "before_cursor_execute", count)
    try:
        (listed,) = client.get("/api/drafts").json()
    finally:
        sa.event.remove(engine, "before_cursor_execute", count)
    assert listed["id"] == draft["id"] and listed["resume_id"] == resume.id
    assert not [s for s in statements if "fact_" in s or "FROM resumes" in s]


# --- built again after the approval -------------------------------------------------------------


@pytest.mark.parametrize("changed", [True, False])
def test_resume_built_after_the_approval_needs_a_new_review(
    client: TestClient,
    session: Session,
    app_paths: AppPaths,
    startup: Prospect,
    resume: Resume,
    make_pdf_again: Callable[..., Resume],
    changed: bool,
) -> None:
    url = approve(client, new_draft(client, startup))
    if changed:
        content = ResumeContent.model_validate(resume.content)
        content.entries[0].bullets[0].text = "Built an API with Python."
        update_resume(session, resume, ResumeUpdate(content=content))
        approve_resume(session, resume, paths=app_paths)
    make_pdf_again()

    assert refusals(client, url) == {REBUILT}
    shown = client.get(url).json()
    assert (shown["status"], shown["resume_problem"]) == ("approved", REBUILT)
    # The new PDF can be looked at before the review.
    assert [choice["id"] for choice in shown["resume_choices"]] == [resume.id]
    assert client.get(f"/api/resumes/{resume.id}/resume.pdf").status_code == 200

    approve(client, shown)
    assert client.get(url).json()["resume_problem"] is None
    assert files(client, url) == ["resume-Alex-Example.pdf"]
    # Downloaded once does not mean that a later version may follow.
    make_pdf_again()
    assert refusals(client, url) == {REBUILT}


def test_failed_and_missing_builds_name_their_own_reason(
    client: TestClient,
    startup: Prospect,
    resume: Resume,
    make_pdf_again: Callable[..., Resume],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = approve(client, new_draft(client, startup))
    make_pdf_again(pages=3)  # too long, so it is not prepared any more
    changed = "Résumé version 1 changed after it was attached."
    assert refusals(client, url) == {f"{changed} Build it again, or choose another or none."}

    # On a computer without a TeX engine the build has no PDF. A new review would not help.
    monkeypatch.setattr(build, "find_engine", lambda prefs: None)
    make_pdf_again()
    assert resume.status == ResumeStatus.PREPARED and resume.pdf_pages is None
    missing = "The PDF of résumé version 1 is missing."
    assert refusals(client, url) == {f"{missing} Build it again, or choose another or none."}
    shown = client.get(url).json()
    assert (shown["resume_choices"], shown["resume_problem"]) == (
        [], f"{missing} Build it again, or choose another or none."
    )  # fmt: skip
    without = client.patch(url, json={"resume_id": None}).json()
    assert files(client, approve(client, without)) == []


def test_draft_without_a_resume_does_not_care_about_builds(
    client: TestClient,
    session: Session,
    startup: Prospect,
    resume: Resume,
    make_pdf_again: Callable[..., Resume],
) -> None:
    draft = new_draft(client, startup)
    without = client.patch(f"/api/drafts/{draft['id']}", json={"resume_id": None}).json()
    url = approve(client, without)
    make_pdf_again()
    change_fact(client, cited(session, resume), "rejected")
    assert client.get(url).json()["resume_problem"] is None
    assert files(client, url) == []


def test_sent_and_discarded_drafts_report_no_problem(
    client: TestClient, session: Session, startup: Prospect, resume: Resume
) -> None:
    url = approve(client, new_draft(client, startup))
    assert files(client, url) == ["resume-Alex-Example.pdf"]
    change_fact(client, cited(session, resume), "rejected")
    # It went out as it was. That the résumé is outdated now changes nothing about it.
    sent = client.post(f"{url}/sent", json={})
    assert sent.status_code == 200 and sent.json()["resume_problem"] is None


# --- application pages ----------------------------------------------------------------------------


def test_page_draft_offers_only_a_pdf_that_still_holds(
    client: TestClient, session: Session, startup: Prospect, resume: Resume
) -> None:
    """The user adds this file by hand, so nothing else would tell them that it is outdated."""
    draft = new_draft(client, startup, ChannelType.APPLICATION_URL.value)
    url = f"/api/drafts/{draft['id']}"
    assert (draft["resume_id"], draft["resume_choices"]) == (None, [])
    assert draft["pdf_to_add"] == {"id": resume.id, "version": 1, "language": "en"}
    change_fact(client, cited(session, resume), "rejected")
    assert client.get(url).json()["pdf_to_add"] is None


def test_email_and_job_drafts_offer_no_pdf_to_add(
    client: TestClient, session: Session, startup: Prospect, resume: Resume
) -> None:
    assert new_draft(client, startup)["pdf_to_add"] is None
    job = add_prospect(
        session, startup.organization, ProspectKind.JOB, "Engineer", "https://example.org/job"
    )
    resume.prospect_id = job.id
    session.commit()
    draft = new_draft(client, job, ChannelType.APPLICATION_URL.value)
    assert draft["pdf_to_add"] is None
