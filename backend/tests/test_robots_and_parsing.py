"""robots.txt matching and HTML parsing stay fast and never fail on hostile input."""

from __future__ import annotations

import random
import re
import time

import pytest

from prospectai.services.html_extract import (
    MAX_HTML_CHARS,
    MAX_TEXT_CHARS,
    Page,
    find_emails,
    parse_page,
)
from prospectai.services.http_client import BlockedUrlError
from prospectai.services.robots import (
    MAX_PATH_CHARS,
    MAX_RULE_CHARS,
    MAX_RULES,
    RobotsCache,
    parse_robots,
)
from tests.conftest import FakeWeb

URL = "https://www.acme.example.com/kontakt"


def robots(*lines: str) -> str:
    return "User-agent: *\n" + "".join(f"{line}\n" for line in lines)


# --- robots.txt ---------------------------------------------------------------------------


def test_wildcard_rules_match_in_linear_time() -> None:
    # As a regular expression this pattern backtracks: 40 characters took 2 seconds.
    rules = parse_robots(robots("Disallow: /*a*a*a*a*a*a*a*a*b"))
    start = time.perf_counter()
    assert rules.allowed("/" + "a" * 2000)
    assert not rules.allowed("/" + "a" * 2000 + "b")
    assert time.perf_counter() - start < 2


def test_many_long_rules_are_still_fast() -> None:
    rule = "/*" + "a" * 200 + "b" + "a" * 190  # 1,010 of them still fit in 500 KiB
    rules = parse_robots(robots(*[f"Disallow: {rule}{n}" for n in range(MAX_RULES + 10)]))
    assert len(rules.rules) == MAX_RULES
    start = time.perf_counter()
    assert rules.allowed("/" + "a" * (MAX_PATH_CHARS - 1))
    assert time.perf_counter() - start < 2


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        ("/private", "/private/team", True),
        ("/private", "/privat", False),
        ("/*.pdf$", "/files/report.pdf", True),
        ("/*.pdf$", "/files/report.pdf?download=1", False),
        ("/*.pdf", "/files/report.pdf?download=1", True),
        ("/a**b", "/axxb", True),
        ("/a*aa$", "/aa", False),  # the anchored end cannot reuse characters
        ("/a*aa$", "/aaa", True),
        ("/a*b*c", "/acb", False),
        ("/a*b*c", "/abc", True),
        ("/page$", "/page", True),
        ("/page$", "/pages", False),
        ("/a$b", "/a$b/c", True),  # "$" in the middle is a plain character
        ("*", "/anything", True),
        ("$", "/", True),
        ("/%7Euser", "/~user/", True),
        ("/~user", "/%7Euser/", True),
        ("/a%2Ab", "/axxb", True),  # an encoded "*" is decoded first, as before
    ],
)
def test_pattern_semantics(pattern: str, path: str, expected: bool) -> None:
    assert parse_robots(robots(f"Disallow: {pattern}")).allowed(path) is not expected


def _oracle(pattern: str, path: str) -> bool:
    anchored = pattern.endswith("$")
    body = pattern[:-1] if anchored else pattern
    regex = ".*".join(re.escape(part) for part in body.split("*"))
    return re.match(regex + (r"\Z" if anchored else ""), path, re.DOTALL) is not None


def test_matcher_agrees_with_a_regular_expression() -> None:
    rng = random.Random(9309)  # noqa: S311 - reproducible test data, not cryptography
    for _ in range(3000):
        pattern = "/" + "".join(rng.choice("ab*") for _ in range(rng.randint(0, 6)))
        pattern += "$" if rng.random() < 0.5 else ""
        path = "/" + "".join(rng.choice("ab") for _ in range(rng.randint(0, 8)))
        rules = parse_robots(robots(f"Disallow: {pattern}"))
        assert rules.allowed(path) is not _oracle(pattern, path), (pattern, path)


def test_longest_match_and_ties_still_apply() -> None:
    rules = parse_robots(robots("Disallow: /*", "Allow: /*/press", "Disallow: /x/press$"))
    assert not rules.allowed("/x/team")
    assert rules.allowed("/x/press/2024")
    assert not rules.allowed("/x/press")
    assert parse_robots(robots("Disallow: /*a", "Allow: /*a")).allowed("/a")


