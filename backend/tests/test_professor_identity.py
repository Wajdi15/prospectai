"""Whose name, address and office it is, when professors of one university are easily mixed up."""

from __future__ import annotations

import json
from datetime import timedelta
from importlib import resources
from typing import Any

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from prospectai.db.base import local_day, utcnow
from prospectai.db.enums import ChannelType, ProspectKind
from prospectai.db.models import Contact, ContactChannel, Evidence, Organization, Prospect
from prospectai.paths import AppPaths
from prospectai.schemas.direct import read_signal
from prospectai.services.contact_store import record_channel
from prospectai.services.direct import own_evidence
from tests.direct_data import record_sent
from tests.research_data import approve_draft, new_run
from tests.test_direct_email_task import shown
from tests.test_direct_limits import (
    CAN_BE,
    LISTED,
    WAIT,
    do_not_contact,
    send,
    start_run,
    suggested,
    values,
    write_to,
)
from tests.test_outreach import by_value, eligibility, import_items
from tests.test_professor_import import (
    GROUP,
    HOST,
    NAMESAKE,
    OFFICE,
    POSITION_CONTACT,
    PROFILE,
    PROOF,
    ROBIN,
    ROBIN_PROFILE,
    ROBIN_WORK,
    ROBOTICS,
    SAM,
    SIGNAL,
    SITE,
    UNIVERSITY,
    YEAR,
    check,
    colleague,
    groups,
    import_professors,
    other_professor,
    own,
    professor,
    prospects,
    refusal,
    research_item,
    robin,
    sam,
    state,
)
from tests.test_startup_import import KNOWN, NO_WAY, email, import_into, page, person, proof, rows

pytestmark = pytest.mark.one_app

INSTITUTE = {"name": "Institute of Computer Science", "url": f"https://{HOST}/institute"}
SARA_PAGE = f"https://{HOST}/people/sara-sample"
SARA = f"sara.sample@{HOST}"
KIM = f"kim.example@{HOST}"
UNCLEAR_WORK = "It is unclear whose work this is."
TAKEN = "A published organizational email is already recorded for someone else"
NOT_AN_OFFICE = (
    "An email address was left out: it looks like the address of a person, not of an office."
)
LAST_YEAR = {**SIGNAL, "year": YEAR - 1}
WALKED = {**LAST_YEAR, "title": "Walking robots", "url": ROBIN_WORK}


def named(name: str, *channels: Any, **extra: Any) -> dict[str, Any]:
    """Sam with the name as another page writes it."""
    return sam(*channels, full_name=name, excerpt=name, **extra)


def sara(name: str = "Sara Sample", **changes: Any) -> dict[str, Any]:
    """Sara, who studies robots at the same institute, with a page and an address of their own."""
    person_ = robin(own(SARA, SARA_PAGE), full_name=name, excerpt=name, source_url=SARA_PAGE)
    values_ = {
        "url": SARA_PAGE,
        "group": INSTITUTE,
        "contacts": [person_],
        "evidence": [proof(ROBIN_WORK, "Robots learn to walk."), proof(SARA_PAGE, "Robots.")],
    }
    return other_professor(**{**values_, **changes})


def kim(*channels: Any, **extra: Any) -> dict[str, Any]:
    values_ = {"source_url": GROUP, "channels": list(channels), **extra}
    return person("Kim Example", "Secretary", **values_)


def elsewhere(item: dict[str, Any], url: str, *contacts: Any, **changes: Any) -> dict[str, Any]:
    """The same item, found on another page."""
    evidence = [item["evidence"][0], proof(url, "Research topics")]
    return {**item, "url": url, "evidence": evidence, "contacts": list(contacts), **changes}


def names_in(session: Session, prospect: Prospect) -> list[str]:
    here = Contact.organization_id == prospect.organization_id
    return [contact.full_name for contact in rows(session, Contact, here)]


# --- one professor or two -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("first", "second"),
    [("Sam Sample", "S. Sample"), ("S. Sample", "Sara Sample"), ("Sam Sample", "Sam Sample")],
)
def test_unclear_name_in_one_institute_is_refused(
    onboarded: TestClient, session: Session, first: str, second: str
) -> None:
    """Each has a page and an address. Sara's newer work must never be called Sam's."""
    import_professors(
        onboarded, professor(group=INSTITUTE, signal=LAST_YEAR, contacts=[named(first, own(SAM))])
    )
    before = state(session)
    (report,) = import_professors(onboarded, sara(second))
    assert (report["outcome"], report["reason"]) == ("rejected", NAMESAKE)
    assert state(session) == before


def test_address_of_a_second_entry_counts(onboarded: TestClient, session: Session) -> None:
    """Claude names Sam twice, and only the second entry has the address that proves who it is."""
    import_professors(onboarded, professor())
    url = f"https://{HOST}/staff/42"
    entries = (
        named("Sam Sample", source_url=url),
        named("Prof. Sam Sample", own(SAM, url), source_url=url),
    )
    (report,) = import_professors(onboarded, elsewhere(professor(), url, *entries, group=None))
    assert (report["outcome"], report["reason"]) == ("duplicate", KNOWN)
    assert [c.full_name for c in rows(session, Contact)] == ["Sam Sample"]


def test_colleague_with_the_same_initial_is_not_the_main_contact(
    onboarded: TestClient, session: Session
) -> None:
    """Both are written "S. Sample", and a group has only one row for a name."""
    import_professors(onboarded, professor(signal=LAST_YEAR, contacts=[named("S. Sample")]))
    team = f"{GROUP}/team"
    other = person("S. Sample", "Secretary", source_url=team, channels=[own(SARA, team)])
    (report,) = import_professors(
        onboarded,
        colleague(
            contacts=[robin(own(ROBIN, ROBIN_PROFILE)), other],
            channels=[email(OFFICE, GROUP), own(SARA, team)],
        ),
    )
    assert report["warnings"] == [
        "S. Sample was left out: another person with this name is already stored."
    ]
    (prospect,) = prospects(session)
    assert values(eligibility(onboarded, prospect.id)) == [ROBIN, OFFICE]
    # So Sara's own work cannot become that of the main contact through the address.
    (report,) = import_professors(onboarded, sara("S. Sample", group=None))
    assert (report["outcome"], report["reason"]) == ("rejected", NAMESAKE)
    assert read_signal(prospects(session)[0].opportunity).title == "Learned query plans"


def test_colleague_with_an_initial_is_found_again(onboarded: TestClient, session: Session) -> None:
    """The same result again brings nothing that could be somebody else's. Another address of a
    "K. Example" on the page of the team does."""
    team = f"{GROUP}/team"
    entry = person("K. Example", "Secretary", source_url=team)
    login = email(f"x11@{HOST}", team)
    other = email(f"x12@{HOST}", team)
    left_out = "K. Example was left out: another person with this name is already stored."
    for channels, warnings in (
        ([login], []),
        ([], []),
        ([login], []),
        ([other], [left_out]),
        ([own(KIM, team)], [left_out]),
    ):
        kim_ = {**entry, "channels": channels}
        (report,) = import_professors(onboarded, professor(contacts=[sam(own(SAM)), kim_]))
        assert report["warnings"] == warnings
    assert [c.full_name for c in rows(session, Contact)] == ["Sam Sample", "K. Example"]
    (prospect,) = prospects(session)
    found = by_value(eligibility(onboarded, prospect.id))
    assert {value: c["contact_name"] for value, c in found.items()} == {
        SAM: "Sam Sample",
        f"x11@{HOST}": "K. Example",
        OFFICE: None,
    }


def test_another_middle_initial_is_a_colleague(onboarded: TestClient, session: Session) -> None:
    first, second = import_professors(
        onboarded,
        professor(group=INSTITUTE, signal=LAST_YEAR, contacts=[named("Sam A. Sample", own(SAM))]),
        sara("Sam B. Sample"),
    )
    assert (second["outcome"], second["prospect_id"]) == ("duplicate", first["prospect_id"])
    (prospect,) = prospects(session)
    assert prospect.contact.full_name == "Sam A. Sample"
    assert prospect.opportunity.title == "Query planning for shared databases"
    assert read_signal(prospect.opportunity).title == "Learned query plans"
    assert names_in(session, prospect) == ["Sam A. Sample", "Sam B. Sample"]
    texts = session.scalars(sa.select(Evidence).where(own_evidence(prospect)))
    assert ROBIN_WORK not in {e.source_url for e in texts}
    found = by_value(eligibility(onboarded, prospect.id))
    assert [found[v]["contact_name"] for v in (SAM, SARA)] == ["Sam A. Sample", "Sam B. Sample"]


@pytest.mark.parametrize("name", ["S. Sample", "Sam A. Sample", "Sam Sample"])
@pytest.mark.parametrize("group", [None, {"name": "Robotics Group", "url": ROBOTICS}])
def test_unclear_name_elsewhere_at_the_university_is_refused(
    onboarded: TestClient, session: Session, name: str, group: dict[str, str] | None
) -> None:
    """Also when the page of the second one was read as evidence for the first one."""
    seen = professor(evidence=[*PROOF, proof(SARA_PAGE)], signal=LAST_YEAR)
    import_professors(onboarded, seen)
    before = state(session)
    (report,) = import_professors(onboarded, sara(name, group=group))
    assert (report["outcome"], report["reason"]) == ("rejected", NAMESAKE)
    assert state(session) == before


