"""Outbound HTTP for public sources and optional providers.

Every request ProspectAI makes itself goes through `SafeHttpClient`:

* only http(s) URLs with a public host name, default ports and no credentials in the URL;
* every connection is checked when it is opened: the host name is resolved, the
  connection is refused if any address is not public (loopback, private, link-local,
  shared, multicast, reserved...), and the socket connects to the checked address, so a
  DNS answer cannot change between the check and the connection;
* redirects are followed by hand (at most 5) and every target is checked again;
* no proxies from the environment and no cookies are kept;
* every response body has a size limit, and every exchange (connecting, sending, reading
  the headers and the body) has an overall deadline on top of the per-read timeout;
* bodies are decoded only with character sets that decode in linear time;
* requests to the same host are spaced by a minimum interval.
"""

from __future__ import annotations

import codecs
import contextlib
import contextvars
import functools
import ipaddress
import json
import logging
import re
import socket
import ssl
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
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
# Seconds one exchange may take in total, however slowly the server drips its answer.
TOTAL_TIMEOUT = 30.0

logger = logging.getLogger(__name__)
REDIRECT_CODES = {301, 302, 303, 307, 308}
ALLOWED_PORTS = {"http": 80, "https": 443}
# Building or parsing a URL raises these for malformed or non-IDNA host names.
URL_ERRORS = (httpx.InvalidURL, UnicodeError, ValueError)

Resolver = Callable[[str, int], list[str]]

# IPv6 ranges that embed or translate an IPv4 address. Older Python versions count some of
# them as global, so they are handled here.
NAT64_PREFIX = ipaddress.IPv6Network("64:ff9b::/96")  # RFC 6052: the last 32 bits are IPv4
BLOCKED_IPV6_NETWORKS = (
    ipaddress.IPv6Network("64:ff9b:1::/48"),  # RFC 8215: local-use IPv4/IPv6 translation
    ipaddress.IPv6Network("::/96"),  # deprecated IPv4-compatible addresses
    ipaddress.IPv6Network("::ffff:0:0:0/96"),  # RFC 2765 (SIIT): IPv4-translated addresses
)

# Character sets a response may be decoded with. Others (for example "punycode", whose
# decoder is quadratic, or "idna", which rejects errors="replace") fall back to UTF-8.
_SAFE_CHARSET_LABELS = (
    "utf-8", "utf-16", "utf-16-le", "utf-16-be", "ascii", "latin-1",
    *(f"iso-8859-{n}" for n in range(1, 17)),
    *(f"windows-{n}" for n in range(1250, 1259)),
    "shift_jis", "euc-jp", "euc-kr", "gb2312", "gbk", "gb18030", "big5", "koi8-r", "koi8-u",
)  # fmt: skip
MAX_CHARSET_LABEL = 40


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
        if any(ip in network for network in BLOCKED_IPV6_NETWORKS):
            return False
        if ip in NAT64_PREFIX:
            ip = ipaddress.IPv4Address(int(ip) & 0xFFFF_FFFF)
        else:
            mapped = ip.ipv4_mapped or ip.sixtofour
            if mapped is not None:
                ip = mapped
    return ip.is_global and not ip.is_multicast


def system_resolver(host: str, port: int) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as exc:
        # UnicodeError: the name cannot be IDNA-encoded (for example a label that is too long).
        raise HttpError(f"Could not resolve {host}.") from exc
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


def check_url(url: str, *, allow_http: bool = True) -> str:
    """Raise BlockedUrlError unless the URL may be fetched."""
    try:
        parts = urlsplit(url)
        port = parts.port
        parsed = httpx.URL(url)
        # Also check the host as httpx sends it (IDNA-encoded, so full-width dots become
        # dots) and decoded again, which fails for malformed names like "xn--.example.org".
        hosts = (parts.hostname, parsed.raw_host.decode("ascii"), parsed.host)
    except URL_ERRORS as exc:
        raise BlockedUrlError("Not a valid URL.") from exc
    schemes = ("http", "https") if allow_http else ("https",)
    if parts.scheme not in schemes:
        raise BlockedUrlError(f"Only {' and '.join(schemes)} URLs are fetched.")
    if parts.username or parts.password:
        raise BlockedUrlError("URLs with credentials are not fetched.")
    if not all(host and is_public_hostname(host) for host in hosts):
        raise BlockedUrlError("Only public host names are fetched.")
    if port is not None and port != ALLOWED_PORTS[parts.scheme]:
        raise BlockedUrlError("Only default ports are fetched.")
    return url


_DEADLINE: contextvars.ContextVar[float | None] = contextvars.ContextVar(
    "prospectai_http_deadline", default=None
)


@contextlib.contextmanager
def request_deadline(seconds: float) -> Iterator[float]:
    """Every socket operation in this block must finish within `seconds` in total."""
    deadline = time.monotonic() + seconds
    token = _DEADLINE.set(deadline)
    try:
        yield deadline
    finally:
        _DEADLINE.reset(token)


def _time_left(timeout: float | None, error: type[Exception]) -> float | None:
    """The per-operation timeout, shortened to the time left before the deadline."""
    deadline = _DEADLINE.get()
    if deadline is None:
        return timeout
    left = deadline - time.monotonic()
    if left <= 0:
        raise error("The request took too long.")
    return left if timeout is None else min(timeout, left)


