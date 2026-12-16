"""Runtime settings, read from environment variables.

Every setting has a safe default. The server only ever binds to a loopback address.
"""

from __future__ import annotations

import ipaddress
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
# The Vite dev server. Trusted only in development mode (PROSPECTAI_DEV=1), because any
# other project served on Vite's default port would otherwise get full API access.
DEV_FRONTEND_ORIGINS = ("http://127.0.0.1:5173", "http://localhost:5173")
LOOPBACK_HOSTNAMES = ("127.0.0.1", "localhost", "::1")


class ConfigError(RuntimeError):
    """Raised when a setting is invalid or unsafe."""


def ensure_loopback(host: str) -> str:
    """Return the host if it is a loopback address, otherwise raise ConfigError."""
    if host == "localhost":
        return host
    try:
        if ipaddress.ip_address(host.strip("[]")).is_loopback:
            return host
    except ValueError:
        pass
    raise ConfigError(
        f"Refusing to bind to {host!r}: ProspectAI only listens on loopback addresses "
        "(127.0.0.1, ::1 or localhost)."
    )


@dataclass(frozen=True)
class Settings:
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    data_dir: Path | None = None
    exchange_dir: Path | None = None
    max_upload_bytes: int = 5 * 1024 * 1024
    max_pdf_pages: int = 20
    extra_origins: tuple[str, ...] = ()
    frontend_dist: Path | None = None
    dev_mode: bool = False

    def __post_init__(self) -> None:
        ensure_loopback(self.host)
        if not 1 <= self.port <= 65535:
            raise ConfigError(f"Invalid port: {self.port}")

    @property
    def allowed_origins(self) -> tuple[str, ...]:
        own = (f"http://127.0.0.1:{self.port}", f"http://localhost:{self.port}")
        dev = DEV_FRONTEND_ORIGINS if self.dev_mode else ()
        return tuple(dict.fromkeys((*own, *dev, *self.extra_origins)))

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if env is None else env

        def path(name: str) -> Path | None:
            value = env.get(name, "").strip()
            return Path(value).expanduser() if value else None

        try:
            port = int(env.get("PROSPECTAI_PORT", DEFAULT_PORT))
            max_mb = float(env.get("PROSPECTAI_MAX_UPLOAD_MB", 5))
        except ValueError as exc:
            raise ConfigError(f"Invalid numeric setting: {exc}") from exc
        origins = tuple(
            o.strip() for o in env.get("PROSPECTAI_EXTRA_ORIGINS", "").split(",") if o.strip()
        )
        return cls(
            host=env.get("PROSPECTAI_HOST", DEFAULT_HOST),
            port=port,
            data_dir=path("PROSPECTAI_DATA_DIR"),
            exchange_dir=path("PROSPECTAI_EXCHANGE_DIR"),
            max_upload_bytes=int(max_mb * 1024 * 1024),
            extra_origins=origins,
            frontend_dist=path("PROSPECTAI_FRONTEND_DIST"),
            dev_mode=env.get("PROSPECTAI_DEV", "").strip().lower() in {"1", "true", "yes"},
        )
