"""Whom an entry on an email address means: whoever it is stored with, and whoever it names."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.enums import ChannelType, ProspectKind
from prospectai.db.models import Contact, Prospect
from prospectai.services.identity import can_be_address_of, name_in_address
from tests.direct_data import add_channel, add_person, make_professor, make_startup
from tests.research_data import PERSONAL_DOMAIN
from tests.test_direct_limits import do_not_contact, statuses
from tests.test_listed_people import cto, first_line, newest
from tests.test_outreach import by_value, eligibility
from tests.test_startup_import import import_startups, rows, startup

pytestmark = pytest.mark.one_app

ACME = "acme.example.com"
SAM = f"sam.sample@{ACME}"
OWN = ChannelType.PUBLISHED_PROFESSIONAL_EMAIL
SHARED = ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL
SITE = "https://example.org/team"


# --- the name in an address -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("local", "expected"),
    [
        # Without "+tag" and without titles.
        ("sam+jobs", True),
        ("sam.sample+news", True),
        ("sam+team", True),
        ("robin+sam", False),
        ("info+sam", False),
        ("jobs+sam", False),
        ("dr.sample", True),
        ("mr.sample", True),
        ("prof.sample", True),
        ("prof-dr-sample", True),
        ("mrs.s.sample", True),
        ("drsample", True),
        ("mr.sam", True),
        ("dr.berg", False),
        ("dr.robin.sample", False),
        # The first name with an initial of the last name.
        ("sam.s", True),
        ("sam-s", True),
        ("sam_s2", True),
        ("s.sam", True),
        ("sams", True),
        ("samuel.s", True),
        ("sam.b", False),
        ("robin.s", False),
        ("sam.berg", False),
        ("sam.jobs", True),
        ("robin.jobs", False),
    ],
)
def test_tags_titles_and_initials(local: str, expected: bool) -> None:
    for name in ("Sam Sample", "Dr. Sam Sample", "Sample, Sam", "Sam Sample, CFA"):
        assert can_be_address_of(f"{local}@{ACME}", name) == expected, name


@pytest.mark.parametrize(
    ("name", "locals_"),
    [
        ("Dipl.-Kfm. Sam Sample", "sam sam.sample s.sample ssample sample.sam"),
        ("Our CTO Sam Sample", "sam sam.sample s.sample ssample sams"),
        ("Miss Sam Sample", "sam sam.sample s.sample"),
        ("Sam Sample Jr.", "sam sam.sample s.sample"),
        ("Sample Samuel", "sam.sample samuel.sample s.sample samuel sample"),
        ("Sample Sam Benjamin", "sam.sample sam sample"),
        ("Dr. Sample", "sam.sample robin.sample sample dr.sample"),
        ("Sam Sample-Berg", "sam.sample sam.berg sam.sample-berg s.sampleberg"),
        ("J\u00f6rg M\u00fcller", "joerg.m j.mueller jorg.muller mueller dr.mueller"),
        ("Sam van der Berg", "sam.vanderberg sam.van.der.berg s.berg vanderberg"),
        ("Jo Sample", "jo jo.s jo.sample jsample"),
        ("Phil Sample", "phil phil.sample phil.s"),
        ("Dev Patel", "dev dev.p dev.patel d.patel"),
        ("Dean Sample", "dean dean.sample"),
    ],
)
def test_address_of_every_spelling(name: str, locals_: str) -> None:
    assert [v for v in locals_.split() if not can_be_address_of(f"{v}@{ACME}", name)] == []


@pytest.mark.parametrize(
    ("name", "locals_"),
    [
        ("Phil Sample", "philosophy physics philippines-desk"),
        ("Mathias Sample", "math mathematics"),
        ("Devin Sample", "dev development"),
        ("Chris Sample", "chem chemistry"),
        ("Anna Maria Weber", "anna.maria.huber anna.huber maria.huber"),
        ("Sam Sample - Head of Data", "data head data.team machine.learning"),
        ("Robin van Sample", "van kim.van.example"),
        ("Bo Li", "library bo.example"),
    ],
)
def test_not_the_address_of(name: str, locals_: str) -> None:
    assert [v for v in locals_.split() if can_be_address_of(f"{v}@{ACME}", name)] == []


# --- the person behind a listed address -----------------------------------------------------


@pytest.mark.parametrize(
    ("local", "name"),
    [
        ("get.in.touch", None),
        ("work.with.us", None),
        ("join.us", None),
        ("say.hello", None),
        ("about.us", None),
        ("und.wir.auch", None),
        ("a.young", "a young"),
        ("sam.sample", "sam sample"),
        ("in.young", "in young"),
        ("sokha.touch", "sokha touch"),
    ],
)
def test_name_in_an_address(local: str, name: str | None) -> None:
    assert name_in_address(f"{local}@{ACME}") == name


def list_address(client: TestClient, value: str) -> None:
    body = {"kind": "email", "value": value, "reason": "They asked"}
    assert client.post("/api/outreach/suppression", json=body).status_code == 201


def add(session: Session, prospect: Prospect, name: str, *addresses: str) -> Contact:
    person = add_person(session, prospect.organization, name, None, SITE)
    for value in addresses:
        add_channel(session, person, OWN, value)
    session.commit()
    return person


def names_on_the_list(client: TestClient, prospect: Prospect) -> set[str]:
    return {p["name"] for p in eligibility(client, prospect.id)["people"] if p["do_not_contact"]}


def test_address_stored_with_the_wrong_person(onboarded: TestClient, session: Session) -> None:
    """Both count: whoever it was published with, and whoever it names."""
    prospect = make_startup(session)
    wrong = f"kim.example@{ACME}"
    add(session, prospect, "Robin Berg", wrong, f"mailbox1@{ACME}")
    add(session, prospect, "Dr. Kim Example", f"mailbox2@{ACME}")
    add(session, prospect, "K. Example", f"mailbox3@{ACME}")
    add(session, prospect, "Alex Berg", f"mailbox4@{ACME}")
    list_address(onboarded, wrong)
    found = statuses(onboarded, prospect)
    assert [found[f"mailbox{n}@{ACME}"] for n in (1, 2, 3, 4)] == [
        "ineligible", "ineligible", "ineligible", "eligible"
    ]  # fmt: skip
    assert found[SAM] == "eligible"


def test_address_of_the_right_person_counts_for_their_other_spellings(
    onboarded: TestClient, session: Session
) -> None:
    """The entry is about Sam, whose name a later page writes in another way."""
    prospect = make_startup(session)
    add(session, prospect, "Sample Samuel", f"mailbox1@{ACME}")
    add(session, prospect, "Robin Sample, CFA", f"mailbox2@{ACME}")
    add_channel(session, prospect.organization, SHARED, f"sam.s@{ACME}")
    list_address(onboarded, SAM)
    found = statuses(onboarded, prospect)
    assert {found[f"mailbox1@{ACME}"], found[f"sam.s@{ACME}"], found[SAM]} == {"ineligible"}
    assert found[f"mailbox2@{ACME}"] == "eligible"


@pytest.mark.parametrize("office", ["team", "office", "kim-office", "hiring"])
def test_entry_on_an_office_blocks_nobody_else(
    onboarded: TestClient, session: Session, office: str
) -> None:
    prospect = make_startup(session)
    own = f"mailbox1@{ACME}"
    add(session, prospect, "Kim Example", f"{office}@{ACME}", own)
    list_address(onboarded, f"{office}@{ACME}")
    found = statuses(onboarded, prospect)
    assert (found[f"{office}@{ACME}"], found[own], found[SAM]) == (
        "ineligible", "eligible", "eligible"
    )  # fmt: skip
    assert names_on_the_list(onboarded, prospect) == set()


@pytest.mark.parametrize("make", [make_startup, make_professor])
@pytest.mark.parametrize("owner", ["person", "organization"])
def test_place_of_an_address_that_is_not_stored(
    onboarded: TestClient, session: Session, make: object, owner: str
) -> None:
    """They write from another host than that of their website."""
    prospect = make_startup(session) if make is make_startup else make_professor(session)
    add(session, prospect, "Kim Example", f"mailbox1@{ACME}")
    value = "hello@mail.example.net"
    if owner == "person":
        add(session, prospect, "Robin Berg", value)
    else:
        add_channel(session, prospect.organization, SHARED, value)
    list_address(onboarded, "kim.example@mail.example.net")
    found = statuses(onboarded, prospect)
    assert found[f"mailbox1@{ACME}"] == "ineligible"


def test_public_mail_provider_is_no_place(onboarded: TestClient, session: Session) -> None:
    """Otherwise one listed private address would block that name everywhere."""
    prospect = make_startup(session)
    add(session, prospect, "Kim Example", f"mailbox1@{ACME}")
    add_channel(session, prospect.organization, SHARED, f"acme@{PERSONAL_DOMAIN}")
    list_address(onboarded, f"kim.example@{PERSONAL_DOMAIN}")
    assert statuses(onboarded, prospect)[f"mailbox1@{ACME}"] == "eligible"


@pytest.mark.parametrize(
    ("listed", "other", "is_blocked"),
    [
        ("ssample", "sam.sample", True),
        ("sam", "sam.sample", True),
        ("dr.sample", "sam.sample", True),
        ("sam.sample+jobs", "s.sample", True),
        ("s.sample", "robin.sample", False),
        ("machine.learning", "machine.vision", False),
        ("math", "mathias.example", False),
    ],
)
def test_two_addresses_without_a_person(
    onboarded: TestClient, session: Session, listed: str, other: str, is_blocked: bool
) -> None:
    prospect = make_startup(session, name="Bakery Example")
    host = "bakery.example.com"
    for channel in rows(session, Contact, Contact.full_name == "Sam Sample"):
        session.delete(channel)
    session.commit()
    add_channel(session, prospect.organization, SHARED, f"{other}@{host}")
    list_address(onboarded, f"{listed}@{host}")
    found = statuses(onboarded, prospect)
    assert found[f"{other}@{host}"] == ("ineligible" if is_blocked else "eligible")


# --- another first name with the same address -----------------------------------------------


def test_nickname_with_the_same_address(onboarded: TestClient, session: Session) -> None:
    michael = f"m.example@{ACME}"
    import_startups(onboarded, startup(contacts=[cto("Michael Example", michael)]))
    do_not_contact(onboarded, session, "Michael Example")
    mike = cto("Mike Example", michael, f"mike@{ACME}")
    (report,) = import_startups(onboarded, startup(contacts=[mike, cto("Robin Berg")]))
    assert report["outcome"] == "duplicate"
    session.expire_all()
    names = {person.full_name for person in rows(session, Contact)}
    assert names == {"Michael Example", "Robin Berg"}
    prospect = newest(session, ProspectKind.STARTUP.value)
    found = by_value(eligibility(onboarded, prospect.id))
    assert found[michael]["do_not_contact"] and found[f"mike@{ACME}"]["do_not_contact"]


def test_two_people_of_one_result_with_one_address_stay_two(
    onboarded: TestClient, session: Session
) -> None:
    """A result that names both says that they are two."""
    shared = f"example.family@{ACME}"
    item = startup(contacts=[cto("Kim Example", shared), cto("Robin Example", shared)])
    import_startups(onboarded, item)
    assert {p.full_name for p in rows(session, Contact)} == {"Kim Example", "Robin Example"}
    import_startups(onboarded, item)
    assert {p.full_name for p in rows(session, Contact)} == {"Kim Example", "Robin Example"}


@pytest.mark.parametrize("address", [f"team@{ACME}", f"sam@{ACME}"])
def test_another_person_with_a_common_office_or_another_last_name(
    onboarded: TestClient, session: Session, address: str
) -> None:
    import_startups(onboarded, startup(contacts=[cto("Sam Sample", address)]))
    other = "Robin Sample" if address.startswith("team") else "Mike Berg"
    import_startups(onboarded, startup(contacts=[cto(other, address)]))
    assert {p.full_name for p in rows(session, Contact)} == {"Sam Sample", other}


def test_message_to_an_office_greets_nobody_who_is_listed_by_address(
    onboarded: TestClient, session: Session
) -> None:
    from tests.test_listed_people import email_file

    prospect = make_startup(session)
    list_address(onboarded, f"sam+private@{ACME}")
    message = email_file(onboarded, prospect, f"jobs@{ACME}")
    assert first_line(message) == "Dear Robin Sample,"
