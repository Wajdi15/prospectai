"""Startups and professors: who to write to, and the limits that keep it to one person."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.base import utcnow
from prospectai.db.enums import ChannelType, DraftStatus, ProspectKind, ResearchRunStatus
from prospectai.db.models import ContactChannel, Draft, Organization, Prospect, ResearchRun
from prospectai.services import direct
from prospectai.services.eligibility import recheck
from prospectai.services.preferences import OutreachPreferences
from prospectai.services.profile_service import ProfileService
from tests.direct_data import (
    UNIVERSITY_DOMAIN,
    add_channel,
    add_person,
    add_prospect,
    make_professor,
    make_startup,
    record_sent,
    share_channel,
)
from tests.research_data import make_item
from tests.test_claude_drafts import paste, result
from tests.test_outreach import ALLOWED, by_value, eligibility, import_items

CTO = "sam.sample@acme.example.com"
JOBS = "jobs@acme.example.com"
INFO = "info@acme.example.com"
PAGE = "https://acme.example.com/careers"
OFFICE = f"office@{UNIVERSITY_DOMAIN}"
WAIT = "New direct messages wait {days} days (Settings → Outreach)."


def values(result: dict[str, Any]) -> list[str]:
    return [channel["value"] for channel in result["channels"]]


def statuses(client: TestClient, prospect: Prospect) -> dict[str, str]:
    channels = eligibility(client, prospect.id)["channels"]
    return {channel["value"]: channel["status"] for channel in channels}


def suggested(result: dict[str, Any]) -> str | None:
    ids = {channel["channel_id"]: channel["value"] for channel in result["channels"]}
    return ids.get(result["suggested_channel_id"])


def write_to(client: TestClient, prospect: Prospect, value: str, *, claude: bool = False):
    channel = by_value(eligibility(client, prospect.id))[value]["channel_id"]
    body: dict[str, Any] = {"prospect_id": prospect.id, "channel_id": channel}
    if claude:
        return client.post("/api/drafts/claude", json={**body, "mode": "manual"})
    return client.post("/api/drafts", json=body)


def send(client: TestClient, prospect: Prospect, value: str) -> int:
    """Write, approve, export and mark as sent, as the user does."""
    created = write_to(client, prospect, value)
    assert created.status_code == 201, created.text
    draft_id = created.json()["id"]
    for step in ("approve", "export", "sent"):
        response = client.post(
            f"/api/drafts/{draft_id}/{step}", json={} if step == "sent" else None
        )
        assert response.status_code == 200, response.text
    return draft_id


def start_run(client: TestClient, prospect: Prospect, value: str) -> dict[str, Any]:
    response = write_to(client, prospect, value, claude=True)
    assert response.status_code == 201, response.text
    return client.get(f"/api/research/runs/{response.json()['run_id']}").json()


# --- the ordered list -----------------------------------------------------------------------


def test_startup_order_and_suggestion(onboarded: TestClient, session: Session) -> None:
    prospect = make_startup(session)
    add_channel(
        session, prospect.organization, ChannelType.CONTACT_FORM, "https://acme.example.com/contact"
    )
    found = eligibility(onboarded, prospect.id)
    assert found["purpose"] == "application" and found["status"] == "eligible"
    assert values(found) == [CTO, JOBS, INFO, PAGE, "https://acme.example.com/contact"]
    assert [(c["rank"], c["rank_label"]) for c in found["channels"]] == [
        (1, "Head of engineering"),
        (4, "Address for applications"),
        (5, "General address"),
        (6, "Application page"),
        (7, "Contact form"),
    ]
    assert suggested(found) == CTO and found["greets"] == "Sam Sample"
    form = found["channels"][-1]
    assert form["channel_type"] == "contact_form" and form["form"] == "application_page"
    assert found["channels"][-2]["channel_type"] == "application_url"


def test_people_without_address_are_listed(onboarded: TestClient, session: Session) -> None:
    prospect = make_startup(session)
    team = "https://acme.example.com/team"
    add_person(session, prospect.organization, "Kim Example", "Accountant", team)
    session.commit()
    robin = {"name": "Robin Sample", "role": "CEO", "source_url": team}
    kim = {"name": "Kim Example", "role": "Accountant", "source_url": team}
    assert eligibility(onboarded, prospect.id)["people"] == [
        {**robin, "rank_label": "Company head"},
        {**kim, "rank_label": "Other"},
    ]
    # A shared address greets the best person known, also when that person cannot be written to.
    channel = session.scalars(sa.select(ContactChannel).where(ContactChannel.value == CTO)).one()
    channel.verification_status = "undeliverable"
    session.commit()
    found = eligibility(onboarded, prospect.id)
    assert suggested(found) == JOBS and found["greets"] == "Sam Sample"


def test_nobody_is_greeted_when_nothing_is_suggested(
    onboarded: TestClient, session: Session
) -> None:
    prospect = make_startup(session)
    record_sent(session, prospect)
    found = eligibility(onboarded, prospect.id)
    assert found["suggested_channel_id"] is None and found["greets"] is None


def test_address_of_an_unknown_person_is_never_suggested(
    onboarded: TestClient, session: Session
) -> None:
    """The website scan stores personal addresses on the organization, without a name."""
    prospect = make_startup(session)
    unknown = "kim.example@acme.example.com"
    personal = ChannelType.PUBLISHED_PROFESSIONAL_EMAIL
    add_channel(session, prospect.organization, personal, unknown)
    found = eligibility(onboarded, prospect.id)
    assert values(found)[-1] == unknown and found["channels"][-1]["rank_label"] == "Other"

    known = {CTO, JOBS, INFO, PAGE}
    channels = session.scalars(sa.select(ContactChannel).where(ContactChannel.value.in_(known)))
    for channel in channels:
        session.delete(channel)
    session.commit()
    found = eligibility(onboarded, prospect.id)
    assert values(found) == [unknown] and found["channels"][0]["status"] == "eligible"
    assert found["suggested_channel_id"] is None


def test_job_prospects_keep_their_order(onboarded: TestClient) -> None:
    job = import_items(onboarded, [make_item()])[0]
    found = eligibility(onboarded, job)
    assert values(found) == [
        "https://jobs.example.com/acme/senior-backend-engineer/apply",
        JOBS,
        CTO,
    ]
    assert {(c["rank"], c["rank_label"]) for c in found["channels"]} == {(99, "Other")}
    assert found["suggested_channel_id"] is None and found["greets"] is None
    assert found["people"] == []


def test_client_prospects_keep_country_rules_in_new_order(
    onboarded: TestClient, session: Session
) -> None:
    startup = make_startup(session)
    prospect = add_prospect(
        session,
        startup.organization,
        ProspectKind.CLIENT,
        "Rebuilds its API",
        "https://example.org",
    )
    onboarded.put("/api/outreach/rules/PT", json=ALLOWED)
    # Germany asks for consent: the order says who comes first, not who may be written to.
    found = eligibility(onboarded, prospect.id)
    assert values(found) == [CTO, JOBS, INFO, PAGE]
    assert found["purpose"] == "client" and found["suggested_channel_id"] is None
    assert "prior consent" in found["channels"][0]["reasons"][0]

    onboarded.put("/api/outreach/rules/DE", json={**ALLOWED, "named": "consent"})
    found = eligibility(onboarded, prospect.id)
    assert [c["status"] for c in found["channels"]] == [
        "ineligible",
        "eligible",
        "eligible",
        "ineligible",  # an application page is not for offers
    ]
    assert suggested(found) == JOBS and found["greets"] is None


@pytest.mark.parametrize("kind", list(ProspectKind))
def test_contact_form_only_for_direct_kinds(
    onboarded: TestClient, session: Session, kind: ProspectKind
) -> None:
    organization = make_startup(session, name="Other Example").organization
    prospect = add_prospect(session, organization, kind, "Something else", "https://example.org/x")
    form = "https://other.example.com/contact"
    add_channel(session, organization, ChannelType.CONTACT_FORM, form)
    channel = by_value(eligibility(onboarded, prospect.id))[form]
    if kind in (ProspectKind.STARTUP, ProspectKind.PROFESSOR):
        assert channel["status"] == "eligible" and channel["form"] == "application_page"
    else:
        assert channel["status"] == "ineligible" and channel["form"] == "none"
        assert channel["reasons"] == ["Contact forms are used only for startups and professors."]


# --- the waiting period ---------------------------------------------------------------------


def test_waiting_period_covers_everyone(onboarded: TestClient, session: Session) -> None:
    prospect = make_startup(session)
    draft_id = send(onboarded, prospect, CTO)
    today = f"{utcnow():%Y-%m-%d}"
    channels = by_value(eligibility(onboarded, prospect.id))
    reason = f"You wrote to Acme Example on {today}. {WAIT.format(days=90)}"
    for value in (CTO, JOBS, INFO, PAGE):
        assert channels[value]["status"] == "ineligible"
        assert reason in channels[value]["reasons"]
    refused = write_to(onboarded, prospect, INFO)
    assert refused.status_code == 409 and reason in refused.json()["detail"]
    assert write_to(onboarded, prospect, INFO, claude=True).status_code == 409

    draft = session.get(Draft, draft_id)
    draft.sent_at = utcnow() - timedelta(days=89)
    session.commit()
    assert set(statuses(onboarded, prospect).values()) == {"ineligible"}

    # The same address is never written to twice, but another one is possible again.
    draft.sent_at = utcnow() - timedelta(days=91)
    session.commit()
    open_again = {CTO: "ineligible", JOBS: "eligible", INFO: "eligible", PAGE: "eligible"}
    assert statuses(onboarded, prospect) == open_again

    draft.sent_at = utcnow()
    session.commit()
    assert set(statuses(onboarded, prospect).values()) == {"ineligible"}
    body = {"client_cooldown_days": 90, "direct_cooldown_days": 0}
    assert onboarded.put("/api/outreach/settings", json=body).status_code == 200
    assert statuses(onboarded, prospect) == open_again


def test_waiting_period_setting(onboarded: TestClient) -> None:
    url = "/api/outreach/settings"
    assert onboarded.get("/api/outreach/rules").json()["direct_cooldown_days"] == 90
    body = {"client_cooldown_days": 90, "direct_cooldown_days": 30}
    assert onboarded.put(url, json=body).json()["direct_cooldown_days"] == 30
    # A request without the new value leaves it alone.
    rules = onboarded.put(url, json={"client_cooldown_days": 10}).json()
    assert (rules["client_cooldown_days"], rules["direct_cooldown_days"]) == (10, 30)
    for days in (-1, 3651):
        bad = {"client_cooldown_days": 90, "direct_cooldown_days": days}
        assert onboarded.put(url, json=bad).status_code == 422


@pytest.mark.parametrize(
    "kind", [ProspectKind.CLIENT, ProspectKind.JOB, ProspectKind.RESEARCH, ProspectKind.STARTUP]
)
def test_message_from_another_prospect_counts(
    onboarded: TestClient, session: Session, kind: ProspectKind
) -> None:
    prospect = make_startup(session)
    other = add_prospect(
        session, prospect.organization, kind, "Something else", "https://example.org/other"
    )
    sent = record_sent(session, other, days_ago=5)
    channels = eligibility(onboarded, prospect.id)["channels"]
    reason = f"You wrote to Acme Example on {sent.sent_at:%Y-%m-%d}. {WAIT.format(days=90)}"
    assert [channel["reasons"] for channel in channels] == [[reason]] * 4


def test_advertised_job_stays_possible(onboarded: TestClient, session: Session) -> None:
    prospect = make_startup(session)
    job = add_prospect(
        session,
        prospect.organization,
        ProspectKind.JOB,
        "Backend Engineer",
        "https://acme.example.com/careers/backend",
    )
    # Not blocked by an open direct message, and not blocking one either.
    direct_id = write_to(onboarded, prospect, CTO).json()["id"]
    draft_id = write_to(onboarded, job, INFO).json()["id"]
    for step in ("approve", "export"):
        assert onboarded.post(f"/api/drafts/{draft_id}/{step}").status_code == 200
        assert onboarded.post(f"/api/drafts/{direct_id}/{step}").status_code == 200
    assert onboarded.post(f"/api/drafts/{direct_id}/sent", json={}).status_code == 200
    assert set(statuses(onboarded, job).values()) == {"eligible"}
    assert write_to(onboarded, job, JOBS).status_code == 201


def test_other_groups_stay_open(onboarded: TestClient, session: Session) -> None:
    first = make_professor(session)
    second = make_professor(session, name="Robin Sample", group="Robotics Group")
    address = eligibility(onboarded, first.id)["channels"][0]["value"]
    send(onboarded, first, address)
    blocked = eligibility(onboarded, first.id)
    assert blocked["status"] == "ineligible"
    label = "You wrote to Data Systems Group, Example University on "
    assert any(reason.startswith(label) for reason in blocked["reasons"])
    assert eligibility(onboarded, second.id)["status"] == "eligible"


def test_marking_as_sent_updates_every_prospect_there(
    onboarded: TestClient, session: Session
) -> None:
    prospect = make_startup(session)
    job = add_prospect(
        session, prospect.organization, ProspectKind.JOB, "Engineer", "https://example.org/job"
    )
    assert eligibility(onboarded, prospect.id)["status"] == "eligible"
    send(onboarded, job, JOBS)
    session.expire_all()
    stored = session.get(Prospect, prospect.id)
    assert stored.eligibility_status.value == "ineligible"
    assert "You wrote to Acme Example on" in stored.eligibility_reasons[0]


# --- the stated policy ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("policy", "quote", "reason"),
    [
        (
            "page_only",
            "Please use our careers page.",
            "They ask for applications through their page only: “Please use our careers page.”",
        ),
        (
            "no_unsolicited",
            "No speculative applications.",
            "They do not accept unsolicited messages: “No speculative applications.”",
        ),
        ("page_only", None, "They ask for applications through their page only."),
        ("no_unsolicited", " ", "They do not accept unsolicited messages."),
    ],
)
def test_page_only_and_no_unsolicited(
    onboarded: TestClient, session: Session, policy: str, quote: str | None, reason: str
) -> None:
    prospect = make_startup(session, application_policy=policy, application_policy_quote=quote)
    form = "https://acme.example.com/contact"
    add_channel(session, prospect.organization, ChannelType.CONTACT_FORM, form)
    found = eligibility(onboarded, prospect.id)
    channels = by_value(found)
    for value in (CTO, JOBS, INFO, form):
        assert channels[value]["status"] == "ineligible"
        assert channels[value]["reasons"] == [reason]
    assert channels[PAGE]["status"] == "eligible" and suggested(found) == PAGE
    refused = write_to(onboarded, prospect, CTO)
    assert refused.status_code == 409 and reason in refused.json()["detail"]
    assert write_to(onboarded, prospect, PAGE).status_code == 201


def test_policy_allowing_email_blocks_nothing(onboarded: TestClient, session: Session) -> None:
    prospect = make_startup(session, application_policy="email_ok")
    assert set(statuses(onboarded, prospect).values()) == {"eligible"}


# --- one open message -----------------------------------------------------------------------


def test_one_open_message_per_startup(onboarded: TestClient, session: Session) -> None:
    prospect = make_startup(session)
    second = add_prospect(
        session, prospect.organization, ProspectKind.STARTUP, "Launches", "https://example.org/2"
    )
    refusal = (
        "There is already an open message to Acme Example ({what}). Finish or discard it first."
    )
    draft_id = write_to(onboarded, prospect, CTO).json()["id"]
    what = refusal.format(what=f"draft {draft_id}")
    for other in (prospect, second):
        for claude in (False, True):
            refused = write_to(onboarded, other, INFO, claude=claude)
            assert refused.status_code == 409 and refused.json()["detail"] == what
    # Approving or exporting does not free the place; discarding does.
    for step in ("approve", "export"):
        assert onboarded.post(f"/api/drafts/{draft_id}/{step}").status_code == 200
        assert write_to(onboarded, prospect, INFO).status_code == 409
    assert onboarded.post(f"/api/drafts/{draft_id}/discard").status_code == 200

    run = start_run(onboarded, prospect, CTO)
    what = refusal.format(what=f"research run {run['id']}")
    for claude in (False, True):
        refused = write_to(onboarded, second, INFO, claude=claude)
        assert refused.status_code == 409 and refused.json()["detail"] == what
    assert onboarded.post(f"/api/research/runs/{run['id']}/cancel").status_code == 200
    assert write_to(onboarded, second, INFO).status_code == 201


def test_other_startups_and_groups_do_not_count(onboarded: TestClient, session: Session) -> None:
    first, second = make_startup(session), make_startup(session, name="Other Example")
    assert write_to(onboarded, first, CTO).status_code == 201
    assert write_to(onboarded, second, "info@other.example.com").status_code == 201
    groups = [
        make_professor(session),
        make_professor(session, name="Robin Sample", group="Robotics Group"),
    ]
    for group in groups:
        address = eligibility(onboarded, group.id)["channels"][0]["value"]
        assert write_to(onboarded, group, address, claude=True).status_code == 201


def test_draft_without_its_channel_still_counts(onboarded: TestClient, session: Session) -> None:
    prospect = make_startup(session)
    draft_id = write_to(onboarded, prospect, CTO).json()["id"]
    session.delete(
        session.scalars(sa.select(ContactChannel).where(ContactChannel.value == CTO)).one()
    )
    session.commit()
    assert direct.open_message(session, prospect.organization_id) == f"draft {draft_id}"
    assert write_to(onboarded, prospect, INFO).status_code == 409


def test_open_draft_can_be_finished(onboarded: TestClient, session: Session) -> None:
    """It is the one open message, so it does not block itself."""
    prospect = make_startup(session)
    send(onboarded, prospect, CTO)
    assert direct.open_message(session, prospect.organization_id) is None


@pytest.mark.parametrize("step", ["approve", "export", "export.eml"])
def test_message_sent_in_the_meantime_stops_the_draft(
    onboarded: TestClient, session: Session, step: str
) -> None:
    prospect = make_startup(session)
    draft_id = write_to(onboarded, prospect, CTO).json()["id"]
    if step != "approve":
        assert onboarded.post(f"/api/drafts/{draft_id}/approve").status_code == 200
    job = add_prospect(
        session, prospect.organization, ProspectKind.JOB, "Engineer", "https://example.org/job"
    )
    record_sent(session, job)
    refused = onboarded.post(f"/api/drafts/{draft_id}/{step}")
    assert refused.status_code == 409
    assert "You wrote to Acme Example on" in refused.json()["detail"]
    session.expire_all()
    assert session.get(Draft, draft_id).status != DraftStatus.EXPORTED


def test_two_open_drafts_cannot_both_be_finished(onboarded: TestClient, session: Session) -> None:
    """The limit is checked again before a draft goes out, however a second one came about."""
    prospect = make_startup(session)
    first = write_to(onboarded, prospect, CTO).json()["id"]
    second = Draft(prospect_id=prospect.id, subject="Hello", body="Hello.")
    session.add(second)
    session.commit()
    refused = onboarded.post(f"/api/drafts/{first}/approve")
    assert refused.status_code == 409 and f"(draft {second.id})" in refused.json()["detail"]
    assert onboarded.post(f"/api/drafts/{second.id}/discard").status_code == 200
    assert onboarded.post(f"/api/drafts/{first}/approve").status_code == 200


def test_result_of_the_waiting_run_is_stored(onboarded: TestClient, session: Session) -> None:
    prospect = make_startup(session)
    run = start_run(onboarded, prospect, CTO)
    response = paste(onboarded, run, result(run["task_id"]))
    assert response.status_code == 200, response.text
    assert response.json()["run"]["draft_id"]


def test_late_result_after_sending_is_refused(onboarded: TestClient, session: Session) -> None:
    prospect = make_startup(session)
    run = start_run(onboarded, prospect, CTO)
    other = add_prospect(
        session, prospect.organization, ProspectKind.CLIENT, "Offer", "https://example.org/offer"
    )
    record_sent(session, other)
    response = paste(onboarded, run, result(run["task_id"]))
    assert response.status_code == 422
    assert "You wrote to Acme Example on" in response.json()["detail"]
    assert session.scalars(sa.select(Draft).where(Draft.prospect_id == prospect.id)).all() == []


def test_result_is_refused_while_another_message_is_open(
    onboarded: TestClient, session: Session
) -> None:
    prospect = make_startup(session)
    late = start_run(onboarded, prospect, CTO)
    # A failed run no longer waits, but its result can still arrive.
    session.get(ResearchRun, late["id"]).status = ResearchRunStatus.FAILED
    session.commit()
    waiting = start_run(onboarded, prospect, JOBS)
    response = paste(onboarded, late, result(late["task_id"]))
    assert response.status_code == 422
    assert f"(research run {waiting['id']})" in response.json()["detail"]
    assert paste(onboarded, waiting, result(waiting["task_id"])).status_code == 200
    response = paste(onboarded, late, result(late["task_id"]))
    assert response.status_code == 422 and "(draft " in response.json()["detail"]


# --- research groups ------------------------------------------------------------------------


@pytest.mark.parametrize("entry", ["domain", "organization"])
def test_group_uses_the_university_block_list(
    onboarded: TestClient, session: Session, entry: str
) -> None:
    prospect = make_professor(session)
    share_channel(session, prospect, ChannelType.CONTACT_FORM, "https://forms.example.org/office")
    assert eligibility(onboarded, prospect.id)["status"] == "eligible"
    parent = prospect.organization.parent
    value = UNIVERSITY_DOMAIN if entry == "domain" else str(parent.id)
    added = onboarded.post(
        "/api/outreach/suppression", json={"kind": entry, "value": value, "reason": "They asked"}
    )
    assert added.status_code == 201, added.text
    channels = eligibility(onboarded, prospect.id)["channels"]
    assert len(channels) == 2
    for channel in channels:
        assert channel["status"] == "ineligible"
        assert channel["reasons"] == ["On your do-not-contact list (They asked)."]


@pytest.mark.parametrize("entry", ["domain", "organization"])
def test_block_list_entry_for_one_group(
    onboarded: TestClient, session: Session, entry: str
) -> None:
    prospect = make_professor(session, website_url="https://dsg.example.org/group")
    other = make_professor(session, name="Robin Sample", group="Robotics Group")
    # The page of a group stands in for the domain it does not have.
    value = "https://dsg.example.org/group" if entry == "domain" else str(prospect.organization_id)
    added = onboarded.post("/api/outreach/suppression", json={"kind": entry, "value": value})
    assert added.status_code == 201, added.text
    assert eligibility(onboarded, prospect.id)["status"] == "ineligible"
    assert eligibility(onboarded, other.id)["status"] == "eligible"


def test_shared_office_address(onboarded: TestClient, session: Session) -> None:
    first = make_professor(session)
    # Another professor of the same name, in another group.
    second = make_professor(session, group="Robotics Group")
    office = ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL
    personal = ChannelType.PUBLISHED_PROFESSIONAL_EMAIL
    own = {
        first.id: f"sam.sample@data-systems-group.{UNIVERSITY_DOMAIN}",
        second.id: f"sam.sample@robotics-group.{UNIVERSITY_DOMAIN}",
    }
    share_channel(session, first, office, OFFICE)
    assert values(eligibility(onboarded, first.id)) == [own[first.id], OFFICE]
    # Not linked to the second professor's research yet.
    assert values(eligibility(onboarded, second.id)) == [own[second.id]]

    share_channel(session, second, office, OFFICE)
    share_channel(session, second, office, f"unlinked@{UNIVERSITY_DOMAIN}", linked=False)
    # Somebody's own address stored on the university: nobody knows whose it is.
    share_channel(session, second, personal, f"kim.example@{UNIVERSITY_DOMAIN}")
    dean = add_person(
        session, second.organization.parent, "Kim Dean", "Professor", "https://www.example.edu"
    )
    address = f"dean@{UNIVERSITY_DOMAIN}"
    owned = share_channel(session, second, office, address)
    owned.contact_id = dean.id
    session.commit()
    for prospect in (first, second):
        found = eligibility(onboarded, prospect.id)
        assert values(found) == [own[prospect.id], OFFICE]
        assert [c["rank_label"] for c in found["channels"]] == [
            "Professor or group leader",
            "Office address",
        ]
        assert found["people"] == [] and found["greets"] == "Sam Sample"


def test_professor_is_greeted_at_the_office(onboarded: TestClient, session: Session) -> None:
    prospect = make_professor(session)
    share_channel(session, prospect, ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL, OFFICE)
    channel = session.scalars(sa.select(ContactChannel).order_by(ContactChannel.id)).first()
    channel.verification_status = "undeliverable"
    session.commit()
    found = eligibility(onboarded, prospect.id)
    assert suggested(found) == OFFICE and found["greets"] == "Sam Sample"


def test_changes_at_the_university_reach_its_groups(
    onboarded: TestClient, session: Session
) -> None:
    """The stored summary of a group follows the channels it shares with the university."""
    prospect = make_professor(session)
    other = make_startup(session)
    parent = prospect.organization.parent
    checked = recheck(
        session,
        ProfileService(session).get(),
        OutreachPreferences(),
        organization_id=parent.id,
    )
    assert checked == 1
    assert prospect.eligibility_status.value == "eligible"
    assert other.eligibility_checked_at is None


def test_organization_label(session: Session) -> None:
    group = make_professor(session).organization
    assert direct.organization_label(group) == "Data Systems Group, Example University"
    assert direct.organization_label(group.parent) == "Example University"
    assert direct.organization_label(Organization(name="Acme Example")) == "Acme Example"


def test_last_message(session: Session) -> None:
    prospect = make_startup(session)
    organization_id = prospect.organization_id
    assert direct.last_message(session, organization_id) is None
    session.add(Draft(prospect_id=prospect.id, subject="Hello", body="Not sent."))
    assert direct.last_message(session, organization_id) is None
    newest = record_sent(session, prospect, days_ago=3)
    record_sent(session, prospect, days_ago=30)
    assert direct.last_message(session, organization_id) == newest.sent_at
