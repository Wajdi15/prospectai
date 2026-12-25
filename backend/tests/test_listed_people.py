"""Nobody on the do-not-contact list gets an email, whatever a later result calls them.

Each test goes from the import to the exported email file, for every kind of prospect.
"""

from __future__ import annotations

from email import message_from_bytes, policy
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.enums import ChannelType, ProspectKind
from prospectai.db.models import Contact, ContactChannel, Prospect
from prospectai.paths import AppPaths
from prospectai.services.identity import can_be_address_of
from tests.direct_data import (
    add_channel,
    add_person,
    make_professor,
    make_startup,
    share_channel,
)
from tests.research_data import approve_draft, edit_draft, make_item
from tests.source_data import enable
from tests.test_direct_email_task import shown
from tests.test_direct_limits import (
    CAN_BE,
    LISTED,
    do_not_contact,
    start_run,
    statuses,
    suggested,
    values,
    write_to,
)
from tests.test_outreach import ALLOWED, by_value, eligibility, import_items
from tests.test_professor_import import (
    GROUP,
    HOST,
    OFFICE,
    import_professors,
    other_professor,
    own,
    professor,
    robin,
    sam,
)
from tests.test_startup_import import (
    NO_WAY,
    TEAM,
    email,
    import_startups,
    page,
    person,
    rows,
    startup,
)

pytestmark = pytest.mark.one_app

SAM_ACME = "sam.sample@acme.example.com"
SAMUEL_ACME = "samuel.sample@acme.example.com"
JOBS = "jobs@acme.example.com"
NOT_AN_OFFICE = (
    "An email address was left out: it looks like the address of a person, not of an office."
)
PERSONAL = "published_professional_email"
SHARED = "published_organizational_email"
COMPANY_KINDS = ["startup", "client", "job"]
CAN_BE_SAM = CAN_BE.format("Sam Sample")


def company_item(kind: str, *contacts: Any, number: int = 1, **changes: Any) -> dict[str, Any]:
    """An item of this kind about Acme Example, with the address for applications."""
    values_ = {"contacts": list(contacts), "channels": [email(JOBS)], **changes}
    if kind == "startup":
        return startup(**values_)
    title = f"{kind} number {number}"
    return make_item(kind=kind, title=title, url=f"https://jobs.example.com/{number}", **values_)


def import_one(client: TestClient, kind: str, item: dict[str, Any]) -> None:
    if kind == "startup":
        assert import_startups(client, item)[0]["outcome"] != "rejected"
    else:
        import_items(client, [item], agent=f"{kind}_hunter")


def newest(session: Session, kind: str) -> Prospect:
    return rows(session, Prospect, Prospect.kind == ProspectKind(kind))[-1]


def cto(name: str, *addresses: str, **extra: Any) -> dict[str, Any]:
    channels = [email(value, TEAM, type=PERSONAL) for value in addresses]
    return person(name, "CTO", channels=channels, **extra)


def email_file(client: TestClient, prospect: Prospect, value: str) -> Any:
    """Write, approve and export as the user does. The message, or None when it is refused."""
    created = write_to(client, prospect, value)
    if created.status_code != 201:
        assert "on your do-not-contact list" in created.json()["detail"].lower()
        return None
    url = f"/api/drafts/{created.json()['id']}"
    assert approve_draft(client, url, confirm_warnings=True).status_code == 200
    exported = client.post(f"{url}/export.eml")
    assert exported.status_code == 200, exported.text
    assert client.post(f"{url}/discard").status_code == 200
    return message_from_bytes(exported.content, policy=policy.default)


def first_line(message: Any) -> str:
    return message.get_content().splitlines()[0]


def allow_client_work(client: TestClient) -> None:
    for country in ("DE", "PT"):
        assert client.put(f"/api/outreach/rules/{country}", json=ALLOWED).status_code == 200


# --- the same person under another name -------------------------------------------------------


