"""Importing professors: what is refused, what is stored, and who is never mixed up with whom."""

from __future__ import annotations

import copy
import csv
import io
import json
from datetime import UTC, date, datetime
from typing import Any

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.base import utcnow
from prospectai.db.enums import (
    ChannelType,
    OrganizationType,
    ProspectKind,
    ResearchAgent,
    WantedPosition,
)
from prospectai.db.models import (
    Contact,
    ContactChannel,
    Draft,
    Evidence,
    Opportunity,
    Organization,
    PostingSnapshot,
    Prospect,
    ResearchRun,
)
from prospectai.paths import AppPaths
from prospectai.schemas.direct import read_request, read_signal
from prospectai.schemas.research import ResultItem
from prospectai.services import scoring
from prospectai.services.demo import remove_demo
from prospectai.services.direct import own_evidence
from prospectai.services.direct_import import CheckedItem, DirectItemError, check_professor
from prospectai.services.sources.websites import is_denied_host, is_never_fetched
from tests.conftest import FakeWeb
from tests.research_data import make_item, new_run
from tests.source_data import enable
from tests.test_direct_email_task import shown, task_of
from tests.test_direct_limits import (
    CAN_BE,
    LISTED,
    do_not_contact,
    start_run,
    suggested,
    values,
    write_to,
)
from tests.test_outreach import by_value, eligibility, import_items
from tests.test_registries import FAKE_KEY, serve_companies_house
from tests.test_startup_import import (
    KNOWN,
    NO_WAY,
    email,
    import_into,
    import_startups,
    page,
    person,
    proof,
    rows,
    startup,
)

YEAR = utcnow().year
HOST = "cs.uni.example.org"
SITE = "https://www.uni.example.org"
WORK = "https://publisher.example.com/articles/query-plans"
PROFILE = f"https://{HOST}/people/sam-sample"
GROUP = f"https://{HOST}/data-systems"
ROBIN_WORK = "https://publisher.example.com/articles/walking-robots"
ROBIN_PROFILE = f"https://{HOST}/people/robin-sample"
ROBOTICS = f"https://{HOST}/robotics"
SAM = f"sam.sample@{HOST}"
ROBIN = f"robin.sample@{HOST}"
OFFICE = f"cs-office@{HOST}"
DBIS = f"dbis@{HOST}"  # can be that of a group or of its professor
LINKEDIN = "https://www.linkedin.com/in/sam-sample"

NO_WORK = "No publication or project with a source."
TOO_OLD = "The publication or project is older than two years."
NO_PROFILE = "No official page of the university is in the evidence."
NO_PROOF = "The page of the publication or project is not in the evidence."
NOBODY = "No professor or group leader is named."
NAMESAKE = "Another professor with this name is already stored."
NO_TOOLS = "Website tools are not available for research groups."

UNIVERSITY = {
    "name": "Example University",
    "website": SITE,
    "country": "DE",
    "org_type": "university",
}
SIGNAL = {"type": "publication", "title": "Learned query plans", "url": WORK, "year": YEAR}
PROOF = [
    proof(WORK, "We learn query plans for databases that many users share."),
    proof(PROFILE, "Research topics: query planning", source_type="official_website"),
]


def own(value: str, source: str = PROFILE, **extra: Any) -> dict[str, Any]:
    return email(value, source, **{"type": "published_professional_email", **extra})


def sam(*channels: Any, **extra: Any) -> dict[str, Any]:
    values = {"source_url": PROFILE, "is_decision_maker": True, "channels": list(channels)}
    return person("Sam Sample", "Professor of Computer Science", **{**values, **extra})


def robin(*channels: Any, **extra: Any) -> dict[str, Any]:
    values = {"source_url": ROBIN_PROFILE, "is_decision_maker": True, "channels": list(channels)}
    return person("Robin Sample", "Professorin für Robotik", **{**values, **extra})


def professor(**changes: Any) -> dict[str, Any]:
    """Sam Sample of the Data Systems Group, with an address and the office of the department."""
    item = {
        "kind": "professor",
        "title": "Query planning for shared databases",
        "url": PROFILE,
        "organization": UNIVERSITY,
        "group": {"name": "Data Systems Group", "url": GROUP},
        "signal": SIGNAL,
        "summary": "Studies how databases plan queries. The prototypes are written in Python.",
        "fit_notes": "Python matches.",
        "evidence": PROOF,
        "contacts": [sam(own(SAM))],
        "channels": [email(OFFICE, GROUP)],
    }
    return copy.deepcopy({**item, **changes})


def other_professor(**changes: Any) -> dict[str, Any]:
    """Robin Sample of the Robotics Group at the same university, with the same office."""
    return professor(
        **{
            "title": "Robots that walk",
            "url": ROBIN_PROFILE,
            "group": {"name": "Robotics Group", "url": ROBOTICS},
            "signal": {**SIGNAL, "title": "Walking robots", "url": ROBIN_WORK},
            "summary": "Builds robots that walk. The control is written in Rust.",
            "evidence": [
                proof(ROBIN_WORK, "Robots learn to walk."),
                proof(ROBIN_PROFILE, "Research topics: walking robots"),
            ],
            "contacts": [robin(own(ROBIN, ROBIN_PROFILE))],
            "channels": [email(OFFICE, ROBOTICS)],
            **changes,
        }
    )


def colleague(**changes: Any) -> dict[str, Any]:
    """Robin Sample again, as the second professor of the Data Systems Group."""
    return other_professor(**{"group": professor()["group"], **changes})


def research_item(**changes: Any) -> dict[str, Any]:
    """An advertised position at the same university, as Research Hunter returns it."""
    posting = f"https://jobs.uni.example.org/{changes.pop('posting', 'doctorate-databases')}"
    item = make_item(
        kind="research",
        title="Doctoral position in databases",
        url=posting,
        organization=UNIVERSITY,
        evidence=[proof(posting, "We offer a doctoral position.")],
        contacts=[],
        channels=[],
    )
    return {**item, **copy.deepcopy(changes)}


def check(item: dict[str, Any], today: date | None = None) -> CheckedItem:
    return check_professor(ResultItem.model_validate(item), today=today or utcnow().date())


def refusal(item: dict[str, Any]) -> str:
    with pytest.raises(DirectItemError) as refused:
        check(item)
    return str(refused.value)


def professor_run(client: TestClient, **extra: Any) -> dict[str, Any]:
    wanted = {"position": "doctorate", "fields": ["Data and databases"]}
    return new_run(client, "professor_hunter", **{**wanted, **extra})


def import_professors(client: TestClient, *items: Any, **run: Any) -> list[dict[str, Any]]:
    return import_into(client, professor_run(client, **run), *items)


def prospects(session: Session, kind: ProspectKind = ProspectKind.PROFESSOR) -> list[Prospect]:
    return rows(session, Prospect, Prospect.kind == kind)


def ways(client: TestClient, prospect_id: int) -> dict[str, Any]:
    """Everything the check says, except when it ran."""
    found = eligibility(client, prospect_id)
    del found["checked_at"]
    return found


def groups(session: Session) -> list[Organization]:
    is_group = Organization.org_type == OrganizationType.RESEARCH_GROUP
    return rows(session, Organization, is_group)


