"""Optional providers: only found addresses, page confirmation, verification and hard stops."""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.enums import ChannelType, VerificationStatus
from prospectai.db.models import Contact, ContactChannel, Organization
from prospectai.services.normalize import normalize_email
from prospectai.services.sources.verifalia import parse_job
from tests.conftest import FakeWeb
from tests.direct_data import make_startup
from tests.source_data import add_organization, enable

HUNTER = "https://api.hunter.io/v2"
FAKE_KEY = "fictional-hunter-key-0000"


def hunter_account(remaining: float) -> dict[str, Any]:
    return {
        "data": {
            "plan_name": "Free",
            "reset_date": "2027-01-01",
            "requests": {
                "searches": {"used": 1, "available": 25, "remaining": remaining},
                "verifications": {"used": 0, "available": 50, "remaining": remaining},
            },
        }
    }


DOMAIN_SEARCH = {
    "data": {
        "emails": [
            {
                "value": "jordan.sample@acme.example.com",
                "type": "personal",
                "provenance": "found",
                "first_name": "Jordan",
                "last_name": "Sample",
                "position": "CTO",
                "seniority": "executive",
                "sources": [
                    {
                        "uri": "https://www.acme.example.com/team",
                        "still_on_page": True,
                        "last_seen_on": "2026-11-02",
                    }
                ],
            },
            {
                "value": "guess.person@acme.example.com",
                "type": "personal",
                "provenance": "inferred",
                "sources": [],
            },
            {
                "value": "gone@acme.example.com",
                "type": "personal",
                "provenance": "found",
                "sources": [{"uri": "https://www.acme.example.com/old", "still_on_page": False}],
            },
            {
                "value": "hello@acme.example.com",
                "type": "generic",
                "provenance": "found",
                "sources": [{"uri": "https://directory.example.net/acme", "still_on_page": True}],
            },
        ]
    }
}


