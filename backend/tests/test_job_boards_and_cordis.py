"""Greenhouse, Lever and CORDIS imports. All boards, projects and names are fictional."""

from __future__ import annotations

import csv
import io
import zipfile
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from prospectai.paths import AppPaths
from tests.conftest import FakeWeb
from tests.source_data import enable

GREENHOUSE = "https://boards-api.greenhouse.io/v1/boards/acme-example"
GREENHOUSE_JOBS = {
    "jobs": [
        {
            "id": 101,
            "title": "Senior Python Engineer",
            "absolute_url": "https://boards.greenhouse.io/acme-example/jobs/101",
            "location": {"name": "Berlin, Germany"},
            "content": "&lt;p&gt;Build APIs with &lt;b&gt;Python&lt;/b&gt;.&lt;/p&gt;"
            "&lt;script&gt;alert(1)&lt;/script&gt;",
        },
        {
            "id": 102,
            "title": "Office Manager",
            "absolute_url": "https://boards.greenhouse.io/acme-example/jobs/102",
            "location": {"name": "Berlin, Germany"},
            "content": "",
        },
        {
            "id": 103,
            "title": "Python Developer",
            "absolute_url": "https://boards.greenhouse.io/acme-example/jobs/103",
            "location": {"name": "Austin, Texas, United States"},
            "content": "",
        },
        {
            "id": 104,
            "title": "Python Platform Engineer",
            "absolute_url": "https://boards.greenhouse.io/acme-example/jobs/104",
            "location": {"name": "Remote"},
            "content": "",
        },
    ],
    "meta": {"total": 4},
}


def serve_greenhouse(fake_web: FakeWeb) -> None:
    fake_web.add(GREENHOUSE, json_body={"name": "Acme Example", "content": ""})
    fake_web.add(f"{GREENHOUSE}/jobs", json_body=GREENHOUSE_JOBS)


def test_job_board_needs_the_source_turned_on(onboarded: TestClient) -> None:
    body = {"source": "greenhouse", "board": "acme-example"}
    response = onboarded.post("/api/sources/job-board", json=body)
    assert response.status_code == 409


def test_greenhouse_import_filters_and_deduplicates(
    onboarded: TestClient, fake_web: FakeWeb
) -> None:
    serve_greenhouse(fake_web)
    enable(onboarded, "greenhouse")
    body = {"source": "greenhouse", "board": "acme-example", "keywords": ["python"]}
    response = onboarded.post("/api/sources/job-board", json=body)
    assert response.status_code == 200, response.text
    run = response.json()["run"]
    assert run["mode"] == "adapter"
    # Berlin and remote match; the US job is outside the target countries (DE, NL).
    assert run["imported_count"] == 2
    assert "2 of 4 open jobs" in response.json()["notes"]
    assert any("content=true" in url for url in fake_web.urls())

    rows = onboarded.get("/api/prospects?kind=job").json()["items"]
    senior = next(r for r in rows if r["title"] == "Senior Python Engineer")
    detail = onboarded.get(f"/api/prospects/{senior['id']}").json()
    assert detail["organization"]["name"] == "Acme Example"
    assert detail["country"] == "DE"
    assert "alert(1)" not in (detail["summary"] or "")
    assert detail["evidence"][0]["source_type"] == "job_board_api"
    assert detail["channels"][0]["type"] == "application_url"

    again = onboarded.post("/api/sources/job-board", json=body).json()["run"]
    assert again["imported_count"] == 0 and again["duplicate_count"] == 2
    assert onboarded.post(f"/api/research/runs/{run['id']}/claude").status_code == 409


def test_lever_falls_back_to_the_eu_host(onboarded: TestClient, fake_web: FakeWeb) -> None:
    fake_web.add(
        "https://api.eu.lever.co/v0/postings/acme-example",
        json_body=[
            {
                "id": "abc",
                "text": "Backend Engineer",
                "hostedUrl": "https://jobs.eu.lever.co/acme-example/abc",
                "categories": {"location": "Amsterdam"},
                "country": "NL",
                "workplaceType": "hybrid",
                "descriptionPlain": "Work on our Python services.",
                "lists": [
                    {"text": "Requirements", "content": "<li>Python</li><li>EU work permit</li>"}
                ],
            }
        ],
    )
    enable(onboarded, "lever")
    body = {"source": "lever", "board": "acme-example", "organization": "Acme Example B.V."}
    run = onboarded.post("/api/sources/job-board", json=body).json()["run"]
    assert run["imported_count"] == 1
    prospect = onboarded.get("/api/prospects?kind=job").json()["items"][0]
    detail = onboarded.get(f"/api/prospects/{prospect['id']}").json()
    assert detail["remote_policy"] == "hybrid"
    assert "EU work permit" in detail["requirements_text"]
    assert detail["organization"]["name"] == "Acme Example B.V."