def state(session: Session) -> dict[str, list[tuple[Any, ...]]]:
    """Every stored row, to show that nothing has changed."""
    session.expire_all()
    models = (Organization, Contact, ContactChannel, Opportunity, Prospect, Evidence)
    return {
        model.__tablename__: [
            tuple(row) for row in session.execute(sa.select(model.__table__).order_by(model.id))
        ]
        for model in models
    }


# --- what is refused ------------------------------------------------------------------------

REJECTIONS = [
    ({"signal": None}, NO_WORK),
    ({"signal": {**SIGNAL, "type": "funding"}}, NO_WORK),
    ({"signal": {**SIGNAL, "year": None}}, NO_WORK),
    ({"signal": {**SIGNAL, "url": LINKEDIN}, "evidence": [*PROOF, proof(LINKEDIN)]}, NO_WORK),
    ({"signal": {**SIGNAL, "year": YEAR - 3}}, TOO_OLD),
    ({"organization": {**UNIVERSITY, "website": None}}, NO_PROFILE),
    ({"organization": {**UNIVERSITY, "website": LINKEDIN}}, NO_PROFILE),
    ({"organization": {**UNIVERSITY, "website": "https://github.com/uni"}}, NO_PROFILE),
    ({"url": "https://sam-sample.example.com"}, NO_PROFILE),
    ({"url": "https://sam-sample.example.com", "evidence": [
        *PROOF, proof("https://sam-sample.example.com")]}, NO_PROFILE),
    ({"evidence": PROOF[:1]}, NO_PROFILE),
    ({"evidence": PROOF[1:]}, NO_PROOF),
    ({"contacts": []}, NOBODY),
    ({"contacts": [person("Kim Example", "Postdoc", source_url=GROUP)]}, NOBODY),
    ({"contacts": [sam(own(SAM), role_title="Professor emeritus")]}, NOBODY),
    ({"contacts": [sam(own(SAM), source_url=LINKEDIN)]}, NOBODY),
    ({"contacts": [sam()], "channels": []}, NO_WAY),
    ({"contacts": [sam(own(SAM, LINKEDIN))], "channels": []}, NO_WAY),
    ({"contacts": [sam(own(SAM, type="unverified_email"))], "channels": []}, NO_WAY),
    # Several reasons apply: the first one is shown.
    ({"signal": None, "url": LINKEDIN, "contacts": []}, NO_WORK),
    ({"signal": {**SIGNAL, "year": YEAR - 5}, "evidence": PROOF[1:]}, TOO_OLD),
    ({"evidence": [proof(GROUP)], "contacts": []}, NO_PROFILE),
    ({"evidence": PROOF[1:], "contacts": [], "channels": []}, NO_PROOF),
    ({"contacts": [], "channels": []}, NOBODY),
]  # fmt: skip


@pytest.mark.parametrize(("change", "reason"), REJECTIONS)
def test_rejected(change: dict[str, Any], reason: str) -> None:
    assert refusal(professor(**change)) == reason


def test_a_refused_professor_stores_nothing(onboarded: TestClient, session: Session) -> None:
    (report,) = import_professors(onboarded, professor(evidence=PROOF[:1]))
    assert (report["outcome"], report["reason"]) == ("rejected", NO_PROFILE)
    assert all(found == [] for found in state(session).values())


def test_year_limits() -> None:
    for year in (YEAR, YEAR - 1, YEAR - 2):
        assert check(professor(signal={**SIGNAL, "year": year})).signal.known_year == year
    assert refusal(professor(signal={**SIGNAL, "year": YEAR - 3})) == TOO_OLD
    assert refusal(professor(signal={**SIGNAL, "year": YEAR + 1})) == NO_WORK
    # The calendar year counts, on the first day of a year as on the last.
    work = professor(signal={**SIGNAL, "year": 2024})
    assert check(work, date(2026, 1, 1)) and check(work, date(2026, 12, 31))
    with pytest.raises(DirectItemError, match="older than two years"):
        check(work, date(2027, 1, 1))


def test_what_is_kept_of_an_item() -> None:
    dated = {**SIGNAL, "type": "project", "year": None, "date": f"{YEAR - 1}-03-01"}
    found = check(
        professor(signal=dated, posted_at="2026-01-01", deadline_at="2027-01-01",
                  requirements_text="A master's degree.")
    )  # fmt: skip
    assert found.warnings == []
    assert found.item.title == "Query planning for shared databases" and found.item.url == PROFILE
    assert (found.signal.type, found.signal.known_year) == ("project", YEAR - 1)
    kept = (found.item.posted_at, found.item.deadline_at, found.item.requirements_text)
    assert kept == (None, None, None)


def test_sources_that_are_left_out() -> None:
    kim = person("Kim Example", "Coordinator", source_url="https://www.researchgate.net/kim")
    form = page(f"{GROUP}/contact", "contact_form", "https://example.academia.edu/Sam")
    leader = sam(own(SAM), profile_url="https://scholar.google.co.uk/citations?user=x")
    found = check(professor(contacts=[leader, kim], channels=[form]))
    assert found.warnings == [
        "Kim Example was left out: pages on researchgate.net are not accepted as a source.",
        "A contact form was left out: pages on example.academia.edu are not accepted as a source.",
    ]
    assert [(c.full_name, c.profile_url) for c in found.item.contacts] == [("Sam Sample", None)]
    # The page of a group stands in for the domain it does not have.
    found = check(professor(group={"name": "Data Systems Group", "url": LINKEDIN}))
    assert found.item.group is not None and found.item.group.url == PROFILE


@pytest.mark.parametrize(
    ("host", "denied"),
    [
        ("researchgate.net", True),
        ("www.researchgate.net", True),
        ("uni-example.academia.edu", True),
        ("scholar.google.com", True),
        ("scholar.google.de", True),
        ("scholar.google.co.uk", True),
        ("scholar.google.com.au", True),
        ("sites.google.com", True),
        ("scholar.example.org", False),
        ("notresearchgate.net", False),
        ("arxiv.org", False),
        ("dblp.org", False),
    ],
)
def test_denied_hosts(host: str, denied: bool) -> None:
    assert is_denied_host(host) == denied


def test_research_networks_can_still_be_read() -> None:
    """They are employers too: a stored posting there is fetched as before."""
    assert not is_never_fetched("www.researchgate.net") and not is_never_fetched("academia.edu")
    assert is_never_fetched("www.linkedin.com") and is_never_fetched("scholar.google.com")


# --- what is stored -------------------------------------------------------------------------


