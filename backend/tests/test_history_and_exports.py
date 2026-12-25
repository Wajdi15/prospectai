"""Research history, evidence inspection, and CSV/JSON exports."""

from __future__ import annotations

import csv
import io
import json

import pytest
from fastapi.testclient import TestClient

from prospectai.services.exports import safe_cell


@pytest.fixture
def demo(onboarded: TestClient) -> TestClient:
    assert onboarded.post("/api/research/demo").status_code == 201
    return onboarded


def test_research_history_filters(demo: TestClient) -> None:
    runs = demo.get("/api/research/runs").json()
    assert len(runs) == 5 and all(r["campaign_name"] for r in runs)
    campaign = runs[0]["campaign_id"]
    only = demo.get("/api/research/runs", params={"campaign_id": campaign}).json()
    assert only and all(r["campaign_id"] == campaign for r in only)
    assert demo.get("/api/research/runs", params={"status": ["failed"]}).json() == []
    assert demo.get("/api/research/runs", params={"include_demo": False}).json() == []
    assert len(demo.get("/api/research/runs", params={"limit": 1, "offset": 1}).json()) == 1
    detail = demo.get(f"/api/research/runs/{runs[0]['id']}").json()
    assert detail["campaign_name"] == runs[0]["campaign_name"]
    assert detail["import_report"]


def test_evidence_inspection(demo: TestClient) -> None:
    page = demo.get("/api/evidence").json()
    assert page["total"] >= 7
    kinds = {row["supports"]["kind"] for row in page["items"]}
    assert {"opportunity", "contact", "channel"} <= kinds
    assert all(row["source_url"].startswith("https://") for row in page["items"])
    for row in page["items"]:
        if row["supports"]["kind"] == "opportunity":
            assert row["supports"]["prospect_id"]

    prospect = demo.get("/api/prospects", params={"q": "northwind"}).json()["items"][0]
    mine = demo.get("/api/evidence", params={"prospect_id": prospect["id"]}).json()
    assert mine["total"] >= prospect["evidence_count"]
    assert all(r["supports"]["prospect_id"] in (prospect["id"], None) for r in mine["items"])

    assert demo.get("/api/evidence", params={"q": "%"}).json()["total"] == 0
    official = demo.get("/api/evidence", params={"source_type": "official_website"}).json()
    assert all(r["source_type"] == "official_website" for r in official["items"])
    assert demo.get("/api/evidence", params={"prospect_id": 99999}).json()["total"] == 0


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ('=HYPERLINK("https://example.com")', '\'=HYPERLINK("https://example.com")'),
        ("+1 555", "'+1 555"),
        ("-2", "'-2"),
        ("@SUM(A1)", "'@SUM(A1)"),
        ("\tTab", "'\tTab"),
        ("Plain text", "Plain text"),
        (None, ""),
        (42, "42"),
    ],
)
def test_csv_cells_cannot_become_formulas(value: object, expected: str) -> None:
    assert safe_cell(value) == expected


def test_csv_export(demo: TestClient) -> None:
    prospect = demo.get("/api/prospects").json()["items"][0]
    demo.patch(f"/api/prospects/{prospect['id']}", json={"notes": "=cmd|' /C calc'!A0"})
    response = demo.get("/api/exports/prospects.csv")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert response.headers["cache-control"] == "no-store"
    assert "attachment" in response.headers["content-disposition"]
    text = response.content.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert len(rows) == 9
    assert {"Score", "Campaign", "URL", "Notes"} <= set(rows[0])
    noted = next(r for r in rows if r["ID"] == str(prospect["id"]))
    assert noted["Notes"].startswith("'=")
    # A tracking sheet, not a mailing list: no email addresses.
    assert "@" not in text.replace("'@", "")

    filtered = demo.get("/api/exports/prospects.csv", params={"kind": "client"})
    assert len(list(csv.DictReader(io.StringIO(filtered.content.decode("utf-8-sig"))))) == 2
    assert demo.get("/api/exports/prospects.csv", params={"sort": "x"}).status_code == 422


def test_json_export_has_details_and_evidence(demo: TestClient) -> None:
    response = demo.get("/api/exports/prospects.json", params={"kind": "research"})
    assert response.status_code == 200
    body = json.loads(response.content)
    assert body["format"] == "prospectai.prospects_export.v1"
    assert body["count"] == 2
    first = body["prospects"][0]
    assert first["evidence"] and first["evidence"][0]["source_url"].startswith("https://")
    assert first["score"]["criteria"]
    assert "contacts" in first


def test_exports_need_the_request_header(client: TestClient) -> None:
    response = client.get("/api/exports/prospects.csv", headers={"X-ProspectAI-Request": ""})
    assert response.status_code == 403