@pytest.mark.parametrize("kind", COMPANY_KINDS)
@pytest.mark.parametrize("is_listed_first", [True, False])
@pytest.mark.parametrize("by_address", [True, False])
@pytest.mark.parametrize(
    ("name", "address"),
    [
        ("Dr. Sam Sample", SAMUEL_ACME),
        ("Samuel Sample", SAMUEL_ACME),
        ("S. Sample", "s.sample@acme.example.com"),
        ("Sam Sample-Example", "sam@acme.example.com"),
        ("Sample, Sam", "ssample@acme.example.com"),
    ],
)
def test_listed_person_under_another_name(
    onboarded: TestClient, session: Session, kind: str, is_listed_first: bool, by_address: bool,
    name: str, address: str,
) -> None:  # fmt: skip
    allow_client_work(onboarded)
    known = cto("Sam Sample", *([SAM_ACME] if by_address else []))
    import_one(onboarded, kind, company_item(kind, known))
    listed_address = SAM_ACME if by_address else None
    if is_listed_first:
        do_not_contact(onboarded, session, "Sam Sample", listed_address)
    import_one(onboarded, kind, company_item(kind, cto(name, address), number=2))
    prospect = newest(session, kind)
    if not is_listed_first:
        assert email_file(onboarded, prospect, address)["To"] == address
        do_not_contact(onboarded, session, "Sam Sample", listed_address)

    found = eligibility(onboarded, prospect.id)
    assert email_file(onboarded, prospect, address) is None
    channels = by_value(found)
    # "Dr. Sam Sample" is stored as Sam Sample.
    assert channels[address]["reasons"][0] in (LISTED, CAN_BE_SAM)
    assert channels[address]["do_not_contact"]
    assert "Sample" not in (found["greets"] or "")
    assert all(p["do_not_contact"] for p in found["people"] if "Sample" in p["name"])
    assert "Sample" not in first_line(email_file(onboarded, prospect, JOBS))

    # Lifting the entry frees everything.
    (entry,) = onboarded.get("/api/outreach/suppression").json()
    assert onboarded.delete(f"/api/outreach/suppression/{entry['id']}").status_code == 204
    assert set(statuses(onboarded, prospect).values()) == {"eligible"}
    assert email_file(onboarded, prospect, address)["To"] == address


@pytest.mark.parametrize("kind", [*COMPANY_KINDS, "research"])
@pytest.mark.parametrize("by_address", [True, False])
def test_reason_names_the_person_who_is_meant(
    onboarded: TestClient, session: Session, kind: str, by_address: bool
) -> None:
    """Somebody with another name must not look as if they were on the list themselves."""
    allow_client_work(onboarded)
    unknown = "s.sample@acme.example.com"
    people = [cto("Sam Sample", SAM_ACME), cto("Samuel Sample", SAMUEL_ACME)]
    import_one(onboarded, kind, company_item(kind, *people))
    prospect = newest(session, kind)
    organization = prospect.organization
    add_channel(session, organization, ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL, unknown)
    add_person(session, organization, "Sammy Sample", "CTO", TEAM)
    caller = add_person(session, organization, "Sample, S.", "CTO", TEAM)
    add_channel(session, caller, ChannelType.BUSINESS_PHONE, "+49 30 5550102")
    session.commit()
    do_not_contact(onboarded, session, "Sam Sample", SAM_ACME if by_address else None)
    found = eligibility(onboarded, prospect.id)
    channels = by_value(found)
    assert channels[SAM_ACME]["reasons"] == [LISTED]
    assert channels[SAM_ACME]["do_not_contact_reason"] is None
    assert channels[SAMUEL_ACME]["reasons"] == channels[unknown]["reasons"] == [CAN_BE_SAM]
    refused = write_to(onboarded, prospect, SAMUEL_ACME)
    assert refused.status_code == 409 and CAN_BE_SAM in refused.json()["detail"]
    # Without a way to write to them the card shows the reason itself.
    (number,) = (c for c in found["channels"] if c["channel_type"] == "business_phone")
    assert number["do_not_contact"] and number["do_not_contact_reason"] == CAN_BE_SAM
    for without in found["people"]:
        assert without["do_not_contact"] and without["do_not_contact_reason"] == CAN_BE_SAM
    assert len(found["people"]) == (1 if kind in ("startup", "client") else 0)


