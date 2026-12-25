"""Contact eligibility, country rules, the do-not-contact list and drafts."""

from __future__ import annotations

import email
import json
from datetime import UTC, datetime, time, timedelta
from email import policy
from typing import Any

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.models import ContactChannel, Draft, Organization, Prospect
from prospectai.paths import AppPaths
from prospectai.services import drafts
from prospectai.services.outreach_rules import DEFAULT_RULES, CountryRule
from prospectai.services.preferences import load_preferences
from tests.research_data import TODAY, approve_draft, edit_draft, make_item, make_result, new_run

CLIENT_ITEM: dict[str, Any] = {
    "kind": "client",
    "title": "Bakery chain rebuilding its online ordering API",
    "url": "https://news.example.org/fournil-example/ordering-api",
    "organization": {
        "name": "Fournil Example SAS",
        "website": "https://www.fournil.example.com",
        "country": "FR",
        "org_type": "company",
    },
    "country": "FR",
    "summary": "Fournil Example is rebuilding its ordering API with Python.",
    "fit_notes": "Matches the offered API development service.",
    "evidence": [
        {
            "source_url": "https://news.example.org/fournil-example/ordering-api",
            "source_title": "Fournil Example rebuilds ordering",
            "source_type": "news",
            "retrieved_at": TODAY,
            "excerpt": "Fournil Example is rebuilding its ordering API in Python.",
        }
    ],
    "channels": [
        {
            "type": "published_organizational_email",
            "value": "contact@fournil.example.com",
            "source_url": "https://fournil.example.com/contact",
            "excerpt": "Write to contact@fournil.example.com.",
        },
        {
            "type": "application_url",
            "value": "https://fournil.example.com/careers",
            "source_url": "https://fournil.example.com/careers",
        },
        {
            "type": "business_phone",
            "value": "+44 20 7946 0992",
            "source_url": "https://fournil.example.com/contact",
            "excerpt": "Call +44 20 7946 0992.",
        },
    ],
    "contacts": [
        {
            "full_name": "Sam Sample",
            "role_title": "CTO",
            "is_decision_maker": True,
            "source_url": "https://fournil.example.com/team",
            "excerpt": "Sam Sample, CTO.",
            "channels": [
                {
                    "type": "published_professional_email",
                    "value": "sam.sample@fournil.example.com",
                    "source_url": "https://fournil.example.com/team",
                    "excerpt": "Reach Sam at sam.sample@fournil.example.com.",
                }
            ],
        }
    ],
}
ALLOWED = {"organizational": "allowed", "named": "allowed", "requirements": ["identify_sender"]}


def import_items(client: TestClient, items: list[dict[str, Any]], agent: str = "job_hunter"):
    run = new_run(client, agent=agent)
    response = client.post(
        f"/api/research/runs/{run['id']}/import",
        json={"content": json.dumps(make_result(run["task_id"], items))},
    )
    assert response.status_code == 200, response.text
    assert response.json()["run"]["imported_count"] == len(items), response.text
    return [row["id"] for row in client.get("/api/prospects").json()["items"]]


def eligibility(client: TestClient, prospect_id: int) -> dict[str, Any]:
    response = client.get(f"/api/outreach/prospects/{prospect_id}/eligibility")
    assert response.status_code == 200, response.text
    return response.json()


