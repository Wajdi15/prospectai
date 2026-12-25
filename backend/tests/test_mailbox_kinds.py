"""Whose mailbox an address is: that of a known person, of an office, or of nobody knows whom."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.enums import ChannelType
from prospectai.db.models import ContactChannel
from prospectai.services.identity import Mailbox, mailbox_of
from tests.direct_data import add_channel, make_professor, make_startup, share_channel
from tests.test_listed_people import (
    JOBS,
    NOT_AN_OFFICE,
    PERSONAL,
    SHARED,
    allow_client_work,
    company_item,
    cto,
    email_file,
    first_line,
    import_one,
    newest,
    suggested,
    values,
)
from tests.test_outreach import by_value, eligibility
from tests.test_professor_identity import KIM, ROBIN, ROBOTICS, other_professor
from tests.test_professor_import import import_professors
from tests.test_startup_import import NO_WAY, TEAM, email, import_startups, person, rows, startup

pytestmark = pytest.mark.one_app

HOST = "acme.example.com"
KNOWN, OFFICE, PERSON, UNCLEAR = (
    Mailbox.KNOWN_PERSON, Mailbox.OFFICE, Mailbox.PERSON, Mailbox.UNCLEAR
)  # fmt: skip


# --- the table ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "locals_"),
    [
        (KNOWN, "sam sam.sample s.sample ssample ssample2 samsample sample sam.s sam-s s.sam "
                "sams sample.sam sample.s sam+jobs dr.sample drsample mr.sample "
                "mathias devin.berg phil phil.berg d.berg joerg.mueller muller"),
        # Two words, one of which says what the mailbox is about.
        (OFFICE, "tech.jobs early.careers berlin.jobs people.culture phd.applications "
                 "machine.learning computer.vision embedded.systems customer.success "
                 "human.resources computer.science sam.press robin.jobs jobs.berlin"),
        # Departments and teams, also in short, although a first name begins like them.
        (OFFICE, "math maths phys physics chem bio geo art dev eng tech med learning vision "
                 "machine culture philosophy theology genetics leads benefits marketing sales"),
        (OFFICE, "mathe mathematik physik chemie biologie geschichte philosophie theologie "
                 "informatik maschinenbau vertrieb personalabteilung einkauf buchhaltung "
                 "studierende kunst lehre bibliothek"),
        (OFFICE, "mathematiques physique chimie histoire philosophie droit achats ventes "
                 "comptabilite recherche ressources.humaines etudiants stages"),
        (OFFICE, "jobs hiring team office info hello sam-office sample-lab office.sample"),
        # Written like a first and a last name, and nobody of that name is known.
        (PERSON, "robin.other r.other kim.example k.example robin.sample mathias.other"),
        # The beginning of a first name is not enough.
        (UNCLEAR, "mat mathi devi samuel robin x7 dbis acme"),
    ],
)  # fmt: skip
def test_kinds_of_mailboxes(kind: Mailbox, locals_: str) -> None:
    names = [
        "Prof. Dr. Sam Sample", "Mathias Berg", "Devin Berg", "Philipp Example-Berg", "Phil Berg",
        "J\u00f6rg M\u00fcller",
    ]  # fmt: skip
    found = {local: mailbox_of(f"{local}@{HOST}", names) for local in locals_.split()}
    assert {local: k for local, k in found.items() if k != kind} == {}


@pytest.mark.parametrize(
    ("local", "name"),
    [
        ("math", "Mathias Sample"), ("dev", "Devin Sample"), ("phil", "Philipp Sample"),
        ("chris", "Christina Sample"), ("art", "Arthur Sample"), ("med", "Medina Sample"),
        ("sam.berg", "Sam Sample"), ("robin.sample", "Sam Sample"),
        ("engineering", "Sam Sample - Engineering"), ("recruiting", "Recruiting Team"),
    ],
)  # fmt: skip
def test_not_the_mailbox_of_somebody_known(local: str, name: str) -> None:
    assert mailbox_of(f"{local}@{HOST}", [name]) != KNOWN


@pytest.mark.parametrize(
    ("local", "name"),
    [("dev", "Dev Patel"), ("phil", "Phil Sample"), ("art", "Art Sample"), ("dean", "Dean Berg"),
     ("vision", "Robin Vision"), ("lab.sample", "Lab Sample"), ("berlin", "Kim Berlin")],
)  # fmt: skip
def test_name_that_is_also_a_subject(local: str, name: str) -> None:
    """Somebody who is known counts before the words."""
    assert mailbox_of(f"{local}@{HOST}", [name]) == KNOWN


# --- the import -----------------------------------------------------------------------------


@pytest.mark.parametrize("type_", [PERSONAL, SHARED])
@pytest.mark.parametrize("local", ["kim.other", "k.other", "machine.learning", "math", "samuel"])
def test_address_that_is_not_that_of_a_known_person_is_kept(
    onboarded: TestClient, session: Session, local: str, type_: str
) -> None:
    value = f"{local}@{HOST}"
    people = [person("Robin Sample", "CEO"), person("Mathias Sample", "CTO")]
    item = startup(contacts=people, channels=[email(value, TEAM, type=type_), email(JOBS)])
    (report,) = import_startups(onboarded, item)
    assert (report["outcome"], report["warnings"]) == ("imported", [])
    found = eligibility(onboarded, newest(session, "startup").id)
    is_last = local in ("kim.other", "k.other")
    assert values(found)[0] == JOBS and suggested(found) == JOBS
    entry = by_value(found)[value]
    is_unknown = is_last or (local == "samuel" and type_ == PERSONAL)
    assert entry["rank_label"] == ("Other" if is_unknown else "General address")


def test_unknown_address_alone_is_stored_and_never_suggested(
    onboarded: TestClient, session: Session
) -> None:
    item = startup(contacts=[person("Sam Sample", "CTO")], channels=[email(f"kim.other@{HOST}")])
    (report,) = import_startups(onboarded, item)
    assert (report["outcome"], report["warnings"]) == ("imported", [])
    prospect = newest(session, "startup")
    found = eligibility(onboarded, prospect.id)
    assert (found["status"], suggested(found), found["greets"]) == ("eligible", None, None)
    assert first_line(email_file(onboarded, prospect, f"kim.other@{HOST}")) == "Hello,"


def test_reason_of_a_refused_item_says_what_was_left_out(
    onboarded: TestClient, session: Session
) -> None:
    alone = [email(f"sam.sample@{HOST}")]
    item = startup(contacts=[person("Sam Sample", "CTO")], channels=alone)
    (report,) = import_startups(onboarded, item)
    assert (report["outcome"], report["reason"]) == ("rejected", f"{NO_WAY} {NOT_AN_OFFICE}")
    # Compared with a stored person as well. An item that never had an address says only that.
    import_startups(onboarded, startup(contacts=[person("Sam Sample", "CTO")]))
    (report,) = import_startups(onboarded, startup(contacts=[], channels=alone))
    assert (report["outcome"], report["reason"]) == ("rejected", f"{NO_WAY} {NOT_AN_OFFICE}")
    (report,) = import_startups(onboarded, startup(contacts=[], channels=[]))
    assert (report["outcome"], report["reason"]) == ("rejected", NO_WAY)


def test_unknown_address_among_those_of_a_group(onboarded: TestClient, session: Session) -> None:
    item = other_professor(channels=[email(KIM, ROBOTICS), email("math@uni.example.org", ROBOTICS)])
    (report,) = import_professors(onboarded, item)
    assert (report["outcome"], report["warnings"]) == ("imported", [])
    found = eligibility(onboarded, report["prospect_id"])
    assert values(found) == [ROBIN, "math@uni.example.org", KIM]
    prospect = newest(session, "professor")
    assert first_line(email_file(onboarded, prospect, KIM)) == "Hello,"


# --- order and greeting ---------------------------------------------------------------------


@pytest.mark.parametrize("type_", [PERSONAL, SHARED])
@pytest.mark.parametrize("local", ["kim.other", "sam.sample"])
def test_client_address_without_an_owner_is_the_last_choice(
    onboarded: TestClient, session: Session, local: str, type_: str
) -> None:
    allow_client_work(onboarded)
    import_one(onboarded, "client", company_item("client", cto("Sam Sample"), channels=[]))
    prospect = newest(session, "client")
    value = f"{local}@{HOST}"
    add_channel(session, prospect.organization, ChannelType(type_), value)
    found = eligibility(onboarded, prospect.id)
    entry = by_value(found)[value]
    assert (entry["status"], entry["rank_label"]) == ("eligible", "Other")
    assert (suggested(found), found["greets"]) == (None, None)
    assert first_line(email_file(onboarded, prospect, value)) == "Hello,"
    # A team keeps the greeting it had.
    add_channel(session, prospect.organization, ChannelType(type_), f"machine.learning@{HOST}")
    found = eligibility(onboarded, prospect.id)
    assert suggested(found) == f"machine.learning@{HOST}"
    message = email_file(onboarded, prospect, f"machine.learning@{HOST}")
    assert first_line(message) == "Dear Acme Example GmbH team,"


@pytest.mark.parametrize("kind", ["job", "research"])
def test_job_and_research_stay_as_they_were(
    onboarded: TestClient, session: Session, kind: str
) -> None:
    import_one(onboarded, kind, company_item(kind, cto("Sam Sample"), channels=[]))
    prospect = newest(session, kind)
    add_channel(session, prospect.organization, ChannelType(SHARED), f"kim.other@{HOST}")
    entry = by_value(eligibility(onboarded, prospect.id))[f"kim.other@{HOST}"]
    assert (entry["status"], entry["rank_label"]) == ("eligible", "Other")
    greeting = first_line(email_file(onboarded, prospect, f"kim.other@{HOST}"))
    assert greeting == ("Dear Hiring Manager," if kind == "job" else "Dear Acme Example GmbH team,")


@pytest.mark.parametrize("make", [make_startup, make_professor])
@pytest.mark.parametrize("type_", [PERSONAL, SHARED])
def test_team_that_the_website_scan_took_for_a_person(
    onboarded: TestClient, session: Session, make: object, type_: str
) -> None:
    """The scan stores every address without a common word as a personal one."""
    is_startup = make is make_startup
    prospect = make_startup(session) if is_startup else make_professor(session)
    place = prospect.organization if is_startup else prospect.organization.parent
    value = f"computer.vision@{place.domain}"
    if is_startup:
        add_channel(session, place, ChannelType(type_), value)
    else:
        share_channel(session, prospect, ChannelType(type_), value)
    entry = by_value(eligibility(onboarded, prospect.id)).get(value)
    if not is_startup and type_ == PERSONAL:
        assert entry is None  # a personal address is shared with nobody
        return
    assert entry["rank_label"] == ("General address" if is_startup else "Office address")
    greeted = "Dear Sam Sample," if is_startup else "Dear Professor Sam Sample,"
    assert first_line(email_file(onboarded, prospect, value)) == greeted
    assert rows(session, ContactChannel, ContactChannel.value == value)
