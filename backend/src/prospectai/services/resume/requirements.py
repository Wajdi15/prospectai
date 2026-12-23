"""Split a posting snapshot into labelled requirements and detect its language (spec 3.2).

Everything here is local and deterministic; the posting text is untrusted data and is only
split, trimmed and counted, never interpreted.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from prospectai.db.enums import ResumeLanguage

Kind = Literal["required", "responsibility", "preferred", "other"]

MAX_REQUIREMENTS = 30
MAX_CLAUSE_CHARS = 300
MIN_CLAUSE_CHARS = 15
MAX_HEADING_CHARS = 40
MIN_LANGUAGE_HITS = 5
LANGUAGE_MARGIN = 1.5


@dataclass(frozen=True)
class Requirement:
    kind: Kind
    text: str


SECTION_CUES: dict[str, Kind] = {
    cue.casefold(): kind
    for kind, cues in {
        "required": (
            "Requirements",
            "Qualifications",
            "What you bring",
            "Your profile",
            "Must have",
            "Profil recherché",
            "Votre profil",
            "Compétences requises",
            "Anforderungen",
            "Ihr Profil",
            "Was du mitbringst",
            "Was Sie mitbringen",
        ),
        "responsibility": (
            "Responsibilities",
            "What you will do",
            "Your role",
            "Missions",
            "Vos missions",
            "Aufgaben",
            "Ihre Aufgaben",
            "Deine Aufgaben",
        ),
        "preferred": (
            "Nice to have",
            "Bonus",
            "Preferred",
            "Un plus",
            "Atouts",
            "Wünschenswert",
            "Von Vorteil",
        ),
        "other": (
            "About us",
            "About the company",
            "Benefits",
            "What we offer",
            "À propos",
            "Avantages",
            "Über uns",
            "Wir bieten",
        ),
    }.items()
    for cue in cues
}

_REQUIRED_CUES = re.compile(r"\b(?:must|required|exigé[es]*|zwingend)\b", re.IGNORECASE)
_PREFERRED_CUES = re.compile(r"\b(?:nice to have|un plus|wünschenswert)\b", re.IGNORECASE)
_HEADER_LINE = re.compile(r"^\s*(?:title|organization|url)\s*:", re.IGNORECASE)
_BULLET_PREFIX = re.compile(r"^\s*(?:[-*\u2022\u2013\u2014]+\s+|\d{1,2}[.)]\s+)")


def _cue_kind(clause: str) -> Kind | None:
    if _PREFERRED_CUES.search(clause):
        return "preferred"
    if _REQUIRED_CUES.search(clause):
        return "required"
    return None


def _heading(segment: str) -> Kind | None:
    if len(segment) > MAX_HEADING_CHARS:
        return None
    return SECTION_CUES.get(segment.rstrip(" :\uff1a").strip().casefold())


def _truncate(text: str) -> str:
    if len(text) <= MAX_CLAUSE_CHARS:
        return text
    cut = text[:MAX_CLAUSE_CHARS]
    if not text[MAX_CLAUSE_CHARS].isspace():
        head, sep, _ = cut.rpartition(" ")
        if sep:
            cut = head
    return cut.rstrip()


def _segments(text: str) -> list[str]:
    segments: list[str] = []
    for line in text.splitlines():
        if _HEADER_LINE.match(line):
            continue
        for part in line.split("•"):
            segments.append(_BULLET_PREFIX.sub("", part, count=1).strip())
    return segments


def extract_requirements(text: str) -> list[Requirement]:
    """Return at most 30 labelled clauses in document order."""
    section: Kind | None = None
    seen: set[str] = set()
    found: list[Requirement] = []
    for segment in _segments(text):
        if not segment:
            continue
        heading = _heading(segment)
        if heading is not None:
            section = heading
            continue
        if len(segment) < MIN_CLAUSE_CHARS:
            continue
        cue = _cue_kind(segment)
        if section == "other":
            continue
        kind = cue or section
        if kind is None:
            continue
        clause = _truncate(" ".join(segment.split()))
        key = clause.casefold()
        if key in seen:
            continue
        seen.add(key)
        found.append(Requirement(kind=kind, text=clause))
        if len(found) >= MAX_REQUIREMENTS:
            break
    return found


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


STOP_WORDS: dict[ResumeLanguage, frozenset[str]] = {
    ResumeLanguage.EN: (
        _words(
            "the and of to is you we with for that are your our have be this by from at who "
            "they can has not all about their what as it"
        )
    ),
    ResumeLanguage.FR: (
        _words(
            "le la les de des du et un une est pour dans que qui vous nous avec sur au aux ce "
            "cette par pas ou votre notre sont ses leur"
        )
    ),
    ResumeLanguage.DE: (
        _words(
            "der die das und ist zu den dem ein eine einen mit für von auf im nicht sie wir ihre "
            "sich als auch bei oder werden wird sind aus nach"
        )
    ),
}

_WORD = re.compile(r"[^\W\d_]+")


def detect_language(text: str) -> ResumeLanguage:
    """Pick en, fr or de by stop-word counts; without a clear winner it is en."""
    words = _WORD.findall(text.casefold())
    counts = {lang: sum(1 for word in words if word in stops) for lang, stops in STOP_WORDS.items()}
    ranked = sorted(counts.items(), key=lambda item: item[1], reverse=True)
    (winner, top), (_, second) = ranked[0], ranked[1]
    if top >= MIN_LANGUAGE_HITS and top >= LANGUAGE_MARGIN * second:
        return winner
    return ResumeLanguage.EN
