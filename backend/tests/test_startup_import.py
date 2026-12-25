"""Importing startups: what is refused, what is stored, and what happens when one is found again."""

from __future__ import annotations

import copy
import json
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, get_args

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.base import utcnow
from prospectai.db.enums import (
    OrganizationType,
    ProspectKind,
    ProspectStatus,
    ResearchAgent,
    ResearchMode,
    SourceType,
    WantedPosition,
)
from prospectai.db.models import (
    Contact,
    ContactChannel,
    Evidence,
    Opportunity,
    Organization,
    Prospect,
    ResearchRun,
)
from prospectai.paths import AppPaths
from prospectai.schemas.direct import DirectSignal, read_request, read_signal
from prospectai.schemas.research import ResultChannelType, ResultItem, ResultOrganization
from prospectai.services.demo import remove_demo
from prospectai.services.direct_import import (
    CHANNEL_NAMES,
    CheckedItem,
    DirectItemError,
    check_startup,
    is_newer,
    is_own_site,
    is_same_organization,
)
from prospectai.services.draft_tasks import build_draft_task
from prospectai.services.drafts import target
from prospectai.services.preferences import OutreachPreferences
from prospectai.services.research_tasks import RunRequest, create_run
from tests.research_data import make_item, make_result, new_run
from tests.test_outreach import eligibility, import_items

TODAY = utcnow().date()
NOW = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
SITE = "https://www.acme.example.com"
NEWS = "https://news.example.org/startups/seed-rounds"
PRODUCT = "https://acme.example.com/product"
TEAM = "https://acme.example.com/team"
CAREERS = "https://acme.example.com/careers"
LINKEDIN = "https://www.linkedin.com/company/acme-example"
QUOTE = "Please apply only through our careers page."
KNOWN = "Already in your prospects."

NO_SIGN = "No growth sign with a source."
NO_DATE = "The growth sign has no date."
TOO_OLD = "The growth sign is older than 6 months."
IN_FUTURE = "The growth sign is dated in the future."
NO_PROOF = "The page of the growth sign is not in the evidence."
NO_WEBSITE = "No website is given."
NO_WAY = "No published way to contact them."
OTHER_OWNER = "The website is already stored for another organization."
HUB = "https://incubator.example.org"  # one host with a page for every startup


def days_ago(days: int) -> str:
    return (TODAY - timedelta(days=days)).isoformat()


def proof(url: str, excerpt: str | None = None, **extra: Any) -> dict[str, Any]:
    return {"source_url": url, "retrieved_at": NOW, "excerpt": excerpt, **extra}


def person(name: str, role: str | None, **extra: Any) -> dict[str, Any]:
    return {
        "full_name": name,
        "role_title": role,
        "source_url": TEAM,
        "excerpt": f"{name}, {role}",
        **extra,
    }


def email(value: str, source: str = CAREERS, **extra: Any) -> dict[str, Any]:
    return {
        "type": "published_organizational_email",
        "value": value,
        "source_url": source,
        "excerpt": f"Write to {value}.",
        **extra,
    }


def page(value: str, kind: str = "application_url", source: str = SITE) -> dict[str, Any]:
    return {"type": kind, "value": value, "source_url": source}


PHONE = {
    "type": "business_phone",
    "value": "+44 20 7946 0123",
    "source_url": TEAM,
    "excerpt": "Call +44 20 7946 0123.",
}
SIGN = {
    "type": "funding",
    "title": "Acme Example raises a seed round",
    "url": NEWS,
    "date": days_ago(10),
}
HIRING = {"type": "growing_team", "title": "Our team is growing", "url": CAREERS}
# As Claude may return it: `url` is the news page although the agent asks for the website.
STARTUP: dict[str, Any] = {
    "kind": "startup",
    "title": "Acme Example raises a seed round",
    "url": NEWS,
    "organization": {
        "name": "Acme Example GmbH",
        "website": SITE,
        "country": "DE",
        "description": "Software for orders in restaurants.",
    },
    "signal": SIGN,
    "summary": "Builds an ordering API with Python and FastAPI.",
    "fit_notes": "Python and FastAPI match.",
    "evidence": [
        proof(NEWS, "Acme Example raises a seed round."),
        proof(PRODUCT, "Our API is written in Python.", source_type="official_website"),
    ],
    "contacts": [person("Robin Sample", "CEO", is_decision_maker=True)],
    "channels": [email("jobs@acme.example.com")],
}


def startup(**changes: Any) -> dict[str, Any]:
    return {**copy.deepcopy(STARTUP), **copy.deepcopy(changes)}


def named(name: str, **changes: Any) -> dict[str, Any]:
    """Another startup, on the same news page unless changed."""
    slug = name.split()[0].lower()
    values = {
        "organization": {"name": name, "website": f"https://{slug}.example.com"},
        "contacts": [],
        "channels": [email(f"jobs@{slug}.example.com")],
    }
    return startup(**{**values, **changes})


def at(website: str, name: str, **changes: Any) -> dict[str, Any]:
    """A startup with this website and a person and an address of its own."""
    slug = name.split()[0].lower()
    team = [person(f"Kim {name.split()[0]}", "CTO")]
    organization = {"name": name, "website": website}
    return named(name, **{"organization": organization, "contacts": team, **changes}) | {
        "summary": f"Works on {slug}."
    }


def check(item: dict[str, Any], today: date = TODAY) -> CheckedItem:
    return check_startup(ResultItem.model_validate(item), today=today)


def import_into(client: TestClient, run: dict[str, Any], *items: Any) -> list[dict[str, Any]]:
    content = json.dumps(make_result(run["task_id"], list(items)))
    response = client.post(f"/api/research/runs/{run['id']}/import", json={"content": content})
    assert response.status_code == 200, response.text
    return response.json()["run"]["import_report"]


def import_startups(client: TestClient, *items: Any, **run: Any) -> list[dict[str, Any]]:
    created = new_run(client, "startup_hunter", **{"position": "junior_job", **run})
    return import_into(client, created, *items)


def other_campaign(client: TestClient) -> int:
    body = {"name": "Second search", "kind": "startup"}
    return client.post("/api/campaigns", json=body).json()["id"]


def rows(session: Session, model: Any, *conditions: Any) -> list[Any]:
    session.expire_all()
    return list(session.scalars(sa.select(model).where(*conditions).order_by(model.id)))


def only_prospect(session: Session) -> Prospect:
    (prospect,) = rows(session, Prospect)
    return prospect


def excerpts(session: Session, url: str) -> list[str | None]:
    found = rows(
        session, Evidence, Evidence.source_url == url, Evidence.opportunity_id.is_not(None)
    )
    return [evidence.excerpt for evidence in found]


# --- what is refused ------------------------------------------------------------------------

REJECTIONS = [
    ({"signal": None}, NO_SIGN),
    ({"signal": {**SIGN, "type": "publication"}}, NO_SIGN),
    ({"signal": {**SIGN, "url": LINKEDIN}, "evidence": [proof(LINKEDIN, "Seed!")]}, NO_SIGN),
    ({"signal": {**SIGN, "date": None}}, NO_DATE),
    ({"signal": {**SIGN, "type": "launch", "date": None, "year": TODAY.year}}, NO_DATE),
    ({"signal": {**SIGN, "date": days_ago(184)}}, TOO_OLD),
    ({"signal": {**SIGN, "date": days_ago(-1)}}, IN_FUTURE),
    ({"evidence": [proof(PRODUCT, "Our API is written in Python.")]}, NO_PROOF),
    # Without a date the reading date counts, and there is none for this page.
    ({"signal": HIRING}, NO_PROOF),
    ({"organization": {"name": "Acme Example"}}, NO_WEBSITE),
    ({"organization": {"name": "Acme Example", "website": LINKEDIN}}, NO_WEBSITE),
    ({"channels": []}, NO_WAY),
    ({"channels": [PHONE]}, NO_WAY),
    ({"channels": [email("jobs@acme.example.com", LINKEDIN)]}, NO_WAY),
    ({"channels": [page(f"{LINKEDIN}/jobs")]}, NO_WAY),
    ({"channels": [email("sam@acme.example.com", type="unverified_email")]}, NO_WAY),
    # Several reasons apply: the first one is shown.
    ({"signal": None, "organization": {"name": "Acme Example"}, "channels": []}, NO_SIGN),
    ({"signal": {**SIGN, "date": days_ago(400)}, "evidence": [proof(PRODUCT)]}, TOO_OLD),
    ({"organization": {"name": "Acme Example"}, "channels": []}, NO_WEBSITE),
]


@pytest.mark.parametrize(("change", "reason"), REJECTIONS)
def test_rejected(change: dict[str, Any], reason: str) -> None:
    with pytest.raises(DirectItemError) as refused:
        check(startup(**change))
    assert str(refused.value) == reason


def test_a_refused_startup_stores_nothing(onboarded: TestClient, session: Session) -> None:
    (report,) = import_startups(onboarded, startup(channels=[PHONE]))
    assert (report["outcome"], report["reason"]) == ("rejected", NO_WAY)
    assert report["title"] == "Acme Example raises a seed round"
    for model in (Organization, Opportunity, Prospect, Contact, Evidence):
        assert rows(session, model) == []


