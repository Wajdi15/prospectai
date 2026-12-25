"""Split a posting snapshot into labelled requirements and detect its language (spec 3.2).

A startup or a research group has no posting. What stands in for its requirements are topics:
the parts of its own pages that name a technology or a research term.

Everything here is local and deterministic; the text is untrusted data and is only split,
trimmed and counted, never interpreted.
"""

from __future__ import annotations

import re
import textwrap
import unicodedata
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Literal

from prospectai.db.enums import ResumeLanguage
from prospectai.services.cv_extraction import skill_spans
from prospectai.services.normalize import _ascii_fold
from prospectai.services.resume.contact import (
    ADDRESS_REMOVED,
    NUMBER_REMOVED,
    without_contact_details,
)
from prospectai.services.scoring import Terms

Kind = Literal["required", "responsibility", "preferred", "other", "topic"]

MAX_REQUIREMENTS = 30
MAX_TOPICS = 15
MAX_CLAUSE_CHARS = 300
MIN_CLAUSE_CHARS = 15
MIN_TITLE_WORD = 5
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
# The lines ProspectAI itself adds to a copy.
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


def _segments(text: str, header: re.Pattern[str] = _HEADER_LINE) -> list[str]:
    segments: list[str] = []
    for line in text.splitlines():
        if header.match(line):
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


# --- topics ---------------------------------------------------------------------------------

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
# "Node.js/React" and "ASP.NET/C#" are technologies.
_HOST = r"[\w-]+(?:\.[\w-]+)*\.(?!js\b|net\b)[a-z]{2,24}"
_NOT_WORDS = re.compile(
    rf"\b(?:https?://|www\.)\S+|\b{_HOST}/\S*"
    rf"|{re.escape(ADDRESS_REMOVED)}|{re.escape(NUMBER_REMOVED)}"
    # Neither the language R nor Go.
    r"|\bR ?& ?D\b|\bgo (?:to|back)\b",
    re.IGNORECASE,
)
_ONLY_A_HOST = re.compile(_HOST, re.IGNORECASE)
# The copy of a group also says which position the user wants. In a posting such a line may be
# a requirement.
_COPY_HEADER_LINE = re.compile(rf"{_HEADER_LINE.pattern}|^\s*position\s+wanted\s*:", re.IGNORECASE)
_PAGE_START = re.compile(r"^URL: .*$", re.MULTILINE)
# What a website says about itself, not about the organization.
_NOTICE = re.compile(
    r"\bcookies?(?!less|los)"
    r"|\b(?:enabl|disabl|activat|(?:de)?aktivier|(?:dés)?activ(?:er|ez)\b)\w*"
    r"[^.!?]{0,30}\bjavascript\b"
    r"|\bjavascript\b[^.!?]{0,30}"
    r"\b(?:enabled|disabled|turned o(?:n|ff)|(?:de)?aktiviert|(?:dés)?activé)\b"
    r"|\b(?:browser|navigateur)\b[^.!?]{0,30}\bsupport[^.!?]{0,30}\bjavascript\b",
    re.IGNORECASE,
)
# "…, 2024.", "In: Proc. of …": an entry of a publication list, although it ends like a sentence.
_CITATION = re.compile(
    r"[,(] ?(?:19|20)\d\d[.)\]]*$|\bin: |\b(?:et al|proc|doi|pp)\b", re.IGNORECASE
)
MIN_SENTENCE_WORDS = 4
# Not "+" and "#": "C++" is another word than "C".
_AROUND_WORDS = "\"'“”„‟«»()[].,:;!?…"
# Places kept for sentences, so that a list of tools or papers cannot take all of them.
SENTENCE_PLACES = 8


def _clauses(text: str) -> Iterator[str]:
    """Lines as for a posting. A page also has long paragraphs: those are split, not cut off."""
    for segment in _segments(text, _COPY_HEADER_LINE):
        line = " ".join(segment.split())
        split = len(line) > MAX_CLAUSE_CHARS or _NOTICE.search(line)
        for part in _SENTENCE_END.split(line) if split else [line]:
            if not _NOTICE.search(part):
                yield from textwrap.wrap(part, MAX_CLAUSE_CHARS, break_on_hyphens=False)


def _own_words(clause: str) -> str:
    """The clause without what only looks like a technology, such as "python.example.com"."""
    words = " ".join(_NOT_WORDS.sub(" ", clause).split())
    return "" if _ONLY_A_HOST.fullmatch(words) else words


def _count_hits(words: str, wanted: Terms) -> int:
    """How many different things are named. "learning" inside "machine learning" is no second."""
    spans = [
        # The terms are matched in folded text, where "ß" takes two places.
        (len(words[:start].casefold()), len(words[:end].casefold()), name.casefold())
        for start, end, name in skill_spans(words)
    ]
    spans += [(start, end, name.casefold()) for start, end, name in wanted.spans(words)]
    spans.sort(key=lambda span: span[0] - span[1])  # the longest first
    taken: list[tuple[int, int, str]] = []
    for start, end, name in spans:
        if all(end <= other[0] or start >= other[1] for other in taken):
            taken.append((start, end, name))
    return len({name for _, _, name in taken})