def test_what_is_stored(onboarded: TestClient, session: Session) -> None:
    (report,) = import_professors(onboarded, professor())
    assert (report["outcome"], report["reason"], report["warnings"]) == ("imported", None, [])
    (university,) = rows(session, Organization, Organization.parent_id.is_(None))
    assert (university.name, university.org_type) == ("Example University", "university")
    assert university.domain == "uni.example.org"
    (group,) = groups(session)
    assert (group.name, group.parent_id, group.domain) == (
        "Data Systems Group", university.id, None,
    )  # fmt: skip
    assert (group.website_url, group.country) == (GROUP, "DE")
    (prospect,) = prospects(session)
    assert prospect.id == report["prospect_id"] and prospect.organization_id == group.id
    assert prospect.contact.full_name == "Sam Sample"
    assert prospect.contact.organization_id == group.id
    request = read_request(prospect)
    assert request is not None and request.position == WantedPosition.DOCTORATE
    assert request.fields == ["Data and databases"]
    opportunity = prospect.opportunity
    assert opportunity.title == "Query planning for shared databases"
    assert (opportunity.url, opportunity.url_normalized) == (PROFILE, f"professor:{PROFILE}")
    signal = read_signal(opportunity)
    assert (signal.title, signal.url, signal.known_year) == ("Learned query plans", WORK, YEAR)
    assert (opportunity.posted_at, opportunity.deadline_at) == (None, None)
    # A person's address belongs to the person, the office to the university.
    owners = {c.value: (c.contact_id, c.organization_id) for c in rows(session, ContactChannel)}
    assert owners == {SAM: (prospect.contact_id, None), OFFICE: (None, university.id)}
    office = rows(session, Evidence, Evidence.contact_channel_id.is_not(None))
    linked = [e for e in office if e.opportunity_id == opportunity.id]
    assert [(e.source_url, e.excerpt) for e in linked] == [(GROUP, f"Write to {OFFICE}.")]


def test_office_channels_whatever_type_claude_gave(onboarded: TestClient, session: Session) -> None:
    phone = {"type": "business_phone", "value": "+44 20 7946 0123", "source_url": GROUP,
             "excerpt": "Call +44 20 7946 0123."}  # fmt: skip
    ways = [own(OFFICE, GROUP), page(f"{GROUP}/join"), page(f"{GROUP}/contact", "contact_form")]
    (report,) = import_professors(onboarded, professor(channels=[*ways, phone]))
    found = eligibility(onboarded, report["prospect_id"])
    assert [(c["value"], c["rank_label"]) for c in found["channels"]] == [
        (SAM, "Professor or group leader"),
        (OFFICE, "Office address"),
        (f"{GROUP}/join", "Application page"),
        (f"{GROUP}/contact", "Contact form"),
        ("+44 20 7946 0123", "Other"),
    ]
    (stored,) = rows(session, ContactChannel, ContactChannel.value == OFFICE)
    assert stored.channel_type == ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL
    assert stored.contact_id is None


def test_an_unverified_office_address_is_never_published(
    onboarded: TestClient, session: Session
) -> None:
    unclear = email(OFFICE, GROUP, type="unverified_email")
    (report,) = import_professors(onboarded, professor(channels=[unclear]))
    assert values(eligibility(onboarded, report["prospect_id"])) == [SAM]
    stored = rows(session, ContactChannel, ContactChannel.value == OFFICE)
    assert all(c.channel_type == ChannelType.UNVERIFIED_EMAIL for c in stored)


def test_two_professors_one_university(onboarded: TestClient, session: Session) -> None:
    first, second = import_professors(onboarded, professor(), other_professor())
    assert [r["outcome"] for r in (first, second)] == ["imported", "imported"]
    assert (first["warnings"], second["warnings"]) == ([], [])
    (university,) = rows(session, Organization, Organization.parent_id.is_(None))
    assert [(g.name, g.parent_id) for g in groups(session)] == [
        ("Data Systems Group", university.id),
        ("Robotics Group", university.id),
    ]
    expected = (
        (first, "Sam Sample", SAM, ROBIN, GROUP),
        (second, "Robin Sample", ROBIN, SAM, ROBOTICS),
    )
    for report, name, mine, theirs, office_page in expected:
        found = eligibility(onboarded, report["prospect_id"])
        assert values(found) == [mine, OFFICE]
        assert suggested(found) == mine and found["greets"] == name
        assert found["people"] == []
        # The whole page of the prospect knows nothing about the other one.
        detail = onboarded.get(f"/api/prospects/{report['prospect_id']}").json()
        text = json.dumps(detail)
        assert theirs not in text
        other = "Robin" if name.startswith("Sam") else "Sam Sample"
        assert other not in text
        (office,) = detail["channels"]
        assert [e["source_url"] for e in office["evidence"]] == [office_page]
    (office,) = rows(session, ContactChannel, ContactChannel.value == OFFICE)
    links = rows(session, Evidence, Evidence.contact_channel_id == office.id,
                 Evidence.opportunity_id.is_not(None))  # fmt: skip
    assert [e.opportunity_id for e in links] == [p.opportunity_id for p in prospects(session)]


def test_university_channel_without_a_link_is_hidden(
    onboarded: TestClient, session: Session
) -> None:
    import_items(onboarded, [research_item(channels=[email(f"jobs@{HOST}", SITE)])],
                 agent="research_hunter")  # fmt: skip
    (report, _) = import_professors(
        onboarded, professor(), other_professor(channels=[page(f"{ROBOTICS}/join")])
    )
    assert values(eligibility(onboarded, report["prospect_id"])) == [SAM, OFFICE]
    detail = onboarded.get(f"/api/prospects/{report['prospect_id']}").json()
    assert [c["value"] for c in detail["channels"]] == [OFFICE]


@pytest.mark.parametrize(
    "group",
    [None, {"name": "Example University", "url": SITE}, {"name": "Research Group", "url": GROUP}],
)
def test_professor_without_a_named_group(
    onboarded: TestClient, session: Session, group: dict[str, str] | None
) -> None:
    """A name that every group could have would throw professors together."""
    import_professors(onboarded, professor(group=group), other_professor(group=group))
    assert [(g.name, g.website_url) for g in groups(session)] == [
        ("Sam Sample", PROFILE),
        ("Robin Sample", ROBIN_PROFILE),
    ]
    row = onboarded.get("/api/prospects").json()["items"][-1]
    assert row["organization_name"] == "Sam Sample, Example University"


def test_a_legal_form_does_not_make_two_groups_one(onboarded: TestClient, session: Session) -> None:
    """AG is a legal form of companies, but at a university it is an "Arbeitsgruppe"."""
    first = professor(group={"name": "Example Lab", "url": GROUP})
    second = other_professor(group={"name": "Example Lab AG", "url": ROBOTICS})
    assert [r["outcome"] for r in import_professors(onboarded, first, second)] == ["imported"] * 2
    assert len(groups(session)) == 2


def test_general_address_of_the_university_comes_last(onboarded: TestClient) -> None:
    general = email("info@uni.example.org", SITE)
    central = email("jobs@uni.example.org", SITE)
    telling = email("dbis-office@uni.example.org", GROUP)
    form = page(f"{GROUP}/contact", "contact_form")
    item = professor(contacts=[sam()], channels=[general, central, form, telling])
    (report,) = import_professors(onboarded, item)
    found = eligibility(onboarded, report["prospect_id"])
    assert [(c["value"], c["rank_label"]) for c in found["channels"]] == [
        ("dbis-office@uni.example.org", "Office address"),
        (f"{GROUP}/contact", "Contact form"),
        ("info@uni.example.org", "Other"),
        ("jobs@uni.example.org", "Other"),
    ]
    assert suggested(found) == "dbis-office@uni.example.org"

    alone = other_professor(contacts=[robin()], channels=[general])
    (report,) = import_professors(onboarded, alone)
    found = eligibility(onboarded, report["prospect_id"])
    assert values(found) == ["info@uni.example.org"]
    assert suggested(found) is None and found["status"] == "eligible"


