"""Normalization used for validation and deduplication.

Everything here is pure and deterministic, so the same input always gives the same keys.
"""

from __future__ import annotations

import hashlib
import ipaddress
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# Query parameters that only track clicks. Job-board identifiers such as gh_jid are kept.
TRACKING_PARAMS = frozenset(
    {
        "fbclid",
        "gclid",
        "dclid",
        "msclkid",
        "mc_cid",
        "mc_eid",
        "_hsenc",
        "_hsmi",
        "igshid",
        "yclid",
    }
)
TRACKING_PREFIXES = ("utm_",)
DEFAULT_PORTS = {"http": 80, "https": 443}

# Addresses at these providers are personal mailboxes, which ProspectAI never collects.
FREE_MAIL_DOMAINS = frozenset(
    {
        "gmail.com",
        "googlemail.com",
        "outlook.com",
        "hotmail.com",
        "live.com",
        "msn.com",
        "aol.com",
        "icloud.com",
        "me.com",
        "mac.com",
        "proton.me",
        "protonmail.com",
        "pm.me",
        "tutanota.com",
        "tuta.io",
        "fastmail.com",
        "hey.com",
        "zohomail.com",
        "mail.com",
        "gmx.com",
        "gmx.net",
        "gmx.de",
        "web.de",
        "t-online.de",
        "mail.ru",
        "yandex.com",
        "yandex.ru",
        "qq.com",
        "163.com",
        "126.com",
        "orange.fr",
        "wanadoo.fr",
        "free.fr",
        "laposte.net",
        "sfr.fr",
        "libero.it",
        "virgilio.it",
        "btinternet.com",
        "comcast.net",
        "verizon.net",
        "att.net",
        "sbcglobal.net",
        "rediffmail.com",
    }
)
# Provider families that use many country domains (yahoo.co.uk, hotmail.fr, ...).
FREE_MAIL_PREFIXES = ("yahoo.", "ymail.", "hotmail.", "outlook.", "live.", "gmx.", "yandex.")

LEGAL_SUFFIXES = frozenset(
    {
        "inc",
        "incorporated",
        "llc",
        "ltd",
        "limited",
        "plc",
        "corp",
        "corporation",
        "co",
        "company",
        "gmbh",
        "ag",
        "kg",
        "sa",
        "sas",
        "sarl",
        "srl",
        "spa",
        "bv",
        "nv",
        "oy",
        "ab",
        "as",
        "aps",
        "pty",
        "lda",
        "sl",
    }
)

# Academic titles and forms of address around the name of a person.
NAME_TITLES = frozenset(
    {
        "prof", "professor", "professorin", "professeur", "professeure", "dr", "phd", "habil",
        "ing", "med", "rer", "nat", "h", "c", "univ", "pd", "msc", "mba", "mr", "mrs", "ms",
        "mme", "herr", "frau",
    }
)  # fmt: skip

EMAIL_PATTERN = re.compile(
    r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,63}$"
)
_NON_WORD = re.compile(r"[^\w]+", re.UNICODE)
_SPACES = re.compile(r"\s+")


class InvalidUrlError(ValueError):
    pass


def _ascii_fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def clean_text(value: str) -> str:
    """Collapse whitespace and drop control characters."""
    without_controls = "".join(
        ch if ch in "\n\t" or unicodedata.category(ch)[0] != "C" else " " for ch in value
    )
    return _SPACES.sub(" ", without_controls).strip()


def normalize_name(name: str, *, strip_legal_suffix: bool = False) -> str:
    """Casefolded, accent-free, punctuation-free name used as a dedupe key."""
    words = _NON_WORD.sub(" ", _ascii_fold(name).casefold()).replace("_", " ").split()
    if strip_legal_suffix:
        while len(words) > 1 and words[-1] in LEGAL_SUFFIXES:
            words.pop()
    return " ".join(words)


