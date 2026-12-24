"""Which page a web address means, however it is written.

Used to tell pages apart that share a host: the pages of a research group from those of its
neighbours, and two startups that have a page at the same incubator. Everything here is pure.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit

from prospectai.services.normalize import DEFAULT_PORTS, normalize_url

MAX_URL_CHARS = 2_048
MAX_DECODING = 4

# Only known extensions: the last part of "/people/sam.sample" is a name.
_PAGE_EXTENSION = r"\.(?:[xs]?html?|php\d?|phtml|aspx?|jspx?|jsf|cfm|cgi|pl|do)"
PAGE_FILE = re.compile(rf"{_PAGE_EXTENSION}$", re.IGNORECASE)
_INDEX_FILE = re.compile(
    rf"(?:index|default|home)(?:[._-][a-z]{{2}})?{_PAGE_EXTENSION}", re.IGNORECASE
)

_LANGUAGE_PARAMETERS = ("lang", "language", "hl", "locale")
_LANGUAGE_VALUE = re.compile(r"[\w-]{0,12}")
# Not any two letters: "/db/" or "/ml/" may well be a group. "cs" is Czech.
_LANGUAGE_DIRECTORY = re.compile(
    r"(?:ar|bg|ca|cs|cy|da|de|el|en|es|et|eu|fa|fi|fr|ga|gl|he|hi|hr|hu|id|is|it|ja|ko|lb|lt|lv|mk|mt|"
    r"nb|nl|nn|no|pl|pt|ro|ru|sk|sl|sq|sr|sv|th|tr|uk|vi|zh)(?:[_-][a-z]{2,4})?",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class PageAddress:
    """What decides which page a URL is, however it is written."""

    host: str  # without "www."
    segments: tuple[str, ...]  # without an index file, which is the page of its directory
    query: str  # without parameters that only choose a language


def _is_language(name: str, value: str) -> bool:
    # "L" is what TYPO3 calls it; "l" is often a letter of the alphabet to list people by.
    known = name == "L" or name.lower() in _LANGUAGE_PARAMETERS
    return known and _LANGUAGE_VALUE.fullmatch(value) is not None


def is_language_directory(segment: str) -> bool:
    return _LANGUAGE_DIRECTORY.fullmatch(segment) is not None


def page_address(url: str) -> PageAddress | None:
    """None for anything that is not a plain web address.

    Servers and proxies disagree about "..", encoded or not, so a path that still has it is
    refused instead of resolved. Relative links were already resolved when the page was parsed.
    """
    if len(url) > MAX_URL_CHARS:
        return None
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").rstrip(".").removeprefix("www.")
        port = parts.port
        parameters = parse_qsl(urlsplit(normalize_url(url)).query, keep_blank_values=True)
    except ValueError:
        return None
    if parts.scheme not in DEFAULT_PORTS or not host or "@" in parts.netloc:
        return None
    if port not in (None, DEFAULT_PORTS[parts.scheme]):
        return None
    query = urlencode(
        [(name, value) for name, value in parameters if not _is_language(name, value)]
    )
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
    return PageAddress(host, tuple(segments), query)


def is_same_page(url: str, other: str) -> bool:
    """Whether both are one page, in any language: "/de/team" is "/team", and "/de" the root."""

    def page(text: str) -> PageAddress | None:
        address = page_address(text)
        if address and address.segments and is_language_directory(address.segments[0]):
            return replace(address, segments=address.segments[1:])
        return address

    if normalize_url(url) == normalize_url(other):
        return True
    address = page(url)
    return address is not None and address == page(other)