# --- found again ----------------------------------------------------------------------------


def test_same_address_in_a_renamed_group_is_a_duplicate(
    onboarded: TestClient, session: Session
) -> None:
    (first,) = import_professors(onboarded, professor())
    moved = f"https://{HOST}/staff/sample"
    renamed = professor(
        url=moved,
        group={"name": "Chair of Databases", "url": f"https://{HOST}/databases"},
        contacts=[sam(own(SAM, moved), full_name="Prof. Dr. Sam Sample", source_url=moved,
                      excerpt="Prof. Dr. Sam Sample")],
        evidence=[PROOF[0], proof(moved, "Research topics: databases")],
        channels=[page(f"{GROUP}/join")],
    )  # fmt: skip
    (second,) = import_professors(onboarded, renamed)
    assert (second["outcome"], second["reason"]) == ("duplicate", KNOWN)
    assert second["prospect_id"] == first["prospect_id"] and second["warnings"] == []
    assert [g.name for g in groups(session)] == ["Data Systems Group"]
    assert [c.full_name for c in rows(session, Contact)] == ["Sam Sample"]
    assert len(rows(session, Opportunity)) == 1
    # Nothing is lost, and the new page is added.
    found = eligibility(onboarded, first["prospect_id"])
    assert values(found) == [SAM, OFFICE, f"{GROUP}/join"]


def test_same_profile_page_is_a_duplicate_in_every_campaign(
    onboarded: TestClient, session: Session
) -> None:
    (first,) = import_professors(onboarded, professor())
    url = f"/api/prospects/{first['prospect_id']}"
    assert onboarded.patch(url, json={"status": "archived"}).status_code == 200
    body = {"name": "Second search", "kind": "professor"}
    campaign = onboarded.post("/api/campaigns", json=body).json()["id"]
    address = f"s.sample@{HOST}"
    again = professor(
        url=f"{PROFILE}/?utm_source=x",
        evidence=[PROOF[0], proof(f"{PROFILE}/?utm_source=x")],
        group={"name": "Databases", "url": GROUP},
        contacts=[sam(own(address))],
    )
    (second,) = import_professors(onboarded, again, campaign_id=campaign)
    assert (second["outcome"], second["prospect_id"]) == ("duplicate", first["prospect_id"])
    assert len(prospects(session)) == len(groups(session)) == 1
    assert values(eligibility(onboarded, first["prospect_id"])) == [SAM, address, OFFICE]


def test_same_group_name_is_a_duplicate(onboarded: TestClient, session: Session) -> None:
    (first,) = import_professors(onboarded, professor())
    page_ = f"https://{HOST}/staff/7"
    again = professor(
        url=page_,
        evidence=[PROOF[0], proof(page_)],
        group={"name": "DATA SYSTEMS GROUP", "url": f"{GROUP}/home"},
        contacts=[sam()],
    )
    (second,) = import_professors(onboarded, again)
    assert (second["outcome"], second["prospect_id"]) == ("duplicate", first["prospect_id"])
    # The same name at another university is another group.
    beta = "https://www.beta.example.org"
    elsewhere = professor(
        organization={**UNIVERSITY, "name": "Beta University", "website": beta},
        url=f"{beta}/sample",
        evidence=[PROOF[0], proof(f"{beta}/sample")],
        contacts=[sam(own("sam.sample@beta.example.org", beta))],
        channels=[],
    )
    (third,) = import_professors(onboarded, elsewhere)
    assert third["outcome"] == "imported"
    assert len(prospects(session)) == 2


def test_newer_work_replaces_the_stored_one(onboarded: TestClient, session: Session) -> None:
    old = professor(signal={**SIGNAL, "year": YEAR - 1})
    import_professors(onboarded, old)
    newer = {"type": "project", "title": "Plans for everybody",
             "url": "https://funder.example.org/plans", "year": YEAR}  # fmt: skip
    item = professor(title="Shared query plans", signal=newer,
                     evidence=[*PROOF, proof(newer["url"], "A project about plans.")])  # fmt: skip
    import_professors(onboarded, item)
    (prospect,) = prospects(session)
    assert prospect.opportunity.title == "Shared query plans"
    assert read_signal(prospect.opportunity).title == "Plans for everybody"
    import_professors(onboarded, old)  # older again
    (prospect,) = prospects(session)
    assert read_signal(prospect.opportunity).title == "Plans for everybody"
    sources = session.scalars(sa.select(Evidence.source_url).where(own_evidence(prospect))).all()
    assert sorted(sources) == sorted([WORK, PROFILE, newer["url"]])


def test_group_without_a_prospect_gets_its_page_back(
    onboarded: TestClient, session: Session
) -> None:
    """After the profile was deleted, the pages found before are still stored."""
    import_professors(onboarded, professor())
    session.execute(sa.delete(Prospect))
    session.commit()
    (report,) = import_professors(onboarded, professor())
    assert report["outcome"] == "imported"
    assert len(rows(session, Opportunity)) == len(groups(session)) == 1
    session.execute(sa.delete(Prospect))
    session.commit()
    (report,) = import_professors(onboarded, colleague())
    assert report["outcome"] == "imported"
    (prospect,) = prospects(session)
    assert prospect.contact.full_name == "Robin Sample"
    assert read_signal(prospect.opportunity).title == "Walking robots"


# --- professors who are not the same --------------------------------------------------------


def test_two_professors_on_one_list_page(onboarded: TestClient, session: Session) -> None:
    """The agent is told not to give a list, but if it does, the page is not the person."""
    people = f"https://{HOST}/people"
    items = [
        professor(url=f"{people}#sam", evidence=[PROOF[0], proof(people)], group=None),
        other_professor(url=f"{people}#robin", group=None,
                        evidence=[proof(ROBIN_WORK), proof(people)]),
    ]  # fmt: skip
    reports = import_professors(onboarded, *items)
    assert [r["outcome"] for r in reports] == ["imported", "imported"]
    assert [p.contact.full_name for p in prospects(session)] == ["Sam Sample", "Robin Sample"]
    again = import_professors(onboarded, *items)
    assert [(r["outcome"], r["prospect_id"]) for r in again] == [
        ("duplicate", r["prospect_id"]) for r in reports
    ]
    twice = import_professors(onboarded, items[0], items[0])
    assert twice[1]["reason"] == "Listed twice in this result."


def test_an_office_address_given_to_two_professors(onboarded: TestClient, session: Session) -> None:
    """The same address does not make two people one."""
    reports = import_professors(
        onboarded,
        professor(contacts=[sam(own(OFFICE))], channels=[]),
        other_professor(
            contacts=[robin(own(OFFICE, ROBIN_PROFILE), own(ROBIN, ROBIN_PROFILE))], channels=[]
        ),
    )
    assert [r["outcome"] for r in reports] == ["imported", "imported"]
    assert len(reports[1]["warnings"]) == 1
    assert "already recorded for someone else" in reports[1]["warnings"][0]
    assert [p.contact.full_name for p in prospects(session)] == ["Sam Sample", "Robin Sample"]
    assert values(eligibility(onboarded, reports[1]["prospect_id"])) == [ROBIN]


