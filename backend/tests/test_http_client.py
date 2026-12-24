"""SSRF protection, redirects, size limits, rate limiting and robots.txt."""

from __future__ import annotations

import socket
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import httpcore
import httpx
import pytest

from prospectai.services.http_client import (
    BlockedUrlError,
    DeadlineStream,
    FetchResult,
    GuardedBackend,
    HttpError,
    RateLimiter,
    ResponseTooLargeError,
    SafeHttpClient,
    check_url,
    is_public_address,
    request_deadline,
    system_resolver,
)
from prospectai.services.robots import RobotsCache, parse_robots
from tests.conftest import FakeWeb


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1", "10.1.2.3", "172.16.0.5", "192.168.1.1", "169.254.169.254", "100.64.0.1",
        "0.0.0.0", "224.0.0.1", "::1", "fe80::1", "fc00::1", "::ffff:127.0.0.1",
        "::ffff:10.0.0.1", "2002:7f00:1::", "not-an-ip",
    ],
)  # fmt: skip
def test_private_and_special_addresses_are_not_public(address: str) -> None:
    assert not is_public_address(address)


@pytest.mark.parametrize("address", ["93.184.215.14", "2606:2800:21f:cb07:6820:80da:af6b:8b2c"])
def test_public_addresses(address: str) -> None:
    assert is_public_address(address)


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com/",
        "https://user:pass@example.com/",
        "https://localhost/",
        "https://127.0.0.1/",
        "https://[::1]/",
        "https://intranet/",
        "https://printer.local/",
        "https://example.com:8443/",
        "file:///etc/passwd",
    ],
)
def test_blocked_urls(url: str) -> None:
    with pytest.raises(BlockedUrlError):
        check_url(url)


def test_https_only_when_asked() -> None:
    assert check_url("http://example.com/") == "http://example.com/"
    with pytest.raises(BlockedUrlError):
        check_url("http://example.com/", allow_http=False)


def test_connection_is_refused_when_dns_points_inside() -> None:
    backend = GuardedBackend(resolver=lambda host, port: ["93.184.215.14", "10.0.0.7"])
    with pytest.raises(BlockedUrlError):
        backend.connect_tcp("rebind.example.com", 443)
    client = SafeHttpClient(
        resolver=lambda host, port: ["127.0.0.1"],
        rate_limiter=RateLimiter(sleep=lambda _s: None),
    )
    with pytest.raises(BlockedUrlError):
        client.get("https://looks-public.example.com/")


def test_redirect_to_internal_address_is_blocked(fake_web: FakeWeb) -> None:
    fake_web.add("https://www.example.com/", status=302, headers={"location": "http://127.0.0.1/"})
    with pytest.raises(BlockedUrlError):
        fake_web.client().get("https://www.example.com/")


def test_credentials_are_not_sent_to_another_host_after_redirect(fake_web: FakeWeb) -> None:
    fake_web.add(
        "https://api.example.com/x", status=302, headers={"location": "https://other.example.org/"}
    )
    fake_web.add("https://other.example.org/", text="ok")
    fake_web.client().get(
        "https://api.example.com/x", headers={"X-API-KEY": "secret"}, auth=("user", "pw")
    )
    final = fake_web.requests[-1]
    assert final.url.host == "other.example.org"
    assert "x-api-key" not in final.headers and "authorization" not in final.headers


def test_response_size_is_limited(fake_web: FakeWeb) -> None:
    fake_web.add("https://big.example.com/", text="x" * 5000)
    with pytest.raises(ResponseTooLargeError):
        fake_web.client().get("https://big.example.com/", max_bytes=1000)


def test_cookies_are_not_kept(fake_web: FakeWeb) -> None:
    fake_web.add("https://a.example.com/", text="ok", headers={"set-cookie": "id=1; Path=/"})
    fake_web.add("https://a.example.com/again", text="ok")
    http = fake_web.client()
    http.get("https://a.example.com/")
    http.get("https://a.example.com/again")
    assert "cookie" not in fake_web.requests[-1].headers


