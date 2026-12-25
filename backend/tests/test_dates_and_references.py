"""Dates and reference numbers stay in the texts for Claude, and phone numbers never do."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.enums import ChannelType, ProspectKind
from prospectai.db.models import Draft, Prospect
from prospectai.paths import AppPaths
from prospectai.services.resume.contact import without_contact_details
from tests.direct_data import make_professor, share_channel
from tests.research_data import edit_draft
from tests.test_direct_email_task import CTO, JOBS, add_source, at_acme, shown, task_of
from tests.test_direct_limits import start_run
from tests.test_direct_text import paste, result
from tests.test_named_in_text import acme, approve, draft_with
from tests.test_professor_import import OFFICE

pytestmark = pytest.mark.one_app

MARKS = ("(address removed)", "(number removed)", "(name removed)")


@pytest.mark.parametrize(
    "text",
    [
        # calendar dates and ranges
        "Contract: 01.10.2026 - 30.09.2029", "Duration 01.10.2026-30.09.2029",
        "From 2026-01-01 to 2026-12-31", "2026-01-01 - 2026-12-31", "2026-10-01/2029-09-30",
        "Start 01/02/2027 to 31/12/2027", "10/01/2026-09/30/2029", "01.10.2026 bis 30.09.2029",
        "01.10.26-30.09.29",  # privacy-audit: allow
        "du 01/10/2026 au 30/09/2029", "1.10.2026 \u2013 30.9.2029",
        "09/2026 - 08/2029", "09.2026-08.2029", "Winter 2024/2025/2026", "E13, 01.10.2026 09:00",
        "Posted 2026-01-01 10:30", "Interviews: 01.10.2026, 02.10.2026, 05.10.2026",
        # numbers behind a word for a reference
        "PhD position (Ref. 2026-0123-456)", "Job ID 100234567", "Job-ID: 0123456789",
        "Reference 2026-0123-456", "Reference number: 0012-3456-789", "Ref.-No. 2026/0123/456",
        "Ref: PHD-2026-0123-456", "Requisition 100234567", "Req. ID R-100234567",
        "Kennziffer 2026-0123-456", "Kennziffer: 0123456789", "Referenz 100234567",
        "Referenznummer 2026.0123.456", "Stellen-ID 100234567", "Stellen-Nr. 2026-0123-456",
        "R\u00e9f\u00e9rence 2026-0123-456", "R\u00e9f. : 2026-0123-456", "Code 100234567",
        "No. 2026-0123-456", "Nr. 100234567", "Offre n\u00b0 2026-0123-456",
        "doi:10.1145/1234567.12345",
        "Ausschreibungsnummer 2026-0123-456", "Project number 101070000", "Call ID 2026-0123-456",
        "Job #100234567",
    ],
)  # fmt: skip
def test_dates_and_references_stay(text: str) -> None:
    for whole in (text, f"Before, {text}. After", f"({text})", f"{text}\nNext line"):
        assert without_contact_details(whole) == whole


@pytest.mark.parametrize(
    "text",
    [
        "Tel. No. 020 7946 0123", "Phone number: 0207946012", "Phone No. 100234567",
        "Mobile No.: 07700-900123", "Telefon-Nr. 02079460123", "Tel.-Nr.: 020/79460123",
        "Fon Nr. 100234567", "Fax No. 100234567", "Handy Nr. 07700900123",
        "Mobil-Nr. 07700900123",
        "T\u00e9l\u00e9phone n\u00b0 0123456789", "Portable n\u00b0 0123456789",
        "WhatsApp ID 07700900123",
        "Telefon (Nr. 02079460123)", "Contact No. 5555550123", "Call No. 5555550123",
        "Our number 5555550123", "No. +44 20 7946 0123", "ID +44 20 7946 0123",
        "No. 020 7946 0123", "No. (020) 7946 0123", "Ref. (0123)4567890",
        "n\u00b0 01 23 45 67 89",  # privacy-audit: allow
        "Area code 020 7946 0123",
        "Ref 12, call 020 7946 0123", "Ref. 2026-0123-456, +44 20 7946 0123",
        "01.10.2026, 020 7946 0123", "01.10.2026 020 7946 0123", "020 7946 0123 01.10.2026",
        "01.23.45.67.89", "01.10.26.30.09", "01-10-26-30-09",  # privacy-audit: allow
        "+44 20 01.10.2026",  # privacy-audit: allow
        "Tel. 01.10.2026", "02/03/04/05/06", "0207 01.10.2026", "555-555-0123", "2026-0123-456",
        "32.13.2026-45.18.2029",
    ],
)  # fmt: skip
def test_phone_numbers_never_stay(text: str) -> None:
    cleaned = without_contact_details(f"Before, {text}. After")
    assert "(number removed)" in cleaned
    for kept in ("Ref 12", "Ref. 2026-0123-456", "01.10.2026"):
        if text.startswith(kept):
            cleaned = cleaned.replace(kept, "", 1)
    assert not any(run in cleaned for run in ("7946", "1234", "2345", "4567", "0123", "45.67"))


@pytest.mark.parametrize(
    "text",
    [
        "415-555-2019", "415.555.1987", "415 555 2019", "(212) 555-2020",  # privacy-audit: allow
        "(212)555-2020", "1-415-555-2019", "1 (415) 555-2019",  # privacy-audit: allow
        "(415)-555-2019", "(415).555.2019", "1 (415)-555-2019",  # privacy-audit: allow
        "Mobile 212 555 1999", "Office 415/555-2019",  # privacy-audit: allow
        "Page 3, 415-555-2019", "Jobs 2026: 415-555-2019",  # privacy-audit: allow
        "01.10.2026, 415-555-2019",  # privacy-audit: allow
    ],
)  # fmt: skip
def test_american_number_that_ends_like_a_year(text: str) -> None:
    for whole in (text, f"Before, {text}. After", f"({text})", f"{text}\nNext line"):
        cleaned = without_contact_details(whole)
        assert "(number removed)" in cleaned, whole
        assert not any(part in cleaned for part in ("555", "2019", "1987", "2020", "1999"))


@pytest.mark.parametrize(
    "text",
    [
        "Ref. 415-555-2019", "Job ID 415-555-2019",  # privacy-audit: allow
        "Page 100, 2019", "3 500 2024", "WS 2024/2025 and SS 2025", "Room 12 2026",
        "in 2019 and 2020", "Grant 234567 2019", "Rooms 215, 555 (2019)",
        "Building 212 01.10.2026", "Grant 212, 10/2026", "WS (200) 300 people 2026",
        "Room (212) - 10/2026", "(212)-01.10.2026",
    ],
)  # fmt: skip
def test_year_behind_other_numbers_stays(text: str) -> None:
    assert without_contact_details(f"Before, {text}. After") == f"Before, {text}. After"


@pytest.mark.parametrize(
    "unit", ["01.10.2026 - ", "Ref. ", "Ref. 1", "No. No. ", "1-", "2026/", "Tel ", "a_1-", "415-"]
)
def test_long_texts_stay_fast(unit: str) -> None:
    started = time.perf_counter()
    without_contact_details((unit * 40_000)[:40_000])
    assert time.perf_counter() - started < 5


# --- tasks ----------------------------------------------------------------------------------

ADVERTISED = [ProspectKind.JOB, ProspectKind.CLIENT, ProspectKind.RESEARCH]


@pytest.mark.parametrize("kind", ADVERTISED)
def test_quoted_pages_have_no_contact_details(
    onboarded: TestClient, session: Session, app_paths: AppPaths, kind: ProspectKind
) -> None:
    prospect = at_acme(onboarded, session, kind)
    phone = "+44 (0)20 / 7946 0123"
    kept = "Ref. 2026-0123-456, 01.10.2026-30.09.2029"
    text = f"Ask {CTO}, jobs (at) acme.example.com or {phone}. {kept}"
    source = add_source(session, prospect, text, source_title=text).id
    run = start_run(onboarded, prospect, JOBS)
    (item,) = [e for e in task_of(app_paths, run)["evidence"] if e["id"] == source]
    cleaned = f"Ask (address removed), (address removed) or (number removed). {kept}"
    assert (item["title"], item["excerpt"]) == (cleaned, cleaned)
    for private in (CTO, "jobs (at)", "7946"):
        assert private not in shown(app_paths, run), private


@pytest.mark.parametrize("kind", ADVERTISED)
def test_quoted_pages_without_any_stay_as_they_are(
    onboarded: TestClient, session: Session, app_paths: AppPaths, kind: ProspectKind
) -> None:
    prospect = at_acme(onboarded, session, kind)
    text = "Kim\u2019s team\u2026 \u00bd day, 60\u00a0000\u00a0\u20ac, Job ID 100234567 (a)\u2122"
    source = add_source(session, prospect, text, source_title=text).id
    run = start_run(onboarded, prospect, JOBS)
    (item,) = [e for e in task_of(app_paths, run)["evidence"] if e["id"] == source]
    assert (item["title"], item["excerpt"]) == (text, text)


# --- the marks are nothing to write ---------------------------------------------------------

RESULT = (
    "The draft repeats “{}”, which stands for something ProspectAI took out. "
    "Start a new run, or take it out of the result and import it again."
)
TEXT = (
    "This text contains “{}”, which stands for something ProspectAI took out. "
    "Take it out, save the text and approve it again."
)
BODY = "Hello,\n\nI would like to help you with your API. {}\n\nKind regards,"


@pytest.fixture(params=["startup", "professor", "client", "job", "research"])
def prospect(request: pytest.FixtureRequest, onboarded: TestClient, session: Session) -> Prospect:
    if request.param == "professor":
        found = make_professor(session)
        share_channel(session, found, ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL, OFFICE)
        return found
    return acme(onboarded, session, request.param)


def address(prospect: Prospect) -> str:
    return OFFICE if prospect.kind == ProspectKind.PROFESSOR else JOBS


@pytest.mark.parametrize("mark", [*MARKS, "( Number  removed )", "(NAME\nremoved)"])
def test_text_with_a_mark_is_refused(
    onboarded: TestClient, session: Session, prospect: Prospect, mark: str
) -> None:
    refused = (409, TEXT.format(" ".join(mark.split())))
    draft = draft_with(onboarded, prospect, BODY.format(mark), value=address(prospect))
    assert approve(onboarded, draft) == refused
    changes = {"body": BODY.format(""), "subject": f"Hello {mark}"}
    assert edit_draft(onboarded, draft["url"], **changes).status_code == 200
    assert approve(onboarded, draft) == refused
    assert edit_draft(onboarded, draft["url"], subject="Hello").status_code == 200
    assert approve(onboarded, draft)[0] == 200
    # Approved by an older version of ProspectAI.
    session.expire_all()
    session.get_one(Draft, draft["id"]).body = BODY.format(mark)
    session.commit()
    for way in ("export", "export.eml"):
        answer = onboarded.post(f"{draft['url']}/{way}")
        assert (answer.status_code, answer.json()["detail"]) == refused


@pytest.mark.parametrize("mark", MARKS)
def test_result_with_a_mark_is_refused(
    onboarded: TestClient, session: Session, prospect: Prospect, mark: str
) -> None:
    run = start_run(onboarded, prospect, address(prospect))
    for change in ({"subject": f"Hello {mark}"}, {"body": BODY.format(mark)}):
        answer = result(run["task_id"], **{"body": BODY.format(""), **change})
        refused = paste(onboarded, run, answer)
        assert refused.status_code == 422
        assert RESULT.format(mark) in refused.json()["detail"]
    assert paste(onboarded, run, result(run["task_id"], body=BODY.format(""))).status_code == 200


def test_every_task_says_what_the_marks_are(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    run = start_run(onboarded, at_acme(onboarded, session, ProspectKind.JOB), JOBS)
    prompt = onboarded.get(f"/api/research/runs/{run['id']}/prompt").json()["prompt"]
    general, _, special = prompt.partition("When the task has an `approach`")
    for mark in MARKS:
        assert mark in general and mark not in special.partition("## Result format")[0]
    assert "Never repeat these marks" in general
