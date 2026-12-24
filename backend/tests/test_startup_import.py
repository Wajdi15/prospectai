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
from prospectai.schemas.research import ResultChannelType, ResultItem
from prospectai.services.demo import remove_demo
from prospectai.services.direct_import import (
    CHANNEL_NAMES,
    CheckedItem,
    DirectItemError,
    check_startup,
    is_newer,
)
from prospectai.services.draft_tasks import build_draft_task
from prospectai.services.drafts import target
from prospectai.services.preferences import OutreachPreferences
from prospectai.services.research_tasks import RunRequest, create_run
from tests.research_data import make_item, make_result, new_run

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


# --- denied hosts and policies --------------------------------------------------------------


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


def test_undated_sign_replaces_an_older_one(onboarded: TestClient, session: Session) -> None:
    import_startups(onboarded, startup())
    import_startups(onboarded, growing(days_ago(2)))
    opportunity = only_prospect(session).opportunity
    assert opportunity.signal["type"] == "growing_team"
    assert opportunity.posted_at is None  # the date of the funding is not that of the team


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
