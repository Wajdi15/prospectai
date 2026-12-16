"""Reading published contact details from official websites."""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.enums import ChannelType, SourceType
from prospectai.db.models import ContactChannel, Evidence
from prospectai.services.html_extract import (
    candidate_pages,
    find_emails,
    find_job_boards,
    find_phones,
    parse_page,
)
from tests.conftest import FakeWeb
from tests.research_data import PERSONAL_DOMAIN
from tests.source_data import add_organization, enable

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
