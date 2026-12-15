from __future__ import annotations

import json

from fastapi.testclient import TestClient

from prospectai.paths import AppPaths
from prospectai.services.secrets import MemorySecretStore

FAKE_KEY = "fictional-test-key-0000"


def test_providers_are_disabled_by_default(client: TestClient) -> None:
    providers = client.get("/api/settings/providers").json()
    assert {p["id"] for p in providers} == {"hunter", "prospeo", "verifalia", "companies_house"}
    assert all(p["enabled"] is False and p["configured"] is False for p in providers)
    assert all(p["implemented"] is False for p in providers)


def test_key_goes_to_secret_store_and_is_never_returned(
    client: TestClient, secret_store: MemorySecretStore, app_paths: AppPaths
) -> None:
    response = client.put("/api/settings/providers/hunter/key", json={"api_key": FAKE_KEY})
    assert response.status_code == 204
    assert secret_store.get("provider/hunter/api_key") == FAKE_KEY

    listing = client.get("/api/settings/providers")
    assert FAKE_KEY not in listing.text
    hunter = next(p for p in listing.json() if p["id"] == "hunter")
    assert hunter["configured"] is True
    assert hunter["enabled"] is False

    # Not in the database, the logs or any other file under the data root.
    for path in app_paths.data_root.rglob("*"):
        if path.is_file():
            assert FAKE_KEY.encode() not in path.read_bytes(), path

    assert client.delete("/api/settings/providers/hunter/key").status_code == 204
    assert secret_store.get("provider/hunter/api_key") is None


def test_unknown_provider_is_rejected(client: TestClient) -> None:
    response = client.put("/api/settings/providers/openai/key", json={"api_key": FAKE_KEY})
    assert response.status_code == 404
    response = client.put("/api/settings/providers/..%2f..%2fx/key", json={"api_key": FAKE_KEY})
    assert response.status_code in (404, 405, 422)


def test_claude_status_uses_injected_detector(client: TestClient) -> None:
    status = client.get("/api/settings/claude-cli").json()
    assert status["installed"] is False
    assert json.dumps(status)  # serializable, contains no account details


def test_data_locations_and_backup(client: TestClient, app_paths: AppPaths) -> None:
    locations = client.get("/api/settings/data-locations").json()
    assert locations["data_root"] == str(app_paths.data_root)
    assert "Anthropic" in locations["remote_processing_note"]

    backup = client.post("/api/settings/backup")
    assert backup.status_code == 201
    assert backup.json()["size_bytes"] > 0
    assert len(list(app_paths.backups_dir.glob("prospectai-*.sqlite3"))) == 1
