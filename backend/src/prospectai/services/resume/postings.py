"""The posting copy a résumé is tailored to.

The posting is re-read before a résumé is written. When the page cannot be read (network
error, robots.txt, not HTML, too little text) the text stored with the opportunity is used
and the user must confirm that the posting is still open. Page text is untrusted data.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urljoin, urlsplit

import sqlalchemy as sa
from sqlalchemy.orm import Session

from prospectai.db.enums import SnapshotMethod
from prospectai.db.models import Opportunity, PostingSnapshot
from prospectai.services.html_extract import parse_page
from prospectai.services.http_client import REDIRECT_CODES, HttpError, SafeHttpClient
from prospectai.services.normalize import sha256_text
from prospectai.services.robots import RobotsCache
from prospectai.services.sources.websites import (
    DEFAULT_DELAY,
    HTML_TYPES,
    MAX_HOPS,
    MAX_PAGE_BYTES,
    is_never_fetched,
)

MIN_PAGE_TEXT = 200


class PostingError(ValueError):
    pass


@dataclass
class PostingCheck:
    snapshot: PostingSnapshot
    needs_confirmation: bool


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


GONE_CODES = (404, 410)


def _read_page_text(http: SafeHttpClient, robots: RobotsCache, url: str) -> str | None:
    """The text of the posting page, or None when it cannot be used.

    Raises PostingError when the page answers 404 or 410: the posting is gone.
    """
    current = url
    try:
        for _ in range(MAX_HOPS + 1):
            if is_never_fetched(urlsplit(current).hostname or "") or not robots.allowed(current):
                return None
            delay = robots.rules_for(current).crawl_delay or DEFAULT_DELAY
            result = http.get(
                current,
                max_bytes=MAX_PAGE_BYTES,
                min_interval=delay,
                follow_redirects=False,
                headers={"Accept": "text/html,application/xhtml+xml"},
            )
            location = result.headers.get("location")
            if result.status_code in REDIRECT_CODES and location:
                current = urljoin(current, location)
                continue
            if result.status_code in GONE_CODES:
                raise PostingError(
                    f"The posting is no longer online (HTTP {result.status_code}). ProspectAI "
                    "does not write résumés for postings that are gone."
                )
            if not result.ok or result.content_type not in HTML_TYPES:
                return None
            text = parse_page(result.text(), result.url).text.strip()
            return text if len(text) >= MIN_PAGE_TEXT else None
    except PostingError:
        raise  # a ValueError too, but it must reach the user
    except (HttpError, ValueError):
        return None
    return None


def _stored_text(opportunity: Opportunity) -> str:
    parts = [opportunity.title, opportunity.description, opportunity.requirements_text]
    return "\n\n".join(part.strip() for part in parts if part and part.strip())


def recheck_posting(
    session: Session,
    http: SafeHttpClient,
    robots: RobotsCache,
    opportunity: Opportunity,
    *,
    now: datetime,
) -> PostingCheck:
    if opportunity.deadline_at is not None and _utc(opportunity.deadline_at) < _utc(now):
        raise PostingError("The deadline for this posting has passed.")

    # Demo postings are fictional: they are never fetched, so no request leaves for demo data.
    fetch = opportunity.url and not opportunity.is_demo
    page_text = _read_page_text(http, robots, opportunity.url) if fetch else None
    method = SnapshotMethod.PAGE if page_text is not None else SnapshotMethod.STORED
    organization = opportunity.organization.name if opportunity.organization else ""
    header = (
        f"Title: {opportunity.title}\nOrganization: {organization}\nURL: {opportunity.url or ''}"
    )
    text = f"{header}\n\n{page_text if page_text is not None else _stored_text(opportunity)}"
    digest = sha256_text(text)

    latest = session.scalars(
        sa.select(PostingSnapshot)
        .where(PostingSnapshot.opportunity_id == opportunity.id)
        .order_by(PostingSnapshot.fetched_at.desc(), PostingSnapshot.id.desc())
        .limit(1)
    ).first()
    if latest is not None and latest.sha256 == digest:
        return PostingCheck(
            latest, latest.method == SnapshotMethod.STORED and latest.confirmed_open_at is None
        )

    snapshot = PostingSnapshot(
        opportunity_id=opportunity.id,
        method=method,
        text=text,
        sha256=digest,
        fetched_at=now,
        is_demo=opportunity.is_demo,
    )
    session.add(snapshot)
    session.flush()
    return PostingCheck(snapshot, method == SnapshotMethod.STORED)


def confirm_open(session: Session, snapshot: PostingSnapshot, now: datetime) -> None:
    snapshot.confirmed_open_at = now
    session.flush()
