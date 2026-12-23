"""The organization copy a résumé is tailored to when no job is advertised.

A startup or a research group has no posting, so a few of its own public pages stand in for
one: the start page and up to three more about its work.

* A startup's pages may be anywhere on its own site.
* A group shares its host with other groups, so only pages below the group page count, plus
  the professor's official profile. A colleague's page must never end up in the copy.
* When the pages say too little, the text stored with the prospect is used instead.

Page text is untrusted data: it is stored as plain text and never written to the log.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from itertools import chain, zip_longest
from urllib.parse import unquote, urldefrag, urlsplit

import sqlalchemy as sa
from sqlalchemy.orm import Session

from prospectai.db.enums import ProspectKind, ResumeLanguage, SnapshotMethod
from prospectai.db.models import Evidence, Opportunity, Organization, PostingSnapshot, Prospect
from prospectai.schemas.direct import read_request, read_signal
from prospectai.services.direct import organization_label
from prospectai.services.direct_text import POSITION_LABELS
from prospectai.services.html_extract import Page
from prospectai.services.http_client import SafeHttpClient
from prospectai.services.normalize import domain_of, normalize_name, normalize_url, sha256_text
from prospectai.services.resume.postings import PostingError
from prospectai.services.resume.requirements import detect_language
from prospectai.services.robots import RobotsCache
from prospectai.services.sources.websites import WebsiteReader, same_site

MAX_PAGES = 4
MAX_PAGE_CHARS = 8_000
MIN_TOTAL_CHARS = 200
# Pages tried after the start page. Some fail or repeat another one, but a site full of
# broken links must not be walked through.
MAX_TRIES = 6
MAX_LINKS = 2_000
MAX_URL_CHARS = 2_048
MAX_LINK_TEXT = 80
MAX_DECODING = 4

# Matched against names in the form of `normalize_name`: lower case, no accents, no punctuation.
# One pattern per kind of page, the most telling kind first.
_STARTUP_KINDS = (
    r"products?|produkt(?!ion|iv)\w*|produits?|platforms?|plattform\w*|plateformes?|"
    r"solutions?|losung\w*|loesung\w*",
    r"tech|technolog\w*|technik|engineering|entwicklung|ingenierie",
    r"about(?:us)?|(?:uber|ueber) uns|a propos|qui sommes nous|company|unternehmen|entreprise",
    r"careers?|jobs?|karriere|carrieres?|stellenangebote|emplois?|recrutement",
)
_GROUP_KINDS = (
    r"research|forschung\w*|recherches?",
    r"projects?|projekt\w*|projets?",
    r"publications?|publikation\w*|veroffentlichung\w*|veroeffentlichung\w*",
    r"thesis|theses|these|abschlussarbeit\w*|masterarbeit\w*|bachelorarbeit\w*|"
    r"doktorarbeit\w*|dissertation\w*",
)
_SKIPPED = re.compile(
    r"\b(?:log ?in|sign ?(?:in|up)|anmeld\w*|einloggen|connexion|blogs?|news\w*|neuigkeiten|"
    r"aktuelles|actualites?|press|presse\w*|legal|rechtliches|imprint|impressum|"
    r"mentions legales|terms|agb|cgu|cgv|cookies?|privacy|datenschutz\w*|confidentialite)\b"
)
_FILES = re.compile(
    r"\.(?:pdf|docx?|odt|pptx?|odp|xlsx?|ods|csv|txt|rtf|epub|ps|bib|ris|json|xml|rss|atom|ics|vcf|"
    r"jpe?g|png|gif|svg|webp|ico|mp[34]|m4[av]|webm|mov|avi|zip|gz|tgz|bz2|xz|7z|rar|tar|"
    r"exe|msi|dmg|pkg|apk)$",
    re.IGNORECASE,
)
# Only known extensions: the last part of "/people/sam.sample" is a name.
_PAGE_EXTENSION = r"\.(?:[xs]?html?|php\d?|phtml|aspx?|jspx?|jsf|cfm|cgi|pl|do)"
_PAGE_FILE = re.compile(rf"{_PAGE_EXTENSION}$", re.IGNORECASE)
_INDEX_FILE = re.compile(
    rf"(?:index|default|home)(?:[._-][a-z]{{2}})?{_PAGE_EXTENSION}", re.IGNORECASE
)


# --- which pages belong to whom -------------------------------------------------------------


@dataclass(frozen=True)
class _Address:
    """What decides which page a URL is, however it is written."""

    host: str
    segments: tuple[str, ...]  # without an index file, which is the page of its directory
    query: str


def _address(url: str) -> _Address | None:
    """None for anything that is not a plain web address.

    Servers and proxies disagree about "..", encoded or not, so a path that still has it is
    refused instead of resolved. Relative links were already resolved when the page was parsed.
    """
    if len(url) > MAX_URL_CHARS:
        return None
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").rstrip(".")
        query = urlsplit(normalize_url(url)).query
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not host:
        return None
    path = parts.path
    for _ in range(MAX_DECODING):
        path = unquote(path)
    if unquote(path) != path:
        return None
    segments = [part for part in re.split(r"[/\\]+", path) if part.strip() not in ("", ".")]
    if any(part.strip().startswith("..") for part in segments):
        return None
    if segments and _INDEX_FILE.fullmatch(segments[-1]):
        segments.pop()
    return _Address(host, tuple(segments), query)


@dataclass(frozen=True)
class _Site:
    """A startup's own website with its subdomains."""

    domain: str

    def part(self, address: _Address) -> tuple[str, ...] | None:
        """What tells the page apart from the others here; None when it lies outside."""
        if not same_site(address.host, self.domain):
            return None
        subdomain = address.host.removeprefix("www.").removesuffix(self.domain)
        return (subdomain, *address.segments)


