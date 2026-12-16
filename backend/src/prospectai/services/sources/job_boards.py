"""Public job boards: Greenhouse and Lever. Read-only, no key.

* Greenhouse Job Board API: https://docs.greenhouse.io/job-board.html
* Lever Postings API: https://github.com/lever/postings-api

Jobs become research items in the same format as Claude results, so validation, evidence
and deduplication are shared. Posting text is untrusted HTML: it is parsed as data and only
plain text is kept.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from prospectai.countries import country_in_text
from prospectai.services.html_extract import parse_page
from prospectai.services.http_client import FetchResult, HttpError, SafeHttpClient
from prospectai.services.sources.quota import SourceError

GREENHOUSE_API = "https://boards-api.greenhouse.io/v1/boards"
LEVER_HOSTS = ("https://api.lever.co/v0/postings", "https://api.eu.lever.co/v0/postings")
BOARD_PATTERN = re.compile(r"^[A-Za-z0-9_-]{2,80}$")
MAX_BOARD_BYTES = 15_000_000
LEVER_WORKPLACE = {"on-site": "onsite", "remote": "remote", "hybrid": "hybrid"}
REQUIREMENT_HEADINGS = re.compile(
    r"require|qualif|you bring|what you.?ll need|profile|must have|skills", re.IGNORECASE
)


@dataclass
class BoardJobs:
    source: str
    board: str
    organization: str
    items: list[dict[str, Any]]
    total: int


def check_board_name(board: str) -> str:
    board = board.strip()
    if not BOARD_PATTERN.fullmatch(board):
        raise SourceError("Use the board name from the job board link, e.g. 'example-co'.")
    return board


def _plain(markup: str | None, limit: int) -> str:
    if not markup:
        return ""
    text = parse_page(markup, "https://invalid.example/").text.replace("\n", " ")
    return re.sub(r"\s+", " ", text).strip()[:limit]


def _matches(title: str, keywords: list[str]) -> bool:
    if not keywords:
        return True
    folded = title.casefold()
    return any(keyword.casefold() in folded for keyword in keywords)


def _remote_policy(text: str) -> str:
    folded = text.casefold()
    if "hybrid" in folded:
        return "hybrid"
    if "remote" in folded:
        return "remote"
    return "unknown"


def _get(http: SafeHttpClient, url: str, params: dict[str, Any] | None = None) -> FetchResult:
    try:
        return http.get(url, params=params, max_bytes=MAX_BOARD_BYTES, allow_http=False)
    except HttpError as exc:
        raise SourceError(str(exc)) from exc


def _json(result: FetchResult, what: str) -> Any:
    if result.status_code == 404:
        raise SourceError(f"No public {what} with that name was found.")
    if not result.ok:
        raise SourceError(f"The {what} answered with HTTP {result.status_code}.")
    try:
        return result.json()
    except HttpError as exc:
        raise SourceError(str(exc)) from exc


def _item(
    *,
    title: str,
    url: str,
    organization: str,
    website: str | None,
    location: str,
    country: str | None,
    remote_policy: str,
    summary: str,
    requirements: str | None,
    retrieved_at: datetime,
    source_title: str,
) -> dict[str, Any]:
    excerpt = summary[:600] or title
    return {
        "kind": "job",
        "title": title,
        "url": url,
        "organization": {"name": organization, "website": website, "country": country},
        "location_text": location or None,
        "country": country,
        "remote_policy": remote_policy,
        "summary": summary or None,
        "requirements_text": requirements,
        "evidence": [
            {
                "source_url": url,
                "source_title": source_title,
                "source_type": "job_board_api",
                "retrieved_at": retrieved_at.isoformat(),
                "excerpt": excerpt,
            }
        ],
        "channels": [{"type": "application_url", "value": url, "source_url": url}],
    }


def greenhouse_jobs(
    http: SafeHttpClient,
    board: str,
    *,
    keywords: list[str],
    countries: list[str],
    limit: int,
    website: str | None = None,
) -> BoardJobs:
    board = check_board_name(board)
    info = _json(_get(http, f"{GREENHOUSE_API}/{board}"), "Greenhouse board")
    result = _get(http, f"{GREENHOUSE_API}/{board}/jobs", {"content": "true"})
    jobs = _json(result, "Greenhouse board").get("jobs") or []
    organization = str(info.get("name") or board).strip()[:300]
    items = []
    for job in jobs:
        title = str(job.get("title") or "").strip()
        url = str(job.get("absolute_url") or "").strip()
        if not title or not url or not _matches(title, keywords):
            continue
        location = str((job.get("location") or {}).get("name") or "").strip()
        country = country_in_text(location)
        if countries and country and country not in countries:
            continue
        content = html.unescape(str(job.get("content") or ""))
        items.append(
            _item(
                title=title[:300],
                url=url,
                organization=organization,
                website=website,
                location=location[:300],
                country=country,
                remote_policy=_remote_policy(location),
                summary=_plain(content, 2000),
                requirements=None,
                retrieved_at=result.retrieved_at,
                source_title=f"{title} - {organization} (Greenhouse)"[:300],
            )
        )
        if len(items) >= limit:
            break
    return BoardJobs("greenhouse", board, organization, items, len(jobs))


def lever_jobs(
    http: SafeHttpClient,
    site: str,
    *,
    organization: str | None,
    keywords: list[str],
    countries: list[str],
    limit: int,
    website: str | None = None,
) -> BoardJobs:
    site = check_board_name(site)
    result: FetchResult | None = None
    for host in LEVER_HOSTS:
        result = _get(http, f"{host}/{site}", {"mode": "json", "limit": 100})
        if result.status_code != 404:
            break
    assert result is not None  # noqa: S101 - LEVER_HOSTS is not empty
    postings = _json(result, "Lever job site")
    if not isinstance(postings, list):
        raise SourceError("The Lever job site returned an unexpected answer.")
    name = (organization or site.replace("-", " ").title()).strip()[:300]
    items = []
    for posting in postings:
        title = str(posting.get("text") or "").strip()
        url = str(posting.get("hostedUrl") or "").strip()
        if not title or not url or not _matches(title, keywords):
            continue
        categories = posting.get("categories") or {}
        location = str(categories.get("location") or "").strip()
        country = str(posting.get("country") or "").upper() or country_in_text(location)
        if countries and country and country not in countries:
            continue
        workplace = LEVER_WORKPLACE.get(str(posting.get("workplaceType") or ""))
        requirements = [
            _plain(entry.get("content"), 1000)
            for entry in posting.get("lists") or []
            if isinstance(entry, dict) and REQUIREMENT_HEADINGS.search(str(entry.get("text")))
        ]
        summary = " ".join(
            part
            for part in (
                str(posting.get("openingPlain") or ""),
                str(posting.get("descriptionPlain") or ""),
            )
            if part
        )
        items.append(
            _item(
                title=title[:300],
                url=url,
                organization=name,
                website=website,
                location=location[:300],
                country=country or None,
                remote_policy=workplace or _remote_policy(location),
                summary=re.sub(r"\s+", " ", summary).strip()[:2000],
                requirements=" ".join(requirements)[:1000] or None,
                retrieved_at=result.retrieved_at,
                source_title=f"{title} - {name} (Lever)"[:300],
            )
        )
        if len(items) >= limit:
            break
    return BoardJobs("lever", site, name, items, len(postings))
