"""SSRF protection, redirects, size limits, rate limiting and robots.txt."""

from __future__ import annotations

import httpx
import pytest

from prospectai.services.http_client import (
    BlockedUrlError,
    GuardedBackend,
    HttpError,
    RateLimiter,
    ResponseTooLargeError,
    SafeHttpClient,
    check_url,
    is_public_address,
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