@dataclass(frozen=True)
class _GroupArea:
    """A group page and what lies in its directory on the same host."""

    page: _Address
    directory: tuple[str, ...] | None  # None: nothing but the page itself

    def part(self, address: _Address) -> tuple[str, ...] | None:
        """As for a site."""
        if address == self.page:
            return ()
        if self.directory is None or address.host != self.page.host:
            return None
        depth = len(self.directory)
        if address.segments[:depth] != self.directory:
            return None
        # "/groups?id=12" is this group, so "/groups?id=13" is another one.
        if depth and self.page.query and address.segments == self.page.segments:
            return None
        return address.segments[depth:]


def _group_area(page: _Address, university: Organization | None) -> _GroupArea:
    if page.segments:
        # A page such as "/people/sam-sample.html" lies among those of colleagues, so only
        # "/people/sam-sample/" is its own.
        *above, name = page.segments
        return _GroupArea(page, (*above, _PAGE_FILE.sub("", name)))
    main_host = university.domain if university else None
    if not main_host and university and university.website_url:
        main_host = domain_of(university.website_url)
    # The root of the university's website is everybody's, and so may be any other root when
    # the university is not known.
    if not main_host or page.host.removeprefix("www.") == main_host.removeprefix("www."):
        return _GroupArea(page, None)
    return _GroupArea(page, ())


# --- choosing and reading pages -------------------------------------------------------------


def _is_skipped(part: tuple[str, ...], text: str = "") -> bool:
    if part and _FILES.search(part[-1]):
        return True
    return any(_SKIPPED.search(normalize_name(words)) for words in (" ".join(part), text))