def test_rate_limiter_spaces_requests_per_host() -> None:
    now = [100.0]
    slept: list[float] = []

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        now[0] += seconds

    limiter = RateLimiter(clock=lambda: now[0], sleep=sleep)
    limiter.wait("a.example.com", 1.0)
    limiter.wait("a.example.com", 1.0)
    limiter.wait("b.example.com", 1.0)
    assert slept == [1.0]


def test_user_agent_identifies_prospectai(fake_web: FakeWeb) -> None:
    fake_web.add("https://a.example.com/", text="ok")
    fake_web.client().get("https://a.example.com/")
    assert fake_web.requests[0].headers["user-agent"].startswith("ProspectAI/")


# --- robots.txt (RFC 9309) -------------------------------------------------------------

ROBOTS = """
User-agent: *
Disallow: /private
Allow: /private/press
Disallow: /*.pdf$
Crawl-delay: 3

User-agent: OtherBot
Disallow: /
"""


def test_longest_match_wins_and_wildcards() -> None:
    rules = parse_robots(ROBOTS)
    assert rules.allowed("/")
    assert not rules.allowed("/private/team")
    assert rules.allowed("/private/press/contact")
    assert not rules.allowed("/files/report.pdf")
    assert rules.allowed("/files/report.pdf?download=1")
    assert rules.crawl_delay == 3


def test_tie_allows_and_specific_group_wins() -> None:
    rules = parse_robots("User-agent: *\nDisallow: /page\nAllow: /page\n")
    assert rules.allowed("/page")
    specific = parse_robots(
        "User-agent: *\nDisallow: /\n\nUser-agent: prospectai\nUser-agent: x\nDisallow: /team\n"
    )
    assert specific.allowed("/contact")
    assert not specific.allowed("/team")
    assert parse_robots("User-agent: *\nDisallow: /\n").allowed("/robots.txt")


def test_robots_fetch_status_handling(fake_web: FakeWeb) -> None:
    fake_web.add("https://open.example.com/robots.txt", status=404)
    fake_web.add("https://down.example.com/robots.txt", status=503)
    fake_web.add(
        "https://rules.example.com/robots.txt", text="User-agent: *\nDisallow: /x\n",
        content_type="text/plain",
    )  # fmt: skip
    cache = RobotsCache(fake_web.client())
    assert cache.allowed("https://open.example.com/anything")
    assert not cache.allowed("https://down.example.com/contact")
    assert "could not be read" in (cache.rules_for("https://down.example.com/").unreadable or "")
    assert cache.rules_for("https://rules.example.com/").unreadable is None
    assert cache.allowed("https://rules.example.com/contact")
    assert not cache.allowed("https://rules.example.com/x/y")
    count = len(fake_web.requests)
    cache.allowed("https://rules.example.com/again")
    assert len(fake_web.requests) == count  # cached


def test_reset_connection_is_retried_once_for_reads_only() -> None:
    calls: list[str] = []

    def flaky(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        if len(calls) % 2 == 1:
            raise httpx.ConnectError("connection reset", request=request)
        return httpx.Response(200, json={"ok": True})

    client = SafeHttpClient(
        transport=httpx.MockTransport(flaky), rate_limiter=RateLimiter(sleep=lambda _s: None)
    )
    assert client.get("https://api.example.com/").status_code == 200
    assert calls == ["GET", "GET"]
    calls.clear()
    with pytest.raises(HttpError):
        client.post_json("https://api.example.com/", {"x": 1})
    assert calls == ["POST"]


def test_mock_transport_is_used_without_network() -> None:
    client = SafeHttpClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(204)),
        rate_limiter=RateLimiter(sleep=lambda _s: None),
    )
    assert client.get("https://anything.example.com/").status_code == 204


# --- audit regressions ---------------------------------------------------------------------


# "example" and "." in full-width form (U+FF45..., U+FF0E), built here to keep the source ASCII.
FULL_WIDTH_EXAMPLE = "".join(chr(ord(c) + 0xFEE0) for c in "example")
FULL_WIDTH_DOT = chr(0xFF0E)