def name_words(name: str) -> str:
    """The name of a person for comparison, without academic titles as long as two words remain."""
    words = normalize_name(name).split()
    while len(words) > 2 and words[0] in NAME_TITLES:
        words.pop(0)
    while len(words) > 2 and words[-1] in NAME_TITLES:
        words.pop()
    return " ".join(words)


def is_same_person(name: str, other: str) -> bool:
    """Whether two names can be one person, for two people found on one page or address.

    "Prof. Dr. Sam Sample", "Sam A. Sample", "S. Sample" and "Sample, Sam" are Sam Sample. Not for
    people who have nothing but the name in common.
    """
    one, two = name_words(name).split(), name_words(other).split()
    if not one or not two or sorted(one) == sorted(two):
        return bool(one and two)
    short, long = sorted((one[0], two[0]), key=len)
    is_first_name = short == long or (len(short) == 1 and long.startswith(short))
    return is_first_name and one[-1] == two[-1]


def is_public_hostname(host: str) -> bool:
    """False for localhost, IP literals and single-label names.

    Research results must point at public websites. When ProspectAI fetches a page itself,
    services/http_client.py also checks the resolved addresses.
    """
    host = host.strip("[]").rstrip(".").lower()
    if not host or host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        return False
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return "." in host
    return False


def validate_public_url(url: str) -> str:
    """Return the URL stripped of whitespace, or raise InvalidUrlError."""
    url = url.strip()
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise InvalidUrlError("Not a valid URL.") from exc
    if parts.scheme not in ("http", "https"):
        raise InvalidUrlError("Only http and https URLs are accepted.")
    if parts.username or parts.password:
        raise InvalidUrlError("URLs with credentials are not accepted.")
    if not parts.hostname or not is_public_hostname(parts.hostname):
        raise InvalidUrlError("The URL must point to a public website.")
    if port is not None and not 0 < port < 65536:
        raise InvalidUrlError("Invalid port.")
    return url


def normalize_url(url: str) -> str:
    """Canonical form for dedupe: lowercase host, no fragment, no tracking parameters."""
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").rstrip(".").lower()
    if host.startswith("www."):
        host = host[4:]
    port = parts.port
    netloc = host if port in (None, DEFAULT_PORTS.get(scheme)) else f"{host}:{port}"
    path = re.sub(r"/{2,}", "/", parts.path or "/")
    if len(path) > 1:
        path = path.rstrip("/")
    query = urlencode(
        sorted(
            (key, value)
            for key, value in parse_qsl(parts.query, keep_blank_values=True)
            if key.lower() not in TRACKING_PARAMS and not key.lower().startswith(TRACKING_PREFIXES)
        )
    )
    # http and https copies of the same page are the same page.
    return urlunsplit(("https" if scheme == "http" else scheme, netloc, path, query, ""))


def domain_of(url: str) -> str | None:
    """Host of a URL without "www.", used as an organization's domain."""
    host = (urlsplit(url.strip()).hostname or "").rstrip(".").lower()
    if host.startswith("www."):
        host = host[4:]
    return host or None


def normalize_email(value: str) -> str:
    return value.strip().lower()


def is_valid_email(value: str) -> bool:
    return bool(EMAIL_PATTERN.match(value.strip())) and ".." not in value


def is_free_mail_domain(domain: str) -> bool:
    domain = domain.lower().rstrip(".")
    return domain in FREE_MAIL_DOMAINS or domain.startswith(FREE_MAIL_PREFIXES)


def phone_digits(value: str) -> str:
    return re.sub(r"\D", "", value)


def normalize_phone(value: str) -> str:
    digits = phone_digits(value)
    return f"+{digits}" if value.strip().startswith("+") else digits


def fingerprint(kind: str, organization: str, title: str, country: str | None) -> str:
    """Identifies the same opening when it is published under different URLs."""
    key = "|".join(
        (
            kind,
            normalize_name(organization, strip_legal_suffix=True),
            normalize_name(title),
            (country or "").upper(),
        )
    )
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