def _candidates(
    page: Page, scope: _Site | _GroupArea, kinds: tuple[str, ...], seen: set[_Address]
) -> list[str]:
    """Links worth reading: the best one of every kind first, then the second best."""
    patterns = [re.compile(rf"\b(?:{kind})\b") for kind in kinds]
    found: list[list[tuple[int, int, str]]] = [[] for _ in kinds]
    listed = set(seen)
    for link in page.links[:MAX_LINKS]:
        address = _address(link.url)
        part = scope.part(address) if address else None
        text = link.text[:MAX_LINK_TEXT]
        if address in listed or part is None or _is_skipped(part, text):
            continue
        # The path says more reliably than the link text what a page is about, and a page
        # high up in the site is an overview.
        for rank, words in enumerate((normalize_name(" ".join(part)), normalize_name(text))):
            kind = next((i for i, pattern in enumerate(patterns) if pattern.search(words)), None)
            if kind is not None:
                found[kind].append((rank, len(part), urldefrag(link.url).url))
                listed.add(address)
                break
    ordered = [[url for *_, url in sorted(links, key=lambda link: link[:2])] for links in found]
    return [url for url in chain.from_iterable(zip_longest(*ordered)) if url is not None]


@dataclass
class _Collector:
    """Reads pages one by one and keeps the text of those that may be used."""

    reader: WebsiteReader
    domain: str | None  # redirects may lead anywhere on it; None: on the host of each page
    pages: list[tuple[str, str]] = field(default_factory=list)
    seen: set[_Address] = field(default_factory=set)

    def read(self, url: str, accepts: Callable[[_Address], bool]) -> Page | None:
        """The page, or None when it cannot be read or a redirect ended somewhere else."""
        address = _address(url)
        if address is None:
            return None
        self.seen.add(address)
        domain = self.domain or address.host.removeprefix("www.")
        read = self.reader.read(url, domain=domain, visits=[])
        final = _address(read.page.url) if read else None
        if read is None or final is None or not accepts(final):
            return None
        self.seen.add(final)
        text = _plain_text(read.page.text)
        # Some sites answer every address with the same page.
        if text and all(text != other for _, other in self.pages):
            self.pages.append((read.page.url, text))
        return read.page


def _read_pages(
    reader: WebsiteReader,
    start: str,
    scope: _Site | _GroupArea,
    kinds: tuple[str, ...],
    profile: str | None = None,
) -> list[tuple[str, str]]:
    """Address and text of each page. The profile comes before the links, so that three pages
    about the group cannot push the professor out of the copy."""
    collector = _Collector(reader, scope.domain if isinstance(scope, _Site) else None)
    first = collector.read(start, lambda address: scope.part(address) is not None)
    own = _address(profile) if profile else None
    if profile and own is not None and own not in collector.seen:
        collector.read(profile, lambda address: address == own)
    if first is None:
        return collector.pages

    def accepts(address: _Address) -> bool:
        part = scope.part(address)
        return part is not None and not _is_skipped(part)

    for url in _candidates(first, scope, kinds, collector.seen)[:MAX_TRIES]:
        if len(collector.pages) >= MAX_PAGES:
            break
        collector.read(url, accepts)
    return collector.pages


def _organization_pages(
    reader: WebsiteReader, prospect: Prospect, organization: Organization, start: str | None
) -> list[tuple[str, str]]:
    address = _address(start) if start else None
    if start is None or address is None:
        return []
    if prospect.kind == ProspectKind.PROFESSOR:
        area = _group_area(address, organization.parent)
        # The opportunity of a professor is stored with the official profile.
        profile = prospect.opportunity.url if prospect.opportunity else None
        return _read_pages(reader, start, area, _GROUP_KINDS, profile)
    site = _Site(organization.domain or address.host.removeprefix("www."))
    if site.part(address) is None:
        return []
    return _read_pages(reader, start, site, _STARTUP_KINDS)


# --- the copy -------------------------------------------------------------------------------


def _plain_text(text: str) -> str:
    """Lines of printable text, cut at the limit for one page."""
    lines = []
    for line in text.split("\n"):
        # Invisible format characters such as soft hyphens stand inside words.
        visible = (ch for ch in line if unicodedata.category(ch) != "Cf")
        cleaned = "".join(" " if unicodedata.category(ch)[0] == "C" else ch for ch in visible)
        lines.append(" ".join(cleaned.split()))
    return "\n".join(line for line in lines if line)[:MAX_PAGE_CHARS].rstrip()