def mock_client(handler: Any, **kwargs: Any) -> SafeHttpClient:
    return SafeHttpClient(
        transport=httpx.MockTransport(handler),
        rate_limiter=RateLimiter(sleep=lambda _s: None),
        **kwargs,
    )


@pytest.mark.parametrize(
    "address",
    [
        "64:ff9b::a9fe:a9fe",  # NAT64 of 169.254.169.254
        "64:ff9b::7f00:1",  # NAT64 of 127.0.0.1
        "64:ff9b::a00:1",  # NAT64 of 10.0.0.1
        "64:ff9b:1::5db8:d70e",  # local-use translation prefix, even with a public IPv4
        "::7f00:1",  # IPv4-compatible 127.0.0.1
        "::5db8:d70e",  # IPv4-compatible addresses are deprecated: always refused
        "::ffff:0:7f00:1",  # SIIT IPv4-translated 127.0.0.1
        "::ffff:0:5db8:d70e",
    ],
)
def test_ipv6_translation_prefixes_are_not_public(address: str) -> None:
    assert not is_public_address(address)


def test_nat64_of_a_public_ipv4_address_is_public() -> None:
    assert is_public_address("64:ff9b::5db8:d70e")  # NAT64 of 93.184.215.14


@pytest.mark.parametrize(
    "url",
    [
        "https://xn--.example.org/",  # malformed A-label: IDNAError inside httpx
        f"https://{FULL_WIDTH_EXAMPLE}.org/",  # full-width letters
        f"https://127.0.0.1{FULL_WIDTH_DOT}/",  # a full-width dot: httpx sends "127.0.0.1."
        "https://[::1/",
    ],
)
def test_malformed_host_names_are_blocked(url: str) -> None:
    with pytest.raises(BlockedUrlError):
        check_url(url)
    with pytest.raises(BlockedUrlError):
        mock_client(lambda request: httpx.Response(200)).get(url)


@pytest.mark.parametrize("follow", [True, False])
def test_malformed_redirect_target_is_an_http_error(follow: bool) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/idna":
            return httpx.Response(302, headers={"location": "https://xn--.example.org/"})
        full_width = f"https://{FULL_WIDTH_EXAMPLE}.org/".encode()
        return httpx.Response(302, headers=[(b"location", full_width)])

    client = mock_client(handler)
    with pytest.raises(BlockedUrlError):
        client.get("https://www.example.com/idna", follow_redirects=follow)
    with pytest.raises(HttpError):
        client.get("https://www.example.com/wide", follow_redirects=follow)


def test_resolver_errors_are_http_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_args: Any, **_kwargs: Any) -> Any:
        raise UnicodeError("label too long")

    monkeypatch.setattr(socket, "getaddrinfo", fail)
    with pytest.raises(HttpError):
        system_resolver("a" * 64 + ".example.com", 443)


def test_odd_content_length_is_ignored() -> None:
    # "²".isdigit() is True, but int("²") raises ValueError.
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=httpx.ByteStream(b"ok"),
                              headers=[(b"content-length", "²".encode("latin-1"))])  # fmt: skip

    assert mock_client(handler).get("https://www.example.com/").content == b"ok"


def fetched(content: bytes, content_type: str) -> FetchResult:
    headers = httpx.Headers({"content-type": content_type})
    return FetchResult("https://www.example.com/", 200, headers, content, datetime.now(UTC))


def test_only_safe_charsets_are_used_for_decoding() -> None:
    assert fetched("é".encode(), "text/html; charset=idna").text() == "é"
    assert fetched(b"caf\xe9", "text/html; charset=ISO-8859-1").text() == "café"
    assert fetched(b"\x80", 'text/html; charset="windows-1252"').text() == "€"
    assert fetched("日本".encode("shift_jis"), "text/html; charset=Shift_JIS").text() == "日本"
    assert fetched(b"ok", "text/html; charset=no-such-charset").text() == "ok"
    # Python's punycode decoder is quadratic: this took about 30 seconds.
    hostile = b"x" * 400_000 + b"-" + b"a" * 400_000
    start = time.perf_counter()
    text = fetched(hostile, "text/html; charset=punycode").text()
    assert time.perf_counter() - start < 2
    assert text.startswith("xxx")