def test_address_of_another_professor_as_an_office(onboarded: TestClient) -> None:
    import_professors(onboarded, professor())
    (report,) = import_professors(onboarded, other_professor(channels=[email(SAM, ROBOTICS)]))
    assert len(report["warnings"]) == 1
    assert values(eligibility(onboarded, report["prospect_id"])) == [ROBIN]


def test_office_that_turns_out_to_be_another_professor(onboarded: TestClient) -> None:
    """Robin's page named an address of Sam. Since Sam is stored with it, it is nobody's office."""
    (first,) = import_professors(onboarded, other_professor(channels=[email(DBIS, ROBOTICS)]))
    assert values(eligibility(onboarded, first["prospect_id"])) == [ROBIN, DBIS]
    (second,) = import_professors(onboarded, professor(contacts=[sam(own(DBIS))]))
    assert second["warnings"] == [
        "An address is no longer shown for Robotics Group, because it belongs to Sam Sample."
    ]
    assert values(eligibility(onboarded, second["prospect_id"])) == [DBIS, OFFICE]
    assert values(eligibility(onboarded, first["prospect_id"])) == [ROBIN]
    row = onboarded.get("/api/prospects", params={"q": "robotics"}).json()["items"][0]
    assert row["eligibility_status"] == "eligible"


def test_own_address_repeated_as_the_office(onboarded: TestClient) -> None:
    (report,) = import_professors(onboarded, professor(channels=[email(SAM, GROUP)]))
    assert report["warnings"] == []
    found = eligibility(onboarded, report["prospect_id"])
    assert [(c["value"], c["contact_name"]) for c in found["channels"]] == [(SAM, "Sam Sample")]


def test_office_address_that_turns_out_to_be_the_professors(onboarded: TestClient) -> None:
    (report,) = import_professors(
        onboarded, professor(contacts=[sam()], channels=[email(DBIS, GROUP)])
    )
    import_professors(onboarded, professor(contacts=[sam(own(DBIS))]))
    found = eligibility(onboarded, report["prospect_id"])
    assert [(c["value"], c["contact_name"]) for c in found["channels"]] == [
        (DBIS, "Sam Sample"),
        (OFFICE, None),
    ]


@pytest.mark.parametrize("stored_group", [None, {"name": "Data Systems Group", "url": GROUP}])
def test_another_professor_with_the_same_name(
    onboarded: TestClient, session: Session, stored_group: dict[str, str] | None
) -> None:
    import_professors(onboarded, professor(group=stored_group))
    before = state(session)
    page_ = "https://physics.uni.example.org/sample"
    namesake = professor(
        group=None,
        url=page_,
        evidence=[PROOF[0], proof(page_, "Research topics: stars")],
        organization={**UNIVERSITY, "description": "Another text."},
        contacts=[sam(own("sample@physics.uni.example.org", page_), source_url=page_)],
    )
    (report,) = import_professors(onboarded, namesake)
    assert (report["outcome"], report["reason"]) == ("rejected", NAMESAKE)
    assert state(session) == before
    # A group of their own does not prove that this is somebody else: Sam may have moved.
    namesake["group"] = {"name": "Physics of Stars", "url": page_}
    (report,) = import_professors(onboarded, namesake)
    assert (report["outcome"], report["reason"]) == ("rejected", NAMESAKE)
    assert state(session) == before


def test_second_professor_of_a_group(onboarded: TestClient, session: Session) -> None:
    (first,) = import_professors(onboarded, professor(signal={**SIGNAL, "year": YEAR - 1}))
    (second,) = import_professors(onboarded, colleague(channels=[page(f"{GROUP}/join")]))
    assert (second["outcome"], second["prospect_id"]) == ("duplicate", first["prospect_id"])
    (prospect,) = prospects(session)
    # Robin's newer work is not Sam's.
    assert prospect.contact.full_name == "Sam Sample"
    assert prospect.opportunity.title == "Query planning for shared databases"
    assert read_signal(prospect.opportunity).title == "Learned query plans"
    assert prospect.opportunity.description == professor()["summary"]
    found = eligibility(onboarded, prospect.id)
    assert values(found) == [SAM, ROBIN, OFFICE, f"{GROUP}/join"]
    assert suggested(found) == SAM and found["greets"] == "Sam Sample"
    # What proves Robin's work is stored with Robin and is never text for Sam.
    texts = session.scalars(sa.select(Evidence).where(own_evidence(prospect))).all()
    assert {e.source_url for e in texts} == {WORK, PROFILE}
    detail = onboarded.get(f"/api/prospects/{prospect.id}").json()
    assert {e["source_url"] for e in detail["evidence"]} == {WORK, PROFILE}
    assert detail["evidence_count"] == len(detail["evidence"]) == 2
    people = {c["full_name"]: c for c in detail["contacts"]}
    assert ROBIN_WORK in {e["source_url"] for e in people["Robin Sample"]["evidence"]}
    # Robin also leads a group. The address must not hide it behind Sam's.
    (third,) = import_professors(onboarded, other_professor())
    assert third["outcome"] == "imported"
    assert [p.contact.full_name for p in prospects(session)] == ["Sam Sample", "Robin Sample"]


def test_the_main_contact_is_first_whoever_was_stored_first(
    onboarded: TestClient, session: Session
) -> None:
    """Robin comes first in the item, but the profile page and the work are Sam's."""
    both = [robin(own(ROBIN, ROBIN_PROFILE)), sam(own(SAM))]
    (report,) = import_professors(onboarded, professor(contacts=both))
    (prospect,) = prospects(session)
    assert prospect.contact.full_name == "Sam Sample"
    found = eligibility(onboarded, report["prospect_id"])
    assert values(found) == [SAM, ROBIN, OFFICE]
    assert suggested(found) == SAM and found["greets"] == "Sam Sample"


def test_restriction_of_the_group_counts_for_everybody(
    onboarded: TestClient, session: Session
) -> None:
    quote = "Please do not send unsolicited applications."
    strict = {"application_policy": "no_unsolicited", "application_policy_quote": quote,
              "application_policy_url": GROUP}  # fmt: skip
    (report,) = import_professors(onboarded, professor())
    import_professors(onboarded, colleague(**strict))
    (prospect,) = prospects(session)
    assert prospect.opportunity.application_policy_quote == quote
    assert eligibility(onboarded, report["prospect_id"])["status"] == "ineligible"
    welcome = {**strict, "application_policy": "email_ok", "application_policy_quote": "Write!"}
    import_professors(onboarded, colleague(**welcome))
    assert prospects(session)[0].opportunity.application_policy == "no_unsolicited"


# --- the university is known already --------------------------------------------------------


def test_company_with_the_same_name_as_a_group(onboarded: TestClient, session: Session) -> None:
    import_professors(onboarded, professor())
    (group,) = groups(session)
    name = {"name": "Data Systems Group", "website": "https://dsg.example.com", "country": "DE"}
    job = make_item(organization={**name, "website": None}, contacts=[], channels=[])
    import_items(onboarded, [job])
    import_startups(onboarded, startup(organization=name, contacts=[],
                                       channels=[email("jobs@dsg.example.com")]))  # fmt: skip
    for kind in (ProspectKind.JOB, ProspectKind.STARTUP):
        (prospect,) = prospects(session, kind)
        assert prospect.organization_id != group.id
        assert prospect.organization.parent_id is None
    assert len(groups(session)) == 1 and groups(session)[0].domain is None


