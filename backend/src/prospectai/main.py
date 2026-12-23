"""FastAPI application factory."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from prospectai import __version__
from prospectai.api import (
    campaigns,
    drafts,
    evidence,
    exports,
    facts,
    meta,
    outreach,
    profile,
    prospects,
    research,
    resumes,
    sources,
    tracking,
)
from prospectai.api import settings as settings_api
from prospectai.config import LOOPBACK_HOSTNAMES, Settings
from prospectai.db.migrate import upgrade_to_head
from prospectai.db.session import create_db_engine, make_session_factory
from prospectai.logging_setup import configure_logging, shutdown_logging
from prospectai.paths import AppPaths, resolve_paths, source_repo_root
from prospectai.security import CLIENT_HEADER, RequestGuardMiddleware
from prospectai.services.claude_cli import ClaudeCliStatus, detect_claude_cli
from prospectai.services.claude_runner import ClaudeRunner
from prospectai.services.exchange_files import install_exchange_files
from prospectai.services.http_client import SafeHttpClient
from prospectai.services.preferences import load_preferences
from prospectai.services.result_watcher import ResultWatcher
from prospectai.services.robots import RobotsCache
from prospectai.services.secrets import KeyringSecretStore, SecretStore

logger = logging.getLogger("prospectai")
MULTIPART_OVERHEAD_BYTES = 64 * 1024
# Sent with the built UI. The page may only talk to this server and load its own assets.
UI_SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; connect-src 'self'; img-src 'self' data:; "
        "style-src 'self' 'unsafe-inline'; script-src 'self'; object-src 'none'; "
        "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


def _frontend_dist(settings: Settings) -> Path | None:
    candidate = settings.frontend_dist
    if candidate is None:
        repo = source_repo_root()
        candidate = repo / "frontend" / "dist" if repo else None
    return candidate if candidate and (candidate / "index.html").is_file() else None


def _mount_frontend(app: FastAPI, dist: Path) -> None:
    index = dist / "index.html"
    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str) -> FileResponse:
        # Client-side routes all serve index.html. Unknown API paths stay 404.
        if full_path.startswith("api/"):
            raise HTTPException(404, "Not found")
        # Revalidated on every load, so an updated build is never hidden by a cached page.
        # The hashed files under /assets can stay cached.
        return FileResponse(index, headers={**UI_SECURITY_HEADERS, "Cache-Control": "no-cache"})


def create_app(
    settings: Settings | None = None,
    *,
    paths: AppPaths | None = None,
    secret_store: SecretStore | None = None,
    claude_detector: Callable[[], ClaudeCliStatus] = detect_claude_cli,
    http_client: SafeHttpClient | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    paths = paths or resolve_paths(settings)
    paths.ensure()
    install_exchange_files(paths)
    configure_logging(paths)

    engine = create_db_engine(paths.database_file)
    upgrade_to_head(engine)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        logger.info("ProspectAI %s started", __version__)
        _app.state.claude_runner.fail_interrupted_runs()
        if load_preferences(paths).watch_results:
            _app.state.result_watcher.start()
        yield
        _app.state.result_watcher.stop()
        _app.state.http_client.close()
        engine.dispose()
        shutdown_logging()

    app = FastAPI(
        title="ProspectAI",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,  # Swagger UI loads assets from a CDN; keep the app fully offline.
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.settings = settings
    app.state.paths = paths
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)
    app.state.secret_store = secret_store or KeyringSecretStore()
    app.state.claude_detector = claude_detector
    app.state.claude_status_cache = {}
    app.state.claude_runner = ClaudeRunner(app.state.session_factory, paths, claude_detector)
    # Every request ProspectAI makes itself goes through this client (SSRF checks, limits).
    app.state.http_client = http_client or SafeHttpClient()
    app.state.robots_cache = RobotsCache(app.state.http_client)
    app.state.result_watcher = ResultWatcher(
        app.state.session_factory,
        paths,
        lambda: load_preferences(paths).watch_interval_seconds,
    )

    # Added first = innermost. CORS is outermost so even rejections carry CORS headers
    # for allowed origins, which keeps errors readable in the UI.
    app.add_middleware(
        RequestGuardMiddleware,
        allowed_hosts=LOOPBACK_HOSTNAMES,
        allowed_origins=settings.allowed_origins,
        max_body_bytes=settings.max_upload_bytes + MULTIPART_OVERHEAD_BYTES,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.allowed_origins),
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["content-type", CLIENT_HEADER],
        allow_credentials=False,
    )

    app.include_router(meta.router)
    app.include_router(profile.router)
    app.include_router(settings_api.router)
    app.include_router(research.router)
    app.include_router(prospects.router)
    app.include_router(campaigns.router)
    app.include_router(evidence.router)
    app.include_router(exports.router)
    app.include_router(outreach.router)
    app.include_router(drafts.router)
    app.include_router(facts.router)
    app.include_router(resumes.router)
    app.include_router(resumes.resumes_router)
    app.include_router(tracking.router)
    app.include_router(sources.router)

    dist = _frontend_dist(settings)
    if dist is not None:
        _mount_frontend(app, dist)
    return app
