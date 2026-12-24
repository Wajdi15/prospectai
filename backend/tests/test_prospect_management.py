"""Prospect list filters, sorting, status changes, notes and the activity timeline."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def demo(onboarded: TestClient) -> TestClient:
    assert onboarded.post("/api/research/demo").status_code == 201
    return onboarded


def ids(client: TestClient, **params: Any) -> list[int]:
    response = client.get("/api/prospects", params=params)
    assert response.status_code == 200, response.text
    return [row["id"] for row in response.json()["items"]]


def test_rows_carry_campaign_score_and_source(demo: TestClient) -> None:
    rows = demo.get("/api/prospects").json()["items"]
    names = {"Jobs", "Clients", "Research", "Startups", "Professors"}
    assert {r["campaign_name"] for r in rows} == names
    assert all(r["score_total"] is not None for r in rows)  # demo data is scored on import
    assert all(r["source_name"] for r in rows)


def test_filters(demo: TestClient) -> None:
    everything = ids(demo)
    assert len(everything) == 9
    assert len(ids(demo, kind="client")) == 2
    german = demo.get("/api/prospects", params={"country": "de"}).json()["items"]
    assert german and all(r["country"] == "DE" for r in german)
    scores = [
        r["score_total"]
        for r in demo.get("/api/prospects", params={"sort": "score"}).json()["items"]
    ]
    assert scores == sorted(scores, reverse=True)
    top = scores[0]
    assert len(ids(demo, min_score=top)) == scores.count(top)
    with_contact = ids(demo, has_contact=True)
    without = ids(demo, has_contact=False)
    assert sorted(with_contact + without) == sorted(everything) and with_contact
    campaign = demo.get("/api/prospects").json()["items"][0]["campaign_id"]
    assert all(
        r["campaign_id"] == campaign
        for r in demo.get("/api/prospects", params={"campaign_id": campaign}).json()["items"]
    )
    options = demo.get("/api/prospects/filters").json()
    assert {"DE", "NL"} <= set(options["countries"]) and options["sources"]


def test_search_matches_literally(demo: TestClient) -> None:
    assert ids(demo, q="%") == []
    assert ids(demo, q="_") == []
    assert len(ids(demo, q="northwind")) == 1


@pytest.mark.parametrize(
    "params",
    [{"country": "Germany"}, {"sort": "random"}, {"min_score": 101}, {"status": "maybe"}],
)
def test_invalid_filters_are_rejected(demo: TestClient, params: dict[str, Any]) -> None:
    assert demo.get("/api/prospects", params=params).status_code == 422


def test_status_changes_are_recorded_in_the_timeline(demo: TestClient) -> None:
    prospect = ids(demo)[0]
    url = f"/api/prospects/{prospect}"
    body = demo.patch(url, json={"status": "shortlisted"}).json()
    assert body["status"] == "shortlisted"
    assert [a["description"] for a in body["activities"]] == ["New → Shortlisted"]
    # Setting the same status again adds nothing.
    body = demo.patch(
        url, json={"status": "shortlisted", "notes": "  Ask about 4-day week. "}
    ).json()
    assert len(body["activities"]) == 1
    assert body["notes"] == "Ask about 4-day week."
    assert ids(demo, q="4-day") == [prospect]
    assert demo.patch(url, json={"notes": ""}).json()["notes"] is None
    assert demo.patch(url, json={"status": "sent"}).status_code == 422
    assert demo.patch(url, json={"notes": "x" * 4001}).status_code == 422
    assert demo.patch("/api/prospects/99999", json={"status": "new"}).status_code == 404

    assert ids(demo, status=["shortlisted"]) == [prospect]
    assert len(ids(demo, status=["new", "shortlisted"])) == 9


def test_bulk_status(demo: TestClient) -> None:
    chosen = ids(demo)[:3]
    response = demo.post(
        "/api/prospects/bulk-status", json={"ids": [*chosen, 99999], "status": "archived"}
    )
    assert response.json() == {"updated": 3}
    again = demo.post("/api/prospects/bulk-status", json={"ids": chosen, "status": "archived"})
    assert again.json() == {"updated": 0}
    assert sorted(ids(demo, status=["archived"])) == sorted(chosen)
    assert (
        demo.post("/api/prospects/bulk-status", json={"ids": [], "status": "new"}).status_code
        == 422
    )


def test_detail_explains_the_score(demo: TestClient) -> None:
    prospect = ids(demo, sort="score")[0]
    detail = demo.get(f"/api/prospects/{prospect}").json()
    score = detail["score"]
    assert score["total"] == detail["score_total"]
    assert [c["key"] for c in score["criteria"]] == [
        "fit",
        "relevance",
        "evidence",
        "location",
        "freshness",
    ]
    assert sum(c["points"] for c in score["criteria"]) == score["total"]
    assert all(c["reasons"] for c in score["criteria"])
    assert detail["campaign_name"] and detail["first_seen_at"]