def test_known_university_is_used(onboarded: TestClient, session: Session) -> None:
    import_items(onboarded, [research_item()], agent="research_hunter")
    subdomain = {**UNIVERSITY, "website": f"https://{HOST}", "org_type": "company"}
    other_name = {**UNIVERSITY, "name": "Uni Example"}
    import_professors(
        onboarded, professor(organization=other_name), other_professor(organization=subdomain)
    )
    (university,) = rows(session, Organization, Organization.parent_id.is_(None))
    assert university.name == "Example University" and university.domain == "uni.example.org"
    assert [g.parent_id for g in groups(session)] == [university.id] * 2


def test_new_university_without_a_type(onboarded: TestClient, session: Session) -> None:
    organization = {key: value for key, value in UNIVERSITY.items() if key != "org_type"}
    import_professors(onboarded, professor(organization=organization))
    (university,) = rows(session, Organization, Organization.parent_id.is_(None))
    assert university.org_type == OrganizationType.UNIVERSITY


POSITION_CONTACT = {
    "source_url": "https://jobs.uni.example.org/doctorate-databases",
    "excerpt": f"Questions: Sam Sample, {SAM}",
    "role_title": None,
}


@pytest.mark.parametrize(
    "known",
    [
        # With the address, by name only, and as an address without a person.
        {"contacts": [sam(own(SAM, SITE), **POSITION_CONTACT)]},
        {"contacts": [sam(**POSITION_CONTACT)]},
        {"channels": [own(SAM, SITE)]},
    ],
)
def test_professor_known_from_an_advertised_position(
    onboarded: TestClient, session: Session, known: dict[str, Any]
) -> None:
    (older,) = import_items(onboarded, [research_item(**known)], agent="research_hunter")
    before = state(session)
    listed = ways(onboarded, older)
    detail = onboarded.get(f"/api/prospects/{older}").json()

    (report,) = import_professors(onboarded, professor())
    assert (report["outcome"], report["warnings"]) == ("imported", [])
    found = eligibility(onboarded, report["prospect_id"])
    assert [(c["value"], c["contact_name"]) for c in found["channels"]] == [
        (SAM, "Sam Sample"),
        (OFFICE, None),
    ]
    assert suggested(found) == SAM and found["greets"] == "Sam Sample"
    page_ = onboarded.get(f"/api/prospects/{report['prospect_id']}").json()
    (contact,) = page_["contacts"]
    assert [c["value"] for c in contact["channels"]] == [SAM]
    assert [e["source_url"] for e in contact["channels"][0]["evidence"]] == [PROFILE]

    # Nothing has changed for the older prospect, and no row was moved.
    after = state(session)
    for table, stored in before.items():
        if table == "contact_channels" or table == "contacts" or table == "evidence":
            assert after[table][: len(stored)] == stored
    assert ways(onboarded, older) == listed
    now = onboarded.get(f"/api/prospects/{older}").json()
    assert {**now, "score": None} == {**detail, "score": None}

    draft = write_to(onboarded, prospects(session)[0], SAM)
    assert draft.status_code == 201, draft.text
    assert draft.json()["body"].startswith("Dear Professor Sam Sample,")


@pytest.mark.parametrize("owner", ["contacts", "channels"])
def test_address_that_was_stored_as_unverified(
    onboarded: TestClient, session: Session, owner: str
) -> None:
    """The professor's page prints it, which proves it for the older prospects too."""
    value = SAM if owner == "contacts" else OFFICE
    unclear = email(value, SITE, type="unverified_email")
    people = [sam(unclear, **POSITION_CONTACT)]
    known = {"contacts": people} if owner == "contacts" else {"channels": [unclear]}
    (older,) = import_items(onboarded, [research_item(**known)], agent="research_hunter")
    listed = ways(onboarded, older)
    (report,) = import_professors(onboarded, professor())
    assert report["warnings"] == []
    assert [way[0] for way in ways(onboarded, older)] == [way[0] for way in listed]
    for prospect_id in (older, report["prospect_id"]):
        assert by_value(eligibility(onboarded, prospect_id))[value]["status"] == "eligible"
    assert values(eligibility(onboarded, report["prospect_id"])) == [SAM, OFFICE]


@pytest.mark.parametrize(
    "known",
    [
        {"contacts": [sam(own(SAM, SITE), **POSITION_CONTACT)]},
        {"channels": [own(SAM, SITE)]},
        {"channels": [email(OFFICE, SITE)]},
        {"contacts": [person("Kim Example", "Coordinator", channels=[own(OFFICE, SITE)])]},
    ],
)
def test_advertised_positions_are_stored_as_before(
    onboarded: TestClient, session: Session, known: dict[str, Any]
) -> None:
    """A professor who was found first takes nothing away from an advertised position."""
    import_professors(onboarded, professor())
    run = new_run(onboarded, "research_hunter")
    (report,) = import_into(onboarded, run, research_item(**known))
    assert (report["outcome"], report["warnings"]) == ("imported", [])
    found = eligibility(onboarded, report["prospect_id"])
    (channel,) = found["channels"]
    assert channel["value"] in (SAM, OFFICE) and channel["status"] == "eligible"
    names = [c["full_name"] for c in known.get("contacts", [])]
    assert channel["contact_name"] == next(iter(names), None)
    # And nothing changes for the professor.
    (prospect,) = prospects(session)
    assert values(eligibility(onboarded, prospect.id)) == [SAM, OFFICE]


def test_office_channels_are_only_shown_for_the_professors(
    onboarded: TestClient, session: Session
) -> None:
    (older,) = import_items(onboarded, [research_item()], agent="research_hunter")
    listed, found = ways(onboarded, older), onboarded.get(f"/api/prospects/{older}").json()
    evidence = onboarded.get("/api/evidence", params={"prospect_id": older}).json()
    import_professors(onboarded, professor(), other_professor())
    after = onboarded.get("/api/evidence", params={"prospect_id": older}).json()
    assert after == evidence
    (newer,) = import_into(
        onboarded, new_run(onboarded, "research_hunter"), research_item(posting="second")
    )
    assert ways(onboarded, older) == listed
    assert onboarded.get(f"/api/prospects/{older}").json()["channels"] == found["channels"] == []
    assert eligibility(onboarded, newer["prospect_id"])["channels"] == []
    query = {"has_contact": True, "kind": "research"}
    assert onboarded.get("/api/prospects", params=query).json()["items"] == []
    mine = prospects(session)[0]
    about = onboarded.get("/api/evidence", params={"prospect_id": mine.id}).json()["items"]
    assert GROUP in {row["source_url"] for row in about}
    assert ROBOTICS not in {row["source_url"] for row in about}
    assert {row["supports"]["prospect_id"] for row in about} == {mine.id}


# --- the do-not-contact list ----------------------------------------------------------------