def test_183_days_is_accepted_and_184_is_not() -> None:
    assert check(startup(signal={**SIGN, "date": days_ago(183)}))
    with pytest.raises(DirectItemError, match="older than 6 months"):
        check(startup(signal={**SIGN, "date": days_ago(184)}))
    assert check(startup(signal={**SIGN, "date": days_ago(0)}))


@pytest.mark.parametrize(
    "way",
    [
        {"channels": [page(CAREERS)]},
        {"channels": [page("https://acme.example.com/contact", "contact_form")]},
        {"contacts": [person("Sam Sample", "CTO", channels=[email("sam@acme.example.com", TEAM)])]},
    ],
)
def test_one_published_way_to_reach_them_is_enough(way: dict[str, Any]) -> None:
    assert check(startup(**{"channels": [], **way})).warnings == []


@pytest.mark.parametrize(
    "website",
    [
        "https://github.com/acme-example",
        "https://www.GitHub.com/acme-example/",
        "https://gitlab.com/acme-example",
        "https://bitbucket.org/acme-example",
        "https://www.notion.so/acme-example",
        "https://linktr.ee/acme-example",
        "https://medium.com/@acme-example",
        "https://substack.com/@acme-example",
        "https://github.com",
    ],
)
def test_a_page_at_a_host_of_many_owners_is_no_website(website: str) -> None:
    with pytest.raises(DirectItemError) as refused:
        check(startup(organization={"name": "Acme Example", "website": website}))
    assert str(refused.value) == NO_WEBSITE


@pytest.mark.parametrize(
    "website",
    [
        "https://acme-example.github.io",
        "https://acme-example.notion.site/home",
        "https://acme-example.medium.com",
        "https://acme-example.substack.com",
        f"{HUB}/startups/acme-example",
    ],
)
def test_an_address_of_their_own_is_a_website(website: str) -> None:
    item = startup(organization={"name": "Acme Example", "website": website})
    assert check(item).item.url == website


@pytest.mark.parametrize(
    ("written", "reason"),
    [("2026-12", NO_DATE), ("", NO_DATE), (f"{days_ago(5)}T23:30:00-05:00", None)],
)
def test_date_that_is_not_a_plain_day(written: str, reason: str | None) -> None:
    item = startup(signal={**SIGN, "date": written})
    if reason is None:
        assert check(item).signal.date == TODAY - timedelta(days=5)
    else:
        with pytest.raises(DirectItemError, match=reason):
            check(item)


def test_the_page_of_the_sign_may_be_written_differently() -> None:
    sign = {**SIGN, "url": "http://www.news.example.org/startups/seed-rounds/?utm_source=feed#top"}
    assert check(startup(signal=sign))


# --- a growing team without a date ----------------------------------------------------------


def growing(read_at: str, **changes: Any) -> dict[str, Any]:
    evidence = [
        proof(CAREERS, "Our team is growing.", retrieved_at=read_at),
        proof(PRODUCT, "Our API is written in Python."),
    ]
    return startup(title=HIRING["title"], signal=HIRING, evidence=evidence, **changes)


