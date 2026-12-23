"""Shared fixtures. All data is fictional and lives in pytest's temporary directory."""

from __future__ import annotations

import json
import zlib
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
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


def make_pdf(text: str, pages: int = 1, padding: int = 0) -> bytes:
    """A minimal valid PDF with `text` on every page (Helvetica, one PDF line per line).

    `padding` > 0 appends that many spaces to the content stream and compresses it, which
    makes a small file that expands to a large stream (a "PDF bomb" when large).
    """

    def escape(line: str) -> str:
        return line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    shown = " ".join(f"({escape(line)}) Tj T*" for line in text.splitlines() or [""])
    content = f"BT /F1 10 Tf 12 TL 72 770 Td {shown} ET".encode("latin-1")
    stream_filter = b""
    if padding:
        content = zlib.compress(content + b" " * padding, 9)
        stream_filter = b" /Filter /FlateDecode"
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(pages))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {pages} >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for i in range(pages):
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % (5 + 2 * i)
        )
        objects.append(
            b"<< /Length %d%s >>\nstream\n%s\nendstream" % (len(content), stream_filter, content)
        )
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    return bytes(out)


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


@pytest.fixture
def resume_ready(onboarded: TestClient, session: Session) -> Any:
    """A draft résumé with a selection of approved fictional facts (Alex Example)."""
    import sqlalchemy as sa

    from prospectai.db.base import utcnow
    from prospectai.db.enums import (
        CampaignKind,
        FactKind,
        FactSource,
        FactStatus,
        ProspectKind,
        ResumeLanguage,
        ResumeStatus,
        SnapshotMethod,
    )
    from prospectai.db.models import (
        Campaign,
        FactEntry,
        FactStatement,
        Opportunity,
        Organization,
        PostingSnapshot,
        Prospect,
        Resume,
        UserProfile,
    )

    profile = session.scalars(sa.select(UserProfile)).first()
    assert profile is not None
    organization = Organization(
        name="Example Labs", normalized_name="example labs", domain="example.com"
    )
    opportunity = Opportunity(
        kind=ProspectKind.JOB,
        title="Backend Engineer",
        url="https://jobs.example.com/backend-engineer",
        url_normalized="https://jobs.example.com/backend-engineer",
        source_name="test",
        fingerprint="1" * 64,
    )
    campaign = Campaign(profile_id=profile.id, name="Resume tests", kind=CampaignKind.JOB)
    session.add_all([organization, opportunity, campaign])
    session.flush()
    opportunity.organization_id = organization.id
    prospect = Prospect(
        campaign_id=campaign.id,
        kind=ProspectKind.JOB,
        opportunity_id=opportunity.id,
        organization_id=organization.id,
        dedupe_key="resume-ready",
    )
    snapshot = PostingSnapshot(
        opportunity_id=opportunity.id,
        method=SnapshotMethod.STORED,
        text="Backend Engineer at Example Labs. You build Python APIs with FastAPI. " * 3,
        sha256="2" * 64,
        fetched_at=utcnow(),
    )
    session.add_all([prospect, snapshot])
    session.flush()

    def entry(kind: FactKind, title: str, org: str, order: int, techs: list[str]) -> FactEntry:
        row = FactEntry(
            profile_id=profile.id,
            kind=kind,
            title=title,
            organization=org,
            dates_text="2020 - 2023",
            location="Remote",
            technologies=techs,
            source=FactSource.MANUAL,
            status=FactStatus.APPROVED,
            sort_order=order,
            key=f"{kind.value}|{title.lower()}|{org.lower()}",
        )
        session.add(row)
        session.flush()
        return row

    def statement(row: FactEntry, text: str, order: int, techs: list[str]) -> FactStatement:
        item = FactStatement(
            entry_id=row.id,
            text=text,
            technologies=techs,
            source=FactSource.MANUAL,
            status=FactStatus.APPROVED,
            sort_order=order,
            key=text.lower(),
        )
        session.add(item)
        session.flush()
        return item

    first = entry(FactKind.JOB, "Backend Engineer", "Example Labs", 0, ["Python", "FastAPI"])
    second = entry(FactKind.JOB, "Developer", "Sample Works", 1, ["TypeScript"])
    school = entry(FactKind.EDUCATION, "MSc Computer Science", "Example University", 2, [])
    statements = [
        statement(first, "Built a payments API with Python and FastAPI.", 0, ["Python", "FastAPI"]),
        statement(first, "Cut the nightly job time from 40 to 25 minutes.", 1, []),
        statement(second, "Wrote the React front end for an internal tool.", 0, ["TypeScript"]),
    ]
    resume = Resume(
        prospect_id=prospect.id,
        snapshot_id=snapshot.id,
        version=1,
        language=ResumeLanguage.EN,
        status=ResumeStatus.DRAFT,
        selection={
            "entry_ids": [first.id, second.id, school.id],
            "statement_ids": [item.id for item in statements],
        },
        requirements=[
            {"kind": "required", "text": "Experience with Python and FastAPI"},
            {"kind": "preferred", "text": "Knowledge of Kubernetes"},
        ],
        content_version=3,
    )
    session.add(resume)
    session.commit()
    return resume