def test_bad_board_names_are_rejected(onboarded: TestClient) -> None:
    enable(onboarded, "greenhouse")
    body = {"source": "greenhouse", "board": "../../admin"}
    assert onboarded.post("/api/sources/job-board", json=body).status_code == 422


def _csv(rows: list[dict[str, str]]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(rows[0]), delimiter=";", quoting=csv.QUOTE_ALL)
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def write_cordis_file(paths: AppPaths) -> None:
    later = (datetime.now(UTC) + timedelta(days=400)).date().isoformat()
    earlier = (datetime.now(UTC) - timedelta(days=30)).date().isoformat()
    projects = [
        {"id": "900001", "acronym": "TRUSTML", "title": "Trustworthy machine learning for health",
         "objective": "Machine learning methods for hospital records.", "keywords": "AI",
         "startDate": "2025-01-01", "endDate": later, "status": "SIGNED"},
        {"id": "900002", "acronym": "OLDML", "title": "Machine learning that already ended",
         "objective": "Finished.", "keywords": "", "startDate": "2020-01-01",
         "endDate": earlier, "status": "CLOSED"},
        {"id": "900003", "acronym": "GRID", "title": "Smart grids",
         "objective": "Energy networks.", "keywords": "", "startDate": "2025-02-01",
         "endDate": later, "status": "SIGNED"},
    ]  # fmt: skip
    organizations = [
        {"projectID": "900001", "name": "EXAMPLE UNIVERSITY", "activityType": "HES",
         "country": "DE", "organizationURL": "https://uni.example.org", "role": "coordinator",
         "city": "Example City"},
        {"projectID": "900001", "name": "PARTNER EXAMPLE BV", "activityType": "PRC",
         "country": "NL", "organizationURL": "", "role": "participant", "city": "Utrecht"},
        {"projectID": "900002", "name": "OLD EXAMPLE INSTITUTE", "activityType": "REC",
         "country": "DE", "organizationURL": "", "role": "coordinator", "city": ""},
        {"projectID": "900003", "name": "GRID EXAMPLE", "activityType": "PRC",
         "country": "DE", "organizationURL": "", "role": "coordinator", "city": ""},
    ]  # fmt: skip
    target = paths.imports_dir / "cordis-HORIZONprojects-csv.zip"
    with zipfile.ZipFile(target, "w") as archive:
        archive.writestr("project.csv", _csv(projects))
        archive.writestr("organization.csv", _csv(organizations))


def test_cordis_reads_a_local_file_only(
    onboarded: TestClient, app_paths: AppPaths, fake_web: FakeWeb
) -> None:
    enable(onboarded, "cordis")
    status = onboarded.get("/api/sources/cordis").json()
    assert status["files"] == [] and status["imports_folder"] == str(app_paths.imports_dir)
    assert onboarded.post("/api/sources/cordis/index").status_code == 422

    write_cordis_file(app_paths)
    indexed = onboarded.post("/api/sources/cordis/index").json()
    assert indexed["projects"] == 3 and indexed["organizations"] == 4

    body = {"keywords": ["machine learning"], "kind": "research"}
    run = onboarded.post("/api/sources/cordis/search", json=body).json()["run"]
    assert run["imported_count"] == 1  # the ended project is skipped
    prospect = onboarded.get("/api/prospects?kind=research").json()["items"][0]
    detail = onboarded.get(f"/api/prospects/{prospect['id']}").json()
    assert detail["url"] == "https://cordis.europa.eu/project/id/900001"
    assert detail["organization"]["name"] == "EXAMPLE UNIVERSITY"
    assert detail["organization"]["org_type"] == "university"
    assert detail["evidence"][0]["source_type"] == "public_dataset"
    assert fake_web.requests == []  # nothing was downloaded
