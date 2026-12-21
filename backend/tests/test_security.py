"""The local API must reject requests that do not come from the ProspectAI UI."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from prospectai.config import Settings
from prospectai.security import display_filename, ensure_within


def test_health_needs_no_custom_header(client: TestClient) -> None:
    response = client.get("/api/health", headers={"X-ProspectAI-Request": ""})
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_api_requires_custom_header(client: TestClient) -> None:
    response = client.get("/api/profile", headers={"X-ProspectAI-Request": ""})
    assert response.status_code == 403


@pytest.mark.parametrize("host", ["evil.example", "127.0.0.1.evil.example", "192.168.0.5:8765"])
def test_rejects_foreign_host_header_dns_rebinding(client: TestClient, host: str) -> None:
    response = client.get("/api/health", headers={"Host": host})
    assert response.status_code == 400


@pytest.mark.parametrize("host", ["127.0.0.1:8765", "localhost:5173", "[::1]:8765"])
def test_accepts_loopback_host_headers(client: TestClient, host: str) -> None:
    assert client.get("/api/health", headers={"Host": host}).status_code == 200


def test_rejects_foreign_origin(client: TestClient) -> None:
    response = client.put(
        "/api/profile", json={"display_name": "x"}, headers={"Origin": "https://evil.example"}
    )
    assert response.status_code == 403


def test_rejects_null_origin(client: TestClient) -> None:
    assert client.get("/api/profile", headers={"Origin": "null"}).status_code == 403


def test_rejects_cross_site_fetch_metadata(client: TestClient) -> None:
    response = client.get("/api/profile", headers={"Sec-Fetch-Site": "cross-site"})
    assert response.status_code == 403


def test_dev_frontend_origin_is_trusted_only_in_dev_mode(client: TestClient) -> None:
    headers = {"Origin": "http://localhost:5173", "Sec-Fetch-Site": "same-site"}
    response = client.put("/api/profile", json={"display_name": "Alex Example"}, headers=headers)
    assert response.status_code == 403


def test_allows_dev_frontend_origin_in_dev_mode() -> None:
    settings = Settings.from_env({"PROSPECTAI_DEV": "1"})
    assert "http://localhost:5173" in settings.allowed_origins
    assert "http://localhost:5173" not in Settings.from_env({}).allowed_origins


def test_cors_preflight_for_foreign_origin_gets_no_allow_header(client: TestClient) -> None:
    response = client.options(
        "/api/profile",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "x-prospectai-request",
        },
    )
    assert "access-control-allow-origin" not in response.headers


def test_rejects_oversized_bodies_early(client: TestClient) -> None:
    response = client.post(
        "/api/profile/cv",
        content=b"x",
        headers={"Content-Length": str(50 * 1024 * 1024), "Content-Type": "application/pdf"},
    )
    assert response.status_code == 413


def test_api_docs_are_disabled(client: TestClient) -> None:
    assert client.get("/docs").status_code == 404


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../../etc/passwd", "passwd"),
        ("..\\..\\Windows\\system.ini", "system.ini"),
        ("C:\\Users\\example\\cv.pdf", "cv.pdf"),
        ("my cv (final).pdf", "my cv _final_.pdf"),
        ("", "upload"),
        ("....", "upload"),
    ],
)
def test_display_filename_strips_paths(raw: str, expected: str) -> None:
    assert display_filename(raw) == expected


def test_ensure_within_blocks_traversal(tmp_path) -> None:
    base = tmp_path / "base"
    base.mkdir()
    assert ensure_within(base, base / "ok.txt").parent == base.resolve()
    with pytest.raises(ValueError):
        ensure_within(base, base / ".." / "escape.txt")


def test_ui_page_is_revalidated_and_locked_down(settings: Settings, tmp_path, secret_store) -> None:
    from dataclasses import replace

    from prospectai.main import create_app

    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>ProspectAI</title>", "utf-8")
    app = create_app(replace(settings, frontend_dist=dist), secret_store=secret_store)
    with TestClient(app, base_url="http://127.0.0.1:8765") as ui:
        page = ui.get("/drafts/1")
        assert page.status_code == 200
        assert page.headers["cache-control"] == "no-cache"  # a new build is never hidden
        assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
        assert ui.get("/api/x", headers={"X-ProspectAI-Request": "1"}).status_code == 404
