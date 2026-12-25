"""Campaign management: targets, keywords, weights and rules for research runs."""

from __future__ import annotations

import json
from typing import Any

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.enums import ProspectKind
from prospectai.db.models import Campaign, Prospect, UserProfile
from prospectai.services.campaigns import default_campaign
from tests.research_data import make_item, make_result, new_run

ONLY_FIT = {"fit": 100, "relevance": 0, "evidence": 0, "location": 0, "freshness": 0}


def create(client: TestClient, **body: Any) -> dict[str, Any]:
    response = client.post("/api/campaigns", json={"name": "Berlin backend", "kind": "job", **body})
    assert response.status_code == 201, response.text
    return response.json()


def import_job(client: TestClient, **run_args: Any) -> dict[str, Any]:
    run = new_run(client, **run_args)
    content = json.dumps(make_result(run["task_id"], [make_item()]))
    response = client.post(f"/api/research/runs/{run['id']}/import", json={"content": content})
    assert response.status_code == 200, response.text
    return run


def test_scoring_criteria_are_listed(client: TestClient) -> None:
    body = client.get("/api/campaigns/scoring").json()
    assert [(c["key"], c["default_weight"]) for c in body] == [
        ("fit", 35),
        ("relevance", 25),
        ("evidence", 15),
        ("location", 15),
        ("freshness", 10),
    ]


def test_create_requires_onboarding(client: TestClient) -> None:
    response = client.post("/api/campaigns", json={"name": "Early", "kind": "job"})
    assert response.status_code == 422


def test_create_list_and_validate(onboarded: TestClient) -> None:
    created = create(onboarded, keywords=["Python"], target_countries=["nl"], daily_target=4)
    assert created["target_countries"] == ["NL"]
    assert created["uses_default_weights"] is True
    assert created["scoring_weights"]["fit"] == 35

    duplicate = onboarded.post("/api/campaigns", json={"name": "BERLIN backend", "kind": "job"})
    assert duplicate.status_code == 422
    assert "already exists" in duplicate.json()["detail"]
    bad_weights = {**ONLY_FIT, "fit": 90}
    response = onboarded.post(
        "/api/campaigns", json={"name": "Odd", "kind": "job", "scoring_weights": bad_weights}
    )
    assert response.status_code == 422
    for bad in ({"name": "", "kind": "job"}, {"name": "x\x00", "kind": "job"}, {"kind": "job"}):
        assert onboarded.post("/api/campaigns", json=bad).status_code == 422

    names = [c["name"] for c in onboarded.get("/api/campaigns").json()]
    assert names == ["Berlin backend"]


def test_runs_use_the_chosen_campaign_and_its_settings(onboarded: TestClient) -> None:
    campaign = create(onboarded, keywords=["Payments"], target_countries=["AT"], daily_target=3)
    run = new_run(onboarded, campaign_id=campaign["id"])
    assert run["campaign_id"] == campaign["id"]
    prompt = onboarded.get(f"/api/research/runs/{run['id']}/prompt").json()["prompt"]
    assert '"Payments"' in prompt
    assert '"AT"' in prompt
    assert '"requested_count": 3' in prompt

    # Without a choice, runs go to the oldest active campaign of their kind...
    create(onboarded, name="Second")
    assert new_run(onboarded)["campaign_id"] == campaign["id"]
    # ...and a "Research" campaign is created when there is none of that kind.
    research = new_run(onboarded, agent="research_hunter")
    names = {c["id"]: c["name"] for c in onboarded.get("/api/campaigns").json()}
    assert names[research["campaign_id"]] == "Research"


def test_runs_are_refused_for_paused_or_mismatched_campaigns(onboarded: TestClient) -> None:
    clients = create(onboarded, name="Agencies", kind="client")
    response = onboarded.post(
        "/api/research/runs",
        json={"agent": "job_hunter", "mode": "manual", "campaign_id": clients["id"]},
    )
    assert response.status_code == 422
    assert "client campaign" in response.json()["detail"]

    jobs = create(onboarded)
    assert (
        onboarded.patch(f"/api/campaigns/{jobs['id']}", json={"status": "paused"}).status_code
        == 200
    )
    response = onboarded.post(
        "/api/research/runs",
        json={"agent": "job_hunter", "mode": "manual", "campaign_id": jobs["id"]},
    )
    assert response.status_code == 422
    assert "paused" in response.json()["detail"]
    missing = onboarded.post(
        "/api/research/runs", json={"agent": "job_hunter", "mode": "manual", "campaign_id": 999}
    )
    assert missing.status_code == 422

    mixed = create(onboarded, name="Everything", kind="mixed")
    assert new_run(onboarded, agent="research_hunter", campaign_id=mixed["id"])


