"""One person named several times: which title counts, and who is one person in one item."""

from __future__ import annotations

from itertools import permutations
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.models import Contact
from prospectai.services.contact_order import has_left
from tests.test_direct_limits import do_not_contact, statuses
from tests.test_outreach import eligibility
from tests.test_professor_import import (
    GROUP,
    OFFICE,
    PROFILE,
    ROBIN,
    SAM,
    colleague,
    import_professors,
    own,
    professor,
    prospects,
    robin,
    sam,
)
from tests.test_startup_import import import_startups, person, read_on, rows, startup

pytestmark = pytest.mark.one_app

PROFESSOR = "Professor of Computer Science"
APPLICATIONS = "Contact for applications"


def called(name: str, title: str | None, *channels: Any, **extra: Any) -> dict[str, Any]:
    """Sam Sample's entry with the name written in this way."""
    return person(name, title, **{"source_url": PROFILE, "channels": list(channels), **extra})


def titles(session: Session) -> dict[str, str | None]:
    session.expire_all()
    return {contact.full_name: contact.role_title for contact in rows(session, Contact)}


# --- one item -------------------------------------------------------------------------------


@pytest.mark.parametrize("order", list(permutations((PROFESSOR, APPLICATIONS, None))))
@pytest.mark.parametrize("times", [1, 2])
def test_professor_named_several_times_in_one_item(
    onboarded: TestClient, session: Session, order: tuple[str | None, ...], times: int
) -> None:
    names = ("Sam Sample", "Prof. Dr. Sam Sample", "Sample, Sam")
    entries = [called(name, title, own(SAM)) for name, title in zip(names, order, strict=True)]
    for _ in range(times):
        (report,) = import_professors(onboarded, professor(contacts=entries))
        assert report["outcome"] != "rejected", report
    (title,) = titles(session).values()
    assert title == PROFESSOR
    found = eligibility(onboarded, report["prospect_id"])
    assert found["channels"][0]["rank_label"] == "Professor or group leader"


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_colleague_named_twice_in_one_item(
    onboarded: TestClient, session: Session, order: tuple[int, int]
) -> None:
    both = [robin(role_title=title, source_url=GROUP) for title in ("Group Leader", APPLICATIONS)]
    item = professor(contacts=[sam(own(SAM)), *(both[i] for i in order)])
    import_professors(onboarded, item)
    assert titles(session)["Robin Sample"] == "Group Leader"


@pytest.mark.parametrize("order", list(permutations(("CTO", "Advisor", None))))
def test_person_of_a_startup_named_several_times(
    onboarded: TestClient, session: Session, order: tuple[str | None, ...]
) -> None:
    team = [
        person("Sam Sample", role, is_decision_maker=role == "CTO", **read_on(3)) for role in order
    ]
    import_startups(onboarded, startup(contacts=team))
    (stored,) = rows(session, Contact)
    assert (stored.role_title, stored.is_decision_maker) == ("CTO", True)


# --- a later result -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("new", "title"),
    [
        ("Professor of Data Systems", "Professor of Data Systems"),
        ("Head of the Data Systems Group", "Head of the Data Systems Group"),
        # They left.
        ("Professor emeritus", "Professor emeritus"), ("Former Professor", "Former Professor"),
        ("Ehemaliger Professor", "Ehemaliger Professor"),
        ("Ancien professeur", "Ancien professeur"), ("Professor (retired)", "Professor (retired)"),
        ("Former group leader", "Former group leader"), ("Professor i.R.", "Professor i.R."),
        # A function ends nothing, also when it is over.
        (APPLICATIONS, PROFESSOR), ("Dean", PROFESSOR), ("PhD Coordinator", PROFESSOR),
        ("Former Dean", PROFESSOR), ("Ehemaliger Dekan", PROFESSOR), ("Spokesperson", PROFESSOR),
        (None, PROFESSOR),
    ],
)  # fmt: skip
def test_later_title_of_a_professor(
    onboarded: TestClient, session: Session, new: str | None, title: str
) -> None:
    kim = person("Kim Example", PROFESSOR, source_url=GROUP)
    import_professors(onboarded, professor(contacts=[sam(own(SAM)), kim]))
    later = {**kim, "role_title": new}
    (report,) = import_professors(onboarded, professor(contacts=[sam(own(SAM)), later]))
    assert report["outcome"] == "duplicate"
    assert titles(session)["Kim Example"] == title


FUNCTIONS = [APPLICATIONS, "Dean", "Coordinator"]


@pytest.mark.parametrize("function", FUNCTIONS)
def test_office_of_a_listed_professor_stays_blocked(
    onboarded: TestClient, session: Session, function: str
) -> None:
    """Found by review: named with a function too, the professor was nobody who leads the group."""
    import_professors(onboarded, professor())
    (prospect,) = prospects(session)
    do_not_contact(onboarded, session, "Sam Sample")
    assert set(statuses(onboarded, prospect).values()) == {"ineligible"}
    twice = [sam(own(SAM)), called("Sam Sample", function, source_url=GROUP)]
    import_professors(onboarded, professor(contacts=twice))
    assert titles(session) == {"Sam Sample": PROFESSOR}
    assert set(statuses(onboarded, prospect).values()) == {"ineligible"}


