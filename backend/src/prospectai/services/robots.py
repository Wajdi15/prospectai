"""robots.txt rules (RFC 9309) for the pages ProspectAI fetches itself.

* The group for the `ProspectAI` product token is used, otherwise the `*` group.
* The longest matching rule wins; on a tie `Allow` wins. `*` and `$` are supported.
* 4xx responses mean "no rules"; 5xx responses and network errors mean "do not fetch".
* Files are cached for 24 hours; only the first 500 KiB is parsed.
* Patterns are matched without regular expressions, in time linear in the path length, and
  the number and length of rules and the length of the path are capped. Caps only ever make
  the rules stricter: over-long `Allow` rules are dropped, over-long `Disallow` rules are
  shortened (which makes them match more), and over-long paths are not fetched.

Python's `urllib.robotparser` applies the first matching rule instead of the longest one,
so it is not used.
"""

from __future__ import annotations

import contextlib
import logging
import math
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import SplitResult, unquote, urlsplit

from prospectai.services.http_client import (
    ROBOTS_TOKEN,
    BlockedUrlError,
    HttpError,
    SafeHttpClient,
)

logger = logging.getLogger(__name__)

MAX_ROBOTS_BYTES = 500 * 1024
CACHE_SECONDS = 24 * 3600
ERROR_CACHE_SECONDS = 600
MAX_CRAWL_DELAY = 30.0
MAX_RULES = 1000  # per group, and in total for the groups that apply
MAX_RULE_CHARS = 512
MAX_PATH_CHARS = 2048


@dataclass
class _Group:
    agents: list[str] = field(default_factory=list)
    rules: list[tuple[bool, str]] = field(default_factory=list)  # (allow, pattern)
    crawl_delay: float | None = None


def _normalize_path(path: str) -> str:
    # Compare decoded paths so that %7E and ~ match; keep the query string.
    return unquote(path) or "/"


def _bounded_rule(allow: bool, pattern: str) -> tuple[bool, str] | None:
    if len(pattern) <= MAX_RULE_CHARS:
        return allow, pattern
    if allow:
        return None  # dropping an Allow rule can only make the rules stricter
    # A shorter Disallow pattern matches every path the full one matches (and more), as
    # long as it does not end in a "$" anchor or a cut-off %-escape.
    cut = pattern[:MAX_RULE_CHARS]
    while cut and (cut.endswith("$") or "%" in cut[-2:]):
        cut = cut[:-1]
    return (False, cut) if cut else None


def _pattern_matches(pattern: str, target: str) -> bool:
    """RFC 9309 matching: `*` matches any characters, a final `$` anchors the end.

    Segments between wildcards are found left to right with str.find, which takes linear
    time; a regular expression with several `.*` can backtrack for minutes.
    """
    anchored = pattern.endswith("$")
    first, *rest = _normalize_path(pattern[:-1] if anchored else pattern).split("*")
    if not target.startswith(first):
        return False
    if not rest:
        return target == first if anchored else True
    *middle, last = rest
    position = len(first)
    for segment in middle:
        if segment:  # repeated `*` leave empty segments
            found = target.find(segment, position)
            if found < 0:
                return False
            position = found + len(segment)
    if anchored:
        return target.endswith(last) and len(target) - len(last) >= position
    return target.find(last, position) >= 0


def _split(url: str) -> SplitResult:
    try:
        return urlsplit(url)
    except ValueError as exc:
        raise BlockedUrlError("Not a valid URL.") from exc


@dataclass
class RobotsRules:
    rules: list[tuple[bool, str]] = field(default_factory=list)
    crawl_delay: float | None = None
    disallow_all: bool = False
    # Set when robots.txt itself could not be read; everything is refused for a while.
    unreadable: str | None = None

    def allowed(self, path_and_query: str) -> bool:
        if self.disallow_all:
            return False
        if path_and_query.split("?", 1)[0] == "/robots.txt":
            return True
        if len(path_and_query) > MAX_PATH_CHARS:
            return False  # too long to match safely; contact pages never have such paths
        target = _normalize_path(path_and_query)
        best: tuple[int, bool] | None = None
        for allow, pattern in self.rules:
            if not pattern:
                continue
            if _pattern_matches(pattern, target):
                candidate = (len(pattern), allow)
                if best is None or candidate > best:
                    best = candidate
        return True if best is None else best[1]


def parse_robots(text: str, token: str = ROBOTS_TOKEN) -> RobotsRules:
    groups: list[_Group] = []
    current: _Group | None = None
    in_agents = False
    for raw_line in text[:MAX_ROBOTS_BYTES].splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent":
            if current is None or not in_agents:
                current = _Group()
                groups.append(current)
            current.agents.append(value.lower())
            in_agents = True
        elif current is not None and key in ("allow", "disallow"):
            rule = _bounded_rule(key == "allow", value)
            if rule is not None and len(current.rules) < MAX_RULES:
                current.rules.append(rule)
            in_agents = False
        elif current is not None and key == "crawl-delay":
            with contextlib.suppress(ValueError):
                delay = float(value)
                # "nan" or a negative delay would switch the spacing between requests off.
                if not math.isnan(delay) and delay >= 0:
                    current.crawl_delay = min(delay, MAX_CRAWL_DELAY)
            in_agents = False

    token = token.lower()
    matching = [g for g in groups if any(a.split("/", 1)[0] == token for a in g.agents)]
    if not matching:
        matching = [g for g in groups if "*" in g.agents]
    rules = [rule for g in matching for rule in g.rules][:MAX_RULES]
    delays = [g.crawl_delay for g in matching if g.crawl_delay is not None]
    return RobotsRules(rules=rules, crawl_delay=max(delays) if delays else None)


class RobotsCache:
    def __init__(self, client: SafeHttpClient, clock: Callable[[], float] = time.monotonic) -> None:
        self.client = client
        self._clock = clock
        self._cache: dict[str, tuple[float, RobotsRules]] = {}
        self._lock = threading.Lock()

    def rules_for(self, url: str) -> RobotsRules:
        parts = _split(url)
        origin = f"{parts.scheme}://{parts.netloc}".lower()
        now = self._clock()
        with self._lock:
            cached = self._cache.get(origin)
            if cached and cached[0] > now:
                return cached[1]
        rules, ttl = self._fetch(origin)
        with self._lock:
            self._cache[origin] = (now + ttl, rules)
        return rules

    def allowed(self, url: str) -> bool:
        parts = _split(url)
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        return self.rules_for(url).allowed(path)

    def _fetch(self, origin: str) -> tuple[RobotsRules, float]:
        try:
            result = self.client.get(f"{origin}/robots.txt", max_bytes=MAX_ROBOTS_BYTES * 2)
        except HttpError as exc:
            # RFC 9309: when robots.txt is unreachable, assume everything is disallowed.
            logger.info("robots.txt for %s could not be read: %s", urlsplit(origin).hostname, exc)
            return self._unreadable(str(exc))
        if result.ok:
            return parse_robots(result.text()[:MAX_ROBOTS_BYTES]), CACHE_SECONDS
        if 400 <= result.status_code < 500:
            return RobotsRules(), CACHE_SECONDS
        return self._unreadable(f"The site answered {result.status_code}.")

    @staticmethod
    def _unreadable(reason: str) -> tuple[RobotsRules, float]:
        minutes = ERROR_CACHE_SECONDS // 60
        text = f"robots.txt could not be read ({reason}) Try again in {minutes} minutes."
        return RobotsRules(disallow_all=True, unreadable=text), ERROR_CACHE_SECONDS