def test_changing_weights_rescores_the_campaign(onboarded: TestClient, session: Session) -> None:
    campaign = create(onboarded)
    import_job(onboarded, campaign_id=campaign["id"])
    prospect = session.scalars(sa.select(Prospect)).one()
    fit = prospect.score_breakdown["criteria"][0]
    assert fit["weight"] == 35

    response = onboarded.patch(
        f"/api/campaigns/{campaign['id']}", json={"scoring_weights": ONLY_FIT}
    )
    assert response.status_code == 200, response.text
    assert response.json()["uses_default_weights"] is False
    session.expire_all()
    prospect = session.scalars(sa.select(Prospect)).one()
    assert prospect.score_breakdown["weights"] == ONLY_FIT
    assert prospect.score_total == prospect.score_breakdown["criteria"][0]["points"]

    reset = onboarded.patch(f"/api/campaigns/{campaign['id']}", json={"scoring_weights": None})
    assert reset.json()["uses_default_weights"] is True
    session.expire_all()
    assert session.scalars(sa.select(Prospect)).one().score_breakdown["weights"]["fit"] == 35

    stats = onboarded.get(f"/api/campaigns/{campaign['id']}").json()
    assert stats["prospect_count"] == 1
    assert stats["by_status"] == {"new": 1}
    assert stats["run_count"] == 1
    assert stats["average_score"] is not None
    assert onboarded.post(f"/api/campaigns/{campaign['id']}/rescore").json() == {"scored": 1}


def test_kind_changes_and_deletion_protect_prospects(
    onboarded: TestClient, session: Session
) -> None:
    campaign = create(onboarded)
    import_job(onboarded, campaign_id=campaign["id"])
    url = f"/api/campaigns/{campaign['id']}"
    assert onboarded.patch(url, json={"kind": "client"}).status_code == 422
    assert onboarded.patch(url, json={"kind": "mixed"}).status_code == 200
    assert onboarded.patch(url, json={"name": None}).status_code == 422

    response = onboarded.delete(url)
    assert response.status_code == 409
    assert "Archive it instead" in response.json()["detail"]
    assert onboarded.patch(url, json={"status": "archived"}).json()["status"] == "archived"

    empty = create(onboarded, name="Empty")
    assert onboarded.delete(f"/api/campaigns/{empty['id']}").status_code == 204
    assert onboarded.get(f"/api/campaigns/{empty['id']}").status_code == 404


def test_renamed_default_campaign_is_still_the_default(
    onboarded: TestClient, session: Session
) -> None:
    first = new_run(onboarded)
    renamed = onboarded.patch(f"/api/campaigns/{first['campaign_id']}", json={"name": "My jobs"})
    assert renamed.status_code == 200
    assert new_run(onboarded)["campaign_id"] == first["campaign_id"]
    assert session.scalar(sa.select(sa.func.count(Campaign.id))) == 1


@pytest.mark.parametrize(
    ("stored", "expected"),
    [
        # Saved before startups and professors had targets of their own.
        ({"job": 15, "client": 10, "research": 5}, 5),
        ({"job": 15, "client": 10, "research": 5, "startup": 0, "professor": 0}, 0),
    ],
)
@pytest.mark.parametrize("kind", [ProspectKind.STARTUP, ProspectKind.PROFESSOR])
def test_default_campaign_target_for_old_profiles(
    onboarded: TestClient,
    session: Session,
    kind: ProspectKind,
    stored: dict[str, int],
    expected: int,
) -> None:
    profile = session.scalars(sa.select(UserProfile)).one()
    profile.daily_targets = stored
    session.commit()
    assert default_campaign(session, profile, kind).daily_target == expected
