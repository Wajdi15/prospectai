"""Shared fixtures. All data is fictional and lives in pytest's temporary directory."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pymupdf
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.config import Settings
from prospectai.main import create_app
from prospectai.paths import AppPaths
from prospectai.services.claude_cli import ClaudeCliStatus
from prospectai.services.http_client import RateLimiter, SafeHttpClient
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


class FakeWeb:
    """Stands in for the internet. Unknown URLs answer 404; nothing leaves the machine."""

    def __init__(self) -> None:
        self.routes: dict[str, Callable[[httpx.Request], httpx.Response]] = {}
        self.requests: list[httpx.Request] = []

    def add(
        self,
        url: str,
        *,
        json_body: Any = None,
        text: str | None = None,
        status: int = 200,
        headers: dict[str, str] | None = None,
        content_type: str | None = None,
    ) -> None:
        def respond(_request: httpx.Request) -> httpx.Response:
            if json_body is not None:
                return httpx.Response(
                    status, content=json.dumps(json_body).encode(), headers={
                        "content-type": "application/json", **(headers or {})
                    }
                )  # fmt: skip
            kind = content_type or "text/html; charset=utf-8"
            return httpx.Response(
                status, content=(text or "").encode(), headers={"content-type": kind,
                                                                **(headers or {})}
            )  # fmt: skip

        self.routes[url] = respond

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        full = str(request.url)
        bare = full.split("?", 1)[0]
        route = self.routes.get(full) or self.routes.get(bare)
        return route(request) if route else httpx.Response(404, content=b"not found")

    def urls(self) -> list[str]:
        return [str(r.url) for r in self.requests]

    def client(self) -> SafeHttpClient:
        return SafeHttpClient(
            transport=httpx.MockTransport(self.handler),
            rate_limiter=RateLimiter(sleep=lambda _seconds: None),
        )


@pytest.fixture
def fake_web() -> FakeWeb:
    return FakeWeb()


@pytest.fixture
def client(
    settings: Settings, app_paths: AppPaths, secret_store: MemorySecretStore, fake_web: FakeWeb
) -> Iterator[TestClient]:
    app = create_app(
        settings,
        paths=app_paths,
        secret_store=secret_store,
        claude_detector=lambda: ClaudeCliStatus(installed=False, note="fake detector"),
        http_client=fake_web.client(),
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
