"""Links that were stored before they were checked as strictly as now.

A new result may not bring such a link any more. A stored one stays as it is, and no page, list,
message or file may fail because of it.
"""

from __future__ import annotations

from email import message_from_bytes, policy
from typing import Any

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.enums import ChannelType
from prospectai.db.models import (
    Contact,
    ContactChannel,
    Evidence,
    Opportunity,
    Organization,
    Prospect,
)
from prospectai.services.normalize import (
    InvalidUrlError,
    domain_of,
    normalize_url,
    validate_public_url,
)
from tests.conftest import FakeWeb
from tests.direct_data import make_professor, make_startup
from tests.research_data import approve_draft, make_item
from tests.source_data import enable
from tests.test_direct_limits import start_run
from tests.test_outreach import ALLOWED, eligibility, import_items
from tests.test_startup_import import import_startups, startup

# What the check accepted before. "{}" is the number of the link, so that all are different.
OLD_LINKS = [
    "https://www.example.org\\.acme.example.com/{}",
    "https://acme.example.com/our team/{}",
    "https://a b.example.com/{}",
    "https://acme.example.com/\u200b{}",
    "https://acme\u3002example.com/{}",
    "https://acme%2eexample.com/{}",
    "https://@acme.example.com/{}",
    "https://acme..example.com/{}",
]
PAGES = (ChannelType.APPLICATION_URL, ChannelType.CONTACT_FORM)


def with_old_links(session: Session, link: str) -> None:
    """Every link in the database becomes one that is refused today."""
    numbers = iter(range(1, 1000))

    def new() -> str:
        return link.format(next(numbers))

    for organization in session.scalars(sa.select(Organization)):
        organization.website_url = new()
        if organization.domain:
            # The host is the same for all of them, but the column is unique.
            organization.domain = f"{organization.id}.{domain_of(organization.website_url)}"
    for opportunity in session.scalars(sa.select(Opportunity)):
        opportunity.url = new()
        opportunity.url_normalized = normalize_url(opportunity.url)
        opportunity.application_policy_url = new()
        if opportunity.signal:
            opportunity.signal = {**opportunity.signal, "url": new()}
    for contact in session.scalars(sa.select(Contact)):
        contact.profile_url = new()
    for channel in session.scalars(sa.select(ContactChannel)):
        channel.source_url = new()
        if channel.channel_type in PAGES:
            channel.value = new()
            channel.value_normalized = normalize_url(channel.value)
    for evidence in session.scalars(sa.select(Evidence)):
        evidence.source_url = new()
    session.commit()


def stored_prospect(client: TestClient, session: Session, kind: str) -> Prospect:
    if kind == "startup":
        return make_startup(session)
    if kind == "professor":
        return make_professor(session)
    return session.get_one(Prospect, import_items(client, [make_item()])[0])


def write(client: TestClient, prospect: Prospect, channel: dict[str, Any]) -> str:
    """Write, approve and export as the user does. The text that leaves the app."""
    body = {"prospect_id": prospect.id, "channel_id": channel["channel_id"]}
    created = client.post("/api/drafts", json=body)
    assert created.status_code == 201, created.text
    url = f"/api/drafts/{created.json()['id']}"
    approved = approve_draft(client, url, confirm_warnings=True)
    assert approved.status_code == 200, approved.text
    exported = client.post(f"{url}/export")
    assert exported.status_code == 200, exported.text
    if channel["form"] == "email":
        file = client.post(f"{url}/export.eml")
        assert file.status_code == 200, file.text
        assert message_from_bytes(file.content, policy=policy.default)["To"] == channel["value"]
    assert client.post(f"{url}/discard").status_code == 200
    return created.json()["body"]


@pytest.mark.parametrize("link", OLD_LINKS)
def test_link_is_refused_today(link: str) -> None:
    with pytest.raises(InvalidUrlError):
        validate_public_url(link.format(1))


@pytest.mark.parametrize("kind", ["job", "startup", "professor"])
@pytest.mark.parametrize("link", OLD_LINKS)
def test_stored_link_breaks_nothing(
    onboarded: TestClient, session: Session, link: str, kind: str
) -> None:
    assert onboarded.put("/api/outreach/rules/DE", json=ALLOWED).status_code == 200
    prospect = stored_prospect(onboarded, session, kind)
    with_old_links(session, link)
    for page in (
        "/api/prospects",
        "/api/prospects/filters",
        "/api/evidence",
        f"/api/evidence?prospect_id={prospect.id}",
        "/api/tracker",
        "/api/research/summary",
        "/api/analytics",
        "/api/exports/prospects.csv",
        "/api/exports/prospects.json",
        "/api/sources",
    ):
        assert onboarded.get(page).status_code == 200, page

    detail = onboarded.get(f"/api/prospects/{prospect.id}")
    assert detail.status_code == 200, detail.text
    # A link stays what it is. Only a sign whose page cannot be named is not mentioned any more.
    assert detail.json()["url"] == prospect.opportunity.url
    assert detail.json()["signal"] is None

    found = eligibility(onboarded, prospect.id)["channels"]
    channels = [c for c in found if c["status"] in ("eligible", "review")]
    assert channels
    for channel in channels:
        assert "I saw" not in write(onboarded, prospect, channel)
    run = start_run(onboarded, prospect, channels[0]["value"])
    prompt = onboarded.get(f"/api/research/runs/{run['id']}/prompt")
    assert prompt.status_code == 200, prompt.text
    assert onboarded.get("/api/research/runs").status_code == 200

    rescored = onboarded.post(f"/api/campaigns/{prospect.campaign_id}/rescore")
    assert rescored.status_code == 200, rescored.text
    listed = {"kind": "organization", "value": str(prospect.organization_id)}
    entry = onboarded.post("/api/outreach/suppression", json=listed)
    assert entry.status_code == 201, entry.text
    assert onboarded.get(f"/api/prospects/{prospect.id}").status_code == 200


@pytest.mark.parametrize("link", OLD_LINKS)
def test_new_result_for_a_company_with_old_links(
    onboarded: TestClient, session: Session, link: str
) -> None:
    make_startup(session)
    with_old_links(session, link)
    (report,) = import_startups(onboarded, startup())
    assert report["outcome"] != "rejected", report
    assert import_items(onboarded, [make_item()])


def test_search_on_a_website_that_is_refused_today(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    """The search says that it cannot open the page. The user can enter the right one."""
    enable(onboarded, "websites")
    prospect = make_startup(session)
    with_old_links(session, OLD_LINKS[0])
    url = f"/api/organizations/{prospect.organization_id}"
    scanned = onboarded.post(f"{url}/scan-website")
    assert scanned.status_code < 500, scanned.text
    changed = onboarded.put(f"{url}/website", json={"url": "https://acme.example.com"})
    assert changed.status_code == 204, changed.text
