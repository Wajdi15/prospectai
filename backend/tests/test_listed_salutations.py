"""A later result has the last name of somebody on the do-not-contact list and only a salutation:
"M. Dupont" for Paul Dupont. From the import to the exported email file, in every kind."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.models import Prospect
from prospectai.paths import AppPaths
from tests.research_data import approve_draft
from tests.test_direct_email_task import shown
from tests.test_direct_limits import do_not_contact, start_run, statuses, suggested, write_to
from tests.test_listed_people import (
    JOBS,
    allow_client_work,
    company_item,
    cto,
    email_file,
    first_line,
    import_one,
    newest,
)
from tests.test_outreach import by_value, eligibility
from tests.test_professor_import import (
    GROUP,
    HOST,
    OFFICE,
    SAM,
    import_professors,
    other_professor,
    own,
    professor,
    robin,
    sam,
)

pytestmark = pytest.mark.one_app

KINDS = ["startup", "client", "job", "research"]
OF_AN_OFFICE = "recrutement@acme.example.com"
OF_A_PERSON = "contact.paris@acme.example.com"
LATER = [
    ("Paul Dupont", "M. Dupont"),
    ("Paul M\u00fcller", "Herrn M\u00fcller"),
    ("Anna M\u00fcller", "Fr. Dr. M\u00fcller"),
    ("Anna Garcia", "Sr.\u00aa Garcia"),
    ("Paul Jansen", "Qrs. Jansen"),
    ("Paul M\u00fcller", "Frau M\u00fcller, Personalabteilung"),
    ("Paul M\u00fcller", "Dr. M\u00fcller, Personalleiter"),
    ("Paul Dupont", "M. Dupont (Recrutement)"),
]


def is_refused(client: TestClient, prospect: Prospect, value: str) -> bool:
    created = write_to(client, prospect, value)
    return created.status_code == 409 and "do-not-contact list" in created.json()["detail"]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("address", [OF_AN_OFFICE, OF_A_PERSON])
@pytest.mark.parametrize(("listed", "later"), LATER)
def test_listed_person_with_only_a_salutation(
    onboarded: TestClient, session: Session, kind: str, address: str, listed: str, later: str
) -> None:
    allow_client_work(onboarded)
    import_one(onboarded, kind, company_item(kind, cto(listed, "ceo@acme.example.com")))
    do_not_contact(onboarded, session, listed)
    import_one(onboarded, kind, company_item(kind, cto(later, address), number=2))
    prospect = newest(session, kind)

    found = eligibility(onboarded, prospect.id)
    assert by_value(found)[address]["do_not_contact"]
    assert statuses(onboarded, prospect)[address] == "ineligible"
    assert suggested(found) != address and found["greets"] is None
    assert is_refused(onboarded, prospect, address)
    message = email_file(onboarded, prospect, JOBS)
    last = listed.split()[-1]
    assert message["To"] == JOBS and last not in message.get_content()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("address", [OF_AN_OFFICE, JOBS])
def test_entry_after_the_draft_was_approved(
    onboarded: TestClient, session: Session, kind: str, address: str
) -> None:
    allow_client_work(onboarded)
    people = [cto("M. Dupont", address), cto("Paul Dupont", "ceo@acme.example.com")]
    import_one(onboarded, kind, company_item(kind, *people, channels=[]))
    prospect = newest(session, kind)
    created = write_to(onboarded, prospect, address)
    assert created.status_code == 201, created.text
    url = f"/api/drafts/{created.json()['id']}"
    assert approve_draft(onboarded, url, confirm_warnings=True).status_code == 200
    assert onboarded.post(f"{url}/export.eml").status_code == 200
    do_not_contact(onboarded, session, "Paul Dupont")
    for path in ("export.eml", "export"):
        refused = onboarded.post(f"{url}/{path}")
        assert refused.status_code == 409, refused.text
        assert "do-not-contact list" in refused.json()["detail"]
    assert approve_draft(onboarded, url, confirm_warnings=True).status_code == 409


def test_professor_with_only_a_salutation(onboarded: TestClient, session: Session) -> None:
    import_professors(onboarded, professor(contacts=[sam()]))
    do_not_contact(onboarded, session, "Sam Sample")
    address = f"leitung@{HOST}"
    again: dict[str, Any] = sam(own(address, GROUP), full_name="Hr. Sample", source_url=GROUP)
    import_professors(onboarded, other_professor(contacts=[robin(), again]))
    prospect = newest(session, "professor")
    assert is_refused(onboarded, prospect, address)
    message = email_file(onboarded, prospect, OFFICE)
    assert first_line(message) == "Dear Professor Robin Sample,"


# --- the greeting, without any entry on the list ---------------------------------------------


@pytest.mark.parametrize("name", ["M. Dupont", "Herrn Dupont", "Fr. Dr. Dupont"])
@pytest.mark.parametrize(
    ("kind", "greeting"),
    [
        ("startup", "Dear Acme Example GmbH team,"),
        ("client", "Dear Acme Example GmbH team,"),
        ("job", "Dear Hiring Manager,"),
        ("research", "Dear Acme Example GmbH team,"),
    ],
)
def test_nobody_is_greeted_with_a_salutation_alone(
    onboarded: TestClient, session: Session, app_paths: AppPaths, kind: str, name: str,
    greeting: str,
) -> None:  # fmt: skip
    allow_client_work(onboarded)
    import_one(onboarded, kind, company_item(kind, cto(name, OF_AN_OFFICE)))
    prospect = newest(session, kind)
    assert eligibility(onboarded, prospect.id)["greets"] is None
    for address in (OF_AN_OFFICE, JOBS):
        assert first_line(email_file(onboarded, prospect, address)) == greeting
    task = shown(app_paths, start_run(onboarded, prospect, OF_AN_OFFICE))
    assert f"Dear {name}" not in task and f'"name": "{name}"' not in task


@pytest.mark.parametrize(
    "name",
    [
        "Dr. Dupont", "Mme Dupont", "S. Dupont", "Paul Dupont", "Th. Huber", "Jo. Example",
        "Ph. Lenoir", "Ed. Young", "Wm. Shaw",
    ],
)  # fmt: skip
@pytest.mark.parametrize("kind", KINDS)
def test_other_names_are_greeted_as_before(
    onboarded: TestClient, session: Session, kind: str, name: str
) -> None:
    allow_client_work(onboarded)
    import_one(onboarded, kind, company_item(kind, cto(name, OF_AN_OFFICE)))
    prospect = newest(session, kind)
    assert first_line(email_file(onboarded, prospect, OF_AN_OFFICE)) == f"Dear {name},"


@pytest.mark.parametrize(
    ("name", "role", "greeting"),
    [
        ("M. Huber", "Professor of Computer Science", "Dear Professor M. Huber,"),
        ("D. Huber", "Professor of Computer Science", "Dear Professor D. Huber,"),
        ("Th. Huber", "Professor of Computer Science", "Dear Professor Th. Huber,"),
        # "Hr." is never an initial, and here nobody says professor.
        ("Hr. Huber", "Professor of Computer Science", "Dear Data Systems Group team,"),
        ("Fr. Dr. Huber", "Professor of Computer Science", "Dear Data Systems Group team,"),
        ("M. Huber", "Head of the Data Systems Group", "Dear Data Systems Group team,"),
    ],
)
def test_initial_behind_the_title_of_a_professor(
    onboarded: TestClient, session: Session, app_paths: AppPaths, name: str, role: str,
    greeting: str,
) -> None:  # fmt: skip
    leader = sam(own(SAM), full_name=name, role_title=role, excerpt=f"{name}, {role}")
    (report,) = import_professors(onboarded, professor(contacts=[leader]))
    assert report["outcome"] == "imported", report
    prospect = newest(session, "professor")
    is_greeted = name.split()[0] in greeting
    assert eligibility(onboarded, prospect.id)["greets"] == (name if is_greeted else None)
    for address in (SAM, OFFICE):
        assert first_line(email_file(onboarded, prospect, address)) == greeting
    task = shown(app_paths, start_run(onboarded, prospect, SAM))
    assert greeting in task and (is_greeted or f'"name": "{name}"' not in task)


@pytest.mark.parametrize(("kind", "team"), [("research", "Acme Example GmbH team"), ("job", None)])
def test_initial_of_a_professor_where_no_title_is_added(
    onboarded: TestClient, session: Session, kind: str, team: str | None
) -> None:
    contact = {**cto("M. Huber", OF_AN_OFFICE), "role_title": "Professor of Computer Science"}
    import_one(onboarded, kind, company_item(kind, contact))
    prospect = newest(session, kind)
    assert eligibility(onboarded, prospect.id)["greets"] is None
    message = email_file(onboarded, prospect, OF_AN_OFFICE)
    assert first_line(message) == f"Dear {team or 'Hiring Manager'},"