def test_group_that_was_not_known_before(onboarded: TestClient, session: Session) -> None:
    """Stored without a group and found with one. Only the address shows who it is."""
    moved = f"https://{HOST}/staff/7"
    import_professors(onboarded, professor(group=None))
    unclear = elsewhere(professor(), moved, sam(source_url=moved))
    (report,) = import_professors(onboarded, unclear)
    assert report["reason"] == NAMESAKE
    proven = elsewhere(professor(), moved, sam(own(SAM, moved), source_url=moved))
    (report,) = import_professors(onboarded, proven)
    assert (report["outcome"], report["reason"]) == ("duplicate", KNOWN)
    assert [g.name for g in groups(session)] == ["Sam Sample"]


def test_one_address_with_two_first_names(onboarded: TestClient, session: Session) -> None:
    import_professors(onboarded, professor())
    before = state(session)
    page_ = f"https://{HOST}/people/alex"
    alex = named("Alex Sample", own(SAM, page_), source_url=page_)
    (report,) = import_professors(onboarded, elsewhere(other_professor(), page_, alex))
    assert (report["outcome"], report["reason"]) == ("rejected", NAMESAKE)
    assert state(session) == before


def test_proof_that_points_at_two_people(onboarded: TestClient, session: Session) -> None:
    """The page is Sara's and the address is Sam's, so "S. Sample" is neither."""
    import_professors(onboarded, professor(), sara(group=None))
    before = state(session)
    short = named("S. Sample", own(SAM, SARA_PAGE), source_url=SARA_PAGE)
    (report,) = import_professors(onboarded, sara(contacts=[short]))
    assert (report["outcome"], report["reason"]) == ("rejected", NAMESAKE)
    assert state(session) == before


def test_office_address_proves_nothing(onboarded: TestClient, session: Session) -> None:
    import_professors(onboarded, professor(group=INSTITUTE, contacts=[sam(own(OFFICE))]))
    short = named("S. Sample", own(OFFICE, SARA_PAGE), source_url=SARA_PAGE)
    (report,) = import_professors(onboarded, sara(contacts=[short]))
    assert (report["outcome"], report["reason"]) == ("rejected", NAMESAKE)


@pytest.mark.parametrize(
    "name",
    [
        "Robin Sample, Ph.D.",
        "Jun.-Prof. Dr. Robin Sample",
        "Priv.-Doz. Dr. Robin Sample",
        "Apl. Prof. Dr. Robin Sample",
        "Associate Prof. Robin Sample",
        "Prof. ir. Robin Sample",
        "Prof. em. Robin Sample",
        "Prof. Dr. Dres. h. c. Robin Sample",
        "Prof. Robin Sample, M.Sc.",
        "J. Robin Sample",
        "R. Sample",
    ],
)
@pytest.mark.parametrize("group", [None, {"name": "Robotics Group", "url": ROBOTICS}])
def test_other_spellings_with_the_same_address(
    onboarded: TestClient, session: Session, name: str, group: dict[str, str] | None
) -> None:
    (first,) = import_professors(onboarded, other_professor(group=group, signal=WALKED))
    moved = f"https://{HOST}/en/7"
    again = robin(own(ROBIN, moved), full_name=name, excerpt=name, source_url=moved)
    item = elsewhere(other_professor(group=None), moved, again)
    (second,) = import_professors(onboarded, item)
    assert (second["outcome"], second["prospect_id"]) == ("duplicate", first["prospect_id"])
    assert second["warnings"] == []
    (prospect,) = prospects(session)
    assert names_in(session, prospect) == ["Robin Sample"]
    assert read_signal(prospect.opportunity).known_year == YEAR


@pytest.mark.parametrize("group", [None, {"name": "Data Systems Group", "url": GROUP}])
def test_umlauts_are_one_person(
    onboarded: TestClient, session: Session, group: dict[str, str] | None
) -> None:
    address, moved = f"joerg.mueller@{HOST}", f"https://{HOST}/en/mueller"
    first = professor(contacts=[named("J\u00f6rg M\u00fcller", own(address))], group=group)
    second = professor(
        contacts=[named("Joerg Mueller", own(address, moved), source_url=moved)],
        group=group,
        url=moved,
        evidence=[PROOF[0], proof(moved)],
    )
    import_professors(onboarded, first)
    (report,) = import_professors(onboarded, second)
    assert (report["outcome"], report["warnings"]) == ("duplicate", [])
    (prospect,) = prospects(session)
    assert names_in(session, prospect) == ["J\u00f6rg M\u00fcller"]
    assert values(eligibility(onboarded, prospect.id)) == [address, OFFICE]


def test_colleague_with_a_known_name_is_left_out(onboarded: TestClient, session: Session) -> None:
    """Two people of one name cannot be told apart in one group, so the second is not mixed in."""
    import_professors(onboarded, professor())
    other_sam = sam(own(SARA, SARA_PAGE), source_url=SARA_PAGE)
    (report,) = import_professors(
        onboarded, colleague(contacts=[robin(own(ROBIN, ROBIN_PROFILE)), other_sam])
    )
    assert report["outcome"] == "duplicate"
    assert report["warnings"] == [
        "Sam Sample was left out: another person with this name is already stored."
    ]
    (prospect,) = prospects(session)
    assert values(eligibility(onboarded, prospect.id)) == [SAM, ROBIN, OFFICE]


BOX = f"informatik@{HOST}"
BOX_TYPES = ["published_organizational_email", "published_professional_email"]


@pytest.mark.parametrize("type_", BOX_TYPES)
@pytest.mark.parametrize("reverse", [False, True])
def test_mailbox_of_the_institute_proves_nothing(
    onboarded: TestClient, session: Session, type_: str, reverse: bool
) -> None:
    """Both pages show it. "S. Sample" is Sara, with an address of their own next to it."""
    sams = named("S. Sample" if reverse else "Sam Sample", own(SAM), own(BOX, type=type_))
    saras = robin(own(SARA, SARA_PAGE), own(BOX, SARA_PAGE, type=type_), source_url=SARA_PAGE)
    saras |= dict.fromkeys(("full_name", "excerpt"), "Sara Sample" if reverse else "S. Sample")
    import_professors(onboarded, professor(group=INSTITUTE, signal=LAST_YEAR, contacts=[sams]))
    before = state(session)
    (report,) = import_professors(onboarded, sara(contacts=[saras]))
    assert (report["outcome"], report["reason"]) == ("rejected", NAMESAKE)
    assert state(session) == before


@pytest.mark.parametrize("group", [INSTITUTE, {"name": "Robotics Group", "url": ROBOTICS}])
def test_two_people_with_one_surname_and_one_mailbox(
    onboarded: TestClient, session: Session, group: dict[str, str]
) -> None:
    joerg = named("J\u00f6rg M\u00fcller", own(f"j@{HOST}"), email(BOX, PROFILE))
    anna = robin(own(f"a@{HOST}", SARA_PAGE), email(BOX, SARA_PAGE), source_url=SARA_PAGE)
    anna |= {"full_name": "Anna M\u00fcller", "excerpt": "Anna M\u00fcller"}
    first, second = import_professors(
        onboarded,
        professor(group=INSTITUTE, contacts=[joerg]),
        sara(group=group, contacts=[anna]),
    )
    assert first["outcome"] == "imported"
    assert second["outcome"] == ("duplicate" if group == INSTITUTE else "imported")
    assert [TAKEN in warning for warning in second["warnings"]] == [True]
    names = [contact.full_name for contact in rows(session, Contact)]
    assert names == ["J\u00f6rg M\u00fcller", "Anna M\u00fcller"]


@pytest.mark.parametrize(
    ("name", "address", "outcome"),
    [
        ("S. Sample", SARA, "rejected"),
        ("Sam A. Sample", SARA, "rejected"),
        ("S. Sample", SAM, "duplicate"),
        ("Sam Sample", SARA, "duplicate"),
    ],
)
def test_staff_list_as_the_page(
    onboarded: TestClient, session: Session, name: str, address: str, outcome: str
) -> None:
    """The page of both results is the list on which everybody stands."""
    staff = f"https://{HOST}/people"
    entry = sam(own(SAM, staff), source_url=staff)
    joerg = named("J\u00f6rg M\u00fcller", own(f"j@{HOST}", staff), source_url=staff)
    import_professors(
        onboarded,
        elsewhere(professor(signal=LAST_YEAR), staff, entry),
        elsewhere(other_professor(), staff, joerg),
    )
    before = state(session)
    other = named(name, own(address, staff), source_url=staff)
    (report,) = import_professors(onboarded, elsewhere(sara(), staff, other, signal=WALKED))
    assert report["outcome"] == outcome
    assert report["reason"] == (NAMESAKE if outcome == "rejected" else KNOWN)
    if outcome == "rejected":
        assert state(session) == before