@pytest.mark.parametrize(
    ("head", "charset"),
    [
        ('<meta charset="iso-8859-1">', "iso-8859-1"),
        ("<META CharSet=windows-1252 />", "windows-1252"),
        ("<html><head>\n<title>x</title><meta\ncharset='shift_jis'>", "shift_jis"),
        (
            '<meta http-equiv="Content-Type" content="text/html; charset=iso-8859-1">',
            "iso-8859-1",
        ),
        ("<meta content='text/html;charset=iso-8859-1' http-equiv=content-type>", "iso-8859-1"),
        ('<!-- <meta charset="shift_jis"> --><meta charset="iso-8859-1">', "iso-8859-1"),
        ('<meta name="author" content="charset=shift_jis"><meta charset=latin1>', "latin1"),
    ],
)
def test_charset_of_the_page_when_the_header_names_none(head: str, charset: str) -> None:
    word = "日本" if charset == "shift_jis" else "café"
    page = f"{head}<p>{word}</p>".encode(charset)
    assert word in fetched(page, "text/html").text()
    assert word in fetched(page, "application/xhtml+xml; profile=x").text()
    # The header comes first, and a file that is no page has no such tag.
    assert word not in fetched(page, "text/html; charset=utf-8").text()
    assert word not in fetched(page, "text/plain").text()


@pytest.mark.parametrize(
    "head",
    [
        '<meta charset="punycode">',
        '<meta charset="utf-16">',
        '<meta charset="no-such-charset">',
        '<meta charset="">',
        "<meta charset",
        '<meta name="charset" content="iso-8859-1">',
        '<meta http-equiv="refresh" content="0; charset=iso-8859-1">',
        " " * 1024 + '<meta charset="iso-8859-1">',
        '\ufeff<meta charset="iso-8859-1">',
    ],
)
def test_other_pages_are_read_as_utf_8(head: str) -> None:
    assert "café" in fetched(f"{head}<p>café</p>".encode(), "text/html").text()


def test_looking_for_the_charset_is_fast() -> None:
    start = time.perf_counter()
    for text in ("<meta " * 200_000, "<!--" * 300_000, "<meta a=" + "'" * 900_000):
        fetched(text.encode(), "text/html").text()
    assert time.perf_counter() - start < 2


class SlowBody(httpx.SyncByteStream):
    def __iter__(self) -> Iterator[bytes]:
        for _ in range(200):  # 10 seconds in all
            time.sleep(0.05)
            yield b"x"


def test_overall_deadline_stops_a_slow_body() -> None:
    client = mock_client(lambda request: httpx.Response(200, stream=SlowBody()),
                         total_timeout=0.3)  # fmt: skip
    start = time.perf_counter()
    with pytest.raises(HttpError, match="did not answer in time"):
        client.get("https://slow.example.com/")
    assert time.perf_counter() - start < 2


class RecordingStream(httpcore.NetworkStream):
    def __init__(self) -> None:
        self.timeouts: list[float | None] = []

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        self.timeouts.append(timeout)
        return b""

    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        self.timeouts.append(timeout)

    def start_tls(self, *args: Any, **kwargs: Any) -> httpcore.NetworkStream:
        return self


def test_deadline_shortens_and_ends_socket_operations() -> None:
    inner = RecordingStream()
    stream = DeadlineStream(inner)
    stream.read(10, timeout=15.0)
    assert inner.timeouts == [15.0]  # no deadline set: unchanged
    with request_deadline(5.0):
        stream.read(10, timeout=15.0)
        stream.write(b"x", timeout=None)
    assert all(t is not None and t <= 5.0 for t in inner.timeouts[1:])
    with request_deadline(-1.0):
        with pytest.raises(httpcore.ReadTimeout):
            stream.read(10, timeout=15.0)
        with pytest.raises(httpcore.WriteTimeout):
            stream.write(b"x", timeout=15.0)
        with pytest.raises(httpcore.ConnectTimeout):
            stream.start_tls(None)  # type: ignore[arg-type]
