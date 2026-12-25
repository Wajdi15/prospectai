"""Onboarding and profile management with a fictional user."""

from __future__ import annotations

from fastapi.testclient import TestClient

from prospectai.paths import AppPaths

FICTIONAL_ONBOARDING = {
    "display_name": "Alex Example",
    "headline": "Backend engineer",
    "current_country": "pt",
    "target_countries": ["DE", "NL", "de"],
    "work_authorization": {"DE": "requires_sponsorship"},
    "target_roles": ["Backend Engineer", "ML Engineer"],
    "target_industries": ["Health tech"],
    "services_offered": ["API development"],
    "skills": ["Python", "python", "FastAPI"],
    "qualifications": [
        {"kind": "education", "text": "MSc in Computer Science", "source": "cv"},
    ],
    "daily_targets": {"job": 12, "client": 6, "research": 3},
    "claude_mode": "cowork",
}


def test_no_profile_before_onboarding(client: TestClient) -> None:
    assert client.get("/api/profile").status_code == 404


def test_full_onboarding_flow(client: TestClient) -> None:
    response = client.put("/api/profile", json=FICTIONAL_ONBOARDING)
    assert response.status_code == 200, response.text
    profile = response.json()

    assert profile["current_country"] == "PT"
    assert profile["target_countries"] == ["DE", "NL"]  # normalized and deduplicated
    assert profile["skills"] == ["Python", "FastAPI"]
    assert profile["daily_targets"] == {
        **{"job": 12, "client": 6, "research": 3},
        **{"startup": 5, "professor": 5},
    }
    assert profile["claude_mode"] == "cowork"
    assert profile["is_demo"] is False
    assert profile["onboarding_completed"] is False

    done = client.post("/api/profile/complete-onboarding")
    assert done.status_code == 200
    assert done.json()["onboarding_completed"] is True


def test_work_authorization_is_never_assumed(client: TestClient) -> None:
    profile = client.put("/api/profile", json=FICTIONAL_ONBOARDING).json()
    # Only DE was answered by the user. NL stays "unknown", even for the current country.
    assert profile["work_authorization"] == {"DE": "requires_sponsorship", "NL": "unknown"}


def test_default_daily_targets(client: TestClient) -> None:
    profile = client.put("/api/profile", json={"display_name": "Alex Example"}).json()
    assert profile["daily_targets"] == {
        "job": 15,
        "client": 10,
        "research": 5,
        "startup": 5,
        "professor": 5,
    }
    assert profile["claude_mode"] == "manual"
    assert profile["current_country"] is None


def test_partial_updates_keep_other_fields(client: TestClient) -> None:
    client.put("/api/profile", json=FICTIONAL_ONBOARDING)
    profile = client.put("/api/profile", json={"headline": "Staff engineer"}).json()
    assert profile["headline"] == "Staff engineer"
    assert profile["target_roles"] == ["Backend Engineer", "ML Engineer"]


def test_validation_errors(client: TestClient) -> None:
    bad = [
        {"current_country": "XX"},
        {"target_countries": ["Germany"]},
        {"daily_targets": {"job": -1, "client": 1, "research": 1}},
        {"daily_targets": {"job": 1000, "client": 1, "research": 1}},
        {"claude_mode": "api_key"},
        {"skills": ["x" * 121]},
        {"skills": ["bad\x00value"]},
        {"unknown_field": True},
        {"work_authorization": {"DE": "probably_fine"}},
    ]
    for payload in bad:
        assert client.put("/api/profile", json=payload).status_code == 422, payload


def test_onboarding_requires_country_and_targets(client: TestClient) -> None:
    client.put("/api/profile", json={"display_name": "Alex Example"})
    response = client.post("/api/profile/complete-onboarding")
    assert response.status_code == 422
    assert set(response.json()["detail"]["missing"]) == {"current_country", "target_countries"}


def test_suggestions_are_not_saved_until_approved(client: TestClient, fictional_pdf: bytes) -> None:
    upload = client.post("/api/profile/cv", files={"file": ("cv.pdf", fictional_pdf)})
    assert upload.status_code == 201
    assert upload.json()["suggestions"]
    profile = client.get("/api/profile").json()
    assert profile["skills"] == []
    assert profile["qualifications"] == []
    assert profile["current_country"] is None
    assert client.get("/api/profile/cv/suggestions").json() == upload.json()["suggestions"]


def test_delete_profile_requires_confirmation(client: TestClient, fictional_pdf: bytes) -> None:
    client.post("/api/profile/cv", files={"file": ("cv.pdf", fictional_pdf)})
    assert client.delete("/api/profile").status_code == 400
    assert client.delete("/api/profile", params={"confirm": "DELETE"}).status_code == 204
    assert client.get("/api/profile").status_code == 404


def test_options_endpoint(client: TestClient) -> None:
    options = client.get("/api/meta/options").json()
    codes = {country["code"] for country in options["countries"]}
    assert len(codes) == 249
    assert {"DE", "FR", "GB", "US", "TN", "JP"} <= codes
    names = [country["name"] for country in options["countries"]]
    assert names.index("Germany") < names.index("Ghana") < names.index("Spain")
    assert names.index("Åland Islands") < names.index("Albania")
    assert options["claude_modes"] == ["cowork", "claude_code", "manual"]
    assert "unknown" in options["work_authorization"]


def test_delete_profile_removes_runs_task_files_and_leaves_no_copy(
    client: TestClient, app_paths: AppPaths
) -> None:
    from tests.research_data import new_run, onboard

    marker = "Zorblaxian Quantum Gardening"  # a fictional skill no other test uses
    onboard(client)
    cv = client.post("/api/profile/cv", files={"file": ("cv.txt", marker.encode(), "text/plain")})
    assert cv.status_code == 201
    assert client.put("/api/profile", json={"headline": marker}).status_code == 200
    run = new_run(client)
    task_files = list(app_paths.tasks_dir.glob(f"{run['task_id']}*"))
    assert task_files

    database = app_paths.database_file
    files = (database, database.with_name(database.name + "-wal"))

    def stored_copies() -> int:
        return sum(f.read_bytes().count(marker.encode()) for f in files if f.exists())

    assert stored_copies() > 0
    assert client.delete("/api/profile", params={"confirm": "DELETE"}).status_code == 204
    assert client.get("/api/research/runs").json() == []
    assert not any(f.exists() for f in task_files)
    assert stored_copies() == 0
