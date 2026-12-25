"""Read published contact details from an HTML page, with the text around each one.

Pages are untrusted: they are parsed as data with the standard library parser, scripts and
styles are ignored, nothing is executed, and only short excerpts are kept as evidence.
Input and output sizes are capped and every regular expression is bounded, so a hostile
page cannot make parsing take long.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import parse_qsl, unquote, urljoin, urlsplit

from prospectai.services.normalize import (
    clean_text,
    is_free_mail_domain,
    is_valid_email,
    normalize_name,
    phone_digits,
)
from prospectai.services.page_address import PAGE_FILE, is_language_directory, page_address

SKIP_TAGS = {"script", "style", "noscript", "template", "svg"}
BLOCK_TAGS = {
    "p", "div", "li", "ul", "ol", "br", "tr", "td", "th", "table", "section", "article",
    "header", "footer", "h1", "h2", "h3", "h4", "h5", "h6", "address", "dd", "dt", "nav",
}  # fmt: skip
EXCERPT_RADIUS = 120
MAX_TEXT_CHARS = 400_000
# HTML handed to the parser. Lower than the fetch limit: before Python 3.12.11 / 3.13.5 the
# standard library parser has slow paths (CVE-2025-6069), so the input stays small.
MAX_HTML_CHARS = 1_000_000
# HTMLParser.close() is quadratic (or worse) on a long unfinished construct such as an
# unclosed tag at the end of the page, so it is only called when the rest is short.
MAX_UNPARSED_TAIL = 1024
# Text areas that no visitor writes in: captchas and traps for spam programs add them to forms
# of every kind.
NOT_A_MESSAGE = frozenset({"g-recaptcha-response", "h-captcha-response", "ak_hp_textarea"})

logger = logging.getLogger(__name__)

# Bounded on purpose: the local part has at most 64 characters, every domain label at most
# 63, and a match cannot start inside a run of address characters, so a long run without
# an "@" is scanned once instead of once per starting position.
EMAIL_IN_TEXT = re.compile(
    r"(?<![\w.%+'-])[A-Za-z0-9._%+'-]{1,64}"
    r"@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63})*\.[A-Za-z]{2,63}"
)
PHONE_LABEL = re.compile(
    r"(?:tel(?:ephone|efon|éfono)?|t[ée]l[ée]phone|phone|fon|switchboard|zentrale)\.?\s*[:.]?\s*"
    r"(\+?\(?\d[\d\s()./-]{6,20}\d)",
    re.IGNORECASE,
)
MOBILE_WORDS = re.compile(r"mobil|mobile|cell|handy|portable|gsm|whatsapp", re.IGNORECASE)

# Role mailboxes: published for the organization rather than for one person.
ROLE_LOCAL_PARTS = frozenset(
    {
        "info",
        "information",
        "contact",
        "contacts",
        "hello",
        "hi",
        "office",
        "mail",
        "team",
        "jobs",
        "job",
        "careers",
        "career",
        "recruiting",
        "recruitment",
        "recruit",
        "hr",
        "people",
        "talent",
        "apply",
        "applications",
        "bewerbung",
        "bewerbungen",
        "karriere",
        "jobs-de",
        "sales",
        "business",
        "bd",
        "partners",
        "partnerships",
        "press",
        "media",
        "presse",
        "kontakt",
        "contacto",
        "contatto",
        "bonjour",
        "accueil",
        "secretariat",
        "sekretariat",
        "empfang",
        "reception",
        "enquiries",
        "inquiries",
        "enquiry",
        "inquiry",
        "support",
        "service",
        "services",
        "hallo",
        "welcome",
        "emploi",
        "emplois",
        "recrutement",
        "vacatures",
        "werken",
        "solliciteren",
    }
)
# Mailboxes that are not a way to reach anyone for work.
IGNORED_LOCAL_PARTS = frozenset(
    {
        "noreply",
        "no-reply",
        "donotreply",
        "do-not-reply",
        "postmaster",
        "abuse",
        "webmaster",
        "hostmaster",
        "privacy",
        "datenschutz",
        "dpo",
        "gdpr",
        "rgpd",
        "unsubscribe",
        "bounce",
        "bounces",
        "mailer-daemon",
        "security",
    }
)

# Mobile number prefixes in some European numbering plans. Numbers that look like mobile
# numbers are skipped, because they may be private. This is a heuristic, not a guarantee.
MOBILE_PREFIXES = (
    "+4915", "+4916", "+4917", "+336", "+337", "+447", "+316", "+324", "+346", "+347",
    "+393", "+3538", "+436", "+4175", "+4176", "+4177", "+4178", "+4179", "+3519",
    "+467", "+479", "+454", "+455",
    "+352621", "+352661", "+352671", "+352691",  # privacy-audit: allow (prefixes only)
)  # fmt: skip

ATS_PATTERNS = {
    "greenhouse": re.compile(
        r"^https://(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board\?for=)?"
        r"([A-Za-z0-9_-]{2,80})",
        re.IGNORECASE,
    ),
    "lever": re.compile(r"^https://jobs(?:\.eu)?\.lever\.co/([A-Za-z0-9_-]{2,80})", re.IGNORECASE),
}


@dataclass
class Link:
    url: str
    text: str


@dataclass
class Page:
    url: str
    title: str
    text: str
    links: list[Link] = field(default_factory=list)
    # A form to write a message in. Forms for a newsletter or a search have no text area.
    has_message_form: bool = False


@dataclass(frozen=True)
class FoundEmail:
    value: str
    role: bool
    excerpt: str


@dataclass(frozen=True)
class FoundPhone:
    value: str
    excerpt: str


class _PageParser(HTMLParser):
    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.parts: list[str] = []
        self.size = 0
        self.links: list[Link] = []
        self.title_parts: list[str] = []
        self._skip = 0
        self._in_title = False
        self._href: str | None = None
        self._link_text: list[str] = []
        self._in_form = False
        self.has_message_form = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in SKIP_TAGS:
            self._skip += 1
        if tag == "title":
            self._in_title = True
        if tag in BLOCK_TAGS:
            self.parts.append("\n")
        if tag == "a":
            href = dict(attrs).get("href")
            self._href = href.strip() if href else None
            self._link_text = []
        if tag == "form":
            self._in_form = True
        if tag == "textarea" and self._in_form and not self._skip:
            self.has_message_form |= dict(attrs).get("name") not in NOT_A_MESSAGE

    def handle_endtag(self, tag: str) -> None:
        if tag in SKIP_TAGS and self._skip:
            self._skip -= 1
        if tag == "title":
            self._in_title = False
        if tag == "form":
            self._in_form = False
        if tag in BLOCK_TAGS:
            self.parts.append("\n")
        if tag == "a" and self._href is not None:
            href = self._href
            if not href.lower().startswith(("javascript:", "data:")):
                url = (
                    href
                    if href.lower().startswith(("mailto:", "tel:"))
                    else urljoin(self.base_url, href)
                )
                self.links.append(Link(url=url, text=clean_text(" ".join(self._link_text))))
            self._href = None

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)
            return
        if self._skip or self.size >= MAX_TEXT_CHARS:
            return
        data = data[: MAX_TEXT_CHARS - self.size]
        self.parts.append(data)
        self.size += len(data)
        if self._href is not None:
            self._link_text.append(data)


def parse_page(html: str, url: str) -> Page:
    parser = _PageParser(url)
    try:
        parser.feed(html[:MAX_HTML_CHARS])
        # What is left is an unfinished construct at the end (or text waiting for more
        # input). Closing finishes it; skip that when it is long and starts with markup.
        tail = parser.rawdata
        if len(tail) <= MAX_UNPARSED_TAIL or not tail.startswith("<"):
            parser.close()
    except Exception:
        # The parser fails on some malformed markup (on Python 3.12.1, "<![ " raises
        # AssertionError). Keep the text read so far.
        logger.debug("The HTML parser stopped early.", exc_info=True)
    raw_lines = "".join(parser.parts).split("\n")
    lines = (re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in raw_lines)
    text = "\n".join(line for line in lines if line)
    title = clean_text(" ".join(parser.title_parts))[:300]
    return Page(
        url=url,
        title=title,
        text=text,
        links=parser.links,
        has_message_form=parser.has_message_form,
    )


def excerpt_around(text: str, needle: str, radius: int = EXCERPT_RADIUS) -> str | None:
    index = text.casefold().find(needle.casefold())
    if index < 0:
        return None
    start, end = max(0, index - radius), min(len(text), index + len(needle) + radius)
    # Do not cut words in half at either end.
    if start:
        space = text.find(" ", start, index)
        start = space + 1 if space >= 0 else start
    if end < len(text):
        space = text.rfind(" ", index + len(needle), end)
        end = space if space >= 0 else end
    snippet = text[start:end].replace("\n", " · ")
    return ("…" if start else "") + snippet.strip() + ("…" if end < len(text) else "")


def _same_site(email_domain: str, site_domain: str) -> bool:
    email_domain, site_domain = email_domain.lower(), site_domain.lower()
    return email_domain == site_domain or email_domain.endswith("." + site_domain)


def find_emails(page: Page, site_domain: str) -> list[FoundEmail]:
    """Emails on the organization's own domain, published on the page."""
    candidates: dict[str, str | None] = {}
    for link in page.links:
        if link.url.lower().startswith("mailto:"):
            address = unquote(link.url[7:].split("?", 1)[0]).strip()
            candidates.setdefault(address.lower(), link.text or None)
    for match in EMAIL_IN_TEXT.finditer(page.text):
        candidates.setdefault(match.group(0).lower(), None)

    found = []
    for address, link_text in candidates.items():
        if not is_valid_email(address):
            continue
        local, _, domain = address.partition("@")
        if not _same_site(domain, site_domain) or is_free_mail_domain(domain):
            continue
        if local in IGNORED_LOCAL_PARTS:
            continue
        excerpt = excerpt_around(page.text, address)
        if excerpt is None:
            # Only linked: record the link text and the address the link points to.
            excerpt = f"{link_text or 'Email link'} (mailto: {address})"
        role = local in ROLE_LOCAL_PARTS or local.split(".")[0] in ROLE_LOCAL_PARTS
        found.append(FoundEmail(value=address, role=role, excerpt=excerpt))
    return found