def by_value(result: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {channel["value"]: channel for channel in result["channels"]}


@pytest.fixture
def job(onboarded: TestClient) -> int:
    return import_items(onboarded, [make_item()])[0]


@pytest.fixture
def client_prospect(onboarded: TestClient) -> int:
    return import_items(onboarded, [CLIENT_ITEM], agent="client_hunter")[0]


# --- rules ----------------------------------------------------------------------------------


def test_default_rules_are_valid_and_cite_official_sources() -> None:
    for code, default in DEFAULT_RULES.items():
        assert len(code) == 2 and code.isupper()
        assert default.sources and all(url.startswith("https://") for url in default.sources)
        assert CountryRule.model_validate(default.rule.model_dump()) == default.rule


def test_rule_overrides_are_validated_and_reset(onboarded: TestClient) -> None:
    rules = onboarded.get("/api/outreach/rules").json()
    assert {"FR", "DE", "GB", "US"} <= {row["country"] for row in rules["rules"]}
    assert rules["client_cooldown_days"] == 90

    bad = {**ALLOWED, "named": "maybe"}
    assert onboarded.put("/api/outreach/rules/PT", json=bad).status_code == 422
    assert onboarded.put("/api/outreach/rules/XX", json=ALLOWED).status_code == 422
    assert onboarded.put("/api/outreach/rules/PT", json={**ALLOWED, "x": 1}).status_code == 422

    rows = onboarded.put("/api/outreach/rules/pt", json=ALLOWED).json()["rules"]
    portugal = next(row for row in rows if row["country"] == "PT")
    assert portugal["default"] is None and portugal["effective"]["named"] == "allowed"

    rows = onboarded.delete("/api/outreach/rules/PT").json()["rules"]
    assert "PT" not in {row["country"] for row in rows}


# --- channel checks -------------------------------------------------------------------------


def test_job_application_channels_are_eligible(onboarded: TestClient, job: int) -> None:
    result = eligibility(onboarded, job)
    assert result["purpose"] == "application" and result["status"] == "eligible"
    channels = by_value(result)
    assert {c["status"] for c in channels.values()} == {"eligible"}
    assert channels["sam.sample@acme.example.com"]["contact_name"] == "Sam Sample"
    assert channels["https://jobs.example.com/acme/senior-backend-engineer/apply"]["form"] == (
        "application_page"
    )
    assert all(c["requirements"] == ["identify_sender"] for c in channels.values())
    # The list and detail carry the stored summary.
    detail = onboarded.get(f"/api/prospects/{job}").json()
    assert detail["eligibility_status"] == "eligible" and detail["eligibility_reasons"]
    assert [r["id"] for r in onboarded.get("/api/prospects?eligibility=eligible").json()["items"]]


def test_phones_and_provider_emails_never_get_a_draft(
    onboarded: TestClient, client_prospect: int, session: Session
) -> None:
    assert onboarded.put("/api/outreach/rules/PT", json=ALLOWED).status_code == 200
    channels = by_value(eligibility(onboarded, client_prospect))
    phone = channels["+44 20 7946 0992"]
    assert phone["status"] == "ineligible" and phone["form"] == "none"
    assert "calling" in phone["reasons"][0]
    # An application page is for applications only.
    assert channels["https://fournil.example.com/careers"]["status"] == "ineligible"

    # An address a provider found (not on the organization's own pages) never qualifies.
    channel = session.scalars(
        sa.select(ContactChannel).where(ContactChannel.value == "contact@fournil.example.com")
    ).one()
    channel.channel_type = "verified_email"
    session.commit()
    channels = by_value(eligibility(onboarded, client_prospect))
    assert channels["contact@fournil.example.com"]["status"] == "ineligible"
    assert "not seen" in channels["contact@fournil.example.com"]["reasons"][0]
    response = onboarded.post(
        "/api/drafts", json={"prospect_id": client_prospect, "channel_id": phone["channel_id"]}
    )
    assert response.status_code == 409


def test_undeliverable_addresses_are_excluded(
    onboarded: TestClient, job: int, session: Session
) -> None:
    channel = session.scalars(
        sa.select(ContactChannel).where(ContactChannel.value == "jobs@acme.example.com")
    ).one()
    channel.verification_status = "undeliverable"
    session.commit()
    assert by_value(eligibility(onboarded, job))["jobs@acme.example.com"]["status"] == "ineligible"


def test_client_rules_use_the_stricter_of_sender_and_recipient(
    onboarded: TestClient, client_prospect: int
) -> None:
    # The sender's country (Portugal in the fictional profile) has no rule yet: unknown.
    result = eligibility(onboarded, client_prospect)
    assert result["purpose"] == "client" and result["status"] == "unknown"
    email_channel = by_value(result)["contact@fournil.example.com"]
    assert any("No rule for Portugal" in reason for reason in email_channel["reasons"])

    # Both allow it: the requirements of both apply (France adds opt-out and source).
    onboarded.put("/api/outreach/rules/PT", json=ALLOWED)
    channels = by_value(eligibility(onboarded, client_prospect))
    assert channels["contact@fournil.example.com"]["status"] == "eligible"
    assert set(channels["contact@fournil.example.com"]["requirements"]) == {
        "identify_sender",
        "opt_out",
        "address_source",
    }

    # A sender rule that needs consent for named addresses blocks the person's address only.
    onboarded.put("/api/outreach/rules/PT", json={**ALLOWED, "named": "consent"})
    channels = by_value(eligibility(onboarded, client_prospect))
    assert channels["contact@fournil.example.com"]["status"] == "eligible"
    assert channels["sam.sample@fournil.example.com"]["status"] == "ineligible"

    # "Review" is unknown, never eligible, whatever the score.
    onboarded.put("/api/outreach/rules/FR", json={**ALLOWED, "organizational": "review"})
    channels = by_value(eligibility(onboarded, client_prospect))
    assert channels["contact@fournil.example.com"]["status"] == "unknown"


def test_consent_countries_block_client_email(onboarded: TestClient) -> None:
    onboarded.put("/api/outreach/rules/PT", json=ALLOWED)
    german = json.loads(json.dumps(CLIENT_ITEM))
    german["organization"]["country"] = german["country"] = "DE"
    german["url"] = "https://news.example.org/fournil-example/de"
    prospect = import_items(onboarded, [german], agent="client_hunter")[0]
    result = eligibility(onboarded, prospect)
    assert result["status"] == "ineligible"
    assert any("prior consent" in reason for reason in result["reasons"])


def test_gb_needs_a_registered_company(onboarded: TestClient, session: Session) -> None:
    onboarded.put("/api/outreach/rules/PT", json=ALLOWED)
    british = json.loads(json.dumps(CLIENT_ITEM))
    british["organization"]["country"] = british["country"] = "GB"
    british["url"] = "https://news.example.org/fournil-example/gb"
    prospect = import_items(onboarded, [british], agent="client_hunter")[0]
    address = "contact@fournil.example.com"
    assert by_value(eligibility(onboarded, prospect))[address]["status"] == "unknown"

    org = session.scalars(sa.select(Organization)).one()
    org.registry_source, org.registry_status, org.registry_id = (
        "companies_house",
        "active",
        "LP012345",
    )
    session.commit()
    assert by_value(eligibility(onboarded, prospect))[address]["status"] == "unknown"
    org.registry_id = "01234567"
    session.commit()
    assert by_value(eligibility(onboarded, prospect))[address]["status"] == "eligible"


def test_profile_requirements(onboarded: TestClient, session: Session) -> None:
    onboarded.put(
        "/api/outreach/rules/PT",
        json={**ALLOWED, "requirements": ["identify_sender", "postal_address"]},
    )
    prospect = import_items(onboarded, [CLIENT_ITEM], agent="client_hunter")[0]
    result = eligibility(onboarded, prospect)
    assert result["status"] == "unknown"
    assert any("postal address" in reason for reason in result["reasons"])

    response = onboarded.put(
        "/api/profile", json={"postal_address": "1 Example Street, 1000-001 Lisboa"}
    )
    assert response.status_code == 200 and response.json()["postal_address"]
    # The profile change re-checked the stored summary.
    session.expire_all()
    assert session.get(Prospect, prospect).eligibility_status.value == "eligible"


def test_do_not_contact_list(onboarded: TestClient, job: int) -> None:
    add = onboarded.post(
        "/api/outreach/suppression",
        json={"kind": "email", "value": " Sam.Sample@ACME.example.com ", "reason": "Asked me"},
    )
    assert add.status_code == 201, add.text
    assert add.json()["value"] == "sam.sample@acme.example.com"
    channels = by_value(eligibility(onboarded, job))
    assert channels["sam.sample@acme.example.com"]["status"] == "ineligible"
    assert "Asked me" in channels["sam.sample@acme.example.com"]["reasons"][0]
    assert channels["jobs@acme.example.com"]["status"] == "eligible"

    # A parent domain covers every address and the application page on it.
    domain = onboarded.post(
        "/api/outreach/suppression", json={"kind": "domain", "value": "https://www.example.com"}
    )
    assert domain.status_code == 201, domain.text
    result = eligibility(onboarded, job)
    assert result["status"] == "ineligible"
    assert {c["status"] for c in result["channels"]} == {"ineligible"}

    entries = onboarded.get("/api/outreach/suppression").json()
    assert len(entries) == 2
    for entry in entries:
        assert onboarded.delete(f"/api/outreach/suppression/{entry['id']}").status_code == 204
    assert eligibility(onboarded, job)["status"] == "eligible"

    bad = [
        {"kind": "email", "value": "not an address"},
        {"kind": "domain", "value": "no_dots"},
        {"kind": "organization", "value": "999999"},
        {"kind": "email", "value": "a@example.com", "expires_at": "2020-01-01T00:00:00Z"},
        {"kind": "email", "value": "a@example.com", "expires_at": "2099-01-01T00:00:00"},
    ]
    for body in bad:
        response = onboarded.post("/api/outreach/suppression", json=body)
        assert response.status_code == 422, body


def test_organization_on_the_list_blocks_everything(
    onboarded: TestClient, job: int, session: Session
) -> None:
    org = session.scalars(sa.select(Organization)).one()
    response = onboarded.post(
        "/api/outreach/suppression", json={"kind": "organization", "value": str(org.id)}
    )
    assert response.status_code == 201 and response.json()["label"] == org.name
    assert eligibility(onboarded, job)["status"] == "ineligible"


# --- drafts ---------------------------------------------------------------------------------


def channel_id(client: TestClient, prospect: int, value: str) -> int:
    return by_value(eligibility(client, prospect))[value]["channel_id"]


def test_template_draft_uses_only_stored_facts(onboarded: TestClient, job: int) -> None:
    channel = channel_id(onboarded, job, "sam.sample@acme.example.com")
    response = onboarded.post("/api/drafts", json={"prospect_id": job, "channel_id": channel})
    assert response.status_code == 201, response.text
    draft = response.json()
    assert draft["status"] == "draft" and draft["origin"] == "template"
    assert draft["recipient"] == "sam.sample@acme.example.com"
    assert draft["subject"] == "Application: Senior Backend Engineer (Python)"
    assert draft["body"].startswith("Dear Sam Sample,")
    assert "Python" in draft["body"] and "FastAPI" in draft["body"]
    assert draft["closing"] == "Alex Example"
    assert draft["evidence_ids"]

    # One open draft per channel.
    again = onboarded.post("/api/drafts", json={"prospect_id": job, "channel_id": channel})
    assert again.status_code == 409
    assert eligibility(onboarded, job)["channels"][0]["open_draft_id"] in (draft["id"], None)


def test_draft_lifecycle_and_eml(onboarded: TestClient, job: int, session: Session) -> None:
    channel = channel_id(onboarded, job, "jobs@acme.example.com")
    draft = onboarded.post("/api/drafts", json={"prospect_id": job, "channel_id": channel}).json()
    url = f"/api/drafts/{draft['id']}"

    # Export needs approval; marking sent needs an export.
    assert onboarded.post(f"{url}/export").status_code == 409
    assert onboarded.post(f"{url}/sent", json={}).status_code == 409

    edited = edit_draft(
        onboarded, url, subject="Hello\r\nBcc: someone@example.org", body="Hi,\n\nThanks."
    )
    assert edited.status_code == 200 and edited.json()["status"] == "draft"
    assert "\n" not in edited.json()["subject"]
    assert approve_draft(onboarded, url).json()["status"] == "approved"
    # Editing an approved draft sends it back for review.
    assert edit_draft(onboarded, url, body="Hi,\n\nThanks again.").json()["status"] == "draft"
    assert approve_draft(onboarded, url).status_code == 200

    exported = onboarded.post(f"{url}/export").json()
    assert exported["is_email"] and exported["recipient"] == "jobs@acme.example.com"
    assert (
        exported["text"].startswith("Hi,\n\nThanks again.") and "Alex Example" in exported["text"]
    )

    eml = onboarded.post(f"{url}/export.eml")
    assert eml.status_code == 200
    assert eml.headers["content-type"].startswith("message/rfc822")
    assert eml.headers["cache-control"] == "no-store"
    message = email.message_from_bytes(eml.content, policy=policy.default)
    assert message["To"] == "jobs@acme.example.com" and message["X-Unsent"] == "1"
    assert message["Bcc"] is None and message["Cc"] is None
    assert message["Subject"] == "Hello Bcc: someone@example.org"

    # Marking it sent records the application, never in the future or before it was written.
    future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    assert onboarded.post(f"{url}/sent", json={"sent_at": future}).status_code == 409
    past = (datetime.now(UTC) - timedelta(days=30)).isoformat()
    assert onboarded.post(f"{url}/sent", json={"sent_at": past}).status_code == 409
    sent = onboarded.post(f"{url}/sent", json={})
    assert sent.status_code == 200 and sent.json()["sent_at"]
    detail = onboarded.get(f"/api/prospects/{job}").json()
    assert detail["status"] == "applied"
    assert "application_submitted" in {a["kind"] for a in detail["activities"]}

    # No second message to the same channel; a sent draft cannot be discarded.
    channels = by_value(eligibility(onboarded, job))
    assert channels["jobs@acme.example.com"]["status"] == "ineligible"
    assert channels["sam.sample@acme.example.com"]["status"] == "eligible"
    assert onboarded.post(f"{url}/discard").status_code == 409
    assert (
        onboarded.post("/api/drafts", json={"prospect_id": job, "channel_id": channel}).status_code
        == 409
    )


def local(days: int, clock: str) -> datetime:
    """A time on the clock of this computer, some days from today."""
    day = datetime.now().astimezone().date() + timedelta(days=days)
    return datetime.combine(day, time.fromisoformat(clock)).astimezone()


@pytest.mark.parametrize("written", ["00:10", "15:00", "23:50"])
def test_day_of_sending_is_a_day_of_the_user(
    onboarded: TestClient, session: Session, job: int, written: str
) -> None:
    """The page sends a day as noon of that day, whatever the time of writing was."""
    channel = channel_id(onboarded, job, "jobs@acme.example.com")
    draft = onboarded.post("/api/drafts", json={"prospect_id": job, "channel_id": channel}).json()
    url = f"/api/drafts/{draft['id']}"
    approve_draft(onboarded, url)
    onboarded.post(f"{url}/export")
    stored = session.get_one(Draft, draft["id"])
    stored.created_at = local(-1, written)
    session.commit()

    def sent_on(when: datetime) -> tuple[int, str]:
        response = onboarded.post(f"{url}/sent", json={"sent_at": when.isoformat()})
        return response.status_code, response.json().get("detail") or response.json()["sent_at"]

    assert sent_on(local(-2, "12:00")) == (
        409,
        "The sent date cannot be before the draft was written.",
    )
    assert sent_on(local(1, "12:00")) == (409, "The sent date cannot be in the future.")
    # A date field sends every year that is typed.
    for year, reason in ((1, "be before the draft was written"), (9999, "be in the future")):
        typed = datetime(year, 6, 1, 12, tzinfo=UTC)
        assert sent_on(typed) == (409, f"The sent date cannot {reason}.")
    code, sent_at = sent_on(local(-1, "12:00"))
    assert code == 200
    # Never earlier than the text itself, so the timeline keeps its order.
    assert datetime.fromisoformat(sent_at) == max(local(-1, "12:00"), local(-1, written))


def test_sent_today_is_never_later_than_now(onboarded: TestClient, job: int) -> None:
    channel = channel_id(onboarded, job, "jobs@acme.example.com")
    draft = onboarded.post("/api/drafts", json={"prospect_id": job, "channel_id": channel}).json()
    url = f"/api/drafts/{draft['id']}"
    approve_draft(onboarded, url)
    onboarded.post(f"{url}/export")
    late = {"sent_at": local(0, "23:59:59.999999").isoformat()}
    sent = onboarded.post(f"{url}/sent", json=late)
    assert sent.status_code == 200, sent.text
    assert datetime.fromisoformat(sent.json()["sent_at"]) <= datetime.now(UTC)


CHANGED = (
    "This draft was changed since you opened it, for example in another tab. "
    "Read its current text first."
)


@pytest.fixture
def open_page(onboarded: TestClient, job: int) -> dict[str, Any]:
    """A draft as a page shows it that was opened now."""
    channel = channel_id(onboarded, job, "jobs@acme.example.com")
    return onboarded.post("/api/drafts", json={"prospect_id": job, "channel_id": channel}).json()


def test_only_the_text_that_was_shown_is_approved(
    onboarded: TestClient, open_page: dict[str, Any]
) -> None:
    url, seen = f"/api/drafts/{open_page['id']}", {"updated_at": open_page["updated_at"]}
    other_tab = edit_draft(onboarded, url, body="Hello from the other tab.").json()

    approved = onboarded.post(f"{url}/approve", json={**seen, "confirm_warnings": True})
    saved = onboarded.patch(url, json={**seen, "body": "Hello from this tab."})

    for refused in (approved, saved):
        assert (refused.status_code, refused.json()["detail"]) == (409, CHANGED)
    # The page loads the draft again, and then both work.
    shown = onboarded.get(url).json()
    assert shown == other_tab and shown["body"] == "Hello from the other tab."
    assert approve_draft(onboarded, url).json()["status"] == "approved"
    # Approved, exported or discarded in another tab is a change too.
    assert onboarded.patch(url, json={**seen, "body": "Late."}).json()["detail"] == CHANGED
    onboarded.post(f"{url}/discard")
    late = onboarded.patch(url, json={**seen, "body": "Late."})
    assert late.json()["detail"] == "Sent and discarded drafts cannot be changed."
    late = onboarded.post(f"{url}/approve", json=seen)
    assert (late.status_code, late.json()["detail"]) == (409, "This draft was discarded.")


def test_the_version_is_required(onboarded: TestClient, open_page: dict[str, Any]) -> None:
    url = f"/api/drafts/{open_page['id']}"
    for body in (None, {}, {"updated_at": None}, {"updated_at": "2026-12-24T10:00:00"}):
        assert onboarded.post(f"{url}/approve", json=body).status_code == 422
        assert onboarded.patch(url, json={**(body or {}), "subject": "Hi"}).status_code == 422
    for year in ("0001", "9999"):
        body = {"updated_at": f"{year}-12-31T23:59:59.999999Z"}
        assert onboarded.post(f"{url}/approve", json=body).json()["detail"] == CHANGED
    assert onboarded.get(url).json() == open_page


def test_one_page_never_meets_the_refusal(onboarded: TestClient, open_page: dict[str, Any]) -> None:
    """Each step sends the version of the answer before, without loading the draft in between."""
    url, shown = f"/api/drafts/{open_page['id']}", open_page

    def step(call: Any, target: str, status: int = 200, **body: Any) -> dict[str, Any]:
        response = call(target, json={"updated_at": shown["updated_at"], **body})
        assert response.status_code == status, response.text
        return response.json()

    shown = step(onboarded.patch, url, subject="First")
    shown = step(onboarded.patch, url, subject="Second")
    # Refused for another reason: the page still shows the current version.
    step(onboarded.patch, url, status=409, subject=" ")
    step(onboarded.patch, url, status=409, resume_id=999)
    shown = step(onboarded.post, f"{url}/approve")
    shown = step(onboarded.patch, url, body="Hello again.")
    shown = step(onboarded.post, f"{url}/approve", confirm_warnings=True)
    onboarded.post(f"{url}/export")
    shown = onboarded.get(url).json()
    shown = step(onboarded.patch, url, body="Hello once more.")
    # What happens elsewhere in the app is no change of the text.
    onboarded.get("/api/drafts")
    eligibility(onboarded, open_page["prospect_id"])
    entry = {"kind": "email", "value": "robin.sample@example.org", "reason": "They asked"}
    assert onboarded.post("/api/outreach/suppression", json=entry).status_code == 201
    shown = step(onboarded.post, f"{url}/approve")
    assert (shown["status"], shown["body"]) == ("approved", "Hello once more.")


def test_versions_differ_within_one_tick_of_the_clock(
    onboarded: TestClient, open_page: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime.now(UTC)
    monkeypatch.setattr("prospectai.services.drafts.utcnow", lambda: now)
    url = f"/api/drafts/{open_page['id']}"
    versions = [
        edit_draft(onboarded, url, body=f"Hello {number}.").json()["updated_at"]
        for number in range(3)
    ]
    versions.append(approve_draft(onboarded, url).json()["updated_at"])
    assert versions == sorted(set(versions))


def test_of_two_requests_at_the_same_time_one_is_refused(
    onboarded: TestClient, session: Session, app_paths: AppPaths, open_page: dict[str, Any]
) -> None:
    """The second one has read the draft before the first one stores its text."""
    draft = session.get_one(Draft, open_page["id"])
    seen = draft.updated_at
    assert edit_draft(onboarded, draft.id, body="The first one.").status_code == 200
    with pytest.raises(drafts.DraftError, match="changed since you opened it"):
        drafts.update_draft(session, app_paths, draft, seen, body="The second one.")
    session.rollback()
    with pytest.raises(drafts.DraftError, match="changed since you opened it"):
        outreach = load_preferences(app_paths).outreach
        drafts.approve_draft(session, app_paths, outreach, draft, seen)
    session.rollback()
    shown = onboarded.get(f"/api/drafts/{draft.id}").json()
    assert (shown["body"], shown["status"]) == ("The first one.", "draft")


def test_application_page_drafts_are_copied_not_emailed(onboarded: TestClient, job: int) -> None:
    page = "https://jobs.example.com/acme/senior-backend-engineer/apply"
    channel = channel_id(onboarded, job, page)
    draft = onboarded.post("/api/drafts", json={"prospect_id": job, "channel_id": channel}).json()
    approve_draft(onboarded, draft["id"])
    exported = onboarded.post(f"/api/drafts/{draft['id']}/export").json()
    assert not exported["is_email"] and exported["recipient"] == page
    assert onboarded.post(f"/api/drafts/{draft['id']}/export.eml").status_code == 409


def test_client_draft_closing_adds_required_notices(
    onboarded: TestClient, client_prospect: int
) -> None:
    onboarded.put("/api/outreach/rules/PT", json=ALLOWED)
    onboarded.put("/api/profile", json={"signature": "Alex Example\nAPI developer"})
    channel = channel_id(onboarded, client_prospect, "contact@fournil.example.com")
    draft = onboarded.post(
        "/api/drafts", json={"prospect_id": client_prospect, "channel_id": channel}
    ).json()
    assert draft["purpose"] == "client"
    assert draft["subject"] == "API development for Fournil Example SAS"
    assert draft["closing"].startswith("Alex Example\nAPI developer")
    assert "reply “no”" in draft["closing"]
    assert "I found your address on https://fournil.example.com/contact" in draft["closing"]

    # A rule change after approval blocks the export: checked again every time.
    approve_draft(onboarded, draft["id"])
    onboarded.put("/api/outreach/rules/FR", json={**ALLOWED, "organizational": "consent"})
    blocked = onboarded.post(f"/api/drafts/{draft['id']}/export")
    assert blocked.status_code == 409 and "consent" in blocked.json()["detail"]


def test_client_cooldown_per_organization(onboarded: TestClient, client_prospect: int) -> None:
    onboarded.put("/api/outreach/rules/PT", json=ALLOWED)
    channel = channel_id(onboarded, client_prospect, "contact@fournil.example.com")
    draft = onboarded.post(
        "/api/drafts", json={"prospect_id": client_prospect, "channel_id": channel}
    ).json()
    url = f"/api/drafts/{draft['id']}"
    approve_draft(onboarded, url)
    onboarded.post(f"{url}/export")
    assert onboarded.post(f"{url}/sent", json={}).status_code == 200

    # The person at the same organization waits for the cooldown too.
    channels = by_value(eligibility(onboarded, client_prospect))
    assert channels["sam.sample@fournil.example.com"]["status"] == "ineligible"
    assert "90 days" in " ".join(channels["sam.sample@fournil.example.com"]["reasons"])

    onboarded.put("/api/outreach/settings", json={"client_cooldown_days": 0})
    channels = by_value(eligibility(onboarded, client_prospect))
    assert channels["sam.sample@fournil.example.com"]["status"] == "eligible"
    assert channels["contact@fournil.example.com"]["status"] == "ineligible"  # already sent


def test_drafts_are_listed_and_discarded(onboarded: TestClient, job: int) -> None:
    channel = channel_id(onboarded, job, "jobs@acme.example.com")
    draft = onboarded.post("/api/drafts", json={"prospect_id": job, "channel_id": channel}).json()
    listed = onboarded.get("/api/drafts").json()
    assert [d["id"] for d in listed] == [draft["id"]]
    assert listed[0]["prospect_title"] == "Senior Backend Engineer (Python)"
    assert onboarded.post(f"/api/drafts/{draft['id']}/discard").json()["status"] == "discarded"
    assert onboarded.get("/api/drafts", params={"status": "draft"}).json() == []
    # A discarded draft frees the channel for a new one.
    again = onboarded.post("/api/drafts", json={"prospect_id": job, "channel_id": channel})
    assert again.status_code == 201
    assert onboarded.get("/api/drafts/999999").status_code == 404