class DeadlineStream(httpcore.NetworkStream):
    """Wraps a connection so that no read or write can outlast the request deadline."""

    def __init__(self, stream: httpcore.NetworkStream) -> None:
        self._stream = stream

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        return self._stream.read(max_bytes, _time_left(timeout, httpcore.ReadTimeout))

    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        self._stream.write(buffer, _time_left(timeout, httpcore.WriteTimeout))

    def close(self) -> None:
        self._stream.close()

    def start_tls(
        self,
        ssl_context: ssl.SSLContext,
        server_hostname: str | None = None,
        timeout: float | None = None,
    ) -> httpcore.NetworkStream:
        left = _time_left(timeout, httpcore.ConnectTimeout)
        return DeadlineStream(self._stream.start_tls(ssl_context, server_hostname, left))

    def get_extra_info(self, info: str) -> Any:
        return self._stream.get_extra_info(info)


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
        timeout = _time_left(timeout, httpcore.ConnectTimeout)
        stream = super().connect_tcp(addresses[0], port, timeout, local_address, socket_options)
        return DeadlineStream(stream)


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


def _codec_name(label: str) -> str | None:
    try:
        return codecs.lookup(label).name
    except (LookupError, ValueError):
        return None


SAFE_CHARSETS = frozenset(
    name for name in (_codec_name(label) for label in _SAFE_CHARSET_LABELS) if name
)


HTML_TYPES = ("text/html", "application/xhtml+xml")
# Where browsers look for the character set that a page declares itself.
_DECLARED_WITHIN = 1024
_COMMENT = re.compile(r"<!--.*?(?:-->|$)", re.DOTALL)
_META_TAG = re.compile(r"<meta[\s/]([^>]*)>", re.IGNORECASE)
_ATTRIBUTE = re.compile(r"""([\w-]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))""")
_IN_CONTENT = re.compile(r"charset\s*=\s*[\"']?([^\s\"';]+)", re.IGNORECASE)


def _declared_charset(content: bytes) -> str:
    """The label in `<meta charset>` or `<meta http-equiv>`, or an empty text."""
    if content.startswith(codecs.BOM_UTF8):
        return "utf-8"
    head = _COMMENT.sub("", content[:_DECLARED_WITHIN].decode("latin-1"))
    for tag in _META_TAG.finditer(head):
        values = {
            name.lower(): next(filter(None, value), "")
            for name, *value in _ATTRIBUTE.findall(tag[1])
        }
        label = values.get("charset", "")
        if values.get("http-equiv", "").lower() == "content-type":
            found = _IN_CONTENT.search(values.get("content", ""))
            label = label or (found[1] if found else "")
        if label:
            # Then the tag itself could not be read like this. Browsers take UTF-8 as well.
            is_wrong = (_codec_name(label[:MAX_CHARSET_LABEL]) or "").startswith(
                ("utf-16", "utf-32")
            )
            return "utf-8" if is_wrong else label
    return ""


def safe_charset(label: str) -> str:
    """The codec to decode a response with: the declared one if it is on the allowlist of
    character sets that decode in linear time, otherwise UTF-8."""
    name = _codec_name(label.strip()[:MAX_CHARSET_LABEL]) if label else None
    return name if name in SAFE_CHARSETS else "utf-8"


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
        charset = ""
        for part in self.headers.get("content-type", "").split(";")[1:]:
            key, _, value = part.strip().partition("=")
            if key.lower() == "charset" and value:
                charset = value.strip("\"'")
        if not charset and self.content_type in HTML_TYPES:
            charset = _declared_charset(self.content)
        try:
            return self.content.decode(safe_charset(charset), errors="replace")
        except (LookupError, UnicodeError):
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
        total_timeout: float = TOTAL_TIMEOUT,
        user_agent: str = USER_AGENT,
    ) -> None:
        self.rate_limiter = rate_limiter or RateLimiter()
        self.total_timeout = total_timeout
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
            try:
                target = str(httpx.URL(result.url).join(location))
                same_host = urlsplit(target).hostname == urlsplit(current).hostname
            except URL_ERRORS as exc:
                raise BlockedUrlError("The redirect target is not a valid URL.") from exc
            # Never send credentials to another host after a redirect.
            if not same_host:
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
            request = self._client.build_request(
                method,
                url,
                params=dict(params) if params else None,
                json=dict(json_body) if json_body is not None else None,
                headers=dict(headers) if headers else None,
            )
        except URL_ERRORS as exc:
            # The URL itself was checked by check_url; this is a parameter or a header.
            raise HttpError(f"The request to {host} could not be prepared.") from exc
        try:
            with request_deadline(self.total_timeout) as deadline:
                try:
                    response = self._client.send(request, auth=auth, stream=True)
                except URL_ERRORS as exc:
                    # httpx parses the Location header of a redirect even when it does not
                    # follow it, and raises these for a malformed or non-IDNA host name.
                    raise BlockedUrlError(
                        f"{host} answered with an address that is not valid."
                    ) from exc
                try:
                    return self._read(response, host, max_bytes, deadline)
                finally:
                    response.close()
        except httpx.TimeoutException as exc:
            raise HttpError(f"{host} did not answer in time.") from exc
        except httpx.ConnectError:
            raise
        except httpx.HTTPError as exc:
            raise HttpError(f"Could not reach {host}.") from exc
        finally:
            self._client.cookies.clear()

    def _read(
        self, response: httpx.Response, host: str, max_bytes: int, deadline: float
    ) -> FetchResult:
        declared = response.headers.get("content-length", "")
        if declared.isascii() and declared.isdigit() and int(declared) > max_bytes:
            raise ResponseTooLargeError(f"The response from {host} is too large.")
        chunks: list[bytes] = []
        size = 0
        for chunk in response.iter_bytes():
            size += len(chunk)
            if size > max_bytes:
                raise ResponseTooLargeError(f"The response from {host} is too large.")
            if time.monotonic() > deadline:
                raise HttpError(f"{host} did not answer in time.")
            chunks.append(chunk)
        return FetchResult(
            url=str(response.url),
            status_code=response.status_code,
            headers=response.headers,
            content=b"".join(chunks),
            retrieved_at=utcnow(),
        )
