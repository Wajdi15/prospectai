"""Shared fixtures. All data is fictional and lives in pytest's temporary directory."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.config import Settings
from prospectai.main import create_app
from prospectai.paths import AppPaths
from prospectai.services.claude_cli import ClaudeCliStatus
from prospectai.services.secrets import MemorySecretStore

API_HEADERS = {"X-ProspectAI-Request": "1"}
BASE_URL = "http://127.0.0.1:8765"

# A fictional person. "Springfield" and "Freedonia" must never show up as an inferred
# location or work authorization.
FICTIONAL_CV_TEXT = """Alex Example - Senior Software Engineer
Springfield, Freedonia | alex@example.com | +44 20 7946 0123
Experienced with Python, FastAPI, React and TypeScript.
Built data pipelines with PostgreSQL, Docker and Kubernetes on AWS.
MSc in Computer Science, Example University, 2019
AWS Certified Solutions Architect - Associate
Languages: English (native), Spanish (B2)
"""


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "private-data",
        exchange_dir=tmp_path / "exchange",
        max_upload_bytes=1024 * 1024,
        max_pdf_pages=3,
        frontend_dist=tmp_path / "no-frontend",
    )


@pytest.fixture
def app_paths(settings: Settings) -> AppPaths:
    assert settings.data_dir and settings.exchange_dir
    return AppPaths(settings.data_dir.resolve(), settings.exchange_dir.resolve())


@pytest.fixture
def secret_store() -> MemorySecretStore:
    return MemorySecretStore()


@pytest.fixture
def client(
    settings: Settings, app_paths: AppPaths, secret_store: MemorySecretStore
) -> Iterator[TestClient]:
    app = create_app(
        settings,
        paths=app_paths,
        secret_store=secret_store,
        claude_detector=lambda: ClaudeCliStatus(installed=False, note="fake detector"),
    )
    with TestClient(app, base_url=BASE_URL, headers=API_HEADERS) as test_client:
        yield test_client


def make_pdf(text: str, pages: int = 1) -> bytes:
    document = pymupdf.open()
    for _ in range(pages):
        page = document.new_page()
        page.insert_text((72, 72), text, fontsize=10)
    data = document.tobytes()
    document.close()
    return data


@pytest.fixture
def fictional_pdf() -> bytes:
    return make_pdf(FICTIONAL_CV_TEXT)


@pytest.fixture
def session(client: TestClient) -> Iterator[Session]:
    with client.app.state.session_factory() as db_session:  # type: ignore[attr-defined]
        yield db_session


@pytest.fixture
def onboarded(client: TestClient) -> TestClient:
    from tests.research_data import onboard

    onboard(client)
    return client