def _looks_mobile(number: str, context: str) -> bool:
    digits = phone_digits(number)
    international = (
        "+" + digits[2:]
        if digits.startswith("00")
        else ("+" + digits if number.strip().startswith("+") else None)
    )
    if international and international.startswith(MOBILE_PREFIXES):
        return True
    return bool(MOBILE_WORDS.search(context))


def find_phones(page: Page) -> list[FoundPhone]:
    """Business phone numbers from tel: links and labelled text. Mobile numbers are skipped."""
    found: dict[str, FoundPhone] = {}

    def add(number: str, context: str, shown_as: str | None = None) -> None:
        number = clean_text(number)
        digits = phone_digits(number)
        if not 7 <= len(digits) <= 15 or _looks_mobile(number, context):
            return
        excerpt = (
            excerpt_around(page.text, number)
            or (excerpt_around(page.text, shown_as) if shown_as else None)
            or context
            or number
        )
        found.setdefault(digits[-9:], FoundPhone(value=number, excerpt=excerpt[:400]))

    for link in page.links:
        if link.url.lower().startswith("tel:"):
            number = unquote(link.url[4:]).strip()
            # The page text shows the link text (often formatted differently from the href).
            add(number, _line_before(page.text, link.text), shown_as=link.text or None)
    for match in PHONE_LABEL.finditer(page.text):
        # The label in front of the number, on the same line, decides whether it is mobile.
        line_start = page.text.rfind("\n", 0, match.start()) + 1
        add(match.group(1), page.text[max(line_start, match.start() - 40) : match.start(1)])
    return list(found.values())


