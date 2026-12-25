"""The organization copy a résumé is tailored to when no job is advertised.

A startup or a research group has no posting, so a few of its own public pages stand in for
one: the start page and up to three more about its work.

* A startup's pages may be anywhere on its own site. When its website is one page among those
  of others, as at an incubator, only that page counts.
* A group shares its host with other groups, so only pages below the group page count, plus
  the professor's official profile. A colleague's page must never end up in the copy. When the
  group page is a list of people, only the profile counts.
* When the pages say too little, the text stored with the prospect is used instead.

Page text is untrusted data: it is stored as plain text and never written to the log.
"""

from __future__ import annotations

import re
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from itertools import chain, zip_longest
from urllib.parse import urldefrag, urlsplit

import sqlalchemy as sa
from sqlalchemy.orm import Session

from prospectai.db.enums import ProspectKind, ResumeLanguage, SnapshotMethod
from prospectai.db.models import Evidence, Opportunity, Organization, PostingSnapshot, Prospect
from prospectai.schemas.direct import read_request, read_signal
from prospectai.services.direct import known_addresses, organization_label, own_evidence
from prospectai.services.direct_import import is_own_site
from prospectai.services.direct_text import POSITION_LABELS
from prospectai.services.html_extract import Page
from prospectai.services.http_client import SafeHttpClient
from prospectai.services.normalize import normalize_name, sha256_text
from prospectai.services.page_address import (
    PAGE_FILE,
    PageAddress,
    is_language_directory,
    page_address,
)
from prospectai.services.resume.contact import without_contact_details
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
# The user waits for the result, and one slow page can already take half a minute.
MAX_SECONDS = 60.0
MAX_LINKS = 2_000
MAX_LINK_TEXT = 80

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
    # Without its accent the French word for one thesis is the English "these".
    r"thesis|theses|(?:sujets?|offres?|propositions?) de these|"
    r"abschlussarbeit\w*|masterarbeit\w*|bachelorarbeit\w*|"
    r"doktorarbeit\w*|dissertation\w*",
)
_PRODUCT = re.compile(rf"\b(?:{_STARTUP_KINDS[0]})\b")
# Compared with a whole path segment or a whole link text. A page about "privacy-preserving
# learning" or a "newsletter builder" is about somebody's work.
_LOGIN = re.compile(
    # With one more word on either side, as in "wp-login.php" or "login page".
    r"(?:\w+ )?(?:log ?(?:in|on)|sign ?(?:in|up)|se connecter|anmelden|einloggen)(?: \w+)?|"
    r"(?:log ?(?:in|on)|sign ?(?:in|up)) (?:to|for|with) .+|"
    # Only alone: "image registration" is research and "accounts payable" a product.
    r"auth|sso|(?:my )?accounts?|register|registration|registrieren|connexion|anmeldung|"
    r"mon compte|mein konto"
)
_ASIDE = re.compile(
    r"(?:\w+ )?blogs?|"
    r"(?:(?:latest|company) )?news|news ?room|news(?: and)? events|neuigkeiten|aktuelles|"
    r"actualites?|magazine?s?|"
    r"press|press ?(?:room|kit|releases?)|presse|pressemitteilung(?:en)?|communiques de presse|"
    r"legal|legal (?:notices?|information|terms)|mentions legales|rechtliches|"
    r"rechtliche hinweise|imprint|impressum|disclaimer|"
    r"terms|terms (?:of (?:service|use)|(?:and )?conditions)|conditions generales(?: .+)?|agb|cgu|"
    r"cgv|nutzungsbedingungen|"
    r"cookies?|cookies? (?:policy|notice|statement|settings|preferences|richtlinien?|"
    r"einstellungen)|politique de cookies|gestion des cookies|"
    r"privacy|(?:data )?privacy (?:policy|notice|statement|settings)|"
    r"data protection (?:policy|notice)|datenschutz|"
    r"datenschutz(?:erklarung|erklaerung|hinweise?|richtlinien?|bestimmungen)|"
    r"(?:politique de )?confidentialite|protection des donnees"
)
# Below a product or solution these name whom or what it is for.
_USES = re.compile(r"legal|privacy|datenschutz")
_FILES = re.compile(
    r"\.(?:pdf|docx?|odt|pptx?|odp|xlsx?|ods|csv|txt|rtf|epub|ps|bib|ris|json|xml|rss|atom|ics|vcf|"
    r"jpe?g|png|gif|svg|webp|ico|mp[34]|m4[av]|webm|mov|avi|zip|gz|tgz|bz2|xz|7z|rar|tar|"
    r"exe|msi|dmg|pkg|apk)$",
    re.IGNORECASE,
)
# Fragments every page may have. Any other one points at a part of the page.
_PLAIN_FRAGMENTS = ("", "top", "content", "main")


# --- which pages belong to whom -------------------------------------------------------------


def _names(part: tuple[str, ...], text: str) -> list[str]:
    """The path segments and the link text, in the form the patterns are written for."""
    return [*(normalize_name(PAGE_FILE.sub("", name)) for name in part), normalize_name(text)]


