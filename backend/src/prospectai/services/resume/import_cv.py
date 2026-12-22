# ruff: noqa: RUF001
"""Splits the text of an uploaded CV into suggested fact entries and statements.

The CV text is untrusted data. It is only split into lines and matched against fixed patterns;
nothing in it is executed or followed, and contact lines are dropped before anything else.
"""

from __future__ import annotations

import re

from prospectai.db.enums import FactKind, FactSource
from prospectai.logging_setup import redact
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

_HEADING_LOOKUP = {name: kind for kind, names in HEADINGS.items() for name in names}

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
_MAX_HEADING_CHARS = 40
_MAX_HEADING_WORDS = 4


def _is_contact_line(line: str) -> bool:
    lowered = line.casefold()
    return (
        redact(line) != line
        or "linkedin.com" in lowered
        or "github.com/" in lowered
        or "http" in lowered
    )


def _other_heading(line: str) -> bool:
    return (
        len(line) <= _MAX_HEADING_CHARS
        and len(line.split()) <= _MAX_HEADING_WORDS
        and not line.endswith(".")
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

    for raw in text.splitlines():
        line = raw.strip()
        if not line or _is_contact_line(line):
            continue

        heading = _HEADING_LOOKUP.get(line.rstrip(":").strip().casefold())
        if heading is not None:
            kind, current = heading, None
            continue

        bullet = _BULLET.match(line)
        if bullet:
            statement = line[bullet.end() :].strip()
            if current is not None and statement:
                current.statements.append(SuggestedStatement(statement, line))
            continue

        match = DATE_RANGE.search(line)
        if match and kind is not None:
            title, organization = _split_title(line[: match.start()] + " " + line[match.end() :])
            if title:
                current = SuggestedEntry(
                    kind=kind,
                    title=title,
                    source=FactSource.CV,
                    source_ref=line,
                    organization=organization,
                    dates_text=match.group(0),
                )
                entries.append(current)
            else:
                current = None
            continue

        if _other_heading(line):
            kind, current = None, None
            continue

        if current is not None and current.statements:
            previous = current.statements[-1]
            if not previous.text.endswith("."):
                previous.text = f"{previous.text} {line}"
                previous.source_excerpt = f"{previous.source_excerpt}\n{line}"
    return entries