def test_growing_team_without_date_uses_the_reading_date(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    (report,) = import_startups(onboarded, growing(f"{days_ago(20)}T23:30:00-05:00"))
    assert report["outcome"] == "imported"
    prospect = only_prospect(session)
    signal = read_signal(prospect.opportunity)
    # The day the page was read, in UTC, and not the day the other page was read.
    assert signal is not None and signal.date == TODAY - timedelta(days=19)
    assert prospect.opportunity.posted_at is None

    detail = onboarded.get(f"/api/prospects/{prospect.id}").json()
    assert detail["posted_at"] is None
    freshness = next(c for c in detail["score"]["criteria"] if c["key"] == "freshness")
    assert freshness["reasons"][0] == (
        "The page about the growing team shows no date. It was read 19 days ago."
    )
    assert "post" not in " ".join(freshness["reasons"]).lower()

    channel = rows(session, ContactChannel)[0]
    task = build_draft_task(
        session, target(session, OutreachPreferences(), prospect.id, channel.id)
    )
    assert task.signal is not None and task.signal.type == "growing_team"
    assert (task.signal.date, task.signal.year) == (None, None)


def test_growing_team_with_a_date_is_like_any_other_sign(
    onboarded: TestClient, session: Session
) -> None:
    sign = {**HIRING, "date": days_ago(30)}
    evidence = [proof(CAREERS, "Our team is growing.")]
    import_startups(onboarded, startup(signal=sign, evidence=evidence))
    prospect = only_prospect(session)
    assert prospect.opportunity.posted_at is not None
    assert prospect.opportunity.posted_at.date() == TODAY - timedelta(days=30)


@pytest.mark.parametrize("written", ["", "2026-12"])
def test_growing_team_with_less_than_a_day_has_no_date(written: str) -> None:
    item = growing(days_ago(20))
    item["signal"]["date"] = written
    checked = check(item)
    assert checked.signal.date == TODAY - timedelta(days=20)
    assert checked.item.posted_at is None


def test_reading_date_of_a_growing_team_has_the_same_limit() -> None:
    assert check(growing(days_ago(183))).signal.date == TODAY - timedelta(days=183)
    with pytest.raises(DirectItemError, match="older than 6 months"):
        check(growing(days_ago(184)))


def test_a_page_read_tomorrow_was_read_today() -> None:
    # Claude's clock may be in another time zone, and nobody reads a page in the future.
    checked = check(growing(f"{days_ago(0)}T12:00:00Z"), today=TODAY - timedelta(days=1))
    assert checked.signal.date == TODAY - timedelta(days=1)


# --- what is stored -------------------------------------------------------------------------


def test_accepted_startup(onboarded: TestClient, session: Session) -> None:
    (report,) = import_startups(onboarded, startup(), position="internship")
    prospect = only_prospect(session)
    assert (report["outcome"], report["prospect_id"]) == ("imported", prospect.id)
    assert report["warnings"] == []
    organization, opportunity = prospect.organization, prospect.opportunity
    assert organization is not None and opportunity is not None
    assert prospect.kind == opportunity.kind == ProspectKind.STARTUP
    assert prospect.dedupe_key == f"startup:{organization.id}"
    request = read_request(prospect)
    assert request is not None
    assert (request.position, request.fields) == (WantedPosition.INTERNSHIP, [])
    assert prospect.agent_notes == "Python and FastAPI match."

    assert opportunity.url == SITE
    assert opportunity.url_normalized == "startup:https://acme.example.com/"
    assert opportunity.title == "Acme Example raises a seed round"
    assert opportunity.description == "Builds an ordering API with Python and FastAPI."
    published = TODAY - timedelta(days=10)
    assert opportunity.posted_at == datetime.combine(published, time(), UTC)
    signal = read_signal(opportunity)
    assert signal is not None
    assert (signal.type, signal.title, signal.url) == ("funding", opportunity.title, NEWS)
    assert (signal.date, signal.year) == (published, None)

    assert organization.domain == "acme.example.com"
    assert excerpts(session, NEWS) == ["Acme Example raises a seed round."]
    assert excerpts(session, PRODUCT) == ["Our API is written in Python."]
    for column in (Evidence.organization_id, Evidence.contact_id, Evidence.contact_channel_id):
        assert rows(session, Evidence, column.is_not(None))
    assert prospect.score_total is not None
    assert prospect.eligibility_status.value == "eligible"


def test_a_startup_is_not_about_a_job(onboarded: TestClient, session: Session) -> None:
    item = startup(
        requirements_text="Five years of Python.", posted_at=days_ago(1), deadline_at=days_ago(-9)
    )
    (report,) = import_startups(onboarded, item)
    assert (report["outcome"], report["warnings"]) == ("imported", [])
    opportunity = only_prospect(session).opportunity
    assert (opportunity.requirements_text, opportunity.deadline_at) == (None, None)
    assert opportunity.posted_at.date() == TODAY - timedelta(days=10)  # the growth sign's


def test_the_sign_is_the_title_and_text_is_cleaned(onboarded: TestClient, session: Session) -> None:
    sign = {**SIGN, "title": " Acme\n Example\u200b  raises\u0007 a seed round "}
    import_startups(onboarded, startup(title="Backend Engineer (m/f/d)", signal=sign))
    opportunity = only_prospect(session).opportunity
    assert opportunity.title == opportunity.signal["title"] == "Acme Example raises a seed round"


def test_times_without_a_zone_are_utc(onboarded: TestClient, session: Session) -> None:
    now = utcnow().strftime("%Y-%m-%dT%H:%M:%S")
    item = startup(contacts=[person("Robin Sample", "CEO", retrieved_at=now)])
    item["evidence"][0]["retrieved_at"] = now
    (report,) = import_startups(onboarded, item)
    assert report["outcome"] == "imported"


def test_an_impossible_time_refuses_only_its_startup(
    onboarded: TestClient, session: Session
) -> None:
    impossible = growing("0001-01-01T00:00:00+14:00")
    reports = import_startups(onboarded, impossible, named("Beta Example"))
    assert [report["outcome"] for report in reports] == ["rejected", "imported"]
    assert "outside the calendar" in reports[0]["reason"]
    assert only_prospect(session).organization.name == "Beta Example"


def test_two_startups_on_one_news_page(onboarded: TestClient, session: Session) -> None:
    reports = import_startups(onboarded, startup(), named("Beta Example"))
    assert [report["outcome"] for report in reports] == ["imported", "imported"]
    urls = {p.opportunity.url for p in rows(session, Prospect)}
    assert urls == {SITE, "https://beta.example.com"}


def test_the_same_website_twice_in_one_result(onboarded: TestClient, session: Session) -> None:
    again = startup(url="https://news.example.org/another-page")
    again["organization"]["website"] = "http://acme.example.com/"
    refused = startup(signal=None)
    reports = import_startups(onboarded, refused, startup(), again)
    # An item that was refused does not stand in the way of a better one.
    assert [report["outcome"] for report in reports] == ["rejected", "imported", "duplicate"]
    assert reports[2]["reason"] == "Listed twice in this result."
    assert only_prospect(session)


def test_page_already_stored_for_a_client(onboarded: TestClient, session: Session) -> None:
    client_run = new_run(onboarded, "client_hunter")
    lead = make_item(
        kind="client", title="Acme needs an API", url=SITE, channels=[], contacts=[], signal=SIGN
    )
    import_into(onboarded, client_run, lead)
    before = only_prospect(session).opportunity
    columns = [column.key for column in sa.inspect(Opportunity).columns]
    stored = {name: getattr(before, name) for name in columns}

    (report,) = import_startups(onboarded, startup())
    assert report["outcome"] == "imported"
    client, found = rows(session, Prospect)
    assert (client.kind, found.kind) == (ProspectKind.CLIENT, ProspectKind.STARTUP)
    assert client.opportunity_id != found.opportunity_id
    assert client.organization_id == found.organization_id
    assert {name: getattr(client.opportunity, name) for name in columns} == stored


def test_main_contact_is_the_best_person_to_write_to(
    onboarded: TestClient, session: Session
) -> None:
    people = [
        person("Kim Example", "Head of Marketing", is_decision_maker=True),
        person("Robin Sample", "CEO", is_decision_maker=True),
        person("Sam Sample", "Co-founder & CTO"),
    ]
    import_startups(onboarded, startup(contacts=people))
    assert only_prospect(session).contact.full_name == "Sam Sample"


def test_of_two_equals_the_one_with_an_address_is_the_main_contact(
    onboarded: TestClient, session: Session
) -> None:
    people = [
        person("Robin Sample", "CTO", is_decision_maker=True),
        person("Sam Sample", "CTO", channels=[email("sam@acme.example.com", TEAM)]),
    ]
    import_startups(onboarded, startup(contacts=people))
    prospect = only_prospect(session)
    # The same person as in the suggestion and in the greeting for a shared address.
    assert prospect.contact.full_name == "Sam Sample"
    assert eligibility(onboarded, prospect.id)["greets"] == "Sam Sample"


def test_two_startups_with_the_same_person(onboarded: TestClient, session: Session) -> None:
    sam = person("Sam Sample", "Co-founder & CTO")
    reports = import_startups(
        onboarded, startup(contacts=[sam]), named("Beta Example", contacts=[sam])
    )
    assert [(r["outcome"], r["warnings"]) for r in reports] == [("imported", [])] * 2
    acme, beta = rows(session, Prospect)
    assert acme.contact_id != beta.contact_id
    for prospect in (acme, beta):
        assert prospect.contact.full_name == "Sam Sample"
        assert prospect.contact.organization_id == prospect.organization_id


def test_two_startups_with_the_same_address(onboarded: TestClient, session: Session) -> None:
    beta = named("Beta Example", channels=[email("jobs@acme.example.com")])
    reports = import_startups(onboarded, startup(), beta)
    assert [report["outcome"] for report in reports] == ["imported", "imported"]
    assert reports[0]["warnings"] == []
    (warning,) = reports[1]["warnings"]
    assert "already recorded for someone else; it was not linked again" in warning
    # It stays with the first one, so the second cannot be written to by mistake.
    first, second = rows(session, Prospect)
    (channel,) = rows(session, ContactChannel)
    assert channel.organization_id == first.organization_id
    assert eligibility(onboarded, second.id)["channels"] == []
    assert second.eligibility_status.value != "eligible"


# --- denied hosts and policies --------------------------------------------------------------


def test_profile_link_to_linkedin_is_not_stored(onboarded: TestClient, session: Session) -> None:
    people = [
        person("Sam Sample", "CTO", profile_url="https://www.linkedin.com/in/sam-sample"),
        person("Robin Sample", "CEO", profile_url=f"{TEAM}/robin-sample"),
    ]
    (report,) = import_startups(onboarded, startup(contacts=people))
    assert (report["outcome"], report["warnings"]) == ("imported", [])
    assert [contact.profile_url for contact in rows(session, Contact)] == [
        None,
        f"{TEAM}/robin-sample",
    ]


def test_linkedin_contact_is_dropped_with_a_warning(
    onboarded: TestClient, session: Session
) -> None:
    item = startup(
        contacts=[
            person(
                "Kim Example",
                "CTO",
                source_url="https://de.linkedin.com/in/kim-example",
                channels=[email("kim@acme.example.com", TEAM)],
            ),
            person("Robin Sample", "CEO", channels=[email("robin@acme.example.com", LINKEDIN)]),
        ],
        channels=[
            email("jobs@acme.example.com"),
            email("info@acme.example.com", "https://www.crunchbase.com/organization/acme"),
            page(f"{LINKEDIN}/jobs"),
        ],
    )
    (report,) = import_startups(onboarded, item)
    assert report["outcome"] == "imported"
    assert report["warnings"] == [
        "Kim Example was left out: pages on de.linkedin.com are not accepted as a source.",
        "An email address was left out: pages on linkedin.com are not accepted as a source.",
        "An email address was left out: pages on crunchbase.com are not accepted as a source.",
        "An application page was left out: pages on linkedin.com are not accepted as a source.",
    ]
    assert [contact.full_name for contact in rows(session, Contact)] == ["Robin Sample"]
    assert [c.value for c in rows(session, ContactChannel)] == ["jobs@acme.example.com"]
    assert only_prospect(session).contact.full_name == "Robin Sample"


@pytest.mark.parametrize("policy", ["page_only", "no_unsolicited"])
@pytest.mark.parametrize(
    "missing",
    [
        {},
        {"application_policy_quote": QUOTE},
        {"application_policy_url": CAREERS},
        {"application_policy_quote": " ", "application_policy_url": CAREERS},
        {"application_policy_quote": QUOTE, "application_policy_url": LINKEDIN},
    ],
)
def test_policy_without_quote_is_dropped(policy: str, missing: dict[str, Any]) -> None:
    checked = check(startup(application_policy=policy, **missing))
    item = checked.item
    assert (item.application_policy, item.application_policy_quote) == (None, None)
    assert checked.warnings == [
        "What they say about applications was left out: a quote and its page are needed."
    ]
    assert len(item.evidence) == 2


def test_policy_with_quote_is_stored_with_its_page(onboarded: TestClient, session: Session) -> None:
    item = startup(
        application_policy="page_only",
        application_policy_quote=QUOTE,
        application_policy_url=CAREERS,
        channels=[page(CAREERS), email("info@acme.example.com")],
    )
    # The page is in the evidence for something else already.
    item["evidence"].append(proof(CAREERS, "Work with us.", source_type="official_website"))
    (report,) = import_startups(onboarded, item)
    assert report["warnings"] == []
    opportunity = only_prospect(session).opportunity
    assert opportunity.application_policy == "page_only"
    assert opportunity.application_policy_quote == QUOTE
    assert excerpts(session, CAREERS) == ["Work with us.", QUOTE]
    quoted = rows(session, Evidence, Evidence.excerpt == QUOTE)[0]
    assert quoted.source_type == SourceType.OFFICIAL_WEBSITE


def test_welcome_by_email_needs_no_quote(onboarded: TestClient, session: Session) -> None:
    unproven = {"application_policy_quote": "Write to us!", "application_policy_url": LINKEDIN}
    (report,) = import_startups(onboarded, startup(application_policy="email_ok", **unproven))
    assert report["warnings"] == []
    opportunity = only_prospect(session).opportunity
    assert opportunity.application_policy == "email_ok"
    assert opportunity.application_policy_quote is None  # nothing is quoted without its page


# --- found again ----------------------------------------------------------------------------


def test_known_startup_in_another_campaign_is_a_duplicate(
    onboarded: TestClient, session: Session
) -> None:
    import_startups(onboarded, startup())
    prospect = only_prospect(session)
    prospect.status = ProspectStatus.ARCHIVED  # the user has put it away
    session.commit()

    launch = "https://acme.example.com/news/launch"
    newer = startup(
        title="Acme Example launches its app",
        signal={
            "type": "launch",
            "title": "Acme Example launches its app",
            "url": launch,
            "date": days_ago(3),
        },
        summary="Another text.",
        evidence=[proof(launch, "Our app is here.")],
        contacts=[person("Sam Sample", "CTO", channels=[email("sam@acme.example.com", TEAM)])],
        channels=[page(CAREERS)],
    )
    campaign = other_campaign(onboarded)
    (report,) = import_startups(onboarded, newer, campaign_id=campaign, position="internship")
    again = only_prospect(session)
    assert (report["outcome"], report["reason"]) == ("duplicate", KNOWN)
    assert report["prospect_id"] == again.id
    assert again.status == ProspectStatus.ARCHIVED
    # The older evidence is kept, and people and channels are added.
    assert excerpts(session, NEWS) and excerpts(session, launch) == ["Our app is here."]
    assert {c.full_name for c in rows(session, Contact)} == {"Robin Sample", "Sam Sample"}
    assert again.contact.full_name == "Sam Sample"
    assert {c.value for c in rows(session, ContactChannel)} == {
        "jobs@acme.example.com",
        "sam@acme.example.com",
        CAREERS,
    }
    # The newer sign wins. The request and the summary stay.
    opportunity = again.opportunity
    assert opportunity.title == opportunity.signal["title"] == "Acme Example launches its app"
    assert opportunity.posted_at.date() == TODAY - timedelta(days=3)
    assert opportunity.description == "Builds an ordering API with Python and FastAPI."
    assert opportunity.url_normalized == "startup:https://acme.example.com/"
    assert read_request(again).position == WantedPosition.JUNIOR_JOB

    # An older one does not, and neither does another one from the same day.
    older = startup()
    same_day = startup(signal={**SIGN, "title": "Acme Example wins a prize", "date": days_ago(3)})
    for item in (older, same_day):
        (report,) = import_startups(onboarded, item)
        assert report["outcome"] == "duplicate"
        opportunity = only_prospect(session).opportunity
        assert opportunity.title == opportunity.signal["title"] == "Acme Example launches its app"
        assert opportunity.posted_at.date() == TODAY - timedelta(days=3)
    assert len(rows(session, Opportunity)) == 1


def test_a_newer_sign_on_a_known_page_has_its_own_excerpt(
    onboarded: TestClient, session: Session
) -> None:
    import_startups(onboarded, startup())
    sign = {**SIGN, "title": "Acme Example opens an office", "date": days_ago(1)}
    evidence = [proof(NEWS, "Acme Example opens an office.")]
    import_startups(onboarded, startup(signal=sign, evidence=evidence))
    assert excerpts(session, NEWS) == [
        "Acme Example raises a seed round.",
        "Acme Example opens an office.",
    ]
    before = len(rows(session, Evidence))
    without_excerpt = [proof(NEWS)]
    for repeated in (evidence, without_excerpt):  # nothing new
        import_startups(onboarded, startup(signal=sign, evidence=repeated))
        assert len(rows(session, Evidence)) == before


def funding(days: int) -> dict[str, Any]:
    return startup(signal={**SIGN, "date": days_ago(days)})


def dated_team(days: int) -> dict[str, Any]:
    evidence = [proof(CAREERS, "Our team is growing.")]
    return startup(signal={**HIRING, "date": days_ago(days)}, evidence=evidence)


@pytest.mark.parametrize(
    ("stored", "days_later", "found", "is_replaced"),
    [
        # A page about a growing team without a date says less than a sign with one.
        (funding(10), 0, growing(days_ago(2)), False),
        (funding(10), 173, growing(days_ago(2)), False),  # 183 days old by now
        (funding(10), 174, growing(days_ago(2)), True),  # and 184
        (dated_team(10), 0, growing(days_ago(2)), False),
        (growing(days_ago(2)), 0, funding(100), True),
        (growing(days_ago(2)), 0, dated_team(100), True),
        # Two without a date: the page that was read last.
        (growing(days_ago(20)), 0, growing(days_ago(2)), True),
        (growing(days_ago(2)), 0, growing(days_ago(20)), False),
        # Two with a date.
        (funding(10), 0, dated_team(3), True),
        (funding(10), 0, dated_team(30), False),
    ],
)
def test_which_sign_stays(
    onboarded: TestClient,
    session: Session,
    stored: dict[str, Any],
    days_later: int,
    found: dict[str, Any],
    is_replaced: bool,
) -> None:
    import_startups(onboarded, stored)
    opportunity = only_prospect(session).opportunity
    if days_later:
        earlier = date.fromisoformat(opportunity.signal["date"]) - timedelta(days=days_later)
        opportunity.signal = {**opportunity.signal, "date": earlier.isoformat()}
        opportunity.posted_at -= timedelta(days=days_later)
        session.commit()
    before = (opportunity.signal, opportunity.title, opportunity.posted_at)

    (report,) = import_startups(onboarded, found)
    assert report["outcome"] == "duplicate"
    opportunity = only_prospect(session).opportunity
    if not is_replaced:
        assert (opportunity.signal, opportunity.title, opportunity.posted_at) == before
        return
    sign, day = found["signal"], found["signal"].get("date")
    assert (opportunity.signal["type"], opportunity.title) == (sign["type"], sign["title"])
    # Without a date on the page nothing says when it was published.
    posted = opportunity.posted_at
    assert (posted.date().isoformat() if posted else None) == day


def test_an_unreadable_sign_is_replaced(onboarded: TestClient, session: Session) -> None:
    import_startups(onboarded, startup())
    only_prospect(session).opportunity.signal = {"type": "funding"}
    session.commit()
    import_startups(onboarded, growing(days_ago(2)))
    opportunity = only_prospect(session).opportunity
    assert opportunity.signal["type"] == "growing_team" and opportunity.posted_at is None


@pytest.mark.parametrize("is_deleted", [True, False])
def test_known_startup_without_its_opportunity_gets_one(
    onboarded: TestClient, session: Session, is_deleted: bool
) -> None:
    import_startups(onboarded, startup())
    prospect = only_prospect(session)
    opportunity, prospect.opportunity = prospect.opportunity, None
    if is_deleted:
        session.delete(opportunity)
    session.commit()
    (report,) = import_startups(onboarded, startup())
    prospect = only_prospect(session)
    assert (report["outcome"], report["prospect_id"]) == ("duplicate", prospect.id)
    (opportunity,) = rows(session, Opportunity)
    assert prospect.opportunity_id == opportunity.id
    assert read_signal(opportunity) is not None and opportunity.posted_at is not None


def test_other_page_of_the_same_website_is_the_same_startup(
    onboarded: TestClient, session: Session
) -> None:
    import_startups(onboarded, startup())
    german = startup()
    german["organization"].update(name="ACME", website="https://acme.example.com/de")
    (report,) = import_startups(onboarded, german)
    assert (report["outcome"], report["reason"]) == ("duplicate", KNOWN)
    assert len(rows(session, Opportunity)) == len(rows(session, Organization)) == 1
    # Also when both are in one result.
    again = import_startups(onboarded, startup(), german)
    assert [report["prospect_id"] for report in again] == [only_prospect(session).id] * 2


# --- several startups on one website --------------------------------------------------------


@pytest.mark.parametrize("in_one_result", [True, False])
@pytest.mark.parametrize(
    ("first", "second"),
    [
        (f"{HUB}/startups/alpha", f"{HUB}/startups/beta"),
        (f"{HUB}/startups/alpha", f"{HUB}/de/startups/beta/"),
        (f"{HUB}/show?id=1", f"{HUB}/show?id=2"),
        (HUB, f"{HUB}/startups/beta"),
        (f"{HUB}/en", f"{HUB}/startups/beta"),
        (f"{HUB}/startups/alpha", HUB),
        (f"{HUB}/startups/alpha", f"{HUB}/de"),
    ],
)
def test_another_startup_on_the_same_host_is_refused(
    onboarded: TestClient, session: Session, first: str, second: str, in_one_result: bool
) -> None:
    alpha, beta = at(first, "Alpha Works GmbH"), at(second, "Beta Foods GmbH")
    if in_one_result:
        reports = import_startups(onboarded, alpha, beta)
    else:
        reports = [*import_startups(onboarded, alpha), *import_startups(onboarded, beta)]
    assert [(r["outcome"], r["reason"]) for r in reports] == [
        ("imported", None),
        ("rejected", OTHER_OWNER),
    ]
    # Nothing of the second one is stored, least of all with the first one.
    prospect = only_prospect(session)
    assert [o.name for o in rows(session, Organization)] == ["Alpha Works GmbH"]
    assert [c.full_name for c in rows(session, Contact)] == ["Kim Alpha"]
    assert [c.value for c in rows(session, ContactChannel)] == ["jobs@alpha.example.com"]
    assert len(rows(session, Opportunity)) == 1
    assert prospect.opportunity.description == "Works on alpha."
    assert eligibility(onboarded, prospect.id)["greets"] == "Kim Alpha"


@pytest.mark.parametrize(
    ("first", "second", "names"),
    [
        # The same page is the same startup, whatever it is called there.
        (f"{HUB}/startups/alpha", f"{HUB}/startups/alpha/", ("Alpha Works", "Umbrella")),
        (f"{HUB}/startups/alpha", f"{HUB}/de/startups/alpha", ("Alpha Works", "Umbrella")),
        (HUB, f"{HUB}/en-gb/", ("Alpha Works", "Umbrella")),
        (f"{HUB}/de/index.html", HUB, ("Alpha Works", "Umbrella")),
        (f"{HUB}/?lang=de", HUB, ("Alpha Works", "Umbrella")),
        # And so is another page of theirs, when one name is part of the other.
        (f"{HUB}/startups/alpha", f"{HUB}/company", ("Alpha Works", "ALPHA GmbH")),
        (HUB, f"{HUB}/company", ("Alpha Wörks", "Älpha")),
        (HUB, f"{HUB}/company", ("Digital Labs", "Digital Labs GmbH")),
    ],
)
def test_the_same_startup_on_the_same_host(
    onboarded: TestClient, session: Session, first: str, second: str, names: tuple[str, str]
) -> None:
    items = [at(first, names[0]), at(second, names[1], contacts=[], channels=[page(CAREERS)])]
    reports = [import_startups(onboarded, item)[0] for item in items]
    assert [report["outcome"] for report in reports] == ["imported", "duplicate"]
    assert reports[1]["prospect_id"] == only_prospect(session).id
    assert len(rows(session, Organization)) == len(rows(session, Opportunity)) == 1


def import_pair(
    client: TestClient, host: str, names: tuple[str, str], *, in_one_result: bool
) -> list[dict[str, Any]]:
    """Two pages on one host, in this order. The addresses are different ones on every host."""
    items = []
    for number, name in enumerate(names):
        address = f"jobs{number}@{host.removeprefix('https://')}"
        items.append(at(f"{host}/startups/{number}", name, channels=[email(address)]))
    if in_one_result:
        return import_startups(client, *items)
    return [report for item in items for report in import_startups(client, item)]


def hosts_for_every_way() -> list[tuple[str, bool, bool]]:
    """A host of its own for one result or two, in the given order or the other one."""
    ways = [(one, turned) for one in (True, False) for turned in (True, False)]
    return [(f"https://hub{i}.example.org", *way) for i, way in enumerate(ways)]


@pytest.mark.parametrize(
    "names",
    [
        *(
            (f"Alpha {ending}", f"Beta {ending}")
            for ending in (
                "UG (haftungsbeschränkt)", "SE", "GbR", "mbH", "gGmbH", "S.A.S.", "B.V.",
                "S.r.l.", "L.L.C.", "G.m.b.H.", "e.V.", "Pte. Ltd.",
                "Health", "Robotics", "Energy", "Berlin", "Ventures", "3D",
                "Labs", "Health GmbH & Co. KG",
            )
        ),
        ("The Alpha AI", "The Beta AI"),
        # Of one name only a word is left that many have.
        ("Digital Health", "Alpha Health"),
        ("A.B. Health", "C.D. Health"),
        ("AI Health", "Beta Health GmbH"),
        ("The Mobility Hub", "Alpha Mobility"),
        ("Alpha & Co", "B & Co"),
        ("Acme Health", "Acme Robotics"),
        # Nothing is left of one name but its legal form, which the other one has too.
        ("Digital SE", "Alpha SE"),
        ("Data Labs UG (haftungsbeschränkt)", "Alpha UG (haftungsbeschränkt)"),
        ("The Hub S.r.l.", "Alpha S.r.l."),
        ("Data A/S", "Alpha A/S"),
    ],
    ids=" - ".join,
)  # fmt: skip
def test_two_names_on_one_host_are_two_startups(
    onboarded: TestClient, session: Session, names: tuple[str, str]
) -> None:
    for host, in_one_result, is_turned in hosts_for_every_way():
        pair = (names[1], names[0]) if is_turned else names
        reports = import_pair(onboarded, host, pair, in_one_result=in_one_result)
        assert [report["reason"] for report in reports] == [None, OTHER_OWNER], (pair, host)
        # The second one's CTO must not end up with the first one.
        (organization,) = rows(session, Organization, Organization.website_url.startswith(host))
        people = rows(session, Contact, Contact.organization_id == organization.id)
        assert organization.name == pair[0]
        assert [person.full_name for person in people] == [f"Kim {pair[0].split()[0]}"]


@pytest.mark.parametrize(
    "names",
    [
        ("Acme", "Acme Example GmbH"),
        ("ACME.io", "Acme"),
        ("AcmeExample", "Acme Example"),
        ("AcmeExample UG (haftungsbeschränkt)", "Acme-Example"),
        ("Acme UG (haftungsbeschränkt)", "Acme SE"),
        ("Acme Health S.A.S.", "ACME Health SAS"),
        ("The Acme Group", "Acme e.V."),
        ("Digital Labs", "Digital Labs GmbH"),
        ("3D", "3 D GmbH"),
        ("Acme AI", "The Acme"),
        ("Digital Health", "Digital Health Berlin"),
    ],
    ids=" - ".join,
)
def test_two_ways_to_write_a_name_are_one_startup(
    onboarded: TestClient, session: Session, names: tuple[str, str]
) -> None:
    for host, in_one_result, is_turned in hosts_for_every_way():
        pair = (names[1], names[0]) if is_turned else names
        reports = import_pair(onboarded, host, pair, in_one_result=in_one_result)
        assert [report["reason"] for report in reports] == [None, KNOWN], (pair, host)
        assert reports[0]["prospect_id"] == reports[1]["prospect_id"]


@pytest.mark.parametrize("in_one_result", [True, False])
def test_startups_that_only_differ_behind_the_hash(
    onboarded: TestClient, session: Session, in_one_result: bool
) -> None:
    alpha, beta = (
        at(f"{HUB}/#/startups/{name.split()[0].lower()}", name)
        for name in ("Alpha Works", "Beta Foods")
    )
    if in_one_result:
        reports = import_startups(onboarded, alpha, beta)
    else:
        reports = [import_startups(onboarded, item)[0] for item in (alpha, beta)]
    assert [report["reason"] for report in reports] == [None, OTHER_OWNER]
    assert [contact.full_name for contact in rows(session, Contact)] == ["Kim Alpha"]
    # The same one again, also when only an anchor on its page is another one.
    again = at(f"{HUB}/#/startups/alpha", "Alpha")
    (report,) = import_startups(onboarded, again)
    assert (report["reason"], report["prospect_id"]) == (KNOWN, reports[0]["prospect_id"])


def test_anchor_on_the_page_of_a_startup_is_the_same_page(onboarded: TestClient) -> None:
    first, second = (
        import_startups(onboarded, startup(organization={"name": "Acme Example", "website": url}))
        for url in (SITE, f"{SITE}/#team")
    )
    assert (second[0]["reason"], second[0]["prospect_id"]) == (KNOWN, first[0]["prospect_id"])


def test_names_without_letters_are_not_the_same() -> None:
    found = ResultOrganization(name="***", website=f"{HUB}/startups/1")
    stored = Organization(name="+++", domain="incubator.example.org", website_url=HUB)
    assert not is_same_organization(found, stored)


@pytest.mark.parametrize(
    ("name", "website", "expected"),
    [
        # Nothing but a start page: the whole host is theirs.
        *(("Alpha Works", f"{HUB}{path}", True) for path in (
            "", "/", "/en", "/en-gb/", "/home", "/Home.html", "/de/home.html", "/index.php",
            "/de/start", "/welcome", "/startseite.html", "/?lang=de", "/?utm_source=news",
        )),
        # One page among others.
        *(("Alpha Works", f"{HUB}{path}", False) for path in (
            "/startups/alpha", "/alpha", "/alpha.html", "/de/alpha", "/start/alpha", "/show?id=1",
            "/?id=1", "/home?id=1", "/../alpha", ":8443/",
        )),
        # The name is in the host, so the page may be any.
        ("Acme Example GmbH", "https://acme.example.com/product", True),
        ("Acme Example GmbH", "https://www.get-acme.example.com/show?id=1", True),
        ("Älpha Works", "https://alpha.example.com/en/product", True),
        ("Acme", "https://acme.example.com:8443/product", True),
        # These words do not tell whose host it is.
        ("Alpha Digital Labs", "https://digital-labs.example.org/alpha", False),
        ("Alpha GmbH", "https://gmbh-founders.example.org/alpha", False),
        ("Q2 Robotics", "https://q2.example.org/robotics", False),
        ("Alpha Org", f"{HUB}/alpha", False),
        ("***", f"{HUB}/startups/1", False),
        # What follows "#" can be a page, too.
        *(("Alpha Works", f"{HUB}{path}", False) for path in (
            "/#/startups/alpha", "#/startups/alpha", "/#!/startups/alpha", "/en/#alpha",
            "/index.html#/alpha",
        )),
        *(("Alpha Works", f"{HUB}{path}", True) for path in ("/#", "/#/", "/#!/", "/#/home")),
        ("Acme Example GmbH", "https://acme.example.com/#/product", True),
        # A short word can be part of another one, unless it stands at the start or the end.
        ("Art Works", "https://startup-center.example.org/art", False),
        ("Arty Works", "https://partygroup.example.org/arty", False),
        ("Art Works", "https://art.example.org/product", True),
        ("Art Works", "https://get-artnow.example.org/product", True),
        ("Art Works", "https://goart.example.org/product", True),
        ("Alpha Works", "https://getalphanow.example.org/product", True),
    ],
)  # fmt: skip
def test_whose_site_a_page_is_on(name: str, website: str, expected: bool) -> None:
    assert is_own_site(name, website) is expected


def test_refused_startup_is_not_listed_twice(onboarded: TestClient, session: Session) -> None:
    beta = at(f"{HUB}/startups/beta", "Beta Foods")
    reports = import_startups(onboarded, at(HUB, "Alpha Works"), beta, beta)
    assert [report["reason"] for report in reports] == [None, OTHER_OWNER, OTHER_OWNER]


@pytest.mark.parametrize("website", [HUB, None])
def test_host_of_a_stored_client(
    onboarded: TestClient, session: Session, website: str | None
) -> None:
    session.add(
        Organization(
            name="Example Incubator",
            normalized_name="example incubator",
            domain="incubator.example.org",
            website_url=website,
        )
    )
    session.commit()
    (report,) = import_startups(onboarded, at(f"{HUB}/startups/beta", "Beta Foods"))
    assert (report["outcome"], report["reason"]) == ("rejected", OTHER_OWNER)
    assert rows(session, Prospect) == []


def test_known_startup_whose_old_host_has_another_one_now(
    onboarded: TestClient, session: Session
) -> None:
    alpha, beta = (at(f"{HUB}/startups/{n.lower()}", f"{n} Works") for n in ("Alpha", "Beta"))
    beta["organization"]["name"] = "Beta Foods"
    import_startups(onboarded, alpha)
    organization = only_prospect(session).organization
    organization.domain, organization.website_url = "alpha.example.com", "https://alpha.example.com"
    session.commit()
    assert import_startups(onboarded, beta)[0]["outcome"] == "imported"

    # The page of the first one is still known, so nothing of it goes to the second one.
    alpha["contacts"] = [person("Sam Sample", "CTO")]
    (report,) = import_startups(onboarded, alpha)
    first, second = rows(session, Prospect)
    assert (report["outcome"], report["prospect_id"]) == ("duplicate", first.id)
    names = {c.full_name: c.organization_id for c in rows(session, Contact)}
    assert names["Sam Sample"] == first.organization_id != second.organization_id
    assert second.contact.full_name == "Kim Beta"
    assert first.organization.domain == "alpha.example.com"


ENGLISH = "https://en.acme.example.com"


@pytest.mark.parametrize(
    ("first", "second", "domain"),
    [
        (SITE, ENGLISH, "acme.example.com"),
        (SITE, "https://app.acme.example.com/login", "acme.example.com"),
        (ENGLISH, SITE, "en.acme.example.com"),
    ],
)
def test_a_subdomain_is_the_same_startup(
    onboarded: TestClient, session: Session, first: str, second: str, domain: str
) -> None:
    again = at(second, "ACME Example", contacts=[person("Sam Sample", "CTO")])
    again["organization"]["country"] = "FR"  # their French site
    import_startups(onboarded, at(first, "Acme Example GmbH"))
    (report,) = import_startups(onboarded, again)
    prospect = only_prospect(session)
    assert (report["outcome"], report["prospect_id"]) == ("duplicate", prospect.id)
    (organization,) = rows(session, Organization)
    assert (organization.domain, organization.website_url) == (domain, first)
    assert {c.full_name for c in rows(session, Contact)} == {"Kim Acme", "Sam Sample"}


def test_other_hosts_stay_apart(onboarded: TestClient, session: Session) -> None:
    items = [
        # The same name, but neither lies below the other.
        at("https://a.github.io", "Acme Example"),
        at("https://b.github.io", "Acme Example", channels=[page(CAREERS)]),
        # A name of its own below a known host.
        at("https://beta.a.github.io", "Beta Foods"),
    ]
    reports = import_startups(onboarded, *items)
    assert [report["outcome"] for report in reports] == ["imported"] * 3
    assert [o.domain for o in rows(session, Organization)] == [
        "a.github.io",
        "b.github.io",
        "beta.a.github.io",
    ]


@pytest.mark.parametrize("domain", [None, "acme.example.com", "en.acme.example.com"])
def test_a_research_group_is_never_the_startup(
    onboarded: TestClient, session: Session, domain: str | None
) -> None:
    university = Organization(name="Example University", normalized_name="example university")
    session.add(university)
    session.flush()
    group = Organization(
        name="Acme Example",
        normalized_name="acme example",
        org_type=OrganizationType.RESEARCH_GROUP,
        parent_id=university.id,
        domain=domain,
    )
    session.add(group)
    session.commit()
    for outcome in ("imported", "duplicate"):
        (report,) = import_startups(onboarded, startup())
        assert report["outcome"] == outcome
    session.refresh(group)
    found = only_prospect(session).organization
    assert found.id != group.id and found.parent_id is None
    assert (group.domain, group.website_url) == (domain, None)
    assert found.domain == (None if domain == "acme.example.com" else "acme.example.com")
    assert {c.organization_id for c in rows(session, Contact)} == {found.id}


# --- people found by another agent on a site that is not accepted ---------------------------


def lead_with_people(*people: dict[str, Any]) -> dict[str, Any]:
    return make_item(
        kind="client", title="Acme needs an API", url=SITE, channels=[], contacts=list(people)
    )


def test_people_from_linkedin_are_not_written_to(onboarded: TestClient, session: Session) -> None:
    profile = "https://www.linkedin.com/in/sam-sample"
    sam = person("Sam Sample", "CTO", source_url=profile, channels=[email("sam@acme.example.com")])
    kim = person("Kim Example", "Head of Engineering", source_url=profile, profile_url=profile)
    import_into(onboarded, new_run(onboarded, "client_hunter"), lead_with_people(sam, kim))
    (client,) = rows(session, Prospect)
    before = eligibility(onboarded, client.id)

    import_startups(onboarded, startup(contacts=[]))
    _, found = rows(session, Prospect)
    assert found.organization_id == client.organization_id
    assert found.contact_id is None
    listed = eligibility(onboarded, found.id)
    assert (listed["people"], listed["greets"]) == ([], None)
    assert [channel["value"] for channel in listed["channels"]] == ["jobs@acme.example.com"]

    import_startups(onboarded, startup())  # with Robin Sample, the CEO, from their team page
    assert rows(session, Prospect)[1].contact.full_name == "Robin Sample"
    listed = eligibility(onboarded, found.id)
    assert [entry["name"] for entry in listed["people"]] == ["Robin Sample"]
    assert listed["greets"] == "Robin Sample"

    # Their own page names the CTO too: now everything about the person counts.
    import_startups(onboarded, startup(contacts=[person("Sam Sample", "CTO")]))
    assert rows(session, Prospect)[1].contact.full_name == "Sam Sample"
    listed = eligibility(onboarded, found.id)
    assert listed["greets"] == "Sam Sample"
    assert listed["channels"][0]["value"] == "sam@acme.example.com"

    # The client lead keeps everybody.
    after = eligibility(onboarded, client.id)
    known = {channel["value"] for channel in before["channels"]}
    assert known == {"sam@acme.example.com"}
    assert known < {channel["value"] for channel in after["channels"]}
    assert [entry["name"] for entry in before["people"]] == ["Kim Example"]
    assert {entry["name"] for entry in after["people"]} == {"Kim Example", "Robin Sample"}


def test_startup_whose_website_the_user_changed_is_still_known(
    onboarded: TestClient, session: Session
) -> None:
    import_startups(onboarded, startup())
    organization = only_prospect(session).organization
    organization.domain, organization.website_url = "acme.example.net", "https://acme.example.net"
    session.commit()
    cto = person("Sam Sample", "CTO")
    (report,) = import_startups(onboarded, startup(contacts=[cto]))
    assert (report["outcome"], report["reason"]) == ("duplicate", KNOWN)
    prospect = only_prospect(session)
    assert len(rows(session, Opportunity)) == len(rows(session, Organization)) == 1
    assert prospect.contact.full_name == "Sam Sample"  # added to the known organization

    # Also when another organization has the old address by now.
    session.add(
        Organization(name="Other Example", normalized_name="other", domain="acme.example.com")
    )
    session.commit()
    (report,) = import_startups(onboarded, startup())
    assert (report["outcome"], report["prospect_id"]) == ("duplicate", only_prospect(session).id)


def test_summary_is_filled_when_it_was_empty(onboarded: TestClient, session: Session) -> None:
    import_startups(onboarded, startup(summary=None))
    assert only_prospect(session).opportunity.description is None
    import_startups(onboarded, startup())
    assert only_prospect(session).opportunity.description == STARTUP["summary"]


def policy(kind: str | None, quote: str | None = None) -> dict[str, Any]:
    url = CAREERS if quote else None
    return {
        "application_policy": kind,
        "application_policy_quote": quote,
        "application_policy_url": url,
    }


@pytest.mark.parametrize(
    ("stored", "found", "expected"),
    [
        (policy("page_only", QUOTE), policy(None), ("page_only", QUOTE)),
        (policy("page_only", QUOTE), policy("email_ok"), ("page_only", QUOTE)),
        (policy("page_only", QUOTE), policy("no_unsolicited"), ("page_only", QUOTE)),
        (
            policy("page_only", QUOTE),
            policy("no_unsolicited", "No unsolicited applications."),
            ("no_unsolicited", "No unsolicited applications."),
        ),
        (policy("email_ok"), policy("page_only", QUOTE), ("page_only", QUOTE)),
        (policy(None), policy("email_ok"), ("email_ok", None)),
    ],
)
def test_policy_of_a_known_startup(
    onboarded: TestClient,
    session: Session,
    stored: dict[str, Any],
    found: dict[str, Any],
    expected: tuple[str, str | None],
) -> None:
    import_startups(onboarded, startup(**stored))
    # Also when the sign in the new result is older.
    import_startups(onboarded, startup(signal={**SIGN, "date": days_ago(90)}, **found))
    opportunity = only_prospect(session).opportunity
    assert (opportunity.application_policy, opportunity.application_policy_quote) == expected
    if expected[1]:
        assert expected[1] in excerpts(session, CAREERS)


@pytest.mark.parametrize("demo_first", [True, False])
def test_demo_and_real_startups_never_mix(
    onboarded: TestClient, session: Session, app_paths: AppPaths, demo_first: bool
) -> None:
    request = RunRequest(
        ResearchAgent.STARTUP_HUNTER, ResearchMode.MANUAL, position=WantedPosition.JUNIOR_JOB
    )

    def demo_run() -> dict[str, Any]:
        run: ResearchRun = create_run(session, app_paths, request, demo=True)
        return {"id": run.id, "task_id": run.task_uuid}

    # One address can only be stored once, so each side has its own.
    demo_item = startup(channels=[email("demo@acme.example.com")])
    steps = [lambda: import_into(onboarded, demo_run(), demo_item)]
    steps.insert(demo_first, lambda: import_startups(onboarded, startup()))
    outcomes = [step()[0]["outcome"] for step in (*steps, *steps)]
    assert outcomes == ["imported", "imported", "duplicate", "duplicate"]

    prospects = rows(session, Prospect)
    assert sorted(prospect.is_demo for prospect in prospects) == [False, True]
    for prospect in prospects:
        assert prospect.organization.is_demo == prospect.opportunity.is_demo == prospect.is_demo
        assert prospect.contact.is_demo == prospect.is_demo
    remove_demo(session, app_paths)
    real = only_prospect(session)
    assert real.organization is not None and real.opportunity is not None
    assert real.opportunity.url_normalized == "startup:https://acme.example.com/"
    assert [c.value for c in rows(session, ContactChannel)] == ["jobs@acme.example.com"]


def test_is_newer_compares_days_and_else_years() -> None:
    def sign(**when: Any) -> DirectSignal:
        return DirectSignal(type="project", title="Work", url=NEWS, **when)

    assert is_newer(sign(year=2025), None)
    assert is_newer(sign(date="2026-05-02"), sign(date="2026-05-01"))
    assert not is_newer(sign(date="2026-05-01"), sign(date="2026-05-01"))
    assert is_newer(sign(year=2026), sign(year=2025))
    assert not is_newer(sign(year=2025), sign(year=2025))
    assert is_newer(sign(year=2026), sign(date="2025-12-31"))
    assert not is_newer(sign(date="2025-12-31"), sign(year=2025))


def test_every_channel_type_has_a_name_for_the_warning() -> None:
    assert set(CHANNEL_NAMES) == set(get_args(ResultChannelType))


# --- the same person under another name -----------------------------------------------------

SAM_ACME = "sam.sample@acme.example.com"
SAM_PAGE = "https://acme.example.com/team/sam"


def own_email(value: str) -> dict[str, Any]:
    return email(value, TEAM, type="published_professional_email")


@pytest.mark.parametrize(
    ("first", "second", "people"),
    [
        # Without titles and spelling the name is the same.
        ({}, {"name": "Dr. Sam Sample"}, 1),
        ({"name": "Prof. Dr. Sam Sample"}, {}, 1),
        ({}, {"name": "Sample, Sam"}, 1),
        ({"name": "J\u00f6rg M\u00fcller"}, {"name": "Joerg Mueller"}, 1),
        # A short form needs the address or a page of their own.
        ({}, {"name": "Samuel Sample"}, 2),
        ({"channels": [own_email(SAM_ACME)]},
         {"name": "Samuel Sample", "channels": [own_email(SAM_ACME)]}, 1),
        ({"channels": [own_email(SAM_ACME)]}, {"name": "Samuel Sample"}, 2),
        ({"profile_url": TEAM}, {"name": "S. Sample", "profile_url": TEAM}, 2),
        ({"profile_url": SAM_PAGE}, {"name": "Samuel Sample"}, 2),
        ({}, {"name": "Robin Sample"}, 2),
        ({"name": "S. Sample"}, {"name": "S. Sample"}, 1),
    ],
)  # fmt: skip
@pytest.mark.parametrize("in_one_result", [True, False])
def test_person_of_a_startup_is_found_again(
    onboarded: TestClient, session: Session, first: dict[str, Any], second: dict[str, Any],
    people: int, in_one_result: bool,
) -> None:  # fmt: skip
    check_people_of_a_startup(onboarded, session, first, second, people, in_one_result)


@pytest.mark.parametrize(("in_one_result", "people"), [(True, 2), (False, 1)])
@pytest.mark.parametrize("name", ["Samuel Sample", "Robin Sample", "Dr. Robin Sample"])
@pytest.mark.parametrize("address", ["x7@acme.example.com", SAM_ACME])
def test_later_person_with_the_address_and_last_name_of_a_stored_one(
    onboarded: TestClient, session: Session, address: str, name: str, in_one_result: bool,
    people: int,
) -> None:  # fmt: skip
    """That is the stored person under another first name, unless one result names both."""
    if in_one_result and address == SAM_ACME and name == "Samuel Sample":
        people = 1  # a short form with the address in the name is proof enough
    first = {"channels": [own_email(address)]}
    second = {"name": name, "channels": [own_email(address)]}
    check_people_of_a_startup(onboarded, session, first, second, people, in_one_result)


def check_people_of_a_startup(
    onboarded: TestClient, session: Session, first: dict[str, Any], second: dict[str, Any],
    people: int, in_one_result: bool,
) -> None:  # fmt: skip
    kim = person("Kim Example", "CEO")
    found = [
        person(entry.get("name", "Sam Sample"), "CTO",
               **{key: value for key, value in entry.items() if key != "name"})
        for entry in (first, second)
    ]  # fmt: skip
    if in_one_result:
        (report,) = import_startups(onboarded, startup(contacts=[kim, *found]))
    else:
        import_startups(onboarded, startup(contacts=[kim, found[0]]))
        (report,) = import_startups(onboarded, startup(contacts=[found[1], kim]))
    assert report["outcome"] != "rejected"
    names = [contact.full_name for contact in rows(session, Contact)]
    assert len(names) == people + 1 and names[:2] == ["Kim Example", found[0]["full_name"]]


@pytest.mark.parametrize(("in_one_result", "people"), [(False, 1), (True, 2)])
def test_page_of_their_own_finds_a_person_again(
    onboarded: TestClient, session: Session, in_one_result: bool, people: int
) -> None:
    """A page that one result gives for two names is not the page of one person."""
    first = person("Sam Sample", "CTO", profile_url=SAM_PAGE)
    second = person("S. Sample", "CTO", profile_url=SAM_PAGE)
    for contacts in ([first, second],) if in_one_result else ([first], [second]):
        (report,) = import_startups(onboarded, startup(contacts=contacts))
        assert report["outcome"] != "rejected"
    assert len(rows(session, Contact)) == people


@pytest.mark.parametrize("has_address", [True, False])
def test_short_name_that_fits_two_people_is_known_by_the_address_only(
    onboarded: TestClient, session: Session, has_address: bool
) -> None:
    pages = [f"https://acme.example.com/team/{name}" for name in ("sam", "sara")]
    team = [person("Sam Sample", "CTO", channels=[own_email("s.sample@acme.example.com")]),
            person("Sara Sample", "CEO", profile_url=pages[1])]  # fmt: skip
    import_startups(onboarded, startup(contacts=team))
    both = {"profile_url": pages[1], "channels": [own_email("s.sample@acme.example.com")]}
    alone = {"profile_url": TEAM}
    short = person("S. Sample", "CTO", **(both if has_address else alone))
    (report,) = import_startups(onboarded, startup(contacts=[short]))
    assert report["outcome"] != "rejected"
    names = [contact.full_name for contact in rows(session, Contact)]
    assert names == ["Sam Sample", "Sara Sample", *([] if has_address else ["S. Sample"])]


def test_older_contacts_with_one_name_stay_two(onboarded: TestClient, session: Session) -> None:
    """Stored before the title was left out. The name as it is written leads to its own row."""
    import_items(onboarded, [make_item()])
    organization = rows(session, Organization)[0]
    row = Contact(
        organization_id=organization.id, full_name="Dr. Sam Sample", normalized_name="dr sam sample"
    )
    session.add(row)
    session.commit()
    for name, role in (("Dr. Sam Sample", "CTO"), ("Sam Sample", "CEO")):
        (report,) = import_startups(onboarded, startup(contacts=[person(name, role)]))
        assert report["outcome"] != "rejected"
    assert len(rows(session, Contact)) == 2


@pytest.mark.parametrize("agent", ["job_hunter", "client_hunter", "research_hunter"])
def test_other_agents_store_people_as_before(
    onboarded: TestClient, session: Session, agent: str
) -> None:
    import_startups(onboarded, startup(contacts=[person("Sam Sample", "CTO")]))
    item = make_item(kind=agent.partition("_")[0])
    item["contacts"][0]["full_name"] = "Dr. Sam Sample"
    import_items(onboarded, [item], agent=agent)
    assert [c.full_name for c in rows(session, Contact)] == ["Sam Sample", "Dr. Sam Sample"]


# --- application pages of the startup itself --------------------------------------------------

ADVERT = "https://acme.example.com/careers/backend-engineer"
ACME_ITEM = {"name": "Acme Example", "website": SITE, "country": "DE", "org_type": "company"}


def advertised_job(**changes: Any) -> dict[str, Any]:
    values = {"organization": ACME_ITEM, "contacts": [], "channels": [page(ADVERT)]}
    return make_item(**{**values, **changes})


def shown(client: TestClient, prospect_id: int) -> list[str]:
    detail = client.get(f"/api/prospects/{prospect_id}").json()
    listed = [c["value"] for c in eligibility(client, prospect_id)["channels"]]
    assert sorted(listed) == sorted(c["value"] for c in detail["channels"])
    return listed


@pytest.mark.parametrize("is_job_first", [True, False])
@pytest.mark.parametrize("agent", ["job_hunter", "client_hunter", "research_hunter"])
def test_page_of_one_advertised_job_is_no_application_page(
    onboarded: TestClient, session: Session, agent: str, is_job_first: bool
) -> None:
    job = advertised_job(kind=agent.partition("_")[0])
    quoted = {
        "application_policy": "page_only",
        "application_policy_quote": QUOTE,
        "application_policy_url": CAREERS,
        "contacts": [],
        "channels": [email("jobs@acme.example.com")],
    }
    if is_job_first:
        import_items(onboarded, [job], agent=agent)
    (report,) = import_startups(onboarded, startup(**quoted))
    if not is_job_first:
        import_items(onboarded, [job], agent=agent)
    id_ = report["prospect_id"]
    assert shown(onboarded, id_) == ["jobs@acme.example.com"]
    found = eligibility(onboarded, id_)
    assert found["status"] == "ineligible" and QUOTE in found["channels"][0]["reasons"][0]
    other = next(p.id for p in rows(session, Prospect) if p.id != id_)
    assert ADVERT in shown(onboarded, other)


@pytest.mark.parametrize("is_job_first", [True, False])
@pytest.mark.parametrize("kind", ["application_url", "contact_form"])
def test_page_that_the_startup_and_a_job_give(
    onboarded: TestClient, session: Session, kind: str, is_job_first: bool
) -> None:
    job = advertised_job(channels=[page(CAREERS, source=CAREERS)])
    if is_job_first:
        import_items(onboarded, [job])
    item = startup(contacts=[], channels=[page(CAREERS, kind, source=CAREERS)])
    (report,) = import_startups(onboarded, item)
    if not is_job_first:
        import_items(onboarded, [job])
    for prospect in rows(session, Prospect):
        assert shown(onboarded, prospect.id) == [CAREERS]
        detail = onboarded.get(f"/api/prospects/{prospect.id}").json()
        assert [e["source_url"] for e in detail["channels"][0]["evidence"]] == [CAREERS]
    found = eligibility(onboarded, report["prospect_id"])
    assert found["channels"][0]["rank_label"] == "Application page"
    assert found["suggested_channel_id"] == found["channels"][0]["channel_id"]


def test_page_of_a_person_of_the_startup(onboarded: TestClient) -> None:
    team = [person("Sam Sample", "CTO", channels=[page(CAREERS)])]
    (report,) = import_startups(onboarded, startup(contacts=team, channels=[]))
    (channel,) = eligibility(onboarded, report["prospect_id"])["channels"]
    assert (channel["value"], channel["contact_name"]) == (CAREERS, "Sam Sample")


def test_filter_for_contacts_knows_the_pages_of_a_startup(
    onboarded: TestClient, session: Session
) -> None:
    """The address was taken by another company, so nothing is left but the page of a job."""
    taken = make_item(organization={"name": "Beta Example", "website": "https://beta.example.com"},
                      contacts=[], channels=[email("jobs@acme.example.com")])  # fmt: skip
    import_items(onboarded, [advertised_job()])
    import_items(onboarded, [{**taken, "url": "https://beta.example.com/job"}])
    item = startup(contacts=[], channels=[email("jobs@acme.example.com")])
    (report,) = import_startups(onboarded, item)
    assert shown(onboarded, report["prospect_id"]) == []
    for has_contact in (True, False):
        params = {"kind": "startup", "has_contact": has_contact}
        rows_ = onboarded.get("/api/prospects", params=params).json()["items"]
        assert len(rows_) == (0 if has_contact else 1)


@pytest.mark.parametrize("way", ["url", "website", "channel", "source"])
def test_link_that_opens_another_site_refuses_the_result(
    onboarded: TestClient, session: Session, way: str
) -> None:
    bad = "https://evil.example.org\\.acme.example.com/apply"
    item = {
        "url": startup(url=bad),
        "website": startup(organization={"name": "Acme Example", "website": bad}),
        "channel": startup(channels=[page(bad)]),
        "source": startup(contacts=[person("Sam Sample", "CTO", source_url=bad)]),
    }[way]
    (report,) = import_startups(onboarded, item)
    assert report["outcome"] == "rejected" and rows(session, Organization) == []


# --- titles that have changed -----------------------------------------------------------------


def read_on(days: int) -> dict[str, Any]:
    day = datetime.combine(TODAY - timedelta(days=days), time(8), UTC)
    return {"retrieved_at": day.isoformat()}


def test_somebody_who_left_is_not_greeted_as_cto(onboarded: TestClient, session: Session) -> None:
    ways = [email("jobs@acme.example.com")]
    cto = person("Sam Sample", "CTO", is_decision_maker=True, **read_on(9))
    team = [cto, person("Robin Sample", "CEO", **read_on(9))]
    (report,) = import_startups(onboarded, startup(contacts=team, channels=ways))
    id_ = report["prospect_id"]
    assert eligibility(onboarded, id_)["greets"] == "Sam Sample"
    left = person("Dr. Sam Sample", "Former CTO, now Advisor", **read_on(0))
    import_startups(onboarded, startup(contacts=[left], channels=ways))
    assert eligibility(onboarded, id_)["greets"] == "Robin Sample"
    session.expire_all()
    stored, other = rows(session, Contact)
    assert (stored.role_title, stored.is_decision_maker) == ("Former CTO, now Advisor", False)
    assert other.role_title == "CEO"
    quotes = [e.excerpt for e in rows(session, Evidence) if e.contact_id == stored.id]
    assert quotes == ["Sam Sample, CTO", "Dr. Sam Sample, Former CTO, now Advisor"]


@pytest.mark.parametrize(
    ("first", "second", "title"),
    [
        (("CTO", 5), ("CEO", 0), "CEO"),
        (("CTO", 5), ("CEO", 5), "CEO"),
        (("CTO", 0), ("CEO", 5), "CTO"),  # the older page says nothing new
        (("CTO", 5), (None, 0), "CTO"),
        (("CTO", 5), ("", 0), "CTO"),
        ((None, 0), ("CTO", 5), "CTO"),  # a gap
    ],
)
def test_title_of_the_newer_result_counts(
    onboarded: TestClient, session: Session, first: Any, second: Any, title: str
) -> None:
    for role, days in (first, second):
        team = [person("Sam Sample", role, **read_on(days))]
        (report,) = import_startups(onboarded, startup(contacts=team))
        assert report["outcome"] != "rejected"
    assert [contact.role_title for contact in rows(session, Contact)] == [title]


def test_title_without_an_accepted_source_changes_nothing(
    onboarded: TestClient, session: Session
) -> None:
    import_startups(onboarded, startup(contacts=[person("Sam Sample", "CTO")]))
    import_startups(
        onboarded, startup(contacts=[person("Sam Sample", "Advisor", source_url=LINKEDIN)])
    )
    assert [contact.role_title for contact in rows(session, Contact)] == ["CTO"]


@pytest.mark.parametrize("agent", ["job_hunter", "client_hunter", "research_hunter"])
def test_other_agents_only_fill_gaps(onboarded: TestClient, session: Session, agent: str) -> None:
    team = [person("Sam Sample", "CTO", **read_on(5)), person("Robin Sample", None, **read_on(5))]
    import_startups(onboarded, startup(contacts=team))
    newer = [person("Sam Sample", "Advisor"), person("Robin Sample", "CEO")]
    item = advertised_job(kind=agent.partition("_")[0], contacts=newer)
    import_items(onboarded, [item], agent=agent)
    assert [contact.role_title for contact in rows(session, Contact)] == ["CTO", "CEO"]