def _line_before(text: str, shown: str) -> str:
    """The text in front of a phone link on the same line, e.g. "Mobile:" or "Phone:"."""
    index = text.find(shown) if shown else -1
    if index < 0:
        return shown
    line_start = text.rfind("\n", 0, index) + 1
    return text[max(line_start, index - 40) : index + len(shown)]


def find_job_boards(page: Page) -> dict[str, set[str]]:
    """Greenhouse board tokens and Lever site names linked from the page."""
    boards: dict[str, set[str]] = {}
    for link in page.links:
        for source, pattern in ATS_PATTERNS.items():
            match = pattern.match(link.url)
            if match:
                boards.setdefault(source, set()).add(match.group(1).lower())
    return boards


CONTACT_PAGE_WORDS = re.compile(
    r"contact|kontakt|impressum|imprint|legal-notice|mentions-legales|about|ueber-uns|"
    r"uber-uns|over-ons|qui-sommes|team|people|careers?|jobs?|karriere|vacatures|"
    r"emplois?|recrutement|join|work-with-us|werken-bij",
    re.IGNORECASE,
)
CAREER_WORDS = re.compile(
    r"careers?|jobs?|karriere|vacatures|emplois?|recrutement|join-us|work-with-us|werken-bij",
    re.IGNORECASE,
)


def candidate_pages(page: Page, site_domain: str, limit: int) -> list[str]:
    """Links on the same site that usually carry contact details, best first."""
    scored: dict[str, int] = {}
    for link in page.links:
        parts = urlsplit(link.url)
        host = (parts.hostname or "").lower()
        if parts.scheme not in ("http", "https") or not _same_site(
            host.removeprefix("www."), site_domain
        ):
            continue
        path = parts.path.lower()
        if re.search(r"\.(pdf|jpe?g|png|gif|zip|docx?|xlsx?)$", path):
            continue
        haystack = f"{path} {link.text}"
        if not CONTACT_PAGE_WORDS.search(haystack):
            continue
        score = 0 if re.search(r"contact|kontakt|impressum|imprint|mentions", haystack, re.I) else 1
        url = parts._replace(fragment="").geturl()
        scored[url] = min(score, scored.get(url, score))
    return [url for url, _ in sorted(scored.items(), key=lambda item: item[1])][:limit]