@pytest.mark.parametrize("kind", [*COMPANY_KINDS, "research"])
def test_reason_names_the_address_that_is_meant(
    onboarded: TestClient, session: Session, kind: str
) -> None:
    """The user added the address by hand, and it is stored with nobody."""
    allow_client_work(onboarded)
    address, unknown = "mailbox@acme.example.com", "ssample@acme.example.com"
    import_one(onboarded, kind, company_item(kind, cto("Samuel Sample", address)))
    prospect = newest(session, kind)
    shared = ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL
    add_channel(session, prospect.organization, shared, unknown)
    session.commit()
    do_not_contact(onboarded, session, "", SAM_ACME)
    channels = by_value(eligibility(onboarded, prospect.id))
    reason = (
        f"This can be the person with the address {SAM_ACME}, which is on your do-not-contact list."
    )
    assert channels[address]["reasons"] == channels[unknown]["reasons"] == [reason]
    assert channels[JOBS]["status"] == "eligible"


def test_reason_for_the_group_of_somebody_who_can_be_listed(
    onboarded: TestClient, session: Session
) -> None:
    import_professors(onboarded, professor(contacts=[sam()], channels=[email(OFFICE, GROUP)]))
    prospect = newest(session, "professor")
    add_person(session, prospect.organization, "S. Sample", "Assistant", GROUP)
    session.commit()
    do_not_contact(onboarded, session, "S. Sample")
    reason = CAN_BE.format("S. Sample")
    assert by_value(eligibility(onboarded, prospect.id))[OFFICE]["reasons"] == [reason]


# Each has an address that says nothing about a name.
OTHER_SPELLINGS = [
    "Dipl.-Kfm. Sam Sample", "Miss Sam Sample", "Sam Sample, CFA", "Sample Samuel",
    "Sample Sam Benjamin", "Dr. Sample", "S. Sample", "Sam Sample Jr.", "Benjamin Sam Sample",
    "Our CTO Sam Sample",
]  # fmt: skip


@pytest.mark.parametrize("kind", ["startup", "professor"])
def test_listed_person_in_every_spelling(
    onboarded: TestClient, session: Session, kind: str
) -> None:
    """The rule itself is tested in test_listed_names.py."""
    if kind == "startup":
        prospect = make_startup(session)
    else:
        prospect = make_professor(session, name="Kim Example")
        add_person(session, prospect.organization, "Sam Sample", None, "https://example.org/team")
    organization = prospect.organization
    others = ["Robin Sample", "Dipl.-Kfm. Robin Sample", "Sam Berg", "Robin Sample, CFA"]
    addresses = {}
    for number, name in enumerate([*OTHER_SPELLINGS, *others]):
        found = add_person(session, organization, name, None, "https://example.org/team")
        value = f"mailbox{chr(97 + number)}@{organization.domain or 'example.org'}"
        add_channel(session, found, ChannelType.PUBLISHED_PROFESSIONAL_EMAIL, value)
        addresses[name] = value
    before = statuses(onboarded, prospect)
    assert {before[value] for value in addresses.values()} == {"eligible"}
    do_not_contact(onboarded, session, "Sam Sample")
    after = statuses(onboarded, prospect)
    assert {name: after[value] for name, value in addresses.items()} == {
        **dict.fromkeys(OTHER_SPELLINGS, "ineligible"),
        **dict.fromkeys(others, "eligible"),
    }


@pytest.mark.parametrize("name", ["Dr. Sam Sample", "Samuel Sample"])
@pytest.mark.parametrize("is_listed_first", [True, False])
def test_listed_professor_under_another_name(
    onboarded: TestClient, session: Session, is_listed_first: bool, name: str
) -> None:
    """In the group of a colleague, with an address that the list does not know."""
    import_professors(onboarded, professor(contacts=[sam()]))
    if is_listed_first:
        do_not_contact(onboarded, session, "Sam Sample")
    address = f"samuel.sample@{HOST}"
    again = sam(own(address, GROUP), full_name=name, source_url=GROUP)
    import_professors(onboarded, other_professor(contacts=[robin(), again]))
    prospect = newest(session, "professor")
    if not is_listed_first:
        assert email_file(onboarded, prospect, address)["To"] == address
        do_not_contact(onboarded, session, "Sam Sample")
    assert email_file(onboarded, prospect, address) is None
    message = email_file(onboarded, prospect, OFFICE)
    assert first_line(message) == "Dear Professor Robin Sample,"


