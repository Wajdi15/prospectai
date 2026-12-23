# ruff: noqa: RUF001
"""Splits the text of an uploaded CV into suggested fact entries and statements.

The CV text is untrusted data. It is only split into lines and matched against fixed patterns;
nothing in it is executed or followed, and contact lines are dropped before anything else.
"""

from __future__ import annotations

import re
import unicodedata

from prospectai.db.enums import FactKind, FactSource
from prospectai.logging_setup import redact
from prospectai.services.resume.contact import is_contact_line
from prospectai.services.resume.facts import SuggestedEntry, SuggestedStatement

HEADINGS: dict[FactKind, tuple[str, ...]] = {
    FactKind.JOB: (
        "experience",
        "work experience",
        "professional experience",
        "expérience professionnelle",
        "experience professionnelle",
        "expérience",
        "berufserfahrung",
    ),
    FactKind.PROJECT: ("projects", "projets", "projekte"),
    FactKind.EDUCATION: ("education", "formation", "ausbildung", "studium"),
    FactKind.CERTIFICATION: ("certifications", "zertifikate"),
}

OTHER_HEADINGS: tuple[str, ...] = (
    "skills",
    "technical skills",
    "languages",
    "interests",
    "summary",
    "profile",
    "contact",
    "references",
    "hobbies",
    "awards",
    "publications",
    "volunteering",
    "compétences",
    "langues",
    "centres d'intérêt",
    "centres d’intérêt",
    "loisirs",
    "résumé",
    "kenntnisse",
    "fähigkeiten",
    "sprachen",
    "interessen",
    "kontakt",
    "hobbys",
)

_HEADING_LOOKUP = {name: kind for kind, names in HEADINGS.items() for name in names}
_OTHER_HEADING_LOOKUP = frozenset(OTHER_HEADINGS)
_MAX_LOCATION_CHARS = 120

_MONTH = (
    r"(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|janv|févr|fevr|avr|mai|juin|juil"
    r"|août|aout|sept|déc|mär|okt|dez)[a-zéûäöü]*\.?\s+|\d{1,2}/)?"
)
_YEAR = r"(?:19|20)\d{2}"
_END = (
    rf"(?:{_MONTH}{_YEAR}|present|présent|aujourd['’]hui|heute|current|now|today|en cours|ongoing)"
)
DATE_RANGE = re.compile(
    rf"(?<![\w/])(?:{_MONTH}{_YEAR}\s*[–—-]\s*{_END}"
    rf"|(?:seit|depuis|since)\s+{_MONTH}{_YEAR})(?!\w)",
    re.IGNORECASE,
)

_BULLET = re.compile(r"^(?:[•\-–*▪●◦➢\uf0b7]|o(?=\s)|\d+\.(?=\s))\s*")
_SEPARATORS = (" at ", " @ ", " | ", " – ", " - ")


def _is_contact_line(line: str) -> bool:
    lowered = line.casefold()
    return (
        redact(line) != line
        or is_contact_line(line)
        or "github.com/" in lowered
        or "www." in lowered
        or "http" in lowered
    )


def _split_title(text: str) -> tuple[str, str | None]:
    positions = [(text.find(sep), sep) for sep in _SEPARATORS if sep in text]
    if not positions:
        return text.strip(" \t-–|@,;()"), None
    index, sep = min(positions)
    title = text[:index].strip(" \t-–|@,;()")
    organization = text[index + len(sep) :].strip(" \t-–|@,;()")
    return title, organization or None


def split_cv(text: str) -> list[SuggestedEntry]:
    entries: list[SuggestedEntry] = []
    kind: FactKind | None = None
    current: SuggestedEntry | None = None
    pending: str | None = None

    def flush_pending() -> None:
        """A held line is the entry's location or the tail of the previous bullet."""
        nonlocal pending
        line, pending = pending, None
        if line is None or current is None:
            return
        if not current.statements and current.location is None:
            if len(line) <= _MAX_LOCATION_CHARS:
                current.location = line
            return
        if current.statements:
            last = current.statements[-1]
            last.text = f"{last.text} {line}"
            last.source_excerpt = f"{last.source_excerpt} {line}"

    def start_entry(header: str, match: re.Match[str], source_ref: str) -> bool:
        nonlocal current
        title, organization = _split_title(header.replace(match.group(0), " ", 1))
        if not title or kind is None:
            return False
        current = SuggestedEntry(
            kind=kind,
            title=title,
            source=FactSource.CV,
            source_ref=source_ref,
            organization=organization,
            dates_text=match.group(0),
        )
        entries.append(current)
        return True

    for raw in unicodedata.normalize("NFC", text).splitlines():
        line = raw.strip()
        if not line or _is_contact_line(line):
            continue

        name = line.rstrip(":").strip().casefold()
        if name in _HEADING_LOOKUP or name in _OTHER_HEADING_LOOKUP:
            flush_pending()
            kind, current = _HEADING_LOOKUP.get(name), None
            continue

        bullet = _BULLET.match(line)
        if bullet:
            flush_pending()
            statement = line[bullet.end() :].strip()
            if current is not None and statement:
                current.statements.append(SuggestedStatement(statement, line))
            continue

        match = DATE_RANGE.search(line)
        if match:
            date_only = not line.replace(match.group(0), " ", 1).strip(" \t-–|@,;()")
            if date_only and pending is not None and kind is not None:
                header, pending = pending, None
                if not start_entry(header, match, f"{header} {line}"):
                    current = None
            elif date_only:
                flush_pending()
            else:
                flush_pending()
                if not start_entry(line, match, line):
                    current = None
            continue

        flush_pending()
        if kind is not None:
            pending = line
    flush_pending()
    return entries
