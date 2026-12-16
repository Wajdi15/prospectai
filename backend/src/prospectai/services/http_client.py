"""Outbound HTTP for public sources and optional providers.

Every request ProspectAI makes itself goes through `SafeHttpClient`:

* only http(s) URLs with a public host name, default ports and no credentials in the URL;
* every connection is checked when it is opened: the host name is resolved, the
  connection is refused if any address is not public (loopback, private, link-local,
  shared, multicast, reserved...), and the socket connects to the checked address, so a
  DNS answer cannot change between the check and the connection;
* redirects are followed by hand (at most 5) and every target is checked again;
* no proxies from the environment and no cookies are kept;
* every response body has a size limit;
* requests to the same host are spaced by a minimum interval.
"""

from __future__ import annotations

import functools
import ipaddress
import json
import logging
import socket
import ssl
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

import httpcore
import httpx

from prospectai import __version__
from prospectai.db.base import utcnow
from prospectai.services.normalize import is_public_hostname

USER_AGENT = f"ProspectAI/{__version__} (local open-source research tool)"
ROBOTS_TOKEN = "ProspectAI"  # noqa: S105 - robots.txt product token, not a secret
DEFAULT_MAX_BYTES = 2_000_000
MAX_REDIRECTS = 5
CONNECT_ATTEMPTS = 2

logger = logging.getLogger(__name__)
REDIRECT_CODES = {301, 302, 303, 307, 308}
ALLOWED_PORTS = {"http": 80, "https": 443}

Resolver = Callable[[str, int], list[str]]


class HttpError(RuntimeError):
    """A request could not be made or completed. Messages never contain secrets."""


class BlockedUrlError(HttpError):
    """The URL or the address it resolves to is not allowed."""


class ResponseTooLargeError(HttpError):
    pass