@pytest.mark.parametrize("kind", COMPANY_KINDS)
def test_somebody_else_with_that_last_name_stays_usable(
    onboarded: TestClient, session: Session, kind: str
) -> None:
    allow_client_work(onboarded)
    sara, robin_ = "sara.sample@acme.example.com", "rsample@acme.example.com"
    people = [cto("Sam Sample", SAM_ACME), cto("Sara Sample", sara), cto("Robin Sample", robin_)]
    import_one(onboarded, kind, company_item(kind, *people))
    do_not_contact(onboarded, session, "Sam Sample")
    prospect = newest(session, kind)
    assert statuses(onboarded, prospect) == {
        SAM_ACME: "ineligible", sara: "eligible", robin_: "eligible", JOBS: "eligible"
    }  # fmt: skip
    for address, name in ((sara, "Sara Sample"), (robin_, "Robin Sample")):
        message = email_file(onboarded, prospect, address)
        assert message["To"] == address
        assert first_line(message) == f"Dear {name},"


def test_the_same_name_at_another_company_stays_usable(
    onboarded: TestClient, session: Session
) -> None:
    make_startup(session)
    other = make_startup(session, name="Bakery Example")
    first = session.query(Contact).filter(Contact.full_name == "Sam Sample").first()
    body = {"kind": "contact", "value": str(first.id), "reason": "They asked"}
    assert onboarded.post("/api/outreach/suppression", json=body).status_code == 201
    assert suggested(eligibility(onboarded, other.id)) == "sam.sample@bakery.example.com"


@pytest.mark.parametrize("kind", COMPANY_KINDS)
@pytest.mark.parametrize("address", [SAM_ACME, "s.sample@acme.example.com"])
def test_address_that_nobody_is_stored_with(
    onboarded: TestClient, session: Session, kind: str, address: str
) -> None:
    """The user copied the address from a page. It says whose it is, so Sam is not greeted."""
    allow_client_work(onboarded)
    people = [cto("Dr. Sam Sample", "sam@acme.example.com"), person("Kim Example", "CEO")]
    import_one(onboarded, kind, company_item(kind, *people))
    do_not_contact(onboarded, session, "Sam Sample", address)
    prospect = newest(session, kind)
    assert email_file(onboarded, prospect, "sam@acme.example.com") is None
    assert "Sample" not in first_line(email_file(onboarded, prospect, JOBS))


@pytest.mark.parametrize("kind", [*COMPANY_KINDS, "research"])
def test_listed_person_is_not_named(onboarded: TestClient, session: Session, kind: str) -> None:
    """The text was written before the entry, or by Claude from a page that names them."""
    allow_client_work(onboarded)
    text = "Sam Sample leads the platform team at Acme Example."
    item = company_item(kind, person("Dr. Sam Sample", "CTO"), summary=text)
    import_one(onboarded, kind, item)
    prospect = newest(session, kind)
    draft = write_to(onboarded, prospect, JOBS).json()
    url = f"/api/drafts/{draft['id']}"
    body = "Hello,\n\nI read that Dr. Sam Sample leads your platform team.\n\nKind regards,"
    assert edit_draft(onboarded, url, body=body).status_code == 200
    do_not_contact(onboarded, session, "Dr. Sam Sample")
    refused = approve_draft(onboarded, url, confirm_warnings=True)
    assert refused.status_code == 409, refused.text
    assert "who is on your do-not-contact list" in refused.json()["detail"]


@pytest.mark.parametrize("kind", [*COMPANY_KINDS, "research"])
def test_task_for_claude_does_not_name_them(
    onboarded: TestClient, session: Session, app_paths: AppPaths, kind: str
) -> None:
    allow_client_work(onboarded)
    text = "Samuel Sample leads the platform team at Acme Example."
    item = company_item(
        kind, person("Sam Sample", "CTO"), person("Samuel Sample", "CTO"), summary=text
    )
    import_one(onboarded, kind, item)
    prospect = newest(session, kind)
    before = shown(app_paths, start_run(onboarded, prospect, JOBS))
    assert "Samuel Sample leads" in before
    (run,) = onboarded.get("/api/research/runs?agent=email_writer").json()
    assert onboarded.post(f"/api/research/runs/{run['id']}/cancel").status_code == 200
    do_not_contact(onboarded, session, "Sam Sample")
    task = shown(app_paths, start_run(onboarded, prospect, JOBS))
    assert "Sample leads" not in task and "leads the platform team at Acme Example" in task