def _stored_text(
    session: Session, prospect: Prospect, opportunity: Opportunity, organization: Organization
) -> str:
    """What is stored about this startup or group itself.

    Evidence of people and addresses is left out: it says nothing about the work. Evidence that
    belongs only to an organization is left out too, because a university's covers every group.
    """
    signal = read_signal(opportunity)
    excerpts = session.scalars(
        sa.select(Evidence.excerpt)
        .where(
            sa.or_(Evidence.opportunity_id == opportunity.id, Evidence.prospect_id == prospect.id),
            Evidence.contact_id.is_(None),
            Evidence.contact_channel_id.is_(None),
        )
        .order_by(Evidence.id)
    )
    parts = (
        opportunity.description,
        organization.description,
        signal.title if signal else opportunity.title,
        *excerpts,
    )
    texts = dict.fromkeys(_plain_text(part) for part in parts if part)
    return "\n\n".join(text for text in texts if text)[:MAX_PAGE_CHARS].rstrip()


def newest_copy(session: Session, opportunity_id: int) -> PostingSnapshot | None:
    return session.scalars(
        sa.select(PostingSnapshot)
        .where(PostingSnapshot.opportunity_id == opportunity_id)
        .order_by(PostingSnapshot.fetched_at.desc(), PostingSnapshot.id.desc())
        .limit(1)
    ).first()


def direct_language(session: Session, opportunity_id: int) -> ResumeLanguage:
    copy = newest_copy(session, opportunity_id)
    return detect_language(copy.text) if copy else ResumeLanguage.EN


def organization_copy(
    session: Session,
    http: SafeHttpClient,
    robots: RobotsCache,
    prospect: Prospect,
    *,
    now: datetime,
) -> PostingSnapshot:
    """Read the organization's pages and store them, or reuse the newest copy if it is the same.

    Raises PostingError when too little is known. Does not commit.
    """
    # Reading pages takes seconds. A flush before it would lock the database for that long.
    with session.no_autoflush:
        organization, opportunity = prospect.organization, prospect.opportunity
        if organization is None or opportunity is None:
            raise PostingError(_too_little("this organization"))
        label = organization_label(organization)
        # Demo organizations are fictional: no request ever leaves for them.
        is_demo = prospect.is_demo or opportunity.is_demo
        start = organization.website_url or opportunity.url
        reader = WebsiteReader(http, robots)
        pages = [] if is_demo else _organization_pages(reader, prospect, organization, start)

    if sum(len(text) for _, text in pages) >= MIN_TOTAL_CHARS:
        method = SnapshotMethod.ORGANIZATION_PAGES
        blocks = [f"URL: {url}\n{text}" for url, text in pages]
    else:
        method = SnapshotMethod.STORED
        blocks = [_stored_text(session, prospect, opportunity, organization)]
        if len(blocks[0]) < MIN_TOTAL_CHARS:
            raise PostingError(_too_little(label))

    request = read_request(prospect)
    header = [f"Organization: {label}", f"URL: {start or ''}"]
    if request is not None:
        header.append(f"Position wanted: {POSITION_LABELS[request.position]}")
    text = "\n\n".join(["\n".join(header), *blocks])
    digest = sha256_text(text)

    newest = newest_copy(session, opportunity.id)
    if newest is not None and newest.sha256 == digest:
        newest.fetched_at = now
        session.flush()
        return newest
    snapshot = PostingSnapshot(
        opportunity_id=opportunity.id,
        method=method,
        text=text,
        sha256=digest,
        fetched_at=now,
        is_demo=is_demo,
    )
    session.add(snapshot)
    session.flush()
    return snapshot


def _too_little(label: str) -> str:
    return f"Too little is published about {label} to tailor a résumé."