LOGIN = f"x12@{HOST}"


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    "channels",
    [[], [email(LOGIN)], [own(BOX)], [email(LOGIN), own(BOX)]],
    ids=["no address", "typed as an office's", "of the unit", "both"],
)
@pytest.mark.parametrize(
    "name",
    ["S. Sample", "Sam A. Sample", "Sam Sample"],
)
def test_staff_list_without_an_address_of_their_own(
    onboarded: TestClient,
    session: Session,
    name: str,
    channels: list[dict[str, Any]],
    reverse: bool,
) -> None:
    """An initial on a staff list can be anybody's, so the page alone does not prove it.

    Nor does it when only the middle name is missing, but each has another address there.
    """
    is_apart = email(LOGIN) in channels
    is_known = name == "Sam Sample" or (name == "Sam A. Sample" and not is_apart)
    outcome = "duplicate" if is_known else "rejected"
    staff = f"https://{HOST}/people"

    def on_the_list(name: str, *channels: dict[str, Any]) -> dict[str, Any]:
        given = [{**channel, "source_url": staff} for channel in channels]
        return named(name, *given, source_url=staff)

    entries = [on_the_list("Sam Sample", own(SAM), own(BOX)), on_the_list(name, *channels)]
    first, second = reversed(entries) if reverse else entries
    import_professors(onboarded, elsewhere(professor(signal=LAST_YEAR), staff, first))
    before = state(session)
    (report,) = import_professors(onboarded, elsewhere(sara(), staff, second, signal=WALKED))
    assert report["outcome"] == outcome
    assert report["reason"] == (NAMESAKE if outcome == "rejected" else KNOWN)
    if outcome == "rejected":
        assert state(session) == before


CLOSE_NAMES = [
    ("Maria Garcia Lopez", "Maria Garcia"),
    ("Robin Example-Sample", "Robin Sample"),
    ("J\u00f6rg Muller", "Joerg Mueller"),
]
WITH_ENDINGS = [
    ("Robert Smith Jr.", "Robert Smith"),
    ("Sam Sample FRS", "Sam Sample"),
    ("Sam Sample, FRS", "Sam Sample"),
]


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    ("names", "proof_"),
    [
        *((names, proof_) for names in CLOSE_NAMES for proof_ in ("both", "address", "page")),
        (("Robin Sample", "Robin Example"), "address"),
    ],
)
def test_close_name_with_proof_is_refused(
    onboarded: TestClient, session: Session, names: tuple[str, str], proof_: str, reverse: bool
) -> None:
    """A shorter name, or a name after marriage. The list must not be left through the office."""
    first, second = reversed(names) if reverse else names
    address, moved = f"m.g@{HOST}", f"https://{HOST}/en/7"
    import_professors(onboarded, professor(contacts=[named(first, own(address))]))
    do_not_contact(onboarded, session, first)
    before = state(session)
    url = moved if proof_ == "address" else PROFILE
    other = f"other@{HOST}" if proof_ == "page" else address
    entry = named(second, own(other, url), source_url=url)
    (report,) = import_professors(onboarded, elsewhere(professor(), url, entry, group=None))
    assert (report["outcome"], report["reason"]) == ("rejected", NAMESAKE)
    assert state(session) == before
    (prospect,) = prospects(session)
    refused = write_to(onboarded, prospect, OFFICE)
    assert refused.status_code == 409 and LISTED in refused.json()["detail"]


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("names", WITH_ENDINGS)
def test_ending_is_no_part_of_the_name(
    onboarded: TestClient, session: Session, names: tuple[str, str], reverse: bool
) -> None:
    first, second = reversed(names) if reverse else names
    address, moved = f"m.g@{HOST}", f"https://{HOST}/en/7"
    import_professors(onboarded, professor(contacts=[named(first, own(address))]))
    do_not_contact(onboarded, session, first)
    entry = named(second, own(address, moved), source_url=moved)
    (report,) = import_professors(onboarded, elsewhere(professor(), moved, entry, group=None))
    assert (report["outcome"], report["warnings"]) == ("duplicate", [])
    (prospect,) = prospects(session)
    assert names_in(session, prospect) == [first]
    assert write_to(onboarded, prospect, OFFICE).status_code == 409


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("names", CLOSE_NAMES)
def test_close_name_without_proof_is_another_person_but_listed(
    onboarded: TestClient, session: Session, names: tuple[str, str], reverse: bool
) -> None:
    first, second = reversed(names) if reverse else names
    entry = robin(own(ROBIN, SARA_PAGE), source_url=SARA_PAGE)
    entry |= {"full_name": second, "excerpt": second}
    robotics = {"name": "Robotics Group", "url": ROBOTICS}
    reports = import_professors(
        onboarded,
        professor(contacts=[named(first, own(f"m.g@{HOST}"))]),
        sara(group=robotics, contacts=[entry]),
    )
    assert [report["outcome"] for report in reports] == ["imported", "imported"]
    do_not_contact(onboarded, session, first)
    addresses, reasons = (f"m.g@{HOST}", ROBIN), (LISTED, CAN_BE.format(first))
    for prospect, address, reason in zip(prospects(session), addresses, reasons, strict=True):
        for value in (address, OFFICE):
            refused = write_to(onboarded, prospect, value)
            assert refused.status_code == 409 and reason in refused.json()["detail"]


def test_colleague_with_a_close_name_and_the_same_address(
    onboarded: TestClient, session: Session
) -> None:
    address = f"m.g@{HOST}"
    people = [sam(own(SAM)), kim(own(address, GROUP), full_name="Maria Garcia Lopez")]
    people[1]["excerpt"] = "Maria Garcia Lopez"
    import_professors(onboarded, professor(contacts=people))
    people[1] |= {"full_name": "Maria Garcia", "excerpt": "Maria Garcia"}
    (report,) = import_professors(onboarded, professor(contacts=people))
    assert report["warnings"] == [
        "Maria Garcia was left out: another person with this name is already stored."
    ]
    assert names_in(session, prospects(session)[0]) == ["Sam Sample", "Maria Garcia Lopez"]


@pytest.mark.parametrize("addresses", [(SAM, None), (None, SAM), (SAM, SAM), (SAM, SARA)])
@pytest.mark.parametrize("title", ["Prof. Dr. Sam Sample", "Sam Sample FRS"])
def test_professor_named_twice_is_one_person(
    onboarded: TestClient, session: Session, addresses: tuple[str | None, ...], title: str
) -> None:
    """The first entry is from a staff list, and only the second is from the page of the item."""
    first, second = ([own(value)] if value else [] for value in addresses)
    item = professor(
        contacts=[named(title, *first, source_url=GROUP), sam(*second)],
    )
    (report,) = import_professors(onboarded, item)
    assert (report["outcome"], report["warnings"]) == ("imported", [])
    (prospect,) = prospects(session)
    (contact,) = rows(session, Contact)
    assert prospect.contact is contact and contact.full_name == "Sam Sample"
    found = eligibility(onboarded, prospect.id)
    assert found["greets"] == "Sam Sample"
    given = {value for value in addresses if value}
    assert {c["value"]: c["contact_name"] for c in found["channels"]} == {
        **dict.fromkeys(given, "Sam Sample"),
        OFFICE: None,
    }
    draft = write_to(onboarded, prospect, SAM).json()
    assert draft["body"].startswith("Dear Professor Sam Sample,")
    assert "You work with Python" in draft["body"]


# --- the do-not-contact list ----------------------------------------------------------------


@pytest.mark.parametrize("professor_first", [True, False])
@pytest.mark.parametrize("list_first", [True, False])
def test_listed_person_behind_an_address_without_a_name(
    onboarded: TestClient, session: Session, professor_first: bool, list_first: bool
) -> None:
    """Research Hunter found Sam's address on a posting, without saying whose it is."""

    def posting() -> int:
        run = new_run(onboarded, "research_hunter")
        (report,) = import_into(onboarded, run, research_item(channels=[own(SAM, SITE)]))
        return report["prospect_id"]

    older = None if professor_first else posting()
    import_professors(onboarded, professor())
    if list_first:
        do_not_contact(onboarded, session, "Sam Sample")
    found_id = posting() if older is None else older
    if not list_first:
        do_not_contact(onboarded, session, "Sam Sample")
    found = eligibility(onboarded, found_id)
    assert [(c["value"], c["reasons"]) for c in found["channels"]] == [(SAM, [LISTED])]
    refused = write_to(onboarded, session.get(Prospect, found_id), SAM)
    assert refused.status_code == 409 and LISTED in refused.json()["detail"]


def test_listed_after_the_draft(onboarded: TestClient, session: Session) -> None:
    import_professors(onboarded, professor())
    run = new_run(onboarded, "research_hunter")
    (report,) = import_into(onboarded, run, research_item(channels=[own(SAM, SITE)]))
    draft = write_to(onboarded, session.get(Prospect, report["prospect_id"]), SAM).json()
    do_not_contact(onboarded, session, "Sam Sample")
    approved = approve_draft(onboarded, draft["id"], confirm_warnings=True)
    assert approved.status_code == 409 and LISTED in approved.json()["detail"]