# --- addresses without an owner --------------------------------------------------------------


@pytest.mark.parametrize("type_", [PERSONAL, SHARED])
@pytest.mark.parametrize(
    "address", ["sam.sample", "sam", "ssample2", "sample", "sam.s", "robin.sample"]
)
def test_address_of_a_person_among_those_of_the_startup(
    onboarded: TestClient, session: Session, address: str, type_: str
) -> None:
    offices = [email(f"{name}@acme.example.com") for name in ("hiring", "jobs", "acme-office")]
    value = f"{address}@acme.example.com"
    people = [person("Robin Sample", "CEO"), person("Sam Sample", "CTO")]
    item = startup(contacts=people, channels=[email(value, TEAM, type=type_), *offices])
    (report,) = import_startups(onboarded, item)
    assert (report["outcome"], report["warnings"]) == ("imported", [NOT_AN_OFFICE])
    prospect = newest(session, "startup")
    assert set(values(eligibility(onboarded, prospect.id))) == {o["value"] for o in offices}
    # Without another way to write there is nothing to store.
    (report,) = import_startups(onboarded, {**item, "channels": item["channels"][:1]})
    assert (report["outcome"], report["reason"]) == ("rejected", f"{NO_WAY} {NOT_AN_OFFICE}")


def test_address_of_a_stored_person_among_those_of_the_startup(
    onboarded: TestClient, session: Session
) -> None:
    """This result does not name Sam any more."""
    import_startups(onboarded, startup(contacts=[person("Sam Sample", "CTO")]))
    before = len(rows(session, ContactChannel))
    item = startup(contacts=[], channels=[email("ssample@acme.example.com"), email(JOBS)])
    (report,) = import_startups(onboarded, item)
    assert report["warnings"] == [NOT_AN_OFFICE]
    assert len(rows(session, ContactChannel)) == before
    # A refused item changes nothing, not even the name of the country.
    item = {**item, "channels": item["channels"][:1]}
    (report,) = import_startups(onboarded, item)
    assert (report["outcome"], report["reason"]) == ("rejected", f"{NO_WAY} {NOT_AN_OFFICE}")


@pytest.mark.parametrize("type_", [PERSONAL, SHARED])
def test_address_of_a_person_among_those_of_the_group(
    onboarded: TestClient, session: Session, type_: str
) -> None:
    kim = person("Kim Example", "Contact for applications", source_url=GROUP)
    offices = [email(OFFICE, GROUP), email(f"dbis-office@{HOST}", GROUP)]
    channels = [email(f"kim.example@{HOST}", GROUP, type=type_), *offices]
    (report,) = import_professors(onboarded, professor(contacts=[sam(), kim], channels=channels))
    assert (report["outcome"], report["warnings"]) == ("imported", [NOT_AN_OFFICE])
    prospect = newest(session, "professor")
    assert set(values(eligibility(onboarded, prospect.id))) == {o["value"] for o in offices}


@pytest.mark.parametrize("type_", [PERSONAL, SHARED])
def test_address_without_an_owner_is_the_last_choice(
    onboarded: TestClient, session: Session, app_paths: AppPaths, type_: str
) -> None:
    """As the website scan stores it. The message must not greet the CTO: it may reach Kim."""
    prospect = make_startup(session)
    kim = "kim.other@acme.example.com"
    add_channel(session, prospect.organization, ChannelType(type_), kim)
    found = eligibility(onboarded, prospect.id)
    assert values(found)[-1] == kim and by_value(found)[kim]["status"] == "eligible"
    assert suggested(found) == SAM_ACME
    message = email_file(onboarded, prospect, kim)
    assert first_line(message) == "Hello,"
    # It is never suggested, not even as the only one that is left.
    for channel in rows(session, ContactChannel, ContactChannel.value != kim):
        body = {"kind": "email", "value": channel.value}
        onboarded.post("/api/outreach/suppression", json=body)
        if channel.channel_type == ChannelType.APPLICATION_URL:
            session.delete(channel)
    session.commit()
    found = eligibility(onboarded, prospect.id)
    assert found["status"] == "eligible" and suggested(found) is None and found["greets"] is None
    task = start_run(onboarded, prospect, kim)
    assert '"greeting": "Hello,"' in shown(app_paths, task)