def test_rule_and_path_caps_only_make_rules_stricter() -> None:
    long_tail = "x" * MAX_RULE_CHARS
    rules = parse_robots(robots("Disallow: /private", f"Allow: /private/{long_tail}"))
    assert rules.rules == [(False, "/private")]  # the over-long Allow rule is dropped
    shortened = parse_robots(robots(f"Disallow: /docs/{long_tail}$"))
    [(allow, pattern)] = shortened.rules
    assert not allow and len(pattern) == MAX_RULE_CHARS and not pattern.endswith("$")
    assert not shortened.allowed(f"/docs/{long_tail}")
    assert not parse_robots(robots(f"Disallow: /{'%41' * 200}")).allowed("/" + "A" * 200)
    everything = parse_robots(robots("Allow: /"))
    assert everything.allowed("/" + "a" * (MAX_PATH_CHARS - 1))
    assert not everything.allowed("/" + "a" * MAX_PATH_CHARS)


@pytest.mark.parametrize(("value", "expected"), [("nan", None), ("-5", None), ("inf", 30.0)])
def test_odd_crawl_delays(value: str, expected: float | None) -> None:
    # "nan" or a negative delay would switch the spacing between requests off.
    assert parse_robots(robots(f"Crawl-delay: {value}", "Disallow: /x")).crawl_delay == expected


def test_invalid_url_is_a_blocked_url_error(fake_web: FakeWeb) -> None:
    cache = RobotsCache(fake_web.client())
    with pytest.raises(BlockedUrlError):
        cache.allowed("https://[::1/contact")
    assert fake_web.requests == []


# --- HTML -----------------------------------------------------------------------------------


def test_email_search_is_linear() -> None:
    # The old pattern restarted at every character of a long run: 20,000 took 1 second.
    page = Page(url=URL, title="", text="a" * 100_000 + " " + "b." * 50_000)
    start = time.perf_counter()
    assert find_emails(page, "acme.example.com") == []
    assert time.perf_counter() - start < 2


def test_email_bounds() -> None:
    text = (
        "Write to jobs@acme.example.com or info@sub.acme.example.com. "
        f"{'x' * 65}@acme.example.com is too long. "
        "müller@acme.example.com is not cut to a different address."
    )
    found = {e.value for e in find_emails(Page(url=URL, title="", text=text), "acme.example.com")}
    assert found == {"jobs@acme.example.com", "info@sub.acme.example.com"}


def test_text_is_capped_inside_a_single_chunk() -> None:
    page = parse_page("<p>" + "x" * (MAX_HTML_CHARS - 10) + "</p>", URL)
    assert len(page.text) == MAX_TEXT_CHARS


def test_html_beyond_the_parser_limit_is_ignored() -> None:
    page = parse_page("<p>start</p>" + " " * MAX_HTML_CHARS + "<p>late</p>", URL)
    assert page.text == "start"


@pytest.mark.parametrize("bad", ["<![ ", "<![ broken ]>", "<!["])
def test_parser_errors_keep_the_text_read_so_far(bad: str) -> None:
    page = parse_page(f"<p>Before: info@acme.example.com</p>{bad}<p>after</p>", URL)
    assert "Before: info@acme.example.com" in page.text


@pytest.mark.parametrize("tail", ["<a ", "<a a=", "<!--", "<a b='", "</a a="])
def test_unfinished_markup_at_the_end_is_fast(tail: str) -> None:
    # Before Python 3.12.11 closing the parser on this took hours (CVE-2025-6069).
    start = time.perf_counter()
    page = parse_page("<p>Hello</p>" + tail * (300_000 // len(tail)), URL)
    assert time.perf_counter() - start < 2
    assert page.text.startswith("Hello")


def test_short_unfinished_text_is_still_read() -> None:
    assert parse_page("<p>Fish &amp; chips</p>Salt &", URL).text == "Fish & chips\nSalt &"
