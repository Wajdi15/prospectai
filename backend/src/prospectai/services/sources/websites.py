"""Read published contact details from an organization's own website.

Rules:
* only the organization's own site (its domain and subdomains), at most `MAX_PAGES` pages:
  the start page, then contact, imprint, about, team and careers pages linked from it;
* robots.txt is checked for every page and every redirect, and its Crawl-delay is honoured
  (otherwise one page per second per host);
* sites whose terms forbid automated access (social networks, large job sites) are never
  fetched;
* only HTML is read, with a size limit, and nothing on the page is executed.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

from prospectai.services.html_extract import (
    FoundEmail,
    FoundPhone,
    Page,
    candidate_pages,
    excerpt_around,
    find_emails,
    find_job_boards,
    find_phones,
    is_career_url,
    is_contact_url,
    parse_page,
)
from prospectai.services.http_client import (
    REDIRECT_CODES,
    BlockedUrlError,
    FetchResult,
    HttpError,
    SafeHttpClient,
)
from prospectai.services.normalize import sha256_text
from prospectai.services.robots import RobotsCache

MAX_PAGES = 6
MAX_PAGE_BYTES = 3_000_000
MAX_HOPS = 5
DEFAULT_DELAY = 1.0
HTML_TYPES = ("text/html", "application/xhtml+xml")
# Terms of service forbid automated access, or the content is about people, not
# organizations. ProspectAI never fetches these, whatever robots.txt says.
DENIED_DOMAINS = (
    "linkedin.com", "facebook.com", "instagram.com", "x.com", "twitter.com", "tiktok.com",
    "youtube.com", "xing.com", "indeed.com", "glassdoor.com", "stepstone.de", "monster.com",
    "google.com", "crunchbase.com", "zoominfo.com", "apollo.io", "rocketreach.co",
)  # fmt: skip
# Profiles that people, or a program, write about researchers. They are no source for a startup
# or professor, but ResearchGate and Academia.edu are also employers with websites and postings.
RESEARCH_NETWORKS = ("researchgate.net", "academia.edu")
_GOOGLE_SCHOLAR = re.compile(r"(?:^|\.)scholar\.google\.[a-z]{2,3}(?:\.[a-z]{2})?$")


# Sites where the path names the owner, as in "github.com/<name>". A page there is never an
# organization's own website: its host says nothing about who they are. What belongs here are
# whole hosts with pages of many owners, without "www.". Sites that give every owner a host of
# their own do not belong here: "<name>.github.io" and "<name>.notion.site" are own websites.
SHARED_HOSTS = frozenset({
    # Code
    "github.com", "gist.github.com", "gitlab.com", "bitbucket.org", "codeberg.org",
    "sourceforge.net", "huggingface.co",
    # Pages and lists of links
    "notion.so", "linktr.ee", "beacons.ai", "bio.link", "about.me", "t.me",
    # Articles and newsletters
    "medium.com", "substack.com", "dev.to", "hashnode.com",
    # Directories and crowdfunding
    "producthunt.com", "wellfound.com", "angel.co", "f6s.com", "kickstarter.com",
    "indiegogo.com", "patreon.com", "ko-fi.com",
    # Career pages of many companies
    "jobs.lever.co", "boards.greenhouse.io", "job-boards.greenhouse.io", "jobs.ashbyhq.com",
    "apply.workable.com", "careers.smartrecruiters.com", "join.com",
})  # fmt: skip


def _is_at(host: str, domains: Iterable[str]) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def is_never_fetched(host: str) -> bool:
    return _is_at(host.lower().rstrip("."), DENIED_DOMAINS)


def is_denied_host(host: str) -> bool:
    """Whether a page there is no source for a startup or professor."""
    host = host.lower().rstrip(".")
    return _is_at(host, (*DENIED_DOMAINS, *RESEARCH_NETWORKS)) or bool(_GOOGLE_SCHOLAR.search(host))


def same_site(host: str, domain: str) -> bool:
    host = host.lower().rstrip(".").removeprefix("www.")
    return host == domain or host.endswith("." + domain)


@dataclass
class PageVisit:
    url: str
    outcome: str  # read, robots, denied, other_site, not_html, http_error, error
    note: str | None = None


@dataclass
class ReadPage:
    page: Page
    sha256: str
    retrieved_at: object


@dataclass
class SiteFindings:
    visits: list[PageVisit] = field(default_factory=list)
    emails: list[tuple[FoundEmail, ReadPage]] = field(default_factory=list)
    phones: list[tuple[FoundPhone, ReadPage]] = field(default_factory=list)
    career_pages: list[ReadPage] = field(default_factory=list)
    # Contact pages with a form to write a message in.
    contact_forms: list[ReadPage] = field(default_factory=list)
    job_boards: dict[str, set[str]] = field(default_factory=dict)


class WebsiteReader:
    def __init__(self, http: SafeHttpClient, robots: RobotsCache) -> None:
        self.http = http
        self.robots = robots

    def read(self, url: str, *, domain: str | None, visits: list[PageVisit]) -> ReadPage | None:
        """Fetch one HTML page, checking robots.txt at every redirect. None if not read."""
        current = url
        for _ in range(MAX_HOPS + 1):
            try:
                host = urlsplit(current).hostname or ""
            except ValueError:
                visits.append(PageVisit(current, "error", "Not a valid URL."))
                return None
            if is_never_fetched(host):
                visits.append(PageVisit(current, "denied", "Site terms forbid automated access."))
                return None
            if domain is not None and not same_site(host, domain):
                visits.append(PageVisit(current, "other_site"))
                return None
            try:
                if not self.robots.allowed(current):
                    reason = (
                        self.robots.rules_for(current).unreadable or "Not allowed by robots.txt."
                    )
                    visits.append(PageVisit(current, "robots", reason))
                    return None
                delay = self.robots.rules_for(current).crawl_delay or DEFAULT_DELAY
                result = self.http.get(
                    current,
                    max_bytes=MAX_PAGE_BYTES,
                    min_interval=delay,
                    follow_redirects=False,
                    headers={"Accept": "text/html,application/xhtml+xml"},
                )
            except BlockedUrlError as exc:
                visits.append(PageVisit(current, "denied", str(exc)))
                return None
            except HttpError as exc:
                visits.append(PageVisit(current, "error", str(exc)))
                return None
            location = result.headers.get("location")
            if result.status_code in REDIRECT_CODES and location:
                try:
                    current = urljoin(current, location)
                except ValueError:
                    visits.append(PageVisit(current, "error", "Redirected to an invalid URL."))
                    return None
                continue
            return self._page(result, visits)
        visits.append(PageVisit(url, "error", "Too many redirects."))
        return None

    def _page(self, result: FetchResult, visits: list[PageVisit]) -> ReadPage | None:
        if not result.ok:
            visits.append(PageVisit(result.url, "http_error", f"HTTP {result.status_code}"))
            return None
        if result.content_type not in HTML_TYPES:
            visits.append(PageVisit(result.url, "not_html", result.content_type or None))
            return None
        text = result.text()
        visits.append(PageVisit(result.url, "read"))
        return ReadPage(parse_page(text, result.url), sha256_text(text), result.retrieved_at)

    def scan(self, start_url: str, domain: str, max_pages: int = MAX_PAGES) -> SiteFindings:
        findings = SiteFindings()
        first = self.read(start_url, domain=domain, visits=findings.visits)
        if first is None:
            return findings
        pages = [first]
        seen = {first.page.url, start_url}
        for url in candidate_pages(first.page, domain, limit=max_pages * 2):
            if len(pages) >= max_pages:
                break
            if url in seen:
                continue
            seen.add(url)
            page = self.read(url, domain=domain, visits=findings.visits)
            if page is not None:
                pages.append(page)

        seen_emails: set[str] = set()
        seen_phones: set[str] = set()
        for read in pages:
            for email in find_emails(read.page, domain):
                if email.value not in seen_emails:
                    seen_emails.add(email.value)
                    findings.emails.append((email, read))
            for phone in find_phones(read.page):
                if phone.value not in seen_phones:
                    seen_phones.add(phone.value)
                    findings.phones.append((phone, read))
            if is_career_url(read.page.url):
                findings.career_pages.append(read)
            if (
                read.page.has_message_form
                and is_contact_url(read.page.url)
                and domain not in SHARED_HOSTS  # there it is the form of the host
            ):
                findings.contact_forms.append(read)
            for source, boards in find_job_boards(read.page).items():
                findings.job_boards.setdefault(source, set()).update(boards)
        return findings

    def confirm_email(self, url: str, email: str) -> tuple[ReadPage, str] | None:
        """Read a page someone else reported, and return it with an excerpt if the address
        is really on it."""
        visits: list[PageVisit] = []
        read = self.read(url, domain=None, visits=visits)
        if read is None:
            return None
        excerpt = excerpt_around(read.page.text, email)
        if excerpt is None:
            mailto = f"mailto:{email}".casefold()
            if any(link.url.casefold().startswith(mailto) for link in read.page.links):
                excerpt = f"Email link (mailto: {email})"
        return (read, excerpt) if excerpt else None