def test_person_on_the_list_stays_there_in_the_group(
    onboarded: TestClient, session: Session
) -> None:
    """Research Hunter stored the person at the university, and the user listed them there."""
    known = research_item(contacts=[sam(**POSITION_CONTACT)])
    import_items(onboarded, [known], agent="research_hunter")
    do_not_contact(onboarded, session, "Sam Sample")
    first, second = import_professors(onboarded, professor(), other_professor())
    found = eligibility(onboarded, first["prospect_id"])
    assert found["status"] == "ineligible" and found["greets"] is None
    # The entry is on the person at the university. This one has the same name.
    assert [c["reasons"] for c in found["channels"]] == [[CAN_BE.format("Sam Sample")]] * 2
    assert eligibility(onboarded, second["prospect_id"])["status"] == "eligible"


def test_professor_on_the_list_stays_there_at_the_university(
    onboarded: TestClient, session: Session
) -> None:
    import_professors(onboarded, professor())
    do_not_contact(onboarded, session, "Sam Sample")
    known = research_item(contacts=[sam(own(SAM, SITE), **POSITION_CONTACT)])
    (report,) = import_into(onboarded, new_run(onboarded, "research_hunter"), known)
    (channel,) = eligibility(onboarded, report["prospect_id"])["channels"]
    assert (channel["status"], channel["reasons"]) == ("ineligible", [LISTED])


# --- demo data ------------------------------------------------------------------------------