def test_hunter_keeps_found_addresses_and_confirms_them_on_the_page(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    fake_web.add(f"{HUNTER}/account", json_body=hunter_account(15))
    fake_web.add(f"{HUNTER}/domain-search", json_body=DOMAIN_SEARCH)
    fake_web.add(
        "https://www.acme.example.com/team",
        text="<p>Jordan Sample, CTO - jordan.sample@acme.example.com</p>",
    )
    enable(onboarded, "hunter", api_key=FAKE_KEY)
    enable(onboarded, "websites")
    org = add_organization(session)

    response = onboarded.post(f"/api/organizations/{org}/hunter")
    assert response.status_code == 200, response.text
    assert response.json()["created"] == 2

    search = next(r for r in fake_web.requests if r.url.path.endswith("/domain-search"))
    assert search.url.params["provenance"] == "found"
    assert search.url.params["limit"] == "10"
    assert search.headers["x-api-key"] == FAKE_KEY
    assert all(FAKE_KEY not in url for url in fake_web.urls())

    channels = {c.value: c for c in session.scalars(sa.select(ContactChannel))}
    assert set(channels) == {"jordan.sample@acme.example.com", "hello@acme.example.com"}
    confirmed = channels["jordan.sample@acme.example.com"]
    assert confirmed.channel_type == ChannelType.PUBLISHED_PROFESSIONAL_EMAIL
    assert confirmed.source_url == "https://www.acme.example.com/team"
    contact = session.get(Contact, confirmed.contact_id)
    assert contact.full_name == "Jordan Sample" and contact.is_decision_maker
    reported = channels["hello@acme.example.com"]
    assert reported.channel_type == ChannelType.UNVERIFIED_EMAIL
    assert reported.organization_id == org


def test_hunter_searches_for_a_startup_with_its_own_site(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    """One on a site shared with others is refused, see tests/test_websites.py."""
    fake_web.add(f"{HUNTER}/account", json_body=hunter_account(15))
    fake_web.add(f"{HUNTER}/domain-search", json_body=DOMAIN_SEARCH)
    enable(onboarded, "hunter", api_key=FAKE_KEY)
    startup = make_startup(session, website_url="https://acme.example.com/product")
    response = onboarded.post(f"/api/organizations/{startup.organization_id}/hunter")
    assert response.status_code == 200, response.text
    assert response.json()["created"] == 2


def test_hunter_stops_before_searching_when_the_allowance_is_used_up(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    fake_web.add(f"{HUNTER}/account", json_body=hunter_account(0))
    fake_web.add(f"{HUNTER}/domain-search", json_body=DOMAIN_SEARCH)
    enable(onboarded, "hunter", api_key=FAKE_KEY)
    org = add_organization(session)
    response = onboarded.post(f"/api/organizations/{org}/hunter")
    assert response.status_code == 429
    assert not any(r.url.path.endswith("/domain-search") for r in fake_web.requests)
    hunter = next(s for s in onboarded.get("/api/sources").json() if s["id"] == "hunter")
    assert "2027-01-01" in hunter["usage"]["blocked_reason"]


def test_hunter_quota_error_blocks_further_calls(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    fake_web.add(f"{HUNTER}/account", json_body=hunter_account(5))
    fake_web.add(f"{HUNTER}/domain-search", status=429, json_body={"errors": []})
    enable(onboarded, "hunter", api_key=FAKE_KEY)
    org = add_organization(session)
    assert onboarded.post(f"/api/organizations/{org}/hunter").status_code == 429
    searches = sum(r.url.path.endswith("/domain-search") for r in fake_web.requests)
    assert onboarded.post(f"/api/organizations/{org}/hunter").status_code == 429
    assert sum(r.url.path.endswith("/domain-search") for r in fake_web.requests) == searches


def add_channel(
    session: Session, org: int, value: str, kind: ChannelType = ChannelType.UNVERIFIED_EMAIL
) -> int:
    channel = ContactChannel(
        organization_id=org,
        channel_type=kind,
        value=value,
        value_normalized=normalize_email(value),
        source_url="https://www.acme.example.com/team",
    )
    session.add(channel)
    session.commit()
    return channel.id


VERIFALIA = "https://api.verifalia.com/v2.7"


def test_verifalia_uses_free_credits_only(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    fake_web.add(
        f"{VERIFALIA}/credits/balance",
        json_body={"creditPacks": 500, "freeCredits": 0, "freeCreditsResetIn": "05:00:00"},
    )
    enable(onboarded, "verifalia", username="sample-user", password="fictional-pw")
    org = add_organization(session)
    channel = add_channel(session, org, "jordan.sample@acme.example.com")
    response = onboarded.post(f"/api/channels/{channel}/verify", json={"provider": "verifalia"})
    assert response.status_code == 429
    assert not any(r.method == "POST" for r in fake_web.requests)


def test_verifalia_deliverable_marks_the_address_verified(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    fake_web.add(
        f"{VERIFALIA}/credits/balance",
        json_body={"creditPacks": 0, "freeCredits": 25, "freeCreditsResetIn": "05:00:00"},
    )
    fake_web.add(
        f"{VERIFALIA}/email-validations",
        json_body={
            "overview": {"id": "abc12345-0000", "status": "Completed"},
            "entries": {
                "data": [
                    {
                        "emailAddress": "jordan.sample@acme.example.com",
                        "classification": "Deliverable",
                        "status": "Success",
                    }
                ]
            },
        },
    )
    enable(onboarded, "verifalia", username="sample-user", password="fictional-pw")
    org = add_organization(session)
    channel_id = add_channel(session, org, "jordan.sample@acme.example.com")
    response = onboarded.post(f"/api/channels/{channel_id}/verify", json={"provider": "verifalia"})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "deliverable"
    post = next(r for r in fake_web.requests if r.method == "POST")
    assert (
        b'"retention": "0.00:05:00"' in post.content or b'"retention":"0.00:05:00"' in post.content
    )
    session.expire_all()
    channel = session.get(ContactChannel, channel_id)
    assert channel.channel_type == ChannelType.VERIFIED_EMAIL
    assert channel.verification_status == VerificationStatus.DELIVERABLE
    assert channel.verified_at is not None and channel.verification_method == "Verifalia"


def test_catch_all_is_never_deliverable() -> None:
    job = {"entries": {"data": [{"classification": "Deliverable", "status": "ServerIsCatchAll"}]}}
    assert parse_job(job).status == VerificationStatus.RISKY
    risky = {"entries": {"data": [{"classification": "Risky", "status": "ServerIsCatchAll"}]}}
    assert parse_job(risky).status == VerificationStatus.RISKY


def test_hunter_accept_all_stays_unverified(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    fake_web.add(f"{HUNTER}/account", json_body=hunter_account(10))
    fake_web.add(
        f"{HUNTER}/email-verifier", json_body={"data": {"status": "accept_all", "score": 70}}
    )
    enable(onboarded, "hunter", api_key=FAKE_KEY)
    org = add_organization(session)
    channel_id = add_channel(session, org, "jordan.sample@acme.example.com")
    response = onboarded.post(f"/api/channels/{channel_id}/verify", json={"provider": "hunter"})
    assert response.json()["status"] == "risky"
    session.expire_all()
    assert session.get(ContactChannel, channel_id).channel_type == ChannelType.UNVERIFIED_EMAIL


def test_demo_and_non_email_channels_are_never_sent(
    onboarded: TestClient, session: Session
) -> None:
    enable(onboarded, "hunter", api_key=FAKE_KEY)
    org = add_organization(session)
    session.add(
        ContactChannel(
            organization_id=org,
            channel_type=ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL,
            value="info@demo.example.com",
            value_normalized="info@demo.example.com",
            source_url="https://demo.example.com/",
            is_demo=True,
        )
    )
    session.commit()
    demo = session.scalars(sa.select(ContactChannel.id).where(ContactChannel.is_demo)).one()
    phone = ContactChannel(
        organization_id=org,
        channel_type=ChannelType.BUSINESS_PHONE,
        value="+44 20 7946 0123",
        value_normalized="+442079460123",
        source_url="https://www.acme.example.com/kontakt",
    )
    session.add(phone)
    session.commit()
    for channel_id in (demo, phone.id):
        response = onboarded.post(f"/api/channels/{channel_id}/verify", json={"provider": "hunter"})
        assert response.status_code == 422
    assert session.get(Organization, org) is not None


def test_hunter_never_searches_when_the_balance_is_unknown(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    account = hunter_account(0)
    for bucket in account["data"]["requests"].values():
        del bucket["remaining"], bucket["available"]
    fake_web.add(f"{HUNTER}/account", json_body=account)
    fake_web.add(f"{HUNTER}/domain-search", json_body=DOMAIN_SEARCH)
    enable(onboarded, "hunter", api_key=FAKE_KEY)
    org = add_organization(session)
    response = onboarded.post(f"/api/organizations/{org}/hunter")
    assert response.status_code == 422 and "remaining allowance" in response.json()["detail"]
    assert not any(r.url.path.endswith("/domain-search") for r in fake_web.requests)


def test_hunter_balance_falls_back_to_available_minus_used() -> None:
    from prospectai.services.sources.hunter import _remaining

    assert _remaining({"used": 20, "available": 25}) == 5
    assert _remaining({"used": 1, "available": 25, "remaining": 3}) == 3
    assert _remaining({"used": 1}) is None


def test_balance_check_and_call_hold_the_provider_lock(
    onboarded: TestClient, session: Session, fake_web: FakeWeb, monkeypatch
) -> None:
    from prospectai.services import contact_intel
    from prospectai.services.sources.hunter import HunterClient, Verification

    held = []

    def fake_verify(self: HunterClient, address: str) -> Verification:
        held.append(contact_intel.PAID_CALL_LOCKS["hunter"].locked())
        return Verification(VerificationStatus.RISKY, "Hunter", "accept all")

    monkeypatch.setattr(HunterClient, "verify", fake_verify)
    fake_web.add(f"{HUNTER}/account", json_body=hunter_account(10))
    enable(onboarded, "hunter", api_key=FAKE_KEY)
    org = add_organization(session)
    channel_id = add_channel(session, org, "jordan.sample@acme.example.com")
    response = onboarded.post(f"/api/channels/{channel_id}/verify", json={"provider": "hunter"})
    assert response.status_code == 200
    assert held == [True]
    assert not contact_intel.PAID_CALL_LOCKS["hunter"].locked()