@pytest.mark.parametrize("listed_group", [0, 1])
def test_listed_secretary_of_two_groups(
    onboarded: TestClient, session: Session, listed_group: int
) -> None:
    """One person with one address in two groups. The other addresses stay open."""
    import_professors(
        onboarded,
        professor(contacts=[sam(own(SAM)), kim(own(KIM, GROUP))]),
        other_professor(contacts=[robin(own(ROBIN, ROBIN_PROFILE)), kim(own(KIM, ROBOTICS))]),
    )
    kims = rows(session, Contact, Contact.full_name == "Kim Example")
    assert len(kims) == 2
    body = {"kind": "contact", "value": str(kims[listed_group].id), "reason": "They asked"}
    assert onboarded.post("/api/outreach/suppression", json=body).status_code == 201
    for prospect, address in zip(prospects(session), (SAM, ROBIN), strict=True):
        found = by_value(eligibility(onboarded, prospect.id))
        assert {v: c["status"] for v, c in found.items()} == {
            address: "eligible",
            KIM: "ineligible",
            OFFICE: "eligible",
        }
        assert found[KIM]["reasons"] == [LISTED]


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("Kim Example", "Kim Example"),
        ("Kim Example", "K. Example"),
        ("J\u00f6rg M\u00fcller", "Joerg Mueller"),
    ],
)
@pytest.mark.parametrize("reverse", [False, True])
def test_the_list_counts_for_every_group(
    onboarded: TestClient, session: Session, first: str, second: str, reverse: bool
) -> None:
    """The same name with another address in another group, and at the university itself."""

    def contact(name: str, address: str) -> dict[str, Any]:
        details = {"source_url": GROUP, "excerpt": name, "channels": [own(address, GROUP)]}
        return person(name, "Coordinator", **details)

    one, two, three = (f"{word}@{HOST}" for word in ("first", "second", "third"))
    import_professors(
        onboarded,
        professor(contacts=[sam(own(SAM)), contact(first, one)]),
        other_professor(contacts=[robin(own(ROBIN, ROBIN_PROFILE)), contact(second, two)]),
    )
    run = new_run(onboarded, "research_hunter")
    (job,) = import_into(onboarded, run, research_item(contacts=[contact(first, three)]))
    people = rows(session, Contact, Contact.role_title == "Coordinator")
    listed = people[1 if reverse else 0]
    body = {"kind": "contact", "value": str(listed.id), "reason": "They asked"}
    assert onboarded.post("/api/outreach/suppression", json=body).status_code == 201
    ids = [*(p.id for p in prospects(session)), job["prospect_id"]]
    for prospect_id, address in zip(ids, (one, two, three), strict=True):
        found = by_value(eligibility(onboarded, prospect_id))
        is_listed = address == (two if reverse else one)
        reason = LISTED if is_listed else CAN_BE.format(listed.full_name)
        assert found[address]["reasons"] == [reason]
        others = {c["status"] for v, c in found.items() if v != address}
        assert others <= {"eligible"}


@pytest.mark.parametrize("office_first", [True, False])
def test_office_of_a_listed_secretary(
    onboarded: TestClient, session: Session, office_first: bool
) -> None:
    """Whoever writes to the office writes to Kim, whichever group shows it."""
    items = [
        professor(),
        other_professor(
            contacts=[robin(own(ROBIN, ROBIN_PROFILE)), kim(own(OFFICE, ROBOTICS))], channels=[]
        ),
    ]
    import_professors(onboarded, *(items if office_first else reversed(items)))
    do_not_contact(onboarded, session, "Kim Example")
    for prospect in prospects(session):
        found = by_value(eligibility(onboarded, prospect.id))
        assert found.pop(OFFICE)["reasons"] == [LISTED]
        assert [c["status"] for c in found.values()] == ["eligible"]


# --- a group that must not be written to ----------------------------------------------------


def helper(name: str = "Robin Sample", address: str = ROBIN) -> dict[str, Any]:
    """Robin again, who leads the Robotics Group and also answers questions about Sam's group."""
    return person(
        name, "Contact for applications", source_url=GROUP, channels=[own(address, GROUP)]
    )


def two_groups(
    client: TestClient, session: Session, *, robotics_first: bool, contact: dict[str, Any]
) -> tuple[Prospect, Prospect]:
    """Sam's prospect and Robin's, whichever was stored first."""
    items = [professor(contacts=[sam(own(SAM)), contact]), other_professor()]
    import_professors(client, *(reversed(items) if robotics_first else items))
    found = {prospect.organization.name: prospect for prospect in prospects(session)}
    return found["Data Systems Group"], found["Robotics Group"]


def block_group(client: TestClient, prospect: Prospect) -> None:
    body = {"kind": "organization", "value": str(prospect.organization_id), "reason": "They asked"}
    assert client.post("/api/outreach/suppression", json=body).status_code == 201


def statuses(client: TestClient, prospect: Prospect) -> dict[str, str]:
    return {c["value"]: c["status"] for c in eligibility(client, prospect.id)["channels"]}


OPEN, CLOSED = "eligible", "ineligible"


@pytest.mark.parametrize("robotics_first", [True, False])
@pytest.mark.parametrize("contact", [helper(), helper(address=KIM), helper("R. Sample")])
def test_leader_of_a_blocked_group(
    onboarded: TestClient, session: Session, robotics_first: bool, contact: dict[str, Any]
) -> None:
    """Robin is the group that asked not to be written to, wherever the address is shown."""
    sams, robins = two_groups(onboarded, session, robotics_first=robotics_first, contact=contact)
    (address,) = (channel["value"] for channel in contact["channels"])
    run = new_run(onboarded, "research_hunter")
    (job,) = import_into(onboarded, run, research_item(channels=[own(ROBIN, SITE)]))
    block_group(onboarded, robins)
    found = eligibility(onboarded, sams.id)
    assert statuses(onboarded, sams) == {SAM: OPEN, address: CLOSED, OFFICE: OPEN}
    reason = LISTED if address == ROBIN else CAN_BE.format("Robin Sample")
    assert by_value(found)[address]["reasons"] == [reason]
    assert (suggested(found), found["greets"]) == (SAM, "Sam Sample")
    refused = write_to(onboarded, sams, address)
    assert refused.status_code == 409 and reason in refused.json()["detail"]
    assert statuses(onboarded, robins) == {ROBIN: CLOSED, OFFICE: CLOSED}
    advertised = session.get(Prospect, job["prospect_id"])
    assert statuses(onboarded, advertised) == {ROBIN: CLOSED}
    # The office of the department is also Sam's.
    assert write_to(onboarded, sams, OFFICE).status_code == 201


@pytest.mark.parametrize("robotics_first", [True, False])
def test_group_of_somebody_who_helps_a_blocked_group(
    onboarded: TestClient, session: Session, robotics_first: bool
) -> None:
    sams, robins = two_groups(onboarded, session, robotics_first=robotics_first, contact=helper())
    block_group(onboarded, sams)
    assert set(statuses(onboarded, sams).values()) == {CLOSED}
    assert statuses(onboarded, robins) == {ROBIN: OPEN, OFFICE: OPEN}
    assert write_to(onboarded, robins, ROBIN).status_code == 201


def test_main_contact_without_a_title_stands_for_the_group(
    onboarded: TestClient, session: Session
) -> None:
    sams, robins = two_groups(onboarded, session, robotics_first=True, contact=helper())
    robins.contact.role_title = None
    session.commit()
    block_group(onboarded, robins)
    assert statuses(onboarded, sams) == {SAM: OPEN, ROBIN: CLOSED, OFFICE: OPEN}