@dataclass(frozen=True)
class _Site:
    """A startup's own website with its subdomains."""

    domain: str
    kinds = _STARTUP_KINDS

    def part(self, address: PageAddress) -> tuple[str, ...] | None:
        """What tells the page apart from the others here; None when it lies outside."""
        if not same_site(address.host, self.domain):
            return None
        subdomains = address.host.removesuffix(self.domain).split(".")
        return (*(name for name in subdomains if name), *address.segments)

    def skips(self, part: tuple[str, ...], text: str = "") -> bool:
        """Whether the page is known to say nothing about the work."""
        below_product = False
        for name in _names(part, text):
            is_use = below_product and _USES.fullmatch(name)
            if _LOGIN.fullmatch(name) or (_ASIDE.fullmatch(name) and not is_use):
                return True
            below_product = below_product or _PRODUCT.search(name) is not None
        return False


@dataclass(frozen=True)
class _GroupArea:
    """The page of a group, or of a startup on a shared site, and what lies in its directory."""

    page: PageAddress
    directory: tuple[str, ...] | None  # None: nothing but the page itself
    kinds = _GROUP_KINDS

    @property
    def domain(self) -> str:
        return self.page.host

    def part(self, address: PageAddress) -> tuple[str, ...] | None:
        """As for a site."""
        if address == self.page:
            return ()
        if self.directory is None or address.host != self.page.host:
            return None
        depth = len(self.directory)
        return address.segments[depth:] if address.segments[:depth] == self.directory else None

    def skips(self, part: tuple[str, ...], text: str = "") -> bool:
        """As for a site. News or privacy may be what a group works on."""
        return any(_LOGIN.fullmatch(name) for name in _names(part, text))


_Scope = _Site | _GroupArea

# "/people", "/our-team", "/mitarbeiterinnen-und-mitarbeiter", "/membres-de-l-equipe"
_STAFF = re.compile(
    r"people|persons?|personen|personnes?|staff|teams?|(?:our|the|das|unser|notre)?team|"
    r"(?:team|staff|group)?members?|mitglieder|mitarbeiter(?:in|innen)?|mitarbeitende[nr]?|"
    r"beschaftigten?|beschaeftigten?|personal|personnels?|personenverzeichnis|equipes?|membres?|"
    r"collaborateurs?|employees|faculty|colleagues|kolleg(?:en|innen|ium)|directory|annuaire|"
    r"researchers|scientists|forschende|wissenschaftler(?:in|innen)?|chercheurs?|chercheuses"
)
_BESIDE_STAFF = re.compile(
    r"our|the|us|meet|all|current|and|of|group|lab|research|academic|scientific|list|overview|"
    r"das|die|der|unser|unsere|alle|und|in|innen|gruppe|liste|ubersicht|uebersicht|"
    r"wissenschaftliche[rs]?|nos|notre|les|la|l|le|des|de|du|et"
)


def _lists_people(address: PageAddress) -> bool:
    """Whether the address is that of a list of people: "/people", but not "/people/sam-sample"."""
    if not address.segments:
        return False
    words = normalize_name(PAGE_FILE.sub("", address.segments[-1])).split()
    return any(_STAFF.fullmatch(word) for word in words) and all(
        _STAFF.fullmatch(word) or _BESIDE_STAFF.fullmatch(word) for word in words
    )


def _is_profile(url: str) -> bool:
    """Whether the page can be that of one person: also "/people?id=12" and "/people#sam"."""
    address = page_address(url)
    if address is None or not _lists_people(address):
        return address is not None
    return bool(address.query) or urlsplit(url).fragment.lower() not in _PLAIN_FRAGMENTS


def _is_shared_host(host: str, university: Organization | None) -> bool:
    """Whether this is the university's main host. Without a known host nobody can tell."""
    website = page_address(university.website_url or "") if university else None
    known = [university.domain if university else None, website.host if website else None]
    # The university may be stored with a subdomain, so a host above it is the main one too.
    return not any(known) or any(same_site(name, host) for name in known if name)


def _group_area(url: str, page: PageAddress, university: Organization | None) -> _GroupArea:
    # "/people?id=12", "/index.php?id=12" and "/#sam-sample" are one person among many, and
    # nothing in the path tells which other pages are theirs.
    if page.query or urlsplit(url).fragment.lower() not in _PLAIN_FRAGMENTS:
        return _GroupArea(page, None)
    if not page.segments:
        return _GroupArea(page, None if _is_shared_host(page.host, university) else ())
    # A page such as "/people/sam-sample.html" lies among those of colleagues, so only
    # "/people/sam-sample/" is its own.
    *above, name = page.segments
    directory = (*above, PAGE_FILE.sub("", name))
    is_language = not above and is_language_directory(directory[0])
    if is_language and _is_shared_host(page.host, university):
        return _GroupArea(page, None)
    return _GroupArea(page, directory)