def is_public_address(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        mapped = ip.ipv4_mapped or ip.sixtofour
        if mapped is not None:
            ip = mapped
    return ip.is_global and not ip.is_multicast


def system_resolver(host: str, port: int) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise HttpError(f"Could not resolve {host}.") from exc
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


def check_url(url: str, *, allow_http: bool = True) -> str:
    """Raise BlockedUrlError unless the URL may be fetched."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise BlockedUrlError("Not a valid URL.") from exc
    schemes = ("http", "https") if allow_http else ("https",)
    if parts.scheme not in schemes:
        raise BlockedUrlError(f"Only {' and '.join(schemes)} URLs are fetched.")
    if parts.username or parts.password:
        raise BlockedUrlError("URLs with credentials are not fetched.")
    if not parts.hostname or not is_public_hostname(parts.hostname):
        raise BlockedUrlError("Only public host names are fetched.")
    if port is not None and port != ALLOWED_PORTS[parts.scheme]:
        raise BlockedUrlError("Only default ports are fetched.")
    return url


class GuardedBackend(httpcore.SyncBackend):
    """Resolves the host itself and connects only to public addresses."""

    def __init__(self, resolver: Resolver = system_resolver) -> None:
        self.resolver = resolver

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.NetworkStream:
        addresses = self.resolver(host, port)
        if not addresses or not all(is_public_address(a) for a in addresses):
            raise BlockedUrlError(f"{host} does not resolve to a public address.")
        return super().connect_tcp(addresses[0], port, timeout, local_address, socket_options)


@functools.cache
def _ssl_context() -> ssl.SSLContext:
    # Building a context loads the CA bundle, which is slow; one shared context is enough.
    return httpx.create_ssl_context(trust_env=False)


class GuardedTransport(httpx.HTTPTransport):
    def __init__(self, resolver: Resolver = system_resolver) -> None:
        super().__init__(verify=_ssl_context(), trust_env=False, retries=0)
        self._pool = httpcore.ConnectionPool(
            ssl_context=_ssl_context(),
            max_connections=10,
            max_keepalive_connections=5,
            keepalive_expiry=5.0,
            network_backend=GuardedBackend(resolver),
        )


class RateLimiter:
    """Minimum interval between requests to the same key (usually a host name)."""

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._clock = clock
        self._sleep = sleep
        self._next: dict[str, float] = {}
        self._lock = threading.Lock()

    def wait(self, key: str, min_interval: float) -> None:
        with self._lock:
            now = self._clock()
            start = max(now, self._next.get(key, now))
            self._next[key] = start + max(min_interval, 0.0)
        if start > now:
            self._sleep(start - now)


@dataclass(frozen=True)
class FetchResult:
    url: str
    status_code: int
    headers: httpx.Headers
    content: bytes
    retrieved_at: datetime

    @property
    def ok(self) -> bool:
        return 200 <= self.status_code < 300

    @property
    def content_type(self) -> str:
        return self.headers.get("content-type", "").split(";", 1)[0].strip().lower()

    def text(self) -> str:
        charset = "utf-8"
        for part in self.headers.get("content-type", "").split(";")[1:]:
            key, _, value = part.strip().partition("=")
            if key.lower() == "charset" and value:
                charset = value.strip("\"'")
        try:
            return self.content.decode(charset, errors="replace")
        except LookupError:
            return self.content.decode("utf-8", errors="replace")

    def json(self) -> Any:
        try:
            return json.loads(self.content)
        except ValueError as exc:
            raise HttpError("The response was not valid JSON.") from exc


class SafeHttpClient:
    def __init__(
        self,
        *,
        transport: httpx.BaseTransport | None = None,
        resolver: Resolver = system_resolver,
        rate_limiter: RateLimiter | None = None,
        timeout: float = 15.0,
        user_agent: str = USER_AGENT,
    ) -> None:
        self.rate_limiter = rate_limiter or RateLimiter()
        self._client = httpx.Client(
            transport=transport or GuardedTransport(resolver),
            timeout=httpx.Timeout(timeout, connect=5.0),
            follow_redirects=False,
            trust_env=False,
            headers={"User-Agent": user_agent},
        )

    def close(self) -> None:
        self._client.close()

    def get(
        self,
        url: str,
        *,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        auth: tuple[str, str] | None = None,
        max_bytes: int = DEFAULT_MAX_BYTES,
        min_interval: float = 1.0,
        allow_http: bool = True,
        follow_redirects: bool = True,
    ) -> FetchResult:
        current = url
        current_params = params
        for _ in range(MAX_REDIRECTS + 1):
            result = self._send(
                "GET",
                current,
                params=current_params,
                headers=headers,
                auth=auth,
                max_bytes=max_bytes,
                min_interval=min_interval,
                allow_http=allow_http,
            )
            location = result.headers.get("location")
            if not follow_redirects or result.status_code not in REDIRECT_CODES or not location:
                return result
            target = str(httpx.URL(result.url).join(location))
            # Never send credentials to another host after a redirect.
            if urlsplit(target).hostname != urlsplit(current).hostname:
                auth = None
                headers = None
            current, current_params = target, None
        raise HttpError("Too many redirects.")

    def post_json(
        self,
        url: str,
        body: Mapping[str, Any],
        *,
        headers: Mapping[str, str] | None = None,
        auth: tuple[str, str] | None = None,
        max_bytes: int = DEFAULT_MAX_BYTES,
        min_interval: float = 1.0,
    ) -> FetchResult:
        return self._send(
            "POST",
            url,
            json_body=body,
            headers=headers,
            auth=auth,
            max_bytes=max_bytes,
            min_interval=min_interval,
            allow_http=False,
        )

    def _send(
        self,
        method: str,
        url: str,
        *,
        params: Mapping[str, Any] | None = None,
        json_body: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None,
        auth: tuple[str, str] | None,
        max_bytes: int,
        min_interval: float,
        allow_http: bool,
    ) -> FetchResult:
        check_url(url, allow_http=allow_http)
        host = urlsplit(url).hostname or ""
        # A connection that fails before anything is sent is retried once, for reads only.
        attempts = CONNECT_ATTEMPTS if method == "GET" else 1
        for attempt in range(1, attempts + 1):
            self.rate_limiter.wait(host, min_interval)
            try:
                return self._attempt(
                    method, url, host, params=params, json_body=json_body, headers=headers,
                    auth=auth, max_bytes=max_bytes,
                )  # fmt: skip
            except httpx.ConnectError as exc:
                if attempt == attempts:
                    raise HttpError(f"Could not reach {host}.") from exc
                logger.info("Connection to %s failed; retrying once.", host)
        raise AssertionError("unreachable")  # pragma: no cover

    def _attempt(
        self,
        method: str,
        url: str,
        host: str,
        *,
        params: Mapping[str, Any] | None,
        json_body: Mapping[str, Any] | None,
        headers: Mapping[str, str] | None,
        auth: tuple[str, str] | None,
        max_bytes: int,
    ) -> FetchResult:
        try:
            with self._client.stream(
                method,
                url,
                params=dict(params) if params else None,
                json=dict(json_body) if json_body is not None else None,
                headers=dict(headers) if headers else None,
                auth=auth,
            ) as response:
                declared = response.headers.get("content-length", "")
                if declared.isdigit() and int(declared) > max_bytes:
                    raise ResponseTooLargeError(f"The response from {host} is too large.")
                chunks: list[bytes] = []
                size = 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > max_bytes:
                        raise ResponseTooLargeError(f"The response from {host} is too large.")
                    chunks.append(chunk)
                return FetchResult(
                    url=str(response.url),
                    status_code=response.status_code,
                    headers=response.headers,
                    content=b"".join(chunks),
                    retrieved_at=utcnow(),
                )
        except httpx.TimeoutException as exc:
            raise HttpError(f"{host} did not answer in time.") from exc
        except httpx.ConnectError:
            raise
        except httpx.HTTPError as exc:
            raise HttpError(f"Could not reach {host}.") from exc
        finally:
            self._client.cookies.clear()
