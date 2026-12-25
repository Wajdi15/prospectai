"""Reading published contact details from official websites."""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.enums import ChannelType, ProspectKind, SourceType
from prospectai.db.models import ContactChannel, Evidence, Organization
from prospectai.services.html_extract import (
    candidate_pages,
    find_emails,
    find_job_boards,
    find_phones,
    is_advert_url,
    parse_page,
)
from tests.conftest import FakeWeb
from tests.direct_data import add_channel, add_prospect, make_professor, make_startup
from tests.research_data import PERSONAL_DOMAIN, make_item
from tests.source_data import add_organization, enable
from tests.test_outreach import by_value, eligibility, import_items
from tests.test_providers import FAKE_KEY

SITE = "https://www.acme.example.com"
HOME = """<html><head><title>Acme Example</title><script>var x = "evil@acme.example.com";</script>
</head><body>
<nav><a href="/kontakt">Kontakt</a> <a href="/internal/team">Team</a>
<a href="/careers">Careers</a> <a href="https://www.linkedin.com/company/acme-example">LinkedIn</a>
<a href="/brochure.pdf">Brochure</a> <a href="javascript:alert(1)">x</a></nav>
<p>Write to <a href="mailto:info@acme.example.com?subject=Hi">our team</a>.</p>
</body></html>"""
# A mobile number that must be skipped, from Ofcom's range reserved for drama (07700 900xxx).
MOBILE = "+44 7700 900123"
MOBILE_TEL = "+447700900123"
CONTACT = f"""<html><head><title>Kontakt - Acme Example</title></head><body>
<h1>Kontakt</h1>
<p>Acme Example GmbH, Example Street 1, Berlin</p>
<p>Telefon: +44 20 7946 0123</p>
<p>Mobil: {MOBILE}</p>
<p>Applications: jobs@acme.example.com</p>
<p>Our CTO Jordan Sample: jordan.sample@acme.example.com</p>
<p>Old address: someone@{PERSONAL_DOMAIN}. Privacy: privacy@acme.example.com</p>
<p>Agency: hello@agency.example.org</p>
</body></html>"""
CAREERS = """<html><head><title>Careers</title></head><body>
<p>See our open roles on <a href="https://boards.greenhouse.io/acme-example">Greenhouse</a>.</p>
</body></html>"""


def serve_site(fake_web: FakeWeb) -> None:
    fake_web.add(f"{SITE}/robots.txt", text="User-agent: *\nDisallow: /internal\n",
                 content_type="text/plain")  # fmt: skip
    fake_web.add(f"{SITE}/", text=HOME)
    fake_web.add(f"{SITE}/kontakt", text=CONTACT)
    fake_web.add(f"{SITE}/careers", text=CAREERS)


def test_extraction_rules() -> None:
    page = parse_page(CONTACT, f"{SITE}/kontakt")
    emails = {e.value: e for e in find_emails(page, "acme.example.com")}
    assert set(emails) == {"jobs@acme.example.com", "jordan.sample@acme.example.com"}
    assert emails["jobs@acme.example.com"].role
    assert not emails["jordan.sample@acme.example.com"].role
    assert "Jordan Sample" in emails["jordan.sample@acme.example.com"].excerpt
    phones = [p.value for p in find_phones(page)]
    assert phones == ["+44 20 7946 0123"]  # the mobile number is skipped

    home = parse_page(HOME, f"{SITE}/")
    assert "evil@" not in home.text  # scripts are never read
    assert [e.value for e in find_emails(home, "acme.example.com")] == ["info@acme.example.com"]
    pages = candidate_pages(home, "acme.example.com", limit=10)
    assert pages[0] == f"{SITE}/kontakt"
    assert f"{SITE}/careers" in pages
    assert all("linkedin" not in p and not p.endswith(".pdf") for p in pages)
    linked = parse_page(
        '<p>Reception <a href="tel:+442079460999">020 7946 0999</a></p>'
        f'<p>Mobile: <a href="tel:{MOBILE_TEL}">{MOBILE}</a></p>',
        f"{SITE}/kontakt",
    )
    [reception] = find_phones(linked)
    assert reception.value == "+442079460999"
    assert "Reception 020 7946 0999" in reception.excerpt
    careers = parse_page(CAREERS, f"{SITE}/careers")
    assert find_job_boards(careers) == {"greenhouse": {"acme-example"}}