def test_address_without_an_owner_at_a_university(onboarded: TestClient, session: Session) -> None:
    """Older data has it as an office of the group. It is that of a professor elsewhere."""
    prospect = make_professor(session)
    make_professor(session, name="Robin Other", group="Robotics Group")
    office = ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL
    for local in ("rother", "dbis-office"):
        share_channel(session, prospect, office, f"{local}@{prospect.organization.parent.domain}")
    found = eligibility(onboarded, prospect.id)
    assert [value.partition("@")[0] for value in values(found)] == [
        "sam.sample", "dbis-office", "rother"
    ]  # fmt: skip
    message = email_file(onboarded, prospect, values(found)[-1])
    assert first_line(message) == "Hello,"


@pytest.mark.parametrize("kind", [*COMPANY_KINDS, "research"])
@pytest.mark.parametrize("address", [SAM_ACME, "ssample@acme.example.com", SAMUEL_ACME])
def test_address_without_an_owner_of_a_listed_person(
    onboarded: TestClient, session: Session, kind: str, address: str
) -> None:
    allow_client_work(onboarded)
    import_one(onboarded, kind, company_item(kind, cto("Sam Sample"), cto("Robin Sample")))
    prospect = newest(session, kind)
    others = ["robin.sample@acme.example.com", "press@acme.example.com"]
    for value in (address, *others):
        add_channel(session, prospect.organization, ChannelType(SHARED), value)
    before = eligibility(onboarded, prospect.id)
    assert {c["status"] for c in before["channels"]} == {"eligible"}
    do_not_contact(onboarded, session, "Sam Sample")
    assert email_file(onboarded, prospect, address) is None
    for value in (*others, JOBS):
        assert email_file(onboarded, prospect, value)["To"] == value
    assert suggested(eligibility(onboarded, prospect.id)) != address


@pytest.mark.parametrize("is_listed_first", [True, False])
def test_website_scan_finds_the_address_of_a_listed_person(
    onboarded: TestClient, session: Session, fake_web: Any, is_listed_first: bool
) -> None:
    enable(onboarded, "websites")
    site = "https://www.acme.example.com"
    form = page(f"{site}/contact", "contact_form")
    people = [person("Robin Sample", "CEO"), person("Sam Sample", "CTO")]
    import_startups(onboarded, startup(contacts=people, channels=[form]))
    prospect = newest(session, "startup")
    if is_listed_first:
        do_not_contact(onboarded, session, "Sam Sample")
    fake_web.add(site, text='<a href="/contact">Contact</a>')
    link = f'<a href="mailto:{SAM_ACME}">{SAM_ACME}</a>'
    fake_web.add(f"{site}/contact", text=f"<p>Sam Sample, CTO: {link}</p>")
    scan = onboarded.post(f"/api/organizations/{prospect.organization_id}/scan-website")
    assert scan.status_code == 200, scan.text
    if not is_listed_first:
        message = email_file(onboarded, prospect, SAM_ACME)
        assert first_line(message) == "Hello,"
        do_not_contact(onboarded, session, "Sam Sample")
    assert email_file(onboarded, prospect, SAM_ACME) is None


@pytest.mark.parametrize("kind", ["job", "research"])
def test_address_without_an_owner_changes_nothing_for_the_others(
    onboarded: TestClient, session: Session, kind: str
) -> None:
    """Only the list matters there. Older prospects look the same."""
    import_one(onboarded, kind, company_item(kind, cto("Sam Sample")))
    prospect = newest(session, kind)
    add_channel(session, prospect.organization, ChannelType(SHARED), SAM_ACME)
    found = by_value(eligibility(onboarded, prospect.id))
    assert (found[SAM_ACME]["rank_label"], found[SAM_ACME]["status"]) == ("Other", "eligible")


