"""Protection of the local API against unauthorized browser requests, plus path helpers."""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Iterable
from pathlib import Path, PurePath

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

CLIENT_HEADER = "x-prospectai-request"
EXEMPT_PATHS = frozenset({"/api/health"})


def _hostname(host_header: str) -> str:
    host_header = host_header.strip().lower()
    if host_header.startswith("["):
        return host_header[1 : host_header.find("]")] if "]" in host_header else host_header
    return host_header.rsplit(":", 1)[0] if ":" in host_header else host_header


class RequestGuardMiddleware:
    """Rejects requests that did not come from the ProspectAI UI on this machine.

    * Host must be a loopback name (defeats DNS rebinding).
    * Origin, when present, must be allowlisted (defeats cross-site requests).
    * Sec-Fetch-Site "cross-site" is rejected.
    * /api calls must carry X-ProspectAI-Request: 1. A custom header forces a CORS
      preflight, which fails for origins that are not allowlisted.
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        allowed_hosts: Iterable[str],
        allowed_origins: Iterable[str],
        max_body_bytes: int,
    ) -> None:
        self.app = app
        self.allowed_hosts = frozenset(h.strip("[]").lower() for h in allowed_hosts)
        self.allowed_origins = frozenset(allowed_origins)
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        reason = self._rejection_reason(scope, headers)
        if reason is None:
            await self.app(scope, receive, send)
            return
        status, message = reason
        body = json.dumps({"detail": message}).encode()
        await send(
            {
                "type": "http.response.start",
                "status": status,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})

    def _rejection_reason(self, scope: Scope, headers: Headers) -> tuple[int, str] | None:
        if _hostname(headers.get("host", "")) not in self.allowed_hosts:
            return 400, "Invalid Host header."
        origin = headers.get("origin")
        if origin is not None and origin not in self.allowed_origins:
            return 403, "Origin not allowed."
        if headers.get("sec-fetch-site") == "cross-site":
            return 403, "Cross-site requests are not allowed."
        path: str = scope["path"]
        if (
            path.startswith("/api/")
            and scope["method"] != "OPTIONS"
            and path not in EXEMPT_PATHS
            and headers.get(CLIENT_HEADER) != "1"
        ):
            return 403, "Missing X-ProspectAI-Request header."
        # Reject oversized bodies before the multipart parser spools them to disk.
        length = headers.get("content-length")
        if length is not None and (not length.isdigit() or int(length) > self.max_body_bytes):
            return 413, "Request body too large."
        if headers.get("transfer-encoding", "").lower() == "chunked":
            return 411, "Chunked request bodies are not accepted; send Content-Length."
        return None


_UNSAFE_FILENAME_CHARS = re.compile(r"[^A-Za-z0-9._ -]+")


def display_filename(name: str | None, max_length: int = 120) -> str:
    """A safe, human-readable version of a client filename. Never used as a path."""
    base = PurePath((name or "").replace("\\", "/")).name
    base = unicodedata.normalize("NFKD", base).encode("ascii", "ignore").decode()
    base = _UNSAFE_FILENAME_CHARS.sub("_", base).strip(" .")
    return (base or "upload")[:max_length]


def ensure_within(base: Path, candidate: Path) -> Path:
    """Resolve candidate and make sure it stays inside base (prevents path traversal)."""
    resolved = candidate.resolve()
    try:
        resolved.relative_to(base.resolve())
    except ValueError as exc:
        raise ValueError("Path escapes its base directory.") from exc
    return resolved