def test_blocked_leader_is_not_named_to_claude(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    text = "Builds databases together with Robin Sample. The prototypes are written in Python."
    import_professors(onboarded, professor(summary=text), other_professor())
    sams, robins = prospects(session)
    run = start_run(onboarded, sams, SAM)
    assert "together with Robin Sample" in shown(app_paths, run)
    assert onboarded.post(f"/api/research/runs/{run['id']}/cancel").status_code == 200
    block_group(onboarded, robins)
    written = shown(app_paths, start_run(onboarded, sams, SAM))
    assert "Builds databases" in written and "Robin" not in written


def waits(prospect: Prospect, days_ago: int = 0) -> str:
    day = utcnow() - timedelta(days=days_ago)
    name = f"{prospect.organization.name}, Example University"
    return f"You wrote to {name} on {local_day(day)}. {WAIT.format(days=90)}"


@pytest.mark.parametrize("robotics_first", [True, False])
@pytest.mark.parametrize("sent_to", [ROBIN, OFFICE])
def test_leader_of_a_group_that_was_written_to(
    onboarded: TestClient, session: Session, robotics_first: bool, sent_to: str
) -> None:
    sams, robins = two_groups(onboarded, session, robotics_first=robotics_first, contact=helper())
    send(onboarded, robins, sent_to)
    found = by_value(eligibility(onboarded, sams.id))
    assert statuses(onboarded, sams) == {SAM: OPEN, ROBIN: CLOSED, OFFICE: OPEN}
    assert found[ROBIN]["reasons"] == [waits(robins)]
    refused = write_to(onboarded, sams, ROBIN)
    assert refused.status_code == 409 and waits(robins) in refused.json()["detail"]
    assert write_to(onboarded, sams, OFFICE).status_code == 201


@pytest.mark.parametrize("robotics_first", [True, False])
def test_group_of_somebody_who_helps_a_group_that_was_written_to(
    onboarded: TestClient, session: Session, robotics_first: bool
) -> None:
    sams, robins = two_groups(onboarded, session, robotics_first=robotics_first, contact=helper())
    send(onboarded, sams, SAM)
    assert statuses(onboarded, robins) == {ROBIN: OPEN, OFFICE: OPEN}
    assert write_to(onboarded, robins, ROBIN).status_code == 201


@pytest.mark.parametrize(("days_ago", "status"), [(89, CLOSED), (91, OPEN)])
def test_waiting_for_a_leader_ends(
    onboarded: TestClient, session: Session, days_ago: int, status: str
) -> None:
    sams, robins = two_groups(onboarded, session, robotics_first=True, contact=helper())
    record_sent(session, robins, days_ago=days_ago)
    assert statuses(onboarded, sams)[ROBIN] == status
    # An answer to an advertised position never waits, as before.
    run = new_run(onboarded, "research_hunter")
    (job,) = import_into(onboarded, run, research_item(channels=[own(ROBIN, SITE)]))
    assert statuses(onboarded, session.get(Prospect, job["prospect_id"])) == {ROBIN: OPEN}


def test_lists_show_at_once_that_a_leader_was_written_to(
    onboarded: TestClient, session: Session
) -> None:
    """The stored status of the other groups changes too, without opening the prospect."""
    items = professor(contacts=[sam(), helper()], channels=[]), other_professor()
    import_professors(onboarded, *items)
    sams, robins = prospects(session)
    assert sams.eligibility_status == OPEN
    send(onboarded, robins, ROBIN)
    session.expire_all()
    assert (sams.eligibility_status, sams.eligibility_reasons) == (CLOSED, [waits(robins)])


@pytest.mark.parametrize("robotics_first", [True, False])
def test_address_that_was_written_to_for_another_group(
    onboarded: TestClient, session: Session, robotics_first: bool
) -> None:
    """The letter was about Sam's group, but it went to Robin."""
    sams, robins = two_groups(onboarded, session, robotics_first=robotics_first, contact=helper())
    draft = write_to(onboarded, robins, ROBIN).json()
    assert approve_draft(onboarded, draft["id"]).status_code == 200
    send(onboarded, sams, ROBIN)
    found = eligibility(onboarded, robins.id)
    assert statuses(onboarded, robins) == {ROBIN: CLOSED, OFFICE: OPEN}
    assert by_value(found)[ROBIN]["reasons"] == [waits(sams)]
    assert (suggested(found), found["greets"]) == (OFFICE, "Robin Sample")
    # The draft that was approved before does not leave either.
    refused = onboarded.post(f"/api/drafts/{draft['id']}/export")
    assert refused.status_code == 409 and waits(sams) in refused.json()["detail"]
    assert onboarded.post(f"/api/drafts/{draft['id']}/discard").status_code == 200
    refused = write_to(onboarded, robins, ROBIN)
    assert refused.status_code == 409 and waits(sams) in refused.json()["detail"]
    assert write_to(onboarded, robins, OFFICE).status_code == 201


def test_lists_show_at_once_that_an_address_was_written_to(
    onboarded: TestClient, session: Session
) -> None:
    import_professors(
        onboarded, professor(contacts=[sam(own(SAM)), helper()]), other_professor(channels=[])
    )
    sams, robins = prospects(session)
    assert robins.eligibility_status == OPEN
    send(onboarded, sams, ROBIN)
    session.expire_all()
    assert (robins.eligibility_status, robins.eligibility_reasons) == (CLOSED, [waits(sams)])


@pytest.mark.parametrize(("days_ago", "status"), [(89, CLOSED), (91, OPEN)])
def test_waiting_for_an_address_ends(
    onboarded: TestClient, session: Session, days_ago: int, status: str
) -> None:
    sams, robins = two_groups(onboarded, session, robotics_first=True, contact=helper())
    channel = session.scalars(sa.select(ContactChannel).where(ContactChannel.value == ROBIN)).one()
    record_sent(session, sams, days_ago=days_ago, channel=channel)
    assert statuses(onboarded, robins) == {ROBIN: status, OFFICE: OPEN}
    reasons = by_value(eligibility(onboarded, robins.id))[ROBIN]["reasons"]
    assert reasons == ([waits(sams, days_ago)] if status == CLOSED else [])
    # An answer to an advertised position never waits, as before.
    run = new_run(onboarded, "research_hunter")
    (job,) = import_into(onboarded, run, research_item(channels=[own(ROBIN, SITE)]))
    advertised = session.get(Prospect, job["prospect_id"])
    assert statuses(onboarded, advertised) == {ROBIN: OPEN}


def test_answer_to_an_advertised_position_starts_the_waiting_period(
    onboarded: TestClient, session: Session
) -> None:
    """It went to Robin's own address, whatever it was about."""
    import_professors(onboarded, other_professor())
    (robins,) = prospects(session)
    run = new_run(onboarded, "research_hunter")
    (job,) = import_into(onboarded, run, research_item(channels=[own(ROBIN, SITE)]))
    send(onboarded, session.get(Prospect, job["prospect_id"]), ROBIN)
    assert statuses(onboarded, robins) == {ROBIN: CLOSED, OFFICE: OPEN}
    (reason,) = by_value(eligibility(onboarded, robins.id))[ROBIN]["reasons"]
    assert reason.startswith("You wrote to Example University on ")


@pytest.mark.parametrize("type_", BOX_TYPES)
@pytest.mark.parametrize("value", [KIM, LOGIN])
def test_address_of_a_coordinator_of_two_groups(
    onboarded: TestClient, session: Session, value: str, type_: str
) -> None:
    """Kim leads neither group. An address counts as Kim's by its name or by its type."""
    kims = [
        person("Kim Example", "Coordinator", source_url=url, channels=[own(value, url, type=type_)])
        for url in (GROUP, ROBOTICS)
    ]
    import_professors(
        onboarded,
        professor(contacts=[sam(own(SAM)), kims[0]]),
        other_professor(contacts=[robin(own(ROBIN, ROBIN_PROFILE)), kims[1]]),
    )
    sams, robins = prospects(session)
    is_kims = value == KIM or type_ == "published_professional_email"
    assert statuses(onboarded, robins)[value] == OPEN
    send(onboarded, sams, value)
    expected = {ROBIN: OPEN, value: CLOSED if is_kims else OPEN, OFFICE: OPEN}
    assert statuses(onboarded, robins) == expected


@pytest.mark.parametrize("office", [OFFICE, LOGIN])
@pytest.mark.parametrize("type_", BOX_TYPES)
@pytest.mark.parametrize("sent_by_kim", [True, False])
def test_shared_office_starts_no_waiting_period(
    onboarded: TestClient, session: Session, sent_by_kim: bool, type_: str, office: str
) -> None:
    """Also when one of the groups says who reads it, as if it were a person's address."""
    reader = kim(own(office, GROUP, type=type_))
    import_professors(
        onboarded,
        professor(contacts=[sam(own(SAM)), reader], channels=[]),
        other_professor(channels=[email(office, ROBOTICS)]),
    )
    sams, robins = prospects(session)
    assert statuses(onboarded, sams) == {SAM: OPEN, office: OPEN}
    assert statuses(onboarded, robins) == {ROBIN: OPEN, office: OPEN}
    sender, other = (sams, robins) if sent_by_kim else (robins, sams)
    send(onboarded, sender, office)
    assert set(statuses(onboarded, other).values()) == {OPEN}
    assert write_to(onboarded, other, office).status_code == 201


# --- offices that groups share --------------------------------------------------------------


@pytest.mark.parametrize("office_first", [True, False])
def test_office_with_a_named_person_in_another_group(
    onboarded: TestClient, session: Session, office_first: bool
) -> None:
    items = [
        professor(contacts=[sam()]),
        other_professor(
            contacts=[robin(own(ROBIN, ROBIN_PROFILE)), kim(own(OFFICE, ROBOTICS))], channels=[]
        ),
    ]
    reports = import_professors(onboarded, *(items if office_first else reversed(items)))
    assert [r["warnings"] for r in reports] == [[], []]
    by_name = {p.contact.full_name: eligibility(onboarded, p.id) for p in prospects(session)}
    found = by_name["Sam Sample"]
    assert [(c["value"], c["contact_name"], c["rank_label"]) for c in found["channels"]] == [
        (OFFICE, None, "Office address")
    ]
    assert suggested(found) == OFFICE and found["greets"] == "Sam Sample"
    assert [(c["value"], c["contact_name"]) for c in by_name["Robin Sample"]["channels"]] == [
        (ROBIN, "Robin Sample"),
        (OFFICE, "Kim Example"),
    ]


def test_office_with_a_person_at_the_university(onboarded: TestClient, session: Session) -> None:
    """Research Hunter named Kim for the office. Nothing changes for that prospect."""
    known = research_item(contacts=[person("Kim Example", "Coordinator", channels=[own(OFFICE)])])
    (older,) = import_items(onboarded, [known], agent="research_hunter")
    (report,) = import_professors(onboarded, professor())
    assert report["warnings"] == []
    found = eligibility(onboarded, report["prospect_id"])
    assert [(c["value"], c["contact_name"]) for c in found["channels"]] == [
        (SAM, "Sam Sample"),
        (OFFICE, None),
    ]
    (channel,) = eligibility(onboarded, older)["channels"]
    assert (channel["value"], channel["contact_name"]) == (OFFICE, "Kim Example")


def test_address_of_a_secretary_is_no_office(onboarded: TestClient) -> None:
    """Kim's own address says whose it is, so another group does not get it as an office."""
    import_professors(onboarded, professor(contacts=[sam(own(SAM)), kim(own(KIM, GROUP))]))
    (report,) = import_professors(
        onboarded, other_professor(channels=[email(KIM, ROBOTICS), email(OFFICE, ROBOTICS)])
    )
    assert report["warnings"] == [NOT_AN_OFFICE]
    assert values(eligibility(onboarded, report["prospect_id"])) == [ROBIN, OFFICE]


def test_office_that_belongs_to_a_leader_is_reported(
    onboarded: TestClient, session: Session
) -> None:
    unit = f"dbis@{HOST}"
    (first,) = import_professors(onboarded, other_professor(channels=[email(unit, ROBOTICS)]))
    assert values(eligibility(onboarded, first["prospect_id"])) == [ROBIN, unit]
    item = professor(contacts=[sam(own(unit))], channels=[])
    (second,) = import_professors(onboarded, item)
    assert second["warnings"] == [
        "An address is no longer shown for Robotics Group, because it belongs to Sam Sample."
    ]
    assert values(eligibility(onboarded, first["prospect_id"])) == [ROBIN]
    # Said once, when it happens.
    assert import_professors(onboarded, item)[0]["warnings"] == []


# --- the group of a professor ---------------------------------------------------------------


@pytest.mark.parametrize("role", ["Contact for applications", "Professor of Robotics"])
@pytest.mark.parametrize("together", [True, False])
def test_known_colleague_with_a_group_of_their_own(
    onboarded: TestClient, session: Session, role: str, together: bool
) -> None:
    """Robin's address was stored for Sam's group. It does not make Robotics a part of it."""
    helper = person("Robin Sample", role, source_url=GROUP, channels=[own(ROBIN, GROUP)])
    first = professor(contacts=[sam(own(SAM)), helper])
    if together:
        reports = import_professors(onboarded, first, other_professor())
    else:
        reports = [*import_professors(onboarded, first)]
        reports += import_professors(onboarded, other_professor())
    assert [(r["outcome"], r["warnings"]) for r in reports] == [("imported", [])] * 2
    databases, robotics = prospects(session)
    assert robotics.organization.name == "Robotics Group"
    assert robotics.contact.full_name == "Robin Sample"
    assert read_signal(robotics.opportunity).title == "Walking robots"
    found = eligibility(onboarded, robotics.id)
    assert values(found) == [ROBIN, OFFICE]
    assert suggested(found) == ROBIN and found["greets"] == "Robin Sample"
    assert values(eligibility(onboarded, databases.id)) == [SAM, ROBIN, OFFICE]
    # From now on the address leads to Robin's own group, whatever name the item gives.
    renamed = other_professor(group={"name": "Walking Machines", "url": ROBOTICS})
    (report,) = import_professors(onboarded, renamed)
    assert (report["outcome"], report["prospect_id"]) == ("duplicate", robotics.id)


GROUP_NAMES = [
    ("Sam Sample", "Sample Lab", None),
    ("Sam Sample", "AG Sample", None),
    ("Sam Sample", "Chair of Prof. Sample", None),
    ("Sam Sample", "Sample's Research Group", None),
    ("Sam Sample", "SampleLab", None),
    ("Sam Sample", "Research Group of Prof. Dr. Sam Sample", None),
    ("J\u00f6rg M\u00fcller", "AG M\u00fcller", None),
    ("J\u00f6rg M\u00fcller", "Mueller Lab", None),
    ("Joerg Mueller", "Lehrstuhl Prof. M\u00fcller", None),
    ("Sam Sample", "Example Lab", "Example Lab"),
    ("Sam Sample", "Sample Lab for Databases", "Sample Lab for Databases"),
    ("Sam Sample", "Sampling Group", "Sampling Group"),
]


@pytest.mark.parametrize(("name", "group", "kept"), GROUP_NAMES)
def test_group_named_after_the_professor(name: str, group: str, kept: str | None) -> None:
    item = professor(contacts=[named(name, own(SAM))], group={"name": group, "url": GROUP})
    found = check(item).item.group
    assert (found.name if found else None) == kept


def test_two_labs_with_one_surname(onboarded: TestClient, session: Session) -> None:
    lab = {"name": "Sample Lab", "url": GROUP}
    reports = import_professors(onboarded, professor(group=lab), other_professor(group=lab))
    assert [r["outcome"] for r in reports] == ["imported", "imported"]
    assert [g.name for g in groups(session)] == ["Sam Sample", "Robin Sample"]
    works = [read_signal(p.opportunity).title for p in prospects(session)]
    assert works == ["Learned query plans", "Walking robots"]


# --- whose work it is -----------------------------------------------------------------------

HEAD = person(
    "Kim Example",
    "Director of the Institute for Data Science",
    source_url=f"{GROUP}/head",
    channels=[own(KIM, f"{GROUP}/head")],
)


def test_leader_on_the_page_is_the_professor(onboarded: TestClient, session: Session) -> None:
    import_professors(onboarded, professor(contacts=[HEAD, sam(own(SAM))]))
    (prospect,) = prospects(session)
    assert prospect.contact.full_name == "Sam Sample"
    elsewhere_ = sam(own(SAM), source_url=GROUP, profile_url=PROFILE)
    assert check(professor(contacts=[HEAD, elsewhere_])).item.contacts
    # One leader alone, on whatever page, and one who is given twice.
    assert check(professor(contacts=[sam(own(SAM), source_url=GROUP)])).item.contacts
    twice = [sam(own(SAM), source_url=GROUP), sam(source_url=GROUP)]
    assert check(professor(contacts=twice)).item.contacts


def test_several_leaders_and_no_page_that_says_who() -> None:
    nobody = professor(contacts=[HEAD, sam(own(SAM), source_url=GROUP)])
    assert refusal(nobody) == UNCLEAR_WORK
    both = [robin(own(ROBIN), source_url=PROFILE), sam(own(SAM))]
    assert refusal(professor(contacts=both)) == UNCLEAR_WORK
    # Earlier reasons come first, and this one before the missing address.
    assert refusal({**nobody, "contacts": [HEAD, sam(source_url=GROUP)]}) == UNCLEAR_WORK
    silent = [{**person_, "channels": []} for person_ in nobody["contacts"]]
    assert refusal({**nobody, "contacts": silent, "channels": []}) == UNCLEAR_WORK


# --- what they say about applications -------------------------------------------------------


@pytest.mark.parametrize("policy", ["no_unsolicited", "page_only"])
def test_restriction_of_a_colleague_wins(
    onboarded: TestClient, session: Session, policy: str
) -> None:
    quote = "Please use our form only."
    strict = {
        "application_policy": policy,
        "application_policy_quote": quote,
        "application_policy_url": GROUP,
    }
    welcome = {**strict, "application_policy": "email_ok", "application_policy_quote": "Write!"}
    main = professor(**welcome)
    (report,) = import_professors(onboarded, main)
    import_professors(onboarded, colleague(**strict))
    # Read again, the page of the professor does not lift what the colleague's page says.
    for _ in range(2):
        opportunity = prospects(session)[0].opportunity
        assert opportunity.application_policy == policy
        assert opportunity.application_policy_quote == quote
        assert suggested(eligibility(onboarded, report["prospect_id"])) is None
        import_professors(onboarded, main)


def says(policy: str, quote: str) -> dict[str, str]:
    return {
        "application_policy": policy,
        "application_policy_quote": quote,
        "application_policy_url": GROUP,
    }


def test_detail_links_the_page_with_the_sentence_about_applications(
    onboarded: TestClient, session: Session
) -> None:
    def shown() -> tuple[str | None, str | None]:
        found = onboarded.get(f"/api/prospects/{report['prospect_id']}").json()
        return found["application_policy_quote"], found["application_policy_url"]

    (report,) = import_professors(onboarded, professor())
    assert shown() == (None, None)
    import_professors(onboarded, professor(**says("email_ok", "Write to us at any time.")))
    assert shown() == ("Write to us at any time.", GROUP)
    join = {"application_policy_url": f"{GROUP}/join"}
    import_professors(onboarded, colleague(**says("page_only", "Use the form.") | join))
    assert shown() == ("Use the form.", f"{GROUP}/join")
    # A sentence without its page is shown without a link. No page is made up for it.
    prospects(session)[0].opportunity.application_policy_quote = "Another sentence."
    session.commit()
    assert shown() == ("Another sentence.", None)


@pytest.mark.parametrize("main_quote", ["Use the form.", "Please do not write."])
@pytest.mark.parametrize("main_first", [False, True])
def test_restriction_of_a_colleague_survives_one_of_the_professor(
    onboarded: TestClient, session: Session, main_first: bool, main_quote: str
) -> None:
    """The professor restricts too, and lifts it later. Only their own page has changed."""
    both = [
        colleague(**says("no_unsolicited", "Please do not write.")),
        professor(**says("page_only", main_quote)),
    ]
    import_professors(onboarded, professor())
    for item in reversed(both) if main_first else both:
        import_professors(onboarded, item)
        assert prospects(session)[0].opportunity.application_policy != "email_ok"
    import_professors(onboarded, professor(**says("email_ok", "Write!")))
    opportunity = prospects(session)[0].opportunity
    assert opportunity.application_policy == "no_unsolicited"
    assert opportunity.application_policy_quote == "Please do not write."


def test_own_restriction_can_be_lifted(onboarded: TestClient, session: Session) -> None:
    strict = {
        "application_policy": "no_unsolicited",
        "application_policy_quote": "Please do not write.",
        "application_policy_url": GROUP,
    }
    import_professors(onboarded, professor(**strict))
    welcome = {**strict, "application_policy": "email_ok", "application_policy_quote": "Write!"}
    import_professors(onboarded, professor(**welcome))
    assert prospects(session)[0].opportunity.application_policy == "email_ok"


# --- addresses of the item ------------------------------------------------------------------


@pytest.mark.parametrize("address", [f"rsample@{HOST}", f"robin@{HOST}", KIM, f"k.example@{HOST}"])
def test_address_of_a_person_is_no_office(
    onboarded: TestClient, session: Session, address: str
) -> None:
    people = [robin(own(ROBIN, ROBIN_PROFILE)), kim(source_url=ROBOTICS)]
    channels = [own(address, ROBOTICS), email(OFFICE, ROBOTICS)]
    item = other_professor(contacts=people, channels=channels)
    (report,) = import_professors(onboarded, item)
    assert report["warnings"] == [NOT_AN_OFFICE]
    assert values(eligibility(onboarded, report["prospect_id"])) == [ROBIN, OFFICE]
    assert rows(session, ContactChannel, ContactChannel.value == address) == []


def test_address_of_somebody_who_is_not_known_is_the_last_choice(
    onboarded: TestClient, session: Session
) -> None:
    item = other_professor(channels=[own(KIM, ROBOTICS), email(OFFICE, ROBOTICS)])
    (report,) = import_professors(onboarded, item)
    assert report["warnings"] == []
    found = eligibility(onboarded, report["prospect_id"])
    assert values(found) == [ROBIN, OFFICE, KIM]
    assert found["channels"][-1]["rank_label"] == "Other"


def test_address_of_somebody_stored_at_the_university(
    onboarded: TestClient, session: Session
) -> None:
    """The item does not say who Müller is, but the university is known to have one."""
    import_professors(onboarded, professor(contacts=[named("J\u00f6rg M\u00fcller", own(SAM))]))
    address = f"mueller@{HOST}"
    item = other_professor(channels=[own(address, ROBOTICS)])
    (report,) = import_professors(onboarded, item)
    assert (report["outcome"], report["warnings"]) == ("imported", [NOT_AN_OFFICE])
    before = state(session)
    vision = f"https://{HOST}/people/lee"
    lee = person("Lee Exemplar", "Professor", source_url=vision)
    alone = elsewhere(
        other_professor(channels=[own(address, vision)]), vision, lee,
        group={"name": "Vision Group", "url": vision},
    )  # fmt: skip
    (report,) = import_professors(onboarded, alone)
    assert (report["outcome"], report["reason"]) == ("rejected", f"{NO_WAY} {NOT_AN_OFFICE}")
    assert state(session) == before


@pytest.mark.parametrize("address", [f"hiring@{HOST}", f"dbis-office@{HOST}", f"dbis@{HOST}"])
def test_office_whatever_the_type(onboarded: TestClient, address: str) -> None:
    (report,) = import_professors(onboarded, professor(channels=[own(address, GROUP)]))
    assert report["warnings"] == []
    found = by_value(eligibility(onboarded, report["prospect_id"]))
    assert found[address]["rank_label"] == "Office address"


def test_own_address_given_twice_needs_no_warning(onboarded: TestClient) -> None:
    (report,) = import_professors(onboarded, professor(channels=[own(SAM, GROUP)]))
    assert report["warnings"] == []
    assert values(eligibility(onboarded, report["prospect_id"])) == [SAM]


def test_application_page_of_one_professor_stays_theirs(
    onboarded: TestClient, session: Session
) -> None:
    """A form of the university does not become an application page for older prospects."""
    form = f"{SITE}/contact"
    (older,) = import_items(onboarded, [research_item()], agent="research_hunter")
    (university,) = rows(session, Organization)
    record_channel(
        session,
        channel_type=ChannelType.CONTACT_FORM,
        value=form,
        source_url=SITE,
        excerpt=None,
        retrieved_at=utcnow(),
        source_type="official_website",
        organization=university,
    )
    session.commit()
    import_professors(onboarded, professor(channels=[page(form, "application_url", GROUP)]))
    assert eligibility(onboarded, older)["channels"] == []
    (stored,) = rows(session, ContactChannel, ContactChannel.value == form)
    assert stored.channel_type == ChannelType.CONTACT_FORM


# --- lists ----------------------------------------------------------------------------------


def test_lists_need_no_query_per_row(onboarded: TestClient, session: Session) -> None:
    """The university of a group is read together with the list."""
    queries: list[str] = []
    engine = session.get_bind()

    def count(*args: Any) -> None:
        queries.append(args[2])

    def queries_for(path: str, **params: Any) -> int:
        queries.clear()
        assert onboarded.get(path, params=params).status_code == 200
        return len(queries)

    def add(number: int) -> None:
        site = f"https://u{number}.example.org"
        university = {**UNIVERSITY, "name": f"University {number}", "website": site}
        mine = sam(own(f"sample@u{number}.example.org", site), source_url=site)
        item = elsewhere(professor(organization=university, channels=[]), f"{site}/sam", mine)
        assert import_professors(onboarded, item)[0]["outcome"] == "imported"

    paths = ("/api/prospects", "/api/exports/prospects.csv")
    event.listen(engine, "before_cursor_execute", count)
    try:
        add(1)
        before = [queries_for(path) for path in paths]
        for number in range(2, 6):
            add(number)
        assert [queries_for(path) for path in paths] == before
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert len(prospects(session)) == 5
    labels = {i["organization_name"] for i in onboarded.get("/api/prospects").json()["items"]}
    assert "Data Systems Group, University 5" in labels


def test_unverified_address_is_upgraded_when_the_page_prints_it(
    onboarded: TestClient, session: Session
) -> None:
    """The usual rule: stronger evidence counts for everybody who uses the address."""
    unclear = own(SAM, SITE, type="unverified_email")
    known = research_item(contacts=[sam(unclear, **POSITION_CONTACT)])
    (older,) = import_items(onboarded, [known], agent="research_hunter")
    assert by_value(eligibility(onboarded, older))[SAM]["status"] == "ineligible"
    (report,) = import_professors(onboarded, professor())
    assert report["warnings"] == []
    assert suggested(eligibility(onboarded, report["prospect_id"])) == SAM
    assert by_value(eligibility(onboarded, older))[SAM]["status"] == "eligible"
    (stored,) = rows(session, ContactChannel, ContactChannel.value == SAM)
    assert stored.channel_type == ChannelType.PUBLISHED_PROFESSIONAL_EMAIL
    assert stored.source_url == PROFILE
    research = prospects(session, ProspectKind.RESEARCH)[0]
    assert research.eligibility_status == "eligible"


# --- the instructions of the agent ------------------------------------------------------------


@pytest.mark.parametrize("field", ["source_url", "profile_url"])
def test_group_with_two_leaders_as_the_agent_is_told(
    onboarded: TestClient, session: Session, field: str
) -> None:
    """The professor's contact names the page in `url`, so it is clear whose work this is."""
    text = resources.files("prospectai.agents").joinpath("professor_hunter.md").read_text("utf-8")
    assert "has the page in `url` as its\n  `source_url` or `profile_url`" in text
    leader = robin(own(ROBIN, GROUP), source_url=GROUP, role_title="Group Leader")
    pages = {"source_url": GROUP, field: PROFILE}
    item = professor(contacts=[leader, sam(own(SAM), **pages)])
    item["evidence"].append(proof(GROUP, "The group is led by Sam Sample and Robin Sample."))
    (report,) = import_professors(onboarded, item)
    assert (report["outcome"], report["warnings"]) == ("imported", [])
    (prospect,) = prospects(session)
    assert prospect.contact.full_name == "Sam Sample"
    # Without it nobody can say so.
    item["contacts"][1] = sam(own(SAM), source_url=GROUP)
    (report,) = import_professors(onboarded, item)
    assert report["reason"] == UNCLEAR_WORK


# --- one university under several hosts -------------------------------------------------------


def at_host(host: str | None, name: str = "Example University", **changes: Any) -> dict[str, Any]:
    website = f"https://{host}" if host else None
    return {**UNIVERSITY, "name": name, "website": website, **changes}


@pytest.mark.parametrize(
    ("stored", "found", "is_same"),
    [
        ("jobs.uni.example.org", "cs.uni.example.org", True),
        ("jobs.example.org", "cs.example.org", True),
        ("uni.example.org", "cs.uni.example.org", True),
        ("cs.uni.example.org", "uni.example.org", True),
        (None, "cs.uni.example.org", True),
        ("jobs.uni.example.org", "uni.example.com", False),
        # Two labels in common, but they belong to a whole country.
        ("jobs.ac.uk", "cs.ac.uk", False),
        ("one.edu.au", "two.edu.au", False),
        ("one.co.uk", "two.co.uk", False),
        ("one.ac.at", "two.ac.at", False),
        ("jobs.one.ac.uk", "cs.one.ac.uk", True),
        ("one.fr", "two.fr", False),
    ],
)
def test_university_on_sibling_hosts(
    onboarded: TestClient, session: Session, stored: str | None, found: str, is_same: bool
) -> None:
    import_items(onboarded, [research_item(organization=at_host(stored))], agent="research_hunter")
    (report,) = import_professors(onboarded, on_host(found))
    assert report["outcome"] == "imported"
    universities = [row for row in rows(session, Organization) if row.parent_id is None]
    assert len(universities) == (1 if is_same else 2)
    # And the other way round, with a second professor.
    (second,) = import_professors(onboarded, on_host(f"ee.{found}", other_professor()))
    groups_ = [row for row in rows(session, Organization) if row.parent_id is not None]
    assert second["outcome"] == "imported" and len({g.parent_id for g in groups_}) == 1


def on_host(host: str, item: dict[str, Any] | None = None) -> dict[str, Any]:
    text = json.dumps(item or professor()).replace(HOST, host)
    return {**json.loads(text), "organization": at_host(host)}


def test_institutes_under_one_domain_stay_apart(onboarded: TestClient, session: Session) -> None:
    institutes = ["Institute One", "Institute Two"]
    for name, item in zip(institutes, (professor(), other_professor()), strict=True):
        host = f"{name.split()[1].lower()}.society.example.org"
        item = {**on_host(host, item), "organization": at_host(host, name)}
        import_professors(onboarded, item)
    names = [row.name for row in rows(session, Organization) if row.parent_id is None]
    assert names == institutes


@pytest.mark.parametrize("is_listed_first", [True, False])
def test_listed_person_of_a_university_on_two_hosts(
    onboarded: TestClient, session: Session, is_listed_first: bool
) -> None:
    """Research Hunter stored the university under the host of its job portal."""
    posting = research_item(
        organization=at_host("jobs.uni.example.org"),
        contacts=[person("Dr. Sam Sample", "Contact", channels=[own("sam@jobs.uni.example.org")])],
    )
    import_items(onboarded, [posting], agent="research_hunter")
    if is_listed_first:
        do_not_contact(onboarded, session, "Dr. Sam Sample")
    (report,) = import_professors(onboarded, on_host(HOST))
    if not is_listed_first:
        do_not_contact(onboarded, session, "Dr. Sam Sample")
    found = eligibility(onboarded, report["prospect_id"])
    assert found["status"] == "ineligible" and suggested(found) is None


def test_waiting_period_of_a_university_on_two_hosts(
    onboarded: TestClient, session: Session
) -> None:
    (first,) = import_professors(onboarded, on_host(HOST))
    second = on_host("bio.uni.example.org", other_professor())
    second["contacts"].append(sam(own(SAM), role_title="Coordinator", source_url=ROBOTICS))
    second["contacts"][1]["source_url"] = second["group"]["url"]
    (other,) = import_professors(onboarded, second)
    send(onboarded, session.get(Prospect, first["prospect_id"]), SAM)
    found = by_value(eligibility(onboarded, other["prospect_id"]))
    assert found[SAM]["status"] == "ineligible"


def test_row_with_the_groups_is_the_university(onboarded: TestClient, session: Session) -> None:
    """Research Hunter keeps its own rule, so it can add a second row for a host later."""
    import_items(
        onboarded,
        [research_item(organization=at_host("jobs.uni.example.org"))],
        agent="research_hunter",
    )
    import_professors(onboarded, on_host(HOST))
    import_items(
        onboarded,
        [research_item(posting="another", title="Another position", organization=at_host(HOST))],
        agent="research_hunter",
    )
    import_professors(onboarded, on_host(HOST, other_professor()))
    found = rows(session, Organization)
    parents = {row.parent_id for row in found if row.parent_id is not None}
    assert len(parents) == 1 and len([row for row in found if row.parent_id is None]) == 2


# --- who reads an address ---------------------------------------------------------------------


def test_block_of_the_domain_of_a_group_reaches_its_leader(
    onboarded: TestClient, session: Session
) -> None:
    """Sam is also the coordinator of another group, with the same address."""
    own_host = "dbis.example.net"
    group = {"name": "Data Systems Group", "url": f"https://{own_host}/team"}
    import_professors(onboarded, professor(group=group))
    coordinator = sam(own(SAM), role_title="Coordinator", source_url=ROBOTICS)
    (other,) = import_professors(
        onboarded, other_professor(contacts=[robin(own(ROBIN, ROBIN_PROFILE)), coordinator])
    )
    assert by_value(eligibility(onboarded, other["prospect_id"]))[SAM]["status"] == "eligible"
    entry = onboarded.post("/api/outreach/suppression", json={"kind": "domain", "value": own_host})
    found = by_value(eligibility(onboarded, other["prospect_id"]))
    assert found[SAM]["status"] == "ineligible" and found[ROBIN]["status"] == "eligible"
    onboarded.delete(f"/api/outreach/suppression/{entry.json()['id']}")
    assert by_value(eligibility(onboarded, other["prospect_id"]))[SAM]["status"] == "eligible"


def test_waiting_period_for_somebody_who_only_uses_the_address(
    onboarded: TestClient, session: Session
) -> None:
    """The address was an office at first. Then two groups named Kim, who leads neither."""
    address = f"kexample@{HOST}"
    import_professors(onboarded, other_professor(channels=[email(address, ROBOTICS)]))
    prospects_ = []
    for item in (professor(), sara(group={"name": "Networks Group", "url": SARA_PAGE})):
        item["contacts"].append(kim(email(address, GROUP)))
        (report,) = import_professors(onboarded, item)
        assert report["warnings"] == []
        prospects_.append(session.get(Prospect, report["prospect_id"]))
    first, second = prospects_
    assert by_value(eligibility(onboarded, second.id))[address]["status"] == "eligible"
    send(onboarded, first, address)
    found = by_value(eligibility(onboarded, second.id))
    assert found[address]["status"] == "ineligible"
    assert found[address]["reasons"][0].startswith("You wrote to Data Systems Group")
    assert found[SARA]["status"] == "eligible"


def test_two_names_on_one_page_with_an_address_each(
    onboarded: TestClient, session: Session
) -> None:
    """Published as addresses of offices, so nothing says that they are personal."""
    items = [
        professor(contacts=[sam(email(f"{local}@{HOST}", PROFILE), full_name=name)], channels=[])
        for name, local in (("Sam Sample", "x1"), ("Sam B. Sample", "x2"))
    ]
    reports = [import_professors(onboarded, item)[0] for item in items]
    assert [report["reason"] for report in reports] == [None, NAMESAKE]
    # The same address, or none, is still the same person.
    for ways in ([email(f"x1@{HOST}", PROFILE)], []):
        again = professor(contacts=[sam(*ways, full_name="Sam B. Sample")])
        (report,) = import_professors(onboarded, again)
        assert (report["reason"], report["prospect_id"]) == (KNOWN, reports[0]["prospect_id"])


def test_remark_that_tells_two_professors_apart(onboarded: TestClient, session: Session) -> None:
    people = f"https://{HOST}/people"
    items = [
        professor(url=f"{people}?group={remark}",
                  evidence=[PROOF[0], proof(f"{people}?group={remark}")],
                  group={"name": f"{remark} Lab", "url": f"https://{HOST}/{remark}"},
                  contacts=[named(f"Wei Zhang ({remark})", source_url=people)])
        for remark in ("Databases", "Networks")
    ]  # fmt: skip
    reports = import_professors(onboarded, *items)
    assert [report["reason"] for report in reports] == [None, None]
    assert len(prospects(session)) == 2