def _is_sentence(clause: str) -> bool:
    ends = clause.rstrip("\"'”»)").endswith((".", "!", "?"))
    return ends and len(clause.split()) >= MIN_SENTENCE_WORDS and not _CITATION.search(clause)


def _without_beginnings(found: list[tuple[str, int]]) -> list[tuple[str, int]]:
    """Leaves out a clause that another one begins with: the title of a publication is stored, and
    a quotation from its page often starts with that title. Short clauses such as "Python tools"
    are the beginning of others by chance."""
    words = [
        "".join(f"{word.strip(_AROUND_WORDS)} " for word in clause.casefold().split())
        for clause, _ in found
    ]
    # In this order whatever begins with a clause stands directly behind it.
    order = sorted(range(len(found)), key=lambda index: (words[index], index))
    repeated = {
        index
        for index, following in pairwise(order)
        if words[following].startswith(words[index])
        and words[index].count(" ") >= MIN_SENTENCE_WORDS
    }
    return [clause for index, clause in enumerate(found) if index not in repeated]


def organization_topics(
    text: str, terms: Sequence[str] = (), known: Iterable[str] = ()
) -> list[Requirement]:
    """What an organization works on: clauses with a known technology or one of the terms.

    The 15 that name the most different ones are kept, in document order. Of equal ones, those
    on several pages go first: menus and footers. Then what is no sentence goes. Sentences that
    stand on one page only have 8 places to themselves, because menus and publication lists can
    be long and full of terms. `known` are the addresses stored for the organization.
    """
    wanted = Terms(terms)
    pages: dict[str, set[int]] = {}
    found: list[tuple[str, int]] = []
    # Taken out of the whole text: an address split between two clauses is found in neither.
    for page, block in enumerate(_PAGE_START.split(without_contact_details(text, known))):
        for clause in _clauses(block):
            key = clause.casefold()
            repeated = key in pages
            pages.setdefault(key, set()).add(page)
            words = "" if repeated else _own_words(clause)
            if len(words) >= MIN_CLAUSE_CHARS and (hits := _count_hits(words, wanted)):
                found.append((clause, hits))
    found = _without_beginnings(found)

    def on_several_pages(index: int) -> bool:
        return len(pages[found[index][0].casefold()]) > 1

    def rank(index: int) -> tuple[int, bool, bool]:
        clause, hits = found[index]
        return -hits, on_several_pages(index), not _is_sentence(clause)

    ranked = sorted(range(len(found)), key=rank)
    own = [
        index for index in ranked if _is_sentence(found[index][0]) and not on_several_pages(index)
    ]
    best = dict.fromkeys([*own[:SENTENCE_PLACES], *ranked])
    return [Requirement("topic", found[index][0]) for index in sorted(list(best)[:MAX_TOPICS])]


# Words of 5 letters or more that titles share whatever they are about. "System" and "model" are
# on every page of a computer science group, so they would make a topic of any sentence.
_COMMON_TITLE_WORDS = frozenset(
    _ascii_fold(word)
    for word in _words(
        "about above across after against among analyses analysis application applications "
        "applied approach approaches based basis before being below better between beyond "
        "challenges could during effective efficient enabling evaluating evaluation every "
        "exploring findings first framework further general improved improving introduction "
        "investigating investigation large making method methods model modeling modelling models "
        "novel other overview paper perspective perspectives possible practical practice problem "
        "problems project projects recent report research results review science several should "
        "since studies study studying survey system systems their there these thesis things those "
        "three through toward towards under understanding until using versus where whether which "
        "while within without working works would "
        "ainsi analyse analyser approche approches après aucun autour autre autres avant basé "
        "basée basées basés cadre cette comme comment contre depuis entre étude études évaluation "
        "façon fondé fondée grâce jusque leurs lorsque manière méthode méthodes modèle modèles "
        "moyen notre nouveau nouveaux nouvelle nouvelles parmi pendant permettant plusieurs "
        "problème problèmes projet projets quelques recherche recherches résultats sciences selon "
        "système systèmes thèse toutes travail travaux utilisant utilisation utilisé utilisée "
        "votre "
        "analysen anhand ansatz ansätze anwendung anwendungen arbeit arbeiten basierend "
        "basierende basierte basierten basierter basiertes beitrag dabei damit diese diesem "
        "diesen dieser dieses durch einem einen einer eines einsatz entwicklung ergebnisse "
        "forschung gegen hinsichtlich ihrem ihren ihrer innerhalb mehrere methode methoden "
        "mithilfe mittels modell modelle modellen modells möglichkeiten neuartige neuen neuer "
        "neues projekt projekte sowie studie studien systeme systemen überblick unserer unter "
        "untersuchung untersuchungen verfahren verwendung welche wissenschaft zwischen"
    )
) | {_ascii_fold(word) for words in STOP_WORDS.values() for word in words}


def title_terms(title: str) -> list[str]:
    """The telling words of a research title, to be found on the pages of its group."""
    words = dict.fromkeys(_WORD.findall(unicodedata.normalize("NFKC", title)))
    telling: dict[str, str] = {}
    for word in words:
        if len(word) >= MIN_TITLE_WORD and _ascii_fold(word).casefold() not in _COMMON_TITLE_WORDS:
            telling.setdefault(word.casefold(), word)
    return list(telling.values())