def is_career_url(url: str) -> bool:
    return bool(CAREER_WORDS.search(urlsplit(url).path))


# What the addresses of an overview consist of: "/careers/open-positions", "/jobs/all".
_OVERVIEW = re.compile(
    r"careers?|jobs?|vacatures?|vacanc(?:y|ies)|recruit(?:ment|ing)|hiring|join|work|with|at|us|our|"
    r"the|and|for|all|open|current|new|available|openings?|positions?|roles?|opportunit(?:y|ies)|"
    r"offers?|benefits?|culture|faq|engineering|"
    r"list|listings?|search|find|browse|overview|home|teams?|departments?|locations?|contact|"
    r"apply|applications?|how|to|spontaneous|unsolicited|speculative|internships|students?|"
    r"graduates?|werken|bij|karriere|stellen?|offene|freie|alle|aktuelle|stellenangebote?|"
    r"stellenanzeigen|positionen|vakanzen|"
    r"stellenausschreibungen|jobangebote|jobborse|jobboerse|ubersicht|uebersicht|kontakt|bewerben|"
    r"bewerbung|initiativbewerbung|initiativ|praktikum|praktika|studierende|und|fur|fuer|"
    r"emplois?|recrutement|carrieres?|offres?|postes?|ouverts?|a|d|de|des|les|nos|nous|et|pourvoir|"
    r"rejoindre|rejoignez|postuler|candidatures?|spontanees?|stages?"
)
# "/careers/life-at-acme": whatever follows is the name of the company.
_WORK_THERE = re.compile(r"(?:life|working|work|arbeiten) (?:at|bei) .+")
_ONE_JOB = {"job", "emploi", "vacature"}
# What the first part must name to be that of one job, because "/jobs-acme" is not.
_PROFESSION = re.compile(
    r"\w*(?:engineers?|developers?|scientists?|designers?|managers?|architects?|analysts?|"
    r"administrators?|consultants?|researchers?|technicians?|testers?|entwickler(?:in)?|"
    r"ingenieur(?:in|e)?|informatiker(?:in)?|berater(?:in)?|architekt(?:in)?|leiter(?:in)?|"
    r"administrator(?:in)?|mitarbeiter(?:in)?|techniker(?:in)?|werkstudent(?:in)?|"
    r"developpeu(?:r|se)|concepteur|chercheu(?:r|se)|technicien(?:ne)?|analyste)"
)
# "/careers-for-developers" and "/karriere-als-entwickler" speak to all of them.
_FOR_WHOM = {"for", "as", "fur", "fuer", "als", "pour"}
_JOB_PARAMETER = re.compile(
    r"id|(?:gh_)?jid|\w*(?:job|position|posting|vacancy|stelle|offre|offer|requisition)"
    r"[_-]?(?:id|nr|no|number|key|slug)?",
    re.IGNORECASE,
)


def is_advert_url(url: str) -> bool:
    """Whether a career page is that of one advertised job: "/careers/backend-engineer".

    The general one is at "/careers", or at an address that says so: "/careers/open-positions".
    """
    page = page_address(url)
    if page is None:
        return False
    if any(value and _JOB_PARAMETER.fullmatch(name) for name, value in parse_qsl(page.query)):
        return True
    names = [normalize_name(PAGE_FILE.sub("", segment)).split() for segment in page.segments]
    start = next((i for i, part in enumerate(page.segments) if CAREER_WORDS.search(part)), None)
    if start is None:
        return False
    # "/job-backend-engineer" and "/jobs-backend-engineer", but not "/jobs-at-acme".
    first = names[start]
    is_one = not _ONE_JOB.isdisjoint(first) or (
        _FOR_WHOM.isdisjoint(first) and any(map(_PROFESSION.fullmatch, first))
    )
    below = [
        word
        for segment, words in zip(page.segments[start + 1 :], names[start + 1 :], strict=True)
        if not is_language_directory(segment) and not _WORK_THERE.fullmatch(" ".join(words))
        for word in words
    ]
    return any(not _OVERVIEW.fullmatch(word) for word in (*(first if is_one else ()), *below))


def is_contact_url(url: str) -> bool:
    """Only the path counts: "/contact-us", "/kontakt" or "/nous-contacter"."""
    return bool(re.search(r"contact|kontakt", urlsplit(url).path, re.IGNORECASE))