def test_scan_requires_the_source_to_be_on(onboarded: TestClient, session: Session) -> None:
    org = add_organization(session)
    response = onboarded.post(f"/api/organizations/{org}/scan-website")
    assert response.status_code == 409
    assert "turned off" in response.json()["detail"]


def test_scan_stores_published_channels_with_evidence(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    serve_site(fake_web)
    enable(onboarded, "websites")
    org = add_organization(session)
    response = onboarded.post(f"/api/organizations/{org}/scan-website")
    assert response.status_code == 200, response.text
    outcome = response.json()
    assert outcome["created"] == 5
    assert outcome["suggestions"] == {"greenhouse": ["acme-example"]}
    assert any("robots.txt" in s for s in outcome["skipped"])

    query = sa.select(ContactChannel).where(ContactChannel.organization_id == org)
    channels = {c.value: c for c in session.scalars(query)}
    assert set(channels) == {
        "info@acme.example.com",
        "jobs@acme.example.com",
        "jordan.sample@acme.example.com",
        "+44 20 7946 0123",
        f"{SITE}/careers",
    }
    assert (
        channels["info@acme.example.com"].channel_type == ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL
    )
    assert channels["jordan.sample@acme.example.com"].channel_type == (
        ChannelType.PUBLISHED_PROFESSIONAL_EMAIL
    )
    assert channels[f"{SITE}/careers"].channel_type == ChannelType.APPLICATION_URL
    for channel in channels.values():
        evidence = session.scalars(
            sa.select(Evidence).where(Evidence.contact_channel_id == channel.id)
        ).all()
        assert evidence and evidence[0].source_type == SourceType.OFFICIAL_WEBSITE
        assert evidence[0].content_sha256

    visited = fake_web.urls()
    assert not any("linkedin" in url or "/internal/" in url for url in visited)
    assert not any(url.endswith(".pdf") for url in visited)

    # A second scan finds the same channels and creates nothing new.
    again = onboarded.post(f"/api/organizations/{org}/scan-website").json()
    assert again["created"] == 0 and again["unchanged"] == 5


def test_robots_disallow_all_reads_nothing(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    fake_web.add(
        f"{SITE}/robots.txt", text="User-agent: *\nDisallow: /\n", content_type="text/plain"
    )
    fake_web.add(f"{SITE}/", text=HOME)
    enable(onboarded, "websites")
    org = add_organization(session)
    outcome = onboarded.post(f"/api/organizations/{org}/scan-website").json()
    assert outcome["created"] == 0
    assert "No page could be read." in outcome["messages"]
    assert f"{SITE}/" not in fake_web.urls()


def test_redirect_to_another_site_is_not_followed(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    fake_web.add(f"{SITE}/", status=301, headers={"location": "https://parked.example.net/"})
    enable(onboarded, "websites")
    org = add_organization(session)
    outcome = onboarded.post(f"/api/organizations/{org}/scan-website").json()
    assert outcome["created"] == 0
    assert "https://parked.example.net/" not in fake_web.urls()


@pytest.mark.parametrize(
    "location", ["https://xn--.example.org/", "https://a\uff03@www.acme.example.com/"]
)
def test_malformed_redirects_are_skipped_not_a_server_error(
    onboarded: TestClient, session: Session, fake_web: FakeWeb, location: str
) -> None:
    # A full-width "#" in the user info passes httpx but made urljoin raise ValueError.
    fake_web.add(f"{SITE}/", status=302, headers={"location": location})
    enable(onboarded, "websites")
    org = add_organization(session)
    response = onboarded.post(f"/api/organizations/{org}/scan-website")
    assert response.status_code == 200, response.text
    assert response.json()["created"] == 0


def test_hostile_charset_and_broken_markup_are_read(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    # charset=idna used to raise UnicodeError and "<![ " AssertionError in the HTML parser.
    fake_web.add(
        f"{SITE}/",
        text="<p>Write to info@acme.example.com</p><![ broken",
        content_type="text/html; charset=idna",
    )
    enable(onboarded, "websites")
    org = add_organization(session)
    response = onboarded.post(f"/api/organizations/{org}/scan-website")
    assert response.status_code == 200, response.text
    assert response.json()["created"] == 1


def test_demo_organizations_are_never_fetched(onboarded: TestClient, session: Session) -> None:
    enable(onboarded, "websites")
    org = add_organization(session, "Demo Example", domain="demo.example.com", demo=True)
    response = onboarded.post(f"/api/organizations/{org}/scan-website")
    assert response.status_code == 409


def test_local_cap_stops_further_scans(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    serve_site(fake_web)
    enable(onboarded, "websites", cap=1)
    org = add_organization(session)
    assert onboarded.post(f"/api/organizations/{org}/scan-website").status_code == 200
    response = onboarded.post(f"/api/organizations/{org}/scan-website")
    assert response.status_code == 429
    assert "limit of 1" in response.json()["detail"]
    source = next(s for s in onboarded.get("/api/sources").json() if s["id"] == "websites")
    assert source["usage"]["request_count"] == 1
    assert source["usage"]["blocked_reason"]


# --- contact forms --------------------------------------------------------------------------

MESSAGE = '<form action="/send"><input name="email"><textarea name="message"></textarea></form>'
NEWSLETTER = '<form action="/subscribe"><input type="email" name="email"></form>'
SEARCH = '<form role="search" action="/search"><input type="search" name="q"></form>'
CAPTCHA = '<textarea name="g-recaptcha-response"></textarea>'
TRAP = '<p style="display:none"><textarea name="ak_hp_textarea"></textarea></p>'


def serve(fake_web: FakeWeb, *links: str, **pages: str) -> None:
    """A start page with these links, and pages by path without the slash."""
    menu = " ".join(f'<a href="{link}">Contact</a>' for link in links)
    fake_web.add(f"{SITE}/", text=f"<title>Acme Example</title><nav>{menu}</nav>")
    for path, body in pages.items():
        fake_web.add(f"{SITE}/{path}", text=f"<title>Write to us</title>{body}")


def scan(client: TestClient, organization_id: int) -> dict:
    enable(client, "websites")
    response = client.post(f"/api/organizations/{organization_id}/scan-website")
    assert response.status_code == 200, response.text
    return response.json()


def stored(session: Session) -> dict[str, ChannelType]:
    session.expire_all()
    return {c.value: c.channel_type for c in session.scalars(sa.select(ContactChannel))}


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        (MESSAGE, True),
        (NEWSLETTER + MESSAGE, True),
        ("<form><textarea>", True),  # never closed, as on many real pages
        (NEWSLETTER, False),
        (SEARCH, False),
        ("<textarea></textarea>", False),
        (NEWSLETTER + "<textarea></textarea>", False),
        (f"<template>{MESSAGE}</template>", False),
        (f"<noscript>{MESSAGE}</noscript>", False),
        (f"<script>document.write('{MESSAGE}')</script>", False),
        (f"<!-- {MESSAGE} -->", False),
        (f"<form><input name='email'>{CAPTCHA}</form>", False),
        (f"<form><input name='email'>{TRAP}</form>", False),
        (f"<form>{TRAP}<textarea name='message'></textarea>{CAPTCHA}</form>", True),
    ],
)
def test_a_message_form_has_a_text_area(html: str, expected: bool) -> None:
    assert parse_page(html, f"{SITE}/contact").has_message_form is expected


@pytest.mark.parametrize("path", ["contact-us", "de/Kontakt", "fr/nous-contacter"])
def test_contact_page_with_form_is_recorded(
    onboarded: TestClient, session: Session, fake_web: FakeWeb, path: str
) -> None:
    serve(fake_web, f"/{path}", **{path: MESSAGE})
    org = add_organization(session)
    scan(onboarded, org)
    channel = session.scalars(sa.select(ContactChannel)).one()
    assert channel.organization_id == org
    assert channel.channel_type == ChannelType.CONTACT_FORM
    assert channel.value == channel.source_url == f"{SITE}/{path}"
    evidence = session.scalars(sa.select(Evidence)).one()
    assert evidence.contact_channel_id == channel.id
    assert (evidence.source_url, evidence.excerpt) == (channel.value, "Write to us")
    # Only the pages that were read before: a form needs no request of its own.
    assert fake_web.urls() == [f"{SITE}/robots.txt", f"{SITE}/", f"{SITE}/{path}"]
    scan(onboarded, org)
    assert stored(session) == {f"{SITE}/{path}": ChannelType.CONTACT_FORM}


@pytest.mark.parametrize(
    ("kinds", "shown"),
    [
        ([], False),
        ([ProspectKind.JOB, ProspectKind.CLIENT, ProspectKind.RESEARCH], False),
        ([ProspectKind.JOB, ProspectKind.STARTUP], True),
        ([ProspectKind.CLIENT, ProspectKind.PROFESSOR], True),
    ],
)
def test_only_startups_and_professors_hear_of_a_contact_form(
    onboarded: TestClient,
    session: Session,
    fake_web: FakeWeb,
    kinds: list[ProspectKind],
    shown: bool,
) -> None:
    """The others cannot use it, so neither the scan nor the list of sources offers it."""
    serve(fake_web, "/contact", contact=MESSAGE)
    organization = session.get(Organization, add_organization(session))
    assert organization is not None
    ids = [
        add_prospect(session, organization, kind, "Something", f"https://example.org/{kind}").id
        for kind in kinds
    ]
    first, again = scan(onboarded, organization.id), scan(onboarded, organization.id)
    assert (first["created"], again["unchanged"]) == ((1, 1) if shown else (0, 0))
    assert (again["created"], first["unchanged"]) == (0, 0)
    assert first["messages"] == first["skipped"] == []
    assert stored(session) == {f"{SITE}/contact": ChannelType.CONTACT_FORM}
    (evidence,) = onboarded.get("/api/evidence").json()["items"]
    assert evidence["supports"]["label"] == f"contact form: {SITE}/contact"
    assert evidence["supports"]["prospect_id"] == (ids[-1] if shown else None)


def test_newsletter_and_search_forms_are_not(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    serve(fake_web, "/contact", contact=NEWSLETTER + SEARCH)
    outcome = scan(onboarded, add_organization(session))
    assert outcome["created"] == 0 and outcome["messages"] == []
    assert stored(session) == {}


def test_only_the_path_makes_a_contact_page(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    host = "https://contact.acme.example.com"
    serve(fake_web, "/hello?topic=contact", "/about", f"{host}/hello", hello=MESSAGE, about=MESSAGE)
    fake_web.add(f"{host}/hello", text=MESSAGE)
    scan(onboarded, add_organization(session))
    assert {f"{SITE}/hello?topic=contact", f"{SITE}/about", f"{host}/hello"} <= set(fake_web.urls())
    assert stored(session) == {}


def test_a_form_on_another_site_is_not_recorded(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    form = "https://forms.example.org/contact"
    serve(fake_web, "/contact", form)
    fake_web.add(f"{SITE}/contact", status=302, headers={"location": form})
    fake_web.add(form, text=MESSAGE)
    scan(onboarded, add_organization(session))
    assert form not in fake_web.urls()
    assert stored(session) == {}


def test_a_form_of_a_shared_host_is_not_recorded(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    fake_web.add("https://www.notion.so/", text='<a href="/contact">Contact</a>')
    fake_web.add("https://www.notion.so/contact", text=MESSAGE)
    scan(onboarded, add_organization(session, domain="notion.so"))
    assert "https://www.notion.so/contact" in fake_web.urls()
    assert stored(session) == {}


@pytest.mark.parametrize("known", [True, False])
@pytest.mark.parametrize("kind", [ProspectKind.JOB, ProspectKind.CLIENT, ProspectKind.RESEARCH])
def test_a_contact_form_changes_nothing_for_other_prospects(
    onboarded: TestClient, session: Session, fake_web: FakeWeb, kind: ProspectKind, known: bool
) -> None:
    """With and without another way to write to the organization."""
    serve(fake_web, "/contact", contact=MESSAGE)
    organization = session.get(Organization, add_organization(session))
    assert organization is not None
    if known:
        office = ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL
        add_channel(session, organization, office, "info@acme.example.com")
        add_channel(session, organization, ChannelType.APPLICATION_URL, f"{SITE}/careers")
    page = "https://example.org"
    prospect = add_prospect(session, organization, kind, "Something else", f"{page}/other")
    startup = add_prospect(session, organization, ProspectKind.STARTUP, "Seed round", f"{page}/s")

    def seen() -> list:
        found = eligibility(onboarded, prospect.id)
        rows = []
        for has_contact in (True, False):
            query = {"kind": kind.value, "has_contact": has_contact}
            rows.append(onboarded.get("/api/prospects", params=query).json())
        return [
            {key: value for key, value in found.items() if key != "checked_at"},
            rows,
            onboarded.get(f"/api/prospects/{prospect.id}").json(),
            onboarded.get("/api/exports/prospects.json", params={"kind": kind.value}).json()[
                "prospects"
            ],
            onboarded.get("/api/evidence", params={"prospect_id": prospect.id}).json(),
        ]

    before = seen()
    assert scan(onboarded, organization.id)["created"] == 1
    assert seen() == before

    form = f"{SITE}/contact"
    assert by_value(eligibility(onboarded, startup.id))[form]["status"] == "eligible"
    detail = onboarded.get(f"/api/prospects/{startup.id}").json()
    assert form in [channel["value"] for channel in detail["channels"]]
    listed = onboarded.get("/api/prospects", params={"kind": "startup", "has_contact": True})
    assert listed.json()["total"] == 1

    channel = session.scalars(sa.select(ContactChannel).where(ContactChannel.value == form)).one()
    body = {"prospect_id": prospect.id, "channel_id": channel.id}
    assert onboarded.post("/api/drafts", json=body).status_code == 409


def test_an_application_page_with_a_form_stays_one(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    serve(fake_web, "/contact", "/jobs/contact", **{"contact": MESSAGE, "jobs/contact": MESSAGE})
    org = add_organization(session)
    organization = session.get(Organization, org)
    assert organization is not None
    add_channel(session, organization, ChannelType.APPLICATION_URL, f"{SITE}/contact")
    scan(onboarded, org)
    assert stored(session) == {
        f"{SITE}/contact": ChannelType.APPLICATION_URL,
        f"{SITE}/jobs/contact": ChannelType.APPLICATION_URL,
    }


def test_a_job_can_name_a_known_contact_form_as_its_application_page(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    """The order of scan and import must not decide whether the job can be applied for."""
    serve(fake_web, "/contact", contact=MESSAGE)
    scan(onboarded, add_organization(session))
    page = f"{SITE}/contact"
    assert stored(session) == {page: ChannelType.CONTACT_FORM}
    way = {"type": "application_url", "value": page, "source_url": page}
    (job,) = import_items(onboarded, [make_item(channels=[way], contacts=[])])
    assert stored(session) == {page: ChannelType.APPLICATION_URL}
    assert by_value(eligibility(onboarded, job))[page]["status"] == "eligible"


def test_a_research_group_has_no_website_scan(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    """It would collect addresses from the whole university."""
    enable(onboarded, "websites")
    group = make_professor(session).organization_id
    response = onboarded.post(f"/api/organizations/{group}/scan-website")
    assert response.status_code == 422
    assert response.json()["detail"] == "Website tools are not available for research groups."
    assert fake_web.requests == []


# --- the careers page of a startup ------------------------------------------------------------

ADVERT = "/careers/backend-engineer"


def add_startup(session: Session, organization_id: int, title: str = "Seed round") -> int:
    organization = session.get(Organization, organization_id)
    assert organization is not None
    url = f"https://news.example.org/{title.replace(' ', '-')}"
    return add_prospect(session, organization, ProspectKind.STARTUP, title, url).id


def ways(client: TestClient, prospect_id: int) -> list[str]:
    """The ways to write to them, the same on the page, for a draft and in the list filter."""
    found = [c["value"] for c in eligibility(client, prospect_id)["channels"]]
    detail = client.get(f"/api/prospects/{prospect_id}").json()
    assert sorted(found) == sorted(channel["value"] for channel in detail["channels"])
    for has_contact in (True, False):
        params = {"has_contact": has_contact}
        rows = client.get("/api/prospects", params=params).json()["items"]
        assert (prospect_id in [row["id"] for row in rows]) is (bool(found) == has_contact)
        exported = client.get("/api/exports/prospects.json", params=params).json()["prospects"]
        assert (prospect_id in [row["id"] for row in exported]) is (bool(found) == has_contact)
    return found


@pytest.mark.parametrize("is_scan_first", [True, False])
def test_careers_page_from_the_scan_counts_for_a_startup(
    onboarded: TestClient, session: Session, fake_web: FakeWeb, is_scan_first: bool
) -> None:
    serve(fake_web, "/careers", careers="We hire.")
    org = add_organization(session)
    if is_scan_first:
        assert scan(onboarded, org)["created"] == 1
        prospect = add_startup(session, org)
    else:
        prospect = add_startup(session, org)
        assert ways(onboarded, prospect) == []
        assert scan(onboarded, org)["created"] == 1
    assert ways(onboarded, prospect) == [f"{SITE}/careers"]
    (channel,) = eligibility(onboarded, prospect)["channels"]
    assert (channel["status"], channel["rank_label"]) == ("eligible", "Application page")
    body = {"prospect_id": prospect, "channel_id": channel["channel_id"]}
    assert onboarded.post("/api/drafts", json=body).status_code == 201


@pytest.mark.parametrize("order", ["scan, job", "job, scan"])
@pytest.mark.parametrize("agent", ["job_hunter", "client_hunter"])
def test_careers_page_counts_and_the_link_of_the_job_does_not(
    onboarded: TestClient, session: Session, fake_web: FakeWeb, agent: str, order: str
) -> None:
    serve(fake_web, "/careers", ADVERT, **{"careers": "We hire.", ADVERT[1:]: "One job."})
    way = {"type": "application_url", "value": f"{SITE}{ADVERT}", "source_url": f"{SITE}{ADVERT}"}
    company = {"name": "Acme Example", "website": SITE, "country": "DE", "org_type": "company"}
    kind = agent.partition("_")[0]
    item = make_item(kind=kind, organization=company, channels=[way], contacts=[])
    org = add_organization(session)
    if order == "scan, job":
        scan(onboarded, org)
    (other,) = import_items(onboarded, [item], agent=agent)
    if order == "job, scan":
        scan(onboarded, org)
    assert ways(onboarded, add_startup(session, org)) == [f"{SITE}/careers"]
    assert set(ways(onboarded, other)) == {f"{SITE}/careers", f"{SITE}{ADVERT}"}


def test_careers_page_that_a_job_gave_counts_after_the_scan(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    """The page is known already, so the scan has nothing new to store about it."""
    serve(fake_web, "/careers", careers="We hire.")
    page = f"{SITE}/careers"
    way = {"type": "application_url", "value": page, "source_url": page}
    company = {"name": "Acme Example", "website": SITE, "country": "DE", "org_type": "company"}
    org = add_organization(session)
    import_items(onboarded, [make_item(organization=company, channels=[way], contacts=[])])
    prospect = add_startup(session, org)
    assert ways(onboarded, prospect) == []
    evidence = len(session.scalars(sa.select(Evidence)).all())
    assert scan(onboarded, org)["unchanged"] == 1
    assert ways(onboarded, prospect) == [page]
    assert len(session.scalars(sa.select(Evidence)).all()) == evidence


def test_scan_does_not_report_the_page_of_one_job_for_a_startup(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    serve(fake_web, ADVERT, **{ADVERT[1:]: "One job."})
    org = add_organization(session)
    prospect = add_startup(session, org)
    outcome = scan(onboarded, org)
    assert (outcome["created"], outcome["unchanged"]) == (0, 0)
    assert ways(onboarded, prospect) == []


def test_careers_page_of_another_company_or_a_shared_site(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    serve(fake_web, "/careers", careers="We hire.")
    org = add_organization(session)
    scan(onboarded, org)
    prospect = add_startup(session, org)
    organization = session.get(Organization, org)
    # Later it turned out that the start page is one page at an incubator.
    organization.name = "Alpha Works"
    organization.website_url = f"{SITE}/startups/alpha"
    session.commit()
    assert ways(onboarded, prospect) == []


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/careers", False),
        ("/careers/", False),
        ("/careers/index.html", False),
        ("/en/careers.html", False),
        ("/company/jobs", False),
        ("/careers/open-positions", False),
        ("/jobs/all", False),
        ("/jobs/en", False),
        ("/karriere/offene-stellen", False),
        ("/karriere/initiativbewerbung", False),
        ("/recrutement/candidature-spontanee", False),
        ("/carrieres/nos-offres-d-emploi", False),
        ("/join-us", False),
        ("/jobs-at-acme", False),
        ("/jobs?department=engineering&lang=en", False),
        ("/karriere/stellenanzeigen", False),
        ("/karriere/freie-stellen", False),
        ("/karriere/offene-positionen", False),
        ("/careers/available-positions", False),
        ("/careers/life-at-acme", False),
        ("/careers/life-at-acme-example.html", False),
        ("/careers/benefits", False),
        ("/careers/engineering", False),
        ("/recrutement/postes-ouverts", False),
        ("/jobs/internships", False),
        ("/careers-for-developers", False),
        ("/jobs-fuer-entwickler", False),
        ("/jobs-und-karriere", False),
        ("/acme-careers", False),
        ("/careers/life-at-acme/backend-engineer", True),
        ("/careers/engineering/backend-engineer", True),
        ("/careers/software-engineering-manager", True),
        ("/jobs-backend-engineer", True),
        ("/karriere-softwareentwickler", True),
        ("/karriere-softwareentwicklerin-berlin", True),
        ("/recrutement-developpeur-python", True),
        ("/jobs/internship", True),
        ("/careers/backend-engineer", True),
        ("/careers/jobs/backend-engineer", True),
        ("/en/jobs/12345", True),
        ("/careers/open-positions/12345-data-engineer", True),
        ("/job/backend-engineer", True),
        ("/job-backend-engineer.html", True),
        ("/karriere/softwareentwickler-m-w-d", True),
        ("/careers?gh_jid=12345", True),
        ("/careers/position?id=12", True),
        ("/jobs?jobId=12", True),
    ],
)
def test_page_of_one_advertised_job(path: str, expected: bool) -> None:
    assert is_advert_url(f"{SITE}{path}") is expected


# --- startups on a site shared with others --------------------------------------------------

HUB = "https://incubator.example.org"
SHARED = "This website is a page on a site shared with others. Add the startup's own website first."


def serve_incubator(fake_web: FakeWeb, start: str) -> None:
    """Pages of the incubator and of another startup, all linked from the page `start`."""
    others = {
        "/contact": f"office@incubator.example.org{MESSAGE}",
        "/imprint": "Phone: +44 20 7946 0123",
        "/jobs": "Write to jobs@incubator.example.org",
        "/startups/beta/contact": "Write to beta@incubator.example.org",
    }
    menu = " ".join(f'<a href="{path}">Contact</a>' for path in others)
    fake_web.add(f"{HUB}{start}", text=f"<p>Alpha Works</p>{menu}")
    for path, body in others.items():
        fake_web.add(f"{HUB}{path}", text=f"<p>{body}</p>")


@pytest.mark.parametrize("tool", ["scan-website", "hunter"])
@pytest.mark.parametrize("path", ["/startups/alpha", "/alpha", "/show?id=1"])
def test_a_startup_on_a_shared_site_gets_no_addresses_of_others(
    onboarded: TestClient, session: Session, fake_web: FakeWeb, path: str, tool: str
) -> None:
    serve_incubator(fake_web, path)
    enable(onboarded, "websites")
    enable(onboarded, "hunter", api_key=FAKE_KEY)
    startup = make_startup(
        session, name="Alpha Works", domain="incubator.example.org", website_url=f"{HUB}{path}"
    )
    # A job at the same organization does not make the site theirs.
    add_prospect(session, startup.organization, ProspectKind.JOB, "Developer", f"{HUB}/jobs/1")
    before = stored(session)
    response = onboarded.post(f"/api/organizations/{startup.organization_id}/{tool}")
    assert (response.status_code, response.json()["detail"]) == (422, SHARED)
    assert fake_web.requests == []  # not even the balance is asked for
    assert stored(session) == before
    sources = {s["id"]: s for s in onboarded.get("/api/sources").json()}
    for source in ("websites", "hunter"):
        assert sources[source]["usage"]["request_count"] == 0


@pytest.mark.parametrize(
    ("name", "website"),
    [
        *(("Alpha Works", f"{HUB}{path}") for path in ("", "/en", "/home", "/de/home.html")),
        ("Acme Example", "https://acme.example.com/product"),
    ],
)
def test_a_startup_on_its_own_site_is_scanned(
    onboarded: TestClient, session: Session, fake_web: FakeWeb, name: str, website: str
) -> None:
    host = "/".join(website.split("/")[:3])
    domain = host.removeprefix("https://")
    fake_web.add(website, text='<a href="/contact">Contact</a>')
    fake_web.add(f"{host}/contact", text=f"Write to office@{domain}")
    startup = make_startup(session, name=name, domain=domain, website_url=website)
    assert scan(onboarded, startup.organization_id)["created"] == 1
    assert f"office@{domain}" in stored(session)


@pytest.mark.parametrize("kind", [ProspectKind.JOB, ProspectKind.CLIENT, ProspectKind.RESEARCH])
def test_other_organizations_are_scanned_as_before(
    onboarded: TestClient, session: Session, fake_web: FakeWeb, kind: ProspectKind
) -> None:
    serve_incubator(fake_web, "/startups/alpha")
    org = add_organization(session, "Alpha Works", domain="incubator.example.org")
    organization = session.get(Organization, org)
    assert organization is not None
    organization.website_url = f"{HUB}/startups/alpha"
    add_prospect(session, organization, kind, "Something", f"{HUB}/something")
    assert scan(onboarded, org)["created"] > 0
    assert "jobs@incubator.example.org" in stored(session)
