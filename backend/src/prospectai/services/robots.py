"""robots.txt rules (RFC 9309) for the pages ProspectAI fetches itself.

* The group for the `ProspectAI` product token is used, otherwise the `*` group.
* The longest matching rule wins; on a tie `Allow` wins. `*` and `$` are supported.
* 4xx responses mean "no rules"; 5xx responses and network errors mean "do not fetch".
* Files are cached for 24 hours; only the first 500 KiB is parsed.

Python's `urllib.robotparser` applies the first matching rule instead of the longest one,
so it is not used.
"""

from __future__ import annotations

import contextlib
import logging
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit

from prospectai.services.http_client import ROBOTS_TOKEN, HttpError, SafeHttpClient

logger = logging.getLogger(__name__)

MAX_ROBOTS_BYTES = 500 * 1024
CACHE_SECONDS = 24 * 3600
ERROR_CACHE_SECONDS = 600
MAX_CRAWL_DELAY = 30.0


@dataclass
class _Group:
    agents: list[str] = field(default_factory=list)
    rules: list[tuple[bool, str]] = field(default_factory=list)  # (allow, pattern)
    crawl_delay: float | None = None


def _normalize_path(path: str) -> str:
    # Compare decoded paths so that %7E and ~ match; keep the query string.
    return unquote(path) or "/"


def _pattern_regex(pattern: str) -> re.Pattern[str]:
    anchored = pattern.endswith("$")
    body = pattern[:-1] if anchored else pattern
    regex = ".*".join(re.escape(part) for part in _normalize_path(body).split("*"))
    return re.compile(regex + ("$" if anchored else ""))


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
        target = _normalize_path(path_and_query)
        best: tuple[int, bool] | None = None
        for allow, pattern in self.rules:
            if not pattern:
                continue
            if _pattern_regex(pattern).match(target):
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
            current.rules.append((key == "allow", value))
            in_agents = False
        elif current is not None and key == "crawl-delay":
            with contextlib.suppress(ValueError):
                current.crawl_delay = min(float(value), MAX_CRAWL_DELAY)
            in_agents = False

    token = token.lower()
    matching = [g for g in groups if any(a.split("/", 1)[0] == token for a in g.agents)]
    if not matching:
        matching = [g for g in groups if "*" in g.agents]
    rules = [rule for g in matching for rule in g.rules]
    delays = [g.crawl_delay for g in matching if g.crawl_delay is not None]
    return RobotsRules(rules=rules, crawl_delay=max(delays) if delays else None)


class RobotsCache:
    def __init__(self, client: SafeHttpClient, clock: Callable[[], float] = time.monotonic) -> None:
        self.client = client
        self._clock = clock
        self._cache: dict[str, tuple[float, RobotsRules]] = {}
        self._lock = threading.Lock()

    def rules_for(self, url: str) -> RobotsRules:
        parts = urlsplit(url)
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
        parts = urlsplit(url)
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