@pytest.mark.parametrize("function", FUNCTIONS)
def test_colleague_does_not_end_a_professorship(
    onboarded: TestClient, session: Session, function: str
) -> None:
    import_professors(onboarded, professor())
    (prospect,) = prospects(session)
    do_not_contact(onboarded, session, "Sam Sample")
    item = colleague()
    item["contacts"].append(called("Sam Sample", function, source_url=GROUP))
    (report,) = import_professors(onboarded, item)
    assert report["outcome"] == "duplicate"
    assert titles(session)["Sam Sample"] == PROFESSOR
    found = statuses(onboarded, prospect)
    # With a second leader who is not on the list, the group itself stays open.
    assert (found[SAM], found[ROBIN], found[OFFICE]) == ("ineligible", "eligible", "eligible")
    left = robin(role_title="Former Professor", source_url=GROUP)
    import_professors(onboarded, professor(contacts=[sam(own(SAM)), left]))
    assert statuses(onboarded, prospect)[OFFICE] == "ineligible"  # it is Sam's alone again


def on_another_page(team: list[dict[str, Any]]) -> dict[str, Any]:
    """The same startup a second time in one result, with the English pages as its website."""
    organization = {**startup()["organization"], "website": "https://en.acme.example.com"}
    return startup(organization=organization, contacts=team)


def test_startup_title_on_the_same_day(onboarded: TestClient, session: Session) -> None:
    """Another result of that day counts as later, another item of the same result does not."""
    first = startup(contacts=[person("Sam Sample", "CTO", **read_on(3))])
    second = on_another_page([person("Sam Sample", "Advisor", **read_on(3))])
    import_startups(onboarded, first, second)
    assert titles(session) == {"Sam Sample": "CTO"}
    newer = on_another_page([person("Sam Sample", "CEO", **read_on(2))])
    import_startups(onboarded, first, newer)
    assert titles(session) == {"Sam Sample": "CEO"}  # read on a later day
    import_startups(onboarded, startup(contacts=[person("Sam Sample", "Advisor", **read_on(2))]))
    assert titles(session) == {"Sam Sample": "Advisor"}


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Professor emerita", True), ("Emeritus", True), ("Former Professor of Physics", True),
        ("ehemalige Leiterin der Arbeitsgruppe", True), ("Ancienne professeure", True),
        ("Former member of the group", True), ("Ehemaliger Mitarbeiter", True),
        ("Professor until 2024", True), ("Prof. a.D.", True), ("Former", True),
        ("Former Dean", False), ("Dean until 2024", False), ("Ehemalige Dekanin", False),
        ("Former Dean, Professor of Physics", False), ("Professor, former CTO of Acme", False),
        ("Former contact for applications", False), ("Dean", False), ("", False), (None, False),
    ],
)  # fmt: skip
def test_title_that_says_that_somebody_left(title: str | None, expected: bool) -> None:
    assert has_left(title) == expected


# --- one item, two people -------------------------------------------------------------------


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
@pytest.mark.parametrize("stored", [None, "Sam Sample", "Sam Sample Jr."])
def test_junior_and_senior_in_one_item_of_a_startup(
    onboarded: TestClient, session: Session, stored: str | None, order: tuple[int, int]
) -> None:
    if stored:
        import_startups(onboarded, startup(contacts=[person(stored, "CTO")]))
    both = [person("Sam Sample", "CEO"), person("Dr. Sam Sample Jr.", "CTO")]
    for _ in range(2):
        import_startups(onboarded, startup(contacts=[both[i] for i in order]))
        assert len(titles(session)) == 2
        assert sorted(titles(session).values()) == ["CEO", "CTO"]


def test_junior_senior_and_a_stored_person_without_an_ending(
    onboarded: TestClient, session: Session
) -> None:
    """The stored person can be either of them, but not both."""
    import_startups(onboarded, startup(contacts=[person("Sam Sample", "Advisor")]))
    both = [person("Sam Sample Sr.", "CEO"), person("Sam Sample Jr.", "CTO")]
    import_startups(onboarded, startup(contacts=both))
    assert titles(session) == {"Sam Sample": "CEO", "Sam Sample Jr.": "CTO"}


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
@pytest.mark.parametrize("is_stored", [False, True])
def test_junior_and_senior_in_one_item_of_a_professor(
    onboarded: TestClient, session: Session, is_stored: bool, order: tuple[int, int]
) -> None:
    if is_stored:  # as a colleague of the professor of the group
        team = [robin(own(ROBIN)), called("Sam Sample Jr.", "Coordinator", source_url=GROUP)]
        import_professors(onboarded, colleague(contacts=team))
        assert "Sam Sample Jr." in titles(session)
    both = [sam(own(SAM)), called("Sam Sample Jr.", "Coordinator")]
    for _ in range(2):
        (report,) = import_professors(onboarded, professor(contacts=[both[i] for i in order]))
        assert report["outcome"] != "rejected", report
        stored = titles(session)
        stored.pop("Robin Sample", None)
        assert stored == {"Sam Sample": PROFESSOR, "Sam Sample Jr.": "Coordinator"}


def test_two_leaders_who_are_junior_and_senior(onboarded: TestClient) -> None:
    """Whose work it is must be clear, as for two people with different names."""
    both: list[Any] = [
        sam(own(SAM), source_url=GROUP), called("Sam Sample Jr.", PROFESSOR, source_url=GROUP)
    ]  # fmt: skip
    (report,) = import_professors(onboarded, professor(contacts=both))
    assert report["outcome"] == "rejected" and "whose work" in report["reason"]