def test_demo_and_real_professors_are_apart(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    def as_demo(run: dict[str, Any]) -> dict[str, Any]:
        session.get(ResearchRun, run["id"]).is_demo = True
        session.commit()
        return run

    (demo,) = import_into(onboarded, as_demo(professor_run(onboarded)), professor())
    (real,) = import_professors(onboarded, professor())
    assert (demo["outcome"], real["outcome"]) == ("imported", "imported")
    first, second = prospects(session)
    assert (first.is_demo, second.is_demo) == (True, False)
    assert first.opportunity.url_normalized == f"professor:demo:{PROFILE}"
    assert first.organization.parent_id != second.organization.parent_id
    assert (first.organization.parent.is_demo, second.organization.parent.is_demo) == (True, False)
    again = as_demo(professor_run(onboarded))
    (again_demo,) = import_into(onboarded, again, professor())
    assert again_demo["prospect_id"] == demo["prospect_id"]
    remove_demo(session, app_paths)
    assert [p.id for p in prospects(session)] == [real["prospect_id"]]


# --- texts ----------------------------------------------------------------------------------


def test_links_of_channels_are_never_text(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    evidence = [*PROOF, proof(GROUP, f"Databases for many users. Write to {OFFICE} or {SAM}.")]
    first, _ = import_professors(onboarded, professor(evidence=evidence), other_professor())
    prospect = session.get(Prospect, first["prospect_id"])
    found = session.scalars(sa.select(Evidence).where(own_evidence(prospect))).all()
    assert {e.source_url for e in found} == {WORK, PROFILE, GROUP}
    run = start_run(onboarded, prospect, OFFICE)
    text = shown(app_paths, run)
    assert "Databases for many users." in text
    assert OFFICE not in text and SAM not in text
    assert "Robin" not in text and "obot" not in text


def test_stored_text_for_a_resume_has_no_address(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    long = "Databases for many users are what we study every day. " * 5
    evidence = [*PROOF, proof(GROUP, f"{long} Write to {OFFICE} or cs-office at {HOST}.")]
    (report,) = import_professors(onboarded, professor(evidence=evidence))
    started = onboarded.post(f"/api/prospects/{report['prospect_id']}/resumes")
    assert started.status_code == 201, started.text
    (snapshot,) = rows(session, PostingSnapshot)
    assert snapshot.method == "stored"
    assert "Databases for many users" in snapshot.text
    assert "@" not in snapshot.text and "cs-office" not in snapshot.text


def test_message_to_the_second_professor(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    """Sam's work must not be called Robin's."""
    import_professors(onboarded, professor(), colleague())
    (prospect,) = prospects(session)
    rule = "is not the recipient's own"
    to_robin = task_of(app_paths, start_run(onboarded, prospect, ROBIN))
    assert to_robin["recipient"]["greeting"] == "Guten Tag Prof. Robin Sample," or to_robin[
        "recipient"
    ]["greeting"].endswith("Professor Robin Sample,")
    assert len([text for text in to_robin["rules"] if rule in text]) == 1
    (run,) = rows(session, ResearchRun, ResearchRun.agent == ResearchAgent.EMAIL_WRITER)
    assert onboarded.post(f"/api/research/runs/{run.id}/cancel").status_code == 200
    for value in (SAM, OFFICE):
        started = start_run(onboarded, prospect, value)
        assert not any(rule in text for text in task_of(app_paths, started)["rules"])
        assert onboarded.post(f"/api/research/runs/{started['id']}/cancel").status_code == 200

    draft = write_to(onboarded, prospect, ROBIN).json()
    assert draft["body"].startswith("Dear Professor Robin Sample,")
    assert "Your group works with Python, which I also use." in draft["body"]
    assert "You work with" not in draft["body"]
    (stored,) = rows(session, Draft)
    cited = rows(session, Evidence, Evidence.id.in_(stored.evidence_ids))
    assert ROBIN_WORK not in {e.source_url for e in cited}


# --- tools and lists ------------------------------------------------------------------------


def test_group_tools(onboarded: TestClient, session: Session, fake_web: FakeWeb) -> None:
    import_professors(onboarded, professor())
    (group,) = groups(session)
    parent_id, url = group.parent_id, f"/api/organizations/{group.id}"
    enable(onboarded, "websites")
    enable(onboarded, "hunter", cap=10, api_key=FAKE_KEY)
    refused = (
        onboarded.post(f"{url}/scan-website"),
        onboarded.put(f"{url}/website", json={"url": "https://dsg.example.org"}),
        onboarded.post(f"{url}/hunter"),
    )
    for response in refused:
        assert (response.status_code, response.json().get("detail")) == (422, NO_TOOLS)
    assert fake_web.requests == []
    (group,) = groups(session)
    assert (group.website_url, group.domain) == (GROUP, None)

    # The register knows the university, not the group.
    (parent,) = rows(session, Organization, Organization.id == parent_id)
    parent.name = "Cargoline Example Ltd"
    session.commit()
    serve_companies_house(fake_web)
    enable(onboarded, "companies_house", api_key=FAKE_KEY)
    body = {"source": "companies_house"}
    found = onboarded.post(f"{url}/registry/search", json=body).json()
    assert "Cargoline" in fake_web.urls()[0]
    assert found["candidates"][0]["name_matches"] is True
    linked = onboarded.post(f"{url}/registry/link", json={**body, "registry_id": "01234567"})
    assert linked.status_code == 200, linked.text
    session.expire_all()
    assert session.get(Organization, parent_id).registry_id == "01234567"
    assert session.get(Organization, group.id).registry_id is None
    assert [c.full_name for c in rows(session, Contact, Contact.organization_id == group.id)] == [
        "Sam Sample"
    ]
    # The page of the prospect shows whose record it is.
    (prospect,) = prospects(session)
    shown_ = onboarded.get(f"/api/prospects/{prospect.id}").json()["organization"]
    assert shown_["parent_name"] == "Cargoline Example Ltd"
    assert (shown_["registry_id"], shown_["registry_status"]) == ("01234567", "active")
    assert len(shown_["evidence"]) == 1


def test_search_and_label(onboarded: TestClient, session: Session) -> None:
    import_items(onboarded, [make_item()])
    import_professors(onboarded, professor(), other_professor())
    label = "Data Systems Group, Example University"

    def found(text: str) -> list[str]:
        items = onboarded.get("/api/prospects", params={"q": text}).json()["items"]
        return sorted(row["organization_name"] for row in items)

    assert found("Example University") == [label, "Robotics Group, Example University"]
    assert found(label) == [label]
    assert found("robotics") == ["Robotics Group, Example University"]
    assert found("acme") == ["Acme Example GmbH"]

    prospect = prospects(session)[0]
    detail = onboarded.get(f"/api/prospects/{prospect.id}").json()
    assert detail["organization_name"] == label
    organization = detail["organization"]
    assert (organization["name"], organization["parent_name"]) == (
        "Data Systems Group", "Example University",
    )  # fmt: skip
    (job,) = prospects(session, ProspectKind.JOB)
    detail = onboarded.get(f"/api/prospects/{job.id}").json()
    assert detail["organization"]["parent_name"] is None

    draft = write_to(onboarded, prospect, SAM).json()
    assert draft["organization_name"] == label
    exported = onboarded.get("/api/exports/prospects.csv", params={"kind": "professor"})
    table = csv.DictReader(io.StringIO(exported.content.decode("utf-8-sig")))
    assert label in {row["Organization"] for row in table}
    body = onboarded.get("/api/exports/prospects.json", params={"kind": "professor"}).json()
    assert label in {row["organization_name"] for row in body["prospects"]}


def test_tracker_label(onboarded: TestClient, session: Session) -> None:
    import_professors(onboarded, professor())
    (prospect,) = prospects(session)
    prospect.follow_up_at = datetime(YEAR, 1, 1, tzinfo=UTC)
    session.commit()
    (row,) = onboarded.get("/api/tracker").json()
    assert row["organization_name"] == "Data Systems Group, Example University"


def test_register_data_counts_for_the_group_score(onboarded: TestClient, session: Session) -> None:
    import_professors(onboarded, professor())

    def reasons() -> tuple[int, list[str]]:
        session.expire_all()
        (prospect,) = prospects(session)
        scoring.rescore(session, prospect_ids=[prospect.id])
        session.commit()
        criteria = {c["key"]: c for c in prospect.score_breakdown["criteria"]}
        return prospect.score_total, criteria["evidence"]["reasons"]

    total, before = reasons()
    listed = "The organization is listed in an official register."
    assert listed not in before
    (university,) = rows(session, Organization, Organization.parent_id.is_(None))
    university.registry_source, university.registry_id = "ror", "0abcdef12"
    session.commit()
    better, after = reasons()
    assert listed in after and better > total


def test_links_do_not_count_as_sources(onboarded: TestClient, session: Session) -> None:
    """A page that only shows an address says nothing about the work."""
    away = "https://office.example.com/contact"
    import_professors(onboarded, professor(channels=[]))
    before = prospects(session)[0].score_breakdown["criteria"]
    import_professors(onboarded, professor(channels=[email(OFFICE, away)]))
    prospect = prospects(session)[0]
    assert prospect.score_breakdown["criteria"] == before
    row = onboarded.get("/api/prospects").json()["items"][0]
    assert row["evidence_count"] == 2


def test_colleague_named_twice_in_one_result(onboarded: TestClient, session: Session) -> None:
    """What the first items stored must count for the later ones, before anything is saved."""
    quiet = [robin()]
    english = f"{ROBIN_PROFILE}/en"
    both = [proof(ROBIN_WORK), proof(ROBIN_PROFILE), proof(english)]
    reports = import_professors(
        onboarded,
        professor(),
        colleague(contacts=quiet, evidence=both),
        colleague(contacts=quiet, url=english, evidence=both),
        other_professor(contacts=quiet, group=None, url=f"{ROBOTICS}/head",
                        evidence=[proof(ROBIN_WORK), proof(f"{ROBOTICS}/head")]),
    )  # fmt: skip
    # The third names the group as well. Of the fourth nobody can tell who it is.
    assert [(r["outcome"], r["reason"]) for r in reports] == [
        ("imported", None),
        ("duplicate", KNOWN),
        ("duplicate", KNOWN),
        ("rejected", NAMESAKE),
    ]
    assert len(groups(session)) == 1


def test_short_name_that_fits_two_leaders(onboarded: TestClient, session: Session) -> None:
    """Sara's newer work must not become Sam's because the page says "S. Sample"."""
    sara = person("Sara Sample", "Professor", source_url=GROUP)
    import_professors(onboarded, professor(contacts=[sam(own(SAM)), sara],
                                           signal={**SIGNAL, "year": YEAR - 1}))  # fmt: skip
    before = state(session)
    short = colleague(contacts=[robin(full_name="S. Sample", excerpt="S. Sample")])
    (report,) = import_professors(onboarded, short)
    assert (report["outcome"], report["reason"]) == ("rejected", NAMESAKE)
    assert state(session) == before
    # With Sam's address it is Sam.
    (report,) = import_professors(
        onboarded, professor(contacts=[sam(own(SAM), full_name="S. Sample", excerpt="S. Sample")])
    )
    assert report["warnings"] == []
    assert read_signal(prospects(session)[0].opportunity).known_year == YEAR
    names = [c.full_name for c in rows(session, Contact)]
    assert names == ["Sam Sample", "Sara Sample"]


def test_result_with_every_kind_of_repeat_never_breaks(
    onboarded: TestClient, session: Session
) -> None:
    """One database error would undo the whole import."""
    group = professor()["group"]
    items = [
        professor(),
        professor(url=f"{PROFILE}/en", evidence=[*PROOF, proof(f"{PROFILE}/en")]),
        professor(group=None),
        colleague(),
        other_professor(),
        other_professor(group=None),
        professor(group={**group, "name": "Data-Systems group"}, contacts=[sam(), sam(own(SAM))]),
        other_professor(organization={**UNIVERSITY, "name": "University of Example"}),
    ]
    for _ in range(2):
        reports = import_professors(onboarded, *items)
        assert {r["outcome"] for r in reports} <= {"imported", "duplicate"}
    assert len(prospects(session)) == 1  # Robin joined the group of Sam


def test_title_of_the_newer_result_counts(onboarded: TestClient, session: Session) -> None:
    kim = person("Kim Example", "Group Leader", source_url=GROUP)
    (first,) = import_professors(onboarded, professor(contacts=[sam(own(SAM)), kim]))
    kim["role_title"] = "PhD Coordinator"  # which does not say that they left
    newer = sam(own(SAM), role_title="Professor of Data Systems")
    (again,) = import_professors(onboarded, professor(contacts=[newer, kim]))
    assert again["prospect_id"] == first["prospect_id"]
    titles = {person.full_name: person.role_title for person in rows(session, Contact)}
    assert titles == {"Sam Sample": "Professor of Data Systems", "Kim Example": "Group Leader"}
    people = eligibility(onboarded, first["prospect_id"])["people"]
    assert [entry["rank_label"] for entry in people] == ["Professor or group leader"]