# --- choosing and reading pages -------------------------------------------------------------


def _candidates(page: Page, scope: _Scope) -> list[str]:
    """Links worth reading: the best one of every kind first, then the second best."""
    patterns = [re.compile(rf"\b(?:{kind})\b") for kind in scope.kinds]
    found: list[list[tuple[int, int, str]]] = [[] for _ in patterns]
    listed: set[PageAddress] = set()
    for link in page.links[:MAX_LINKS]:
        address = page_address(link.url)
        part = scope.part(address) if address else None
        if address is None or part is None or address in listed:
            continue
        text = link.text[:MAX_LINK_TEXT]
        if (part and _FILES.search(part[-1])) or scope.skips(part, text):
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
    clock: Callable[[], float]
    pages: dict[PageAddress, tuple[str, str]] = field(default_factory=dict)
    seen: set[PageAddress] = field(default_factory=set)

    def __post_init__(self) -> None:
        self.deadline = self.clock() + MAX_SECONDS

    def read(self, url: str, domain: str, accepts: Callable[[PageAddress], bool]) -> Page | None:
        """The page, or None when it cannot be read or a redirect ended somewhere else."""
        address = page_address(url)
        if address is None or self.clock() >= self.deadline:
            return None
        self.seen.add(address)
        read = self.reader.read(url, domain=domain, visits=[])
        final = page_address(read.page.url) if read else None
        if read is None or final is None or not accepts(final):
            return None
        self.seen.add(final)
        text = _plain_text(read.page.text)
        # Some sites answer every address with the same page.
        known = final in self.pages or any(text == other for _, other in self.pages.values())
        if text and not known:
            self.pages[final] = (read.page.url, text)
        return read.page


def _read_pages(
    collector: _Collector, start: str, scope: _Scope, profile: str | None = None
) -> list[tuple[str, str]]:
    """Address and text of each page. The profile comes before the links, so that three pages
    about the group cannot push the professor out of the copy."""
    home = page_address(start)

    def accepts(address: PageAddress) -> bool:
        part = scope.part(address)
        return address == home or (part is not None and not scope.skips(part))

    first = collector.read(start, scope.domain, accepts)
    own = page_address(profile) if profile else None
    if profile and own is not None and own not in collector.seen:
        collector.read(profile, own.host, lambda address: address == own)
    tries = 0
    for url in _candidates(first, scope) if first else []:
        if len(collector.pages) >= MAX_PAGES or tries >= MAX_TRIES:
            break
        # Seen meanwhile, when a redirect of another link led there.
        if page_address(url) not in collector.seen:
            tries += 1
            collector.read(url, scope.domain, accepts)
    return list(collector.pages.values())


def _start_url(
    prospect: Prospect, opportunity: Opportunity, organization: Organization
) -> str | None:
    """The organization's page, or the one stored with the opportunity if that is unusable."""
    for url in (organization.website_url, opportunity.url):
        address = page_address(url) if url else None
        if address is None:
            continue
        # A group has no domain of its own.
        if prospect.kind == ProspectKind.PROFESSOR or not organization.domain:
            return url
        if same_site(address.host, organization.domain):
            return url
    return None


def _organization_pages(
    collector: _Collector,
    prospect: Prospect,
    opportunity: Opportunity,
    organization: Organization,
    start: str,
) -> list[tuple[str, str]]:
    address = page_address(start)
    if address is None:
        return []
    if prospect.kind == ProspectKind.PROFESSOR:
        # The opportunity of a professor is stored with the official profile.
        profile = opportunity.url if _is_profile(opportunity.url or "") else None
        if _lists_people(address):
            # It says what each of the colleagues does, and below it are their pages.
            page = page_address(profile) if profile else None
            return _read_pages(collector, profile, _GroupArea(page, None)) if page else []
        area = _group_area(start, address, organization.parent)
        return _read_pages(collector, start, area, profile)
    if not is_own_site(organization.name, start):
        return _read_pages(collector, start, _GroupArea(address, None))
    return _read_pages(collector, start, _Site(organization.domain or address.host))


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
    """What is stored about this startup or group itself."""
    signal = read_signal(opportunity)
    excerpts = session.scalars(
        sa.select(Evidence.excerpt).where(own_evidence(prospect)).order_by(Evidence.id)
    )
    parts = (
        opportunity.description,
        organization.description,
        signal.title if signal else opportunity.title,
        *excerpts,
    )
    if prospect.kind == ProspectKind.PROFESSOR:
        # A page of the university can show the addresses of everybody who works there.
        known = known_addresses(session, prospect)
        parts = tuple(without_contact_details(part, known) for part in parts if part)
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
    clock: Callable[[], float] = time.monotonic,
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
        start = _start_url(prospect, opportunity, organization)
        pages: list[tuple[str, str]] = []
        if start and not is_demo:
            collector = _Collector(WebsiteReader(http, robots), clock)
            pages = _organization_pages(collector, prospect, opportunity, organization, start)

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