@pytest.mark.parametrize("kind", [*COMPANY_KINDS, "research"])
@pytest.mark.parametrize(
    ("local", "is_blocked"),
    [
        ("samsample", True),
        ("sample.sam", True),
        ("samuel.sample", True),
        ("ssample", True),
        ("sam", True),
        ("sara.sample", False),
        ("robin", False),
        ("jobs-berlin", False),
    ],
)
def test_listed_address_of_somebody_who_is_not_stored(
    onboarded: TestClient, session: Session, kind: str, local: str, is_blocked: bool
) -> None:
    """Nobody has said whose the other address is, but the listed one contains a name."""
    allow_client_work(onboarded)
    import_one(onboarded, kind, company_item(kind))
    prospect = newest(session, kind)
    value = f"{local}@acme.example.com"
    add_channel(session, prospect.organization, ChannelType(SHARED), value)
    assert statuses(onboarded, prospect)[value] == "eligible"
    body = {"kind": "email", "value": SAM_ACME, "reason": "They asked"}
    entry = onboarded.post("/api/outreach/suppression", json=body).json()
    found = statuses(onboarded, prospect)
    assert found[value] == ("ineligible" if is_blocked else "eligible")
    assert found[JOBS] == "eligible"
    onboarded.delete(f"/api/outreach/suppression/{entry['id']}")
    assert statuses(onboarded, prospect)[value] == "eligible"


def test_listed_office_is_nobody(onboarded: TestClient, session: Session) -> None:
    """An entry on "human.resources@" or "info@" says nothing about a person."""
    import_one(onboarded, "startup", company_item("startup"))
    prospect = newest(session, "startup")
    add_channel(session, prospect.organization, ChannelType(SHARED), "h.resources@acme.example.com")
    for value in ("human.resources@acme.example.com", "info@acme.example.com"):
        body = {"kind": "email", "value": value, "reason": "They asked"}
        assert onboarded.post("/api/outreach/suppression", json=body).status_code == 201
    assert set(statuses(onboarded, prospect).values()) == {"eligible"}


# --- whose address it can be ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("local", "expected"),
    [
        ("sam.sample", True),
        ("sam_sample2", True),
        ("sample.sam", True),
        ("s.sample", True),
        ("sample.s", True),
        ("sam.b.sample", True),
        ("samuel.sample", True),
        ("samsample", True),
        ("ssample", True),
        ("sasample7", True),
        ("samples", True),
        ("samplesam", True),
        ("sam", True),
        ("samuel", True),
        ("sample", True),
        ("sam.sample.cto", True),
        ("robin.sample", False),
        ("r.sample", False),
        ("rsample", False),
        ("robinsample", False),
        ("sara.sample", False),
        ("sam.berg", False),
        ("samberg", True),  # it can also be a longer first name, and nobody says whose it is
        ("sales", False),
        ("sa", False),
        ("s", False),
        ("robin", False),
        ("samplelab", False),
        ("sample-office", False),
        ("hiring", False),
        ("info", False),
        ("", False),
    ],
)
def test_whose_address_it_can_be(local: str, expected: bool) -> None:
    for name in ("Sam Sample", "Dr. Sam Sample", "Sample, Sam"):
        assert can_be_address_of(f"{local}@acme.example.com", name) == expected


@pytest.mark.parametrize(
    ("local", "name", "expected"),
    [
        ("joerg.mueller", "J\u00f6rg M\u00fcller", True),
        ("jmuller", "J\u00f6rg M\u00fcller", True),
        # The page forgot an umlaut in the name, or the address has none.
        ("joerg.mueller", "J\u00f6rg Muller", True),
        ("jmueller", "Jorg Muller", True),
        ("joerg.muller", "Joerg Mueller", True),
        ("baur", "Kim Bauer", False),
        ("bli", "Bo Li", True),
        ("ali", "Bo Li", False),
        ("hp.sample", "Hans-Peter Sample", True),
        ("hpsample", "Hans-Peter Sample", True),
        ("peter.sample", "Hans-Peter Sample", True),
        ("maria.garcia", "Maria Garcia Lopez", True),
        ("mgarcia", "Maria Garcia Lopez", True),
        ("robin.vansample", "Robin van Sample", True),
        ("sam", "S. Sample", False),
        ("sales", "S. Sample", False),
        ("sara.sample", "S. Sample", True),
        ("rob", "Robert Sample", True),
        ("robotics", "Rob Sample", False),
        ("human.resources", "Hu Sample", False),
        ("sam.sample", "", False),
    ],
)
def test_whose_address_it_can_be_with_other_names(local: str, name: str, expected: bool) -> None:
    assert can_be_address_of(f"{local}@acme.example.com", name) == expected
