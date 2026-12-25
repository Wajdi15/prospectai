"""Whether two published names belong to one person, and whose an address can be.

All professors of a university share its website, its offices and often a surname. A wrong match
means a real email that praises somebody else's work, so when in doubt the answer is "unclear",
and the result is refused with a reason the user can read.

`identify` is the only place that decides about professors. It compares the names, and `Clues` say
what else the two have in common. `compare_addresses` finds out what their addresses say.

The do-not-contact list needs the opposite: whoever can be a listed person counts as listed.
`can_be_listed_as` decides that with one broad rule, in which a word that nobody knows never tells
two people apart. `can_be_address_of` does the same for an address.

Everything here is pure, with one row for each rule in tests/test_identity.py and
tests/test_listed_names.py.

Names are folded here in a way of its own: "Müller" is "Mueller" and also "Muller". The keys of
`normalize_name` are stored and used by every agent, so they do not follow these rules.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import IntEnum, StrEnum
from functools import lru_cache
from itertools import pairwise

from prospectai.services.contact_order import (
    APPLICATION_LOCAL_PARTS,
    GENERAL_LOCAL_PARTS,
    OFFICE_WORDS,
    ORDERED_KINDS,
    OTHER,
    SUBJECT_WORDS,
    is_office_address,
    person_rank,
)
from prospectai.services.mailbox_words import NAMES_TOO, SUBJECTS

# Titles in front of a name. Of "Jun.-Prof." and "Dipl.-Ing." each word is looked up.
TITLES = frozenset(
    {
        "prof", "profs", "professor", "professorin", "professeur", "professeure", "professore",
        "profesor", "profesora", "juniorprofessor", "juniorprofessorin", "jprof",
        "hochschulprofessor", "hochschulprofessorin", "universitatsprofessor",
        "universitatsprofessorin", "assistenzprofessor", "assistenzprofessorin", "dr", "drs",
        "dres", "doctor", "doktor", "docteur", "docteure", "pd", "privatdozent",
        "privatdozentin", "doz", "dozent", "dozentin", "docent", "emeritus", "emerita", "ir",
        "ing", "dipl", "mag", "mcf", "mr", "mrs", "ms", "mx", "mme", "herr", "frau", "sir",
    }
)  # fmt: skip
# Part of a title only when one of those follows: "Jun. Prof. Sam Sample", but not "Jun Sample".
BEFORE_A_TITLE = frozenset(
    {
        "jun", "junior", "priv", "apl", "ao", "o", "univ", "hon", "honorary", "assoc",
        "associate", "asst", "assistant", "adj", "adjunct", "visiting", "guest", "full",
        "tenured", "distinguished", "senior", "em", "emer", "honorar", "tit",
        "ausserplanmassiger", "ausserplanmassige", "ordentlicher", "ordentliche",
    }
)  # fmt: skip
# And only after one of them, with a dot or in lower case: "Dr. phil. Sample", not "Dr. Phil
# Sample".
AFTER_A_TITLE = frozenset(
    {
        "rer", "nat", "med", "phil", "habil", "techn", "sc", "scient", "agr", "oec", "pol",
        "math", "jur", "iur", "theol", "soc", "paed", "vet", "dent", "hum", "biol", "pharm",
        "mult", "em", "emer", "apl", "fh", "inform", "inf", "phys", "chem", "publ",
    }
)  # fmt: skip
# "Dame Wendy Sample" can be Wendy Sample, but "Dame" is a first name as well.
MAYBE_A_TITLE = "dame"
HONORARY = (["h", "c"], ["e", "h"])  # "Dr. h. c.", "Dr. E. h."
# Behind a name, without their dots. The second half are fellowships and orders.
DEGREES = frozenset(
    {
        "phd", "dphil", "msc", "bsc", "mba", "meng", "beng", "mphil", "llm", "md", "dsc", "mres",
        "msci", "habil", "hdr", "esq",
        "frs", "frse", "fba", "freng", "fmedsci", "frsc", "fras", "finstp", "fiet", "fima", "frcp",
        "fieee", "facm", "faaas", "fhea", "sfhea", "pfhea", "mrcp", "ceng", "cphys", "obe", "mbe",
        "cbe", "kbe", "dbe",
    }
)  # fmt: skip
# "Robert Smith Jr." is also called Robert Smith, but he is not Robert Smith Sr.
GENERATIONS = {"sr": 1, "senior": 1, "jr": 2, "junior": 2, "ii": 2, "iii": 3, "iv": 4}
SURNAMES_TOO = frozenset({"senior", "junior"})  # "Jo\u00e3o Sample J\u00fanior", without a comma
DOTTED_GENERATIONS = {"sen": 1, "jun": 2}  # "Hans Smith jun.", but "Kim Sung Jun"
DOTTED_DEGREES = frozenset({"ma", "ba"})  # "Sam Sample, M.A.", but "Sam Ma"
_PHRASES = (
    (re.compile(r"\bph\.? ?d\b\.?", re.I), "PhD"),
    (re.compile(r"\bm\.? ?sc\b\.?", re.I), "MSc"),
    (re.compile(r"\bb\.? ?sc\b\.?", re.I), "BSc"),
    (re.compile(r"\bma[iî]tre(?:sse)? de conf[eé]rences\b", re.I), "Dr."),
    (re.compile(r"\b(dr|prof)\.(?=[^\W\d_]{2})", re.I), r"\1. "),
)
_REMARK = re.compile(r"\s*\(([^()]*)\)(?=\s*(?:,|$))")  # "(she/her)"
# Every other remark can be there to tell people apart: "Wei Zhang (Databases)".
_PRONOUNS = frozenset(
    {
        "she", "her", "hers", "he", "him", "his", "they", "them", "theirs", "xe", "xem", "ze",
        "hir", "zir", "any", "all", "no", "pronouns", "sie", "ihr", "ihre", "er", "ihm", "ihn",
        "sein", "dey", "deren", "denen", "keine", "pronomen", "elle", "il", "lui", "iel",
        "pronoms",
    }
)  # fmt: skip
_APOSTROPHES = re.compile(r"['\u2019\u2018`\u00b4\u02bc]")
_POSSESSIVE = re.compile(r"['\u2019\u00b4]s\b", re.I)
_PIECES = re.compile(r"[^\W_]+")
# Letters that are transcribed, or that do not fall apart into a letter and an accent.
_TRANSCRIBED = str.maketrans(
    {"ä": "ae", "ö": "oe", "ü": "ue", "ø": "oe", "å": "aa", "æ": "ae", "œ": "oe",
     "ł": "l", "đ": "d", "ð": "d", "þ": "th", "\u0131": "i"}
)  # fmt: skip
_PLAIN = str.maketrans(
    {"ø": "o", "æ": "ae", "œ": "oe", "ł": "l", "đ": "d", "ð": "d", "þ": "th", "\u0131": "i"}
)
# "sam.sample", "s.sample" and "sam.sample2"
_FIRST_AND_LAST = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*\.[^\W\d_]{2,}(?:-[^\W\d_]+)*\d*")
# Two people share these without being related: "van Example" and "van Sample".
_PARTICLES = frozenset(
    {
        "van", "von", "vom", "zu", "zur", "der", "den", "de", "di", "da", "do", "dos", "del",
        "della", "la", "le", "du", "ten", "ter", "el", "al", "bin", "ibn",
    }
)  # fmt: skip
# "Mueller" where another page forgot the umlaut and has "Muller", but not "Bauer" and "Baur".
_WRITTEN_UMLAUT = re.compile(r"(o|(?<![aeq])u)e")
_WRITTEN_UMLAUT_IN_LAST = re.compile(r"(a|o|(?<![aeq])u)e")  # "Michael" is not "Michal"
_LONG_ENOUGH = 4  # shorter names are part of other words: "Li" of "library"
_SHORT_FORM = 3  # letters: "Sam" is short for "Samuel", but "Jo" can be too many names
# "machine.learning@" is written like a name, and "math@" like the beginning of Mathias.
_MAILBOX_WORDS = SUBJECTS | OFFICE_WORDS | GENERAL_LOCAL_PARTS | APPLICATION_LOCAL_PARTS
_PHRASE_WORDS = frozenset(
    {
        "get", "with", "us", "our", "your", "and", "for", "about", "join", "hello", "thanks",
        "mit", "und", "fuer", "nous", "notre", "votre", "vous", "avec", "pour",
    }
)  # fmt: skip
_MAILBOX_OR_NAME = NAMES_TOO | {"post"}  # "phil@" is a subject, "phil.example@" can be a person


class Names(StrEnum):
    EQUAL = "equal"
    POSSIBLE = "possible"  # one of them has an initial, a short form, or a middle name more
    CLOSE = "close"  # one of them has a last name more, or an umlaut less
    DIFFERENT = "different"


class Identity(StrEnum):
    SAME = "same"
    DIFFERENT = "different"
    UNCLEAR = "unclear"


@dataclass(frozen=True)
class Clues:
    """What a person who was found has in common with a stored one, apart from the name.

    True means the same, False that both have one and they differ, and None that nothing can be
    said.
    """

    address: bool | None = None  # a published address of their own, never one of an office
    page: bool | None = None  # `item.url` and the page of the stored professor
    group: bool = False  # the same named group
    # Each was published with an address that the other one does not have. Nobody says that these
    # are personal, so it only counts against a name that is not the same.
    apart: bool = False
    # Whether the common address is named after one of them. "informatik@" can be that of a unit.
    named: bool = True


@dataclass(frozen=True)
class Address:
    """A published email address of a person."""

    value: str
    is_personal: bool  # by its type: "published_professional_email"


# --- names ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Word:
    spelled: frozenset[str]
    short: bool = False  # "S." or "Chr."

    def equals(self, other: _Word) -> bool:
        return not self.spelled.isdisjoint(other.spelled)

    def opens(self, other: _Word) -> bool:
        return self.short and any(long.startswith(tuple(self.spelled)) for long in other.spelled)

    def fits(self, other: _Word) -> bool:
        return self.equals(other) or self.opens(other) or other.opens(self)


@dataclass(frozen=True)
class _Name:
    given: tuple[_Word, ...]
    last: _Word  # "Example-Sample" as one word
    last_words: tuple[_Word, ...]
    generation: int | None = None
    remark: frozenset[str] = frozenset()  # of "Wei Zhang (Databases)"

    @property
    def words(self) -> tuple[_Word, ...]:
        return (*self.given, *self.last_words)


def _fold(word: str, letters: Mapping[int, str]) -> str:
    decomposed = unicodedata.normalize("NFKD", word.translate(letters))
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _spellings(word: str) -> frozenset[str]:
    """How a word is written without accents: "Müller" as "mueller" or as "muller"."""
    word = unicodedata.normalize("NFC", word.casefold())
    return frozenset({_fold(word, _TRANSCRIBED), _fold(word, _PLAIN)})


def _plain_words(text: str) -> list[str]:
    text = unicodedata.normalize("NFC", text.casefold())
    return [_fold(piece, _PLAIN) for piece in _PIECES.findall(text)]


def _is_title(token: str) -> bool:
    words = _plain_words(token)
    known = TITLES | BEFORE_A_TITLE | AFTER_A_TITLE
    return not TITLES.isdisjoint(words) and known.issuperset(words)


def _is_degree(token: str) -> bool:
    """ "MEng" and "M.Eng.", but not the surname "Meng"."""
    joined = "".join(_plain_words(token))
    is_marked = "." in token or token.islower() or sum(map(str.isupper, token)) > 1
    return (joined in DEGREES and is_marked) or (joined in DOTTED_DEGREES and "." in token)


def _generation(token: str) -> int | None:
    word = "".join(_plain_words(token))
    if "." in token and word in DOTTED_GENERATIONS:
        return DOTTED_GENERATIONS[word]
    return GENERATIONS.get(word)


def _title_length(tokens: Sequence[str], *, after_title: bool) -> int:
    """How many words at the start belong to a title. The last word never does."""
    for token in tokens[:-1]:
        if _is_title(token):
            return 1
        words = _plain_words(token)
        if not words or not BEFORE_A_TITLE.issuperset(words):
            break
    if not after_title:
        return 0
    words = _plain_words(tokens[0])
    if AFTER_A_TITLE.issuperset(words) and (tokens[0].islower() or not tokens[0][-1].isalpha()):
        return 1
    # "Dr. H. C. Sample" has two initials, so a first and a last name must be left.
    for count in (1, 2):
        if _plain_words(" ".join(tokens[:count])) in HONORARY and len(tokens) >= count + 2:
            return count
    return 0


def _is_ending(tokens: Sequence[str]) -> bool:
    """Whether the last of these words is no part of the name.

    "Naoki Ii" has such a last name, so a first and a last name must be left.
    """
    last = tokens[-1]
    if _is_degree(last) or ("." in last and _is_title(last)):
        return True
    word = "".join(_plain_words(last))
    if word in SURNAMES_TOO:
        return False
    return _generation(last) is not None and (word in ("jr", "sr") or len(tokens) > 2)


def _without_titles(text: str) -> tuple[list[str], list[str]]:
    """The words of a name, and what stood behind them."""
    tokens = [token for token in text.split() if _PIECES.search(token)]
    after_title = False
    while len(tokens) > 1 and (count := _title_length(tokens, after_title=after_title)):
        tokens, after_title = tokens[count:], True
    endings = []
    while len(tokens) > 1 and _is_ending(tokens):
        endings.append(tokens.pop())
    return tokens, endings


def _words_of(token: str) -> list[_Word]:
    return [
        _Word(_spellings(piece), short=len(piece) == 1 or token.endswith(f"{piece}."))
        for piece in _PIECES.findall(token)
    ]


def _remark_of(name: str) -> frozenset[str]:
    """What stands in brackets behind a name, unless it is only pronouns, titles or degrees."""
    words: set[str] = set()
    for remark in _REMARK.findall(name):
        for pattern, replacement in _PHRASES:
            remark = pattern.sub(replacement, remark)
        tokens = re.split(r"[\s/,]+", remark)
        if not all(
            _PRONOUNS.issuperset(_plain_words(token))
            or _is_title(token)
            or _is_degree(token)
            or _generation(token)
            for token in tokens
        ):
            words.update(_plain_words(remark))
    return frozenset(words)


@lru_cache(maxsize=4096)  # one check compares a list of people with every listed one
def _parse(name: str) -> _Name | None:
    text = _REMARK.sub("", _APOSTROPHES.sub("", " ".join(name.split())))
    text = text.title() if text.isupper() else text
    for pattern, replacement in _PHRASES:
        text = pattern.sub(replacement, text)
    parts, endings = [], []
    for part in text.split(","):
        tokens, removed = _without_titles(part)
        endings += removed
        if all(_is_title(t) or _is_degree(t) or _generation(t) for t in tokens):
            endings += tokens  # "Sam Sample, Prof. Dr." and "Sam Sample, Jr."
        else:
            parts.append(tokens)
    if not parts:
        return None
    first, *others = parts
    *given, last = [*others[0], *first] if others else first  # "Sample, Sam"
    return _Name(
        given=tuple(word for token in given for word in _words_of(token)),
        last=_Word(_spellings("".join(_PIECES.findall(last)))),
        last_words=tuple(_words_of(last)),
        generation=next(filter(None, map(_generation, endings)), None),
        remark=_remark_of(" ".join(name.split())),
    )


def _are_equal(one: Sequence[_Word], two: Sequence[_Word]) -> bool:
    return len(one) == len(two) and all(a.equals(b) for a, b in zip(one, two, strict=True))


def _is_within(few: Sequence[_Word], many: Sequence[_Word]) -> bool:
    """Whether each of the few names is one of the many, in the same order."""
    rest = iter(many)
    return all(any(word.fits(other) for other in rest) for word in few)


def _is_short_form(one: _Word, two: _Word) -> bool:
    """Whether one first name is the beginning of the other, as "Sam" of "Samuel"."""
    pairs = (sorted((a, b), key=len) for a in one.spelled for b in two.spelled)
    return any(len(short) >= _SHORT_FORM and long.startswith(short) for short, long in pairs)


def _can_be_one(one: Sequence[_Word], two: Sequence[_Word]) -> bool:
    """Whether first and middle names do not contradict each other."""
    if not one or not two:
        return True
    if one[0].fits(two[0]) or _is_short_form(one[0], two[0]):
        few, many = sorted((one[1:], two[1:]), key=len)
        return _is_within(few, many)
    # "J. Robin Sample" is known as Robin.
    for names, others in ((one, two), (two, one)):
        is_extra = names[0].short or MAYBE_A_TITLE in names[0].spelled
        if not is_extra or len(names) == 1 or others[0].short:
            continue
        if names[1].equals(others[0]) or _is_short_form(names[1], others[0]):
            return _can_be_one(names[1:], others)
    return False


def _without_umlauts(words: Iterable[_Word], pattern: re.Pattern[str]) -> list[_Word]:
    """ "Mueller" and "Müller" as "muller"."""
    return [
        _Word(frozenset(pattern.sub(r"\1", spelled) for spelled in word.spelled), word.short)
        for word in words
    ]


def _are_close(shorter: _Name, longer: _Name) -> bool:
    """Whether the last name of one is part of the full name of the other, and the rest fits.

    "Maria Garcia" is "Maria Garcia Lopez" on another page, or "Robin Sample" was married.
    """
    last = _without_umlauts(shorter.last_words, _WRITTEN_UMLAUT_IN_LAST)
    given = _without_umlauts(longer.given, _WRITTEN_UMLAUT_IN_LAST)
    # The first word is the first name: "Sam Thomas" is not close to "Thomas Sample".
    others = [*given[1:], *_without_umlauts(longer.last_words, _WRITTEN_UMLAUT_IN_LAST)]
    if any(word.short or not any(word.equals(other) for other in others) for word in last):
        return False
    rest = [
        word
        for index, (word, as_last) in enumerate(zip(longer.given, given, strict=True))
        if index == 0 or not any(as_last.equals(taken) for taken in last)
    ]
    return _can_be_one(
        _without_umlauts(shorter.given, _WRITTEN_UMLAUT), _without_umlauts(rest, _WRITTEN_UMLAUT)
    )


def _compare(one: _Name, two: _Name) -> Names:
    if one.generation and two.generation and one.generation != two.generation:
        return Names.DIFFERENT
    names = _compare_words(one, two)
    if names == Names.DIFFERENT:
        return Names.CLOSE if _are_close(one, two) or _are_close(two, one) else names
    if one.remark != two.remark:
        return Names.CLOSE if one.remark and two.remark else Names.POSSIBLE
    return names


def _compare_words(one: _Name, two: _Name) -> Names:
    if _are_equal(one.words, two.words) and len(one.words) > 1 and not one.words[0].short:
        return Names.EQUAL
    if one.last.equals(two.last):
        return Names.POSSIBLE if _can_be_one(one.given, two.given) else Names.DIFFERENT
    # "Sample Sam" on a list that is sorted by surname
    is_turned = len(one.words) == len(two.words) and all(
        any(word.equals(other) for other in two.words) for word in one.words
    )
    return Names.POSSIBLE if is_turned else Names.DIFFERENT


def compare_names(name: str, other: str) -> Names:
    """How well two names go together. First and middle names must never contradict each other."""
    one, two = _parse(name), _parse(other)
    return _compare(one, two) if one and two else Names.DIFFERENT


def are_one_entry(name: str, other: str) -> bool:
    """Whether two entries of one list are one person. There "Sam Sample Jr." is somebody else."""
    return compare_names(name, other) == Names.EQUAL and not have_other_endings(name, other)


def have_other_endings(name: str, other: str) -> bool:
    """ "Sam Sample" and "Sam Sample Jr.", or "Sr." and "Jr."."""
    one, two = _parse(name), _parse(other)
    return bool(one and two) and one.generation != two.generation


def can_be_one_name(name: str, other: str) -> bool:
    """Whether both can be the full name of one person, as it is or with initials."""
    return compare_names(name, other) in (Names.EQUAL, Names.POSSIBLE)


# --- the do-not-contact list ----------------------------------------------------------------

# These say nothing about who somebody is, for the list only: `identify` keeps to the words
# above. Some are names as well, as "Mag", "Math" or "Eng". So a name is read twice, with these
# words as titles and as names, and one reading that fits is enough (`_readings`). A wrong word
# here can block somebody else, but it never tells two spellings of one person apart.
_SAYS_NOTHING = (
    TITLES
    | DEGREES
    | {
        "sig", "dhr", "mevr", "rev", "reverend", "hon", "univ", "di", "lic", "wirtsch",
        "betriebsw", "volksw", "inform", "oec", "oek", "psych", "soz", "geogr", "geol", "biol",
        "phys", "chem", "math", "stat", "jur", "techn", "dott", "eng", "engr", "mgr", "bc", "mudr",
        "judr", "rndr", "csc", "maitre", "cfa", "cpa", "pmp", "acca", "fca", "aca", "frm", "emba",
        "llb", "edd", "psyd", "dba", "jd", "bba", "bcom", "mcom", "mfa", "mpa", "mph", "mps",
        "msw", "rn", "pe", "ceo", "cto", "cfo", "coo", "cio", "cmo", "cpo", "cso", "cro", "ciso",
        "chro", "svp", "evp", "vp", "avp",
    }
)  # fmt: skip
# In English, French, German, Spanish, Italian, Portuguese and Dutch. A short one with a full stop
# needs no list (`_is_a_salutation`).
_SALUTATIONS = frozenset(
    {
        "mister", "messrs", "mmes", "mlles", "messieurs", "mesdames", "mesdemoiselles", "hr", "hrn",
        "herrn", "herren", "frl", "fraulein", "fraeulein", "fam", "familie", "sra", "srta", "sres",
        "sras", "srs", "dna", "dra", "senores", "senoras", "sig", "sigra", "sigg", "signore",
        "signori", "signorina", "ssa", "senhor", "senhora", "senhores", "dhr", "mw", "mevr", "mej",
        "heren", "meneer", "mijnheer", "mejuffrouw",
    }
)  # fmt: skip
# These can be a first name or initials as well, so they say nothing only when nothing else is
# there: "M. Dupont" can be Paul Dupont, and "M. Robin Dupont" is not.
_SALUTATIONS_OR_NAMES = frozenset(
    {"m", "d", "mm", "me", "pr", "fr", "sr", "don", "dona", "dom", "heer", "lord", "lady", "dame"}
)
_KNOWN_SALUTATIONS = _SALUTATIONS | _SALUTATIONS_OR_NAMES
# "Hr.", "Exma.", "Sig.ra" and "Sr.a", in any language. Of the single letters only "M." and "D.",
# which are "Monsieur" and "Don": every other one is an initial.
_SHORT_WITH_DOT = re.compile(
    r"[^\W\d_]{2,5}\.(?:[^\W\d_]{2,4}|[ao\u00aa\u00ba])?\.?"
    r"|[md](?:\.(?:[^\W\d_]{2,4}|[\u00aa\u00ba])?\.?|[\u00aa\u00ba])?",
    re.IGNORECASE,
)
# And these are nobody's first name. "Miss Sam Sample" and "Miss Robin Sample" share only a title.
_NEVER_A_FIRST_NAME = (
    (TITLES - {"mag", "ing", "ir", "ms", "drs", "doz", "mcf", "docent", "emeritus", "emerita"})
    | _SALUTATIONS
    | {
        "miss", "missus", "madam", "madame", "monsieur", "mlle", "mademoiselle", "senor",
        "senora", "senorita", "signor", "signora", "mevrouw", "kfm", "kffr", "kaufmann", "dottssa",
        "dottoressa", "founder", "cofounder", "gruender", "grunder", "gruenderin", "grunderin",
    }
)  # fmt: skip
_ALSO_LAST_NAMES = frozenset({"herr", "kaufmann", "gruender", "grunder", "doctor", "sir"})
# "Hr.M\u00fcller", but not "Sig.ra"
_WITHOUT_A_SPACE = re.compile(r"([^\W\d_]+)\.(?!(?:ra|na|ri|rina)\b)(?=[^\W\d_]{2})", re.IGNORECASE)
_NAMES_BEFORE_A_TITLE = frozenset({"jun", "hon"})  # "Jun Prof. Sample" can be careless or a name
_ENDS_A_PART = re.compile(
    r"[,;|/\u2022\u00b7&+()\[\]{}\"\u201c\u201d\u201e\u00ab\u00bb]|\s[-\u2013\u2014]+\s"
)
# "O Brien" is "O'Brien", and "Mac Example" is "MacExample".
_IN_ONE_WORD = _PARTICLES | {"o", "d", "l", "mac", "mc", "st", "san", "abu", "ben"}
_LONGEST_ACRONYM = 4  # "SAMPLE Sam" has a last name in capitals, and "CTO Sam Sample" a function
_JOINED_WORDS = 3  # "van der Berg" is "Vanderberg"
_PARTS_IN_EVERY_SPELLING = 4


class _Says(IntEnum):
    """What a word of a name tells about the person."""

    NOTHING = 0
    # It looks like a title or a remark: "Mag.", "CTO" and "M.A.". It can still be a first name
    # that the other name has, but two people with one title have nothing in common.
    PERHAPS = 1
    A_NAME = 2


@dataclass(frozen=True)
class _Listed:
    """A word of a name, for the list."""

    word: _Word
    token: int  # "Hans-Peter" is one token with two words
    says: _Says
    can_be_last: bool = False
    salutes: bool = False  # "M.", "Hr." or "Don", which can also be a first name


def _is_a_salutation(token: str) -> bool:
    words = _plain_words(token)
    if (_SALUTATIONS | _SALUTATIONS_OR_NAMES).issuperset(words):
        return True
    return _SHORT_WITH_DOT.fullmatch(unicodedata.normalize("NFC", token)) is not None


def _is_initial(word: str) -> bool:
    """One letter, but not a whole name in a script without capital letters."""
    return len(word) == 1 and word.upper() != word.lower()


def _has_only_initials(token: str) -> bool:
    return all(map(_is_initial, _plain_words(token)))


def _is_a_word(token: str) -> bool:
    """Written like a name: "Mag", but neither "Mag." nor "mag" nor "MAG"."""
    return token.isalpha() and token.istitle()


def _for_the_list(word: _Word) -> _Word:
    """Without the "e" of a written umlaut as well: "Mueller", "Müller" and "Muller" are one."""
    shorter = {_WRITTEN_UMLAUT_IN_LAST.sub(r"\1", form).replace("aa", "a") for form in word.spelled}
    is_whole = not any(map(_is_initial, word.spelled)) and max(map(len, word.spelled)) == 1
    return _Word(word.spelled | shorter, short=word.short and not is_whole)


def _is_certain_title(token: str, *, is_mixed: bool) -> bool:
    """ "Dr.", "Dipl.-Ing.", "Miss" and "PhD", but not "Mag" or "Mba"."""
    words = _plain_words(token)
    if any(word in _NEVER_A_FIRST_NAME for word in words):
        with_dot = any(f"{word}." in token.casefold() for word in words)
        return with_dot or _SAYS_NOTHING.union(_NEVER_A_FIRST_NAME).issuperset(words)
    is_degree = _is_degree(token) and not _has_only_initials(token)
    return is_mixed and is_degree and not _is_a_word(token)


def _titles_in(
    tokens: Sequence[str], *, is_mixed: bool, is_first: bool, with_lists: bool
) -> dict[int, _Says]:
    """The places of the titles and degrees in a part of a name, and of what belongs to them."""
    found: dict[int, _Says] = {}
    for place, token in enumerate(tokens):
        words = _plain_words(token)
        is_certain = _is_certain_title(token, is_mixed=is_mixed)
        is_title = is_certain
        # "Mag." is a title in both readings, and only "Mag" can be a name.
        is_listed = with_lists or "." in token
        if is_listed and not (is_first and place == 0 and _has_only_initials(token)):
            is_title = is_title or _is_title(token) or _is_degree(token)
            is_title = is_title or _SAYS_NOTHING.issuperset(words) or "".join(words) in DEGREES
        if not is_title and place - 1 in found:
            is_behind_a_title = token.islower() or (token.endswith(".") and len(words[0]) > 1)
            is_title = is_mixed and is_behind_a_title  # "Dr. rer. nat." and "Dipl. Forstw."
            for count in (1, 2) if with_lists else ():
                if _plain_words(" ".join(tokens[place : place + count])) in HONORARY:
                    found.update(dict.fromkeys(range(place, place + count), _Says.PERHAPS))
                    is_title = True
        if not is_title:
            continue
        is_lower = is_mixed and token.islower()
        is_dotted = "." in token and not is_certain and not is_lower
        found[place] = _Says.PERHAPS if is_dotted else _Says.NOTHING
        before = place - 1 if not TITLES.isdisjoint(words) else -1  # "Sample, Jun PhD"
        while before >= 0 and BEFORE_A_TITLE.issuperset(_plain_words(tokens[before])):
            is_name_too = not _NAMES_BEFORE_A_TITLE.isdisjoint(_plain_words(tokens[before]))
            if is_name_too and _is_a_word(tokens[before]) and not with_lists:
                break
            found[before] = _Says.PERHAPS if is_name_too else _Says.NOTHING
            before -= 1
    return found


def _last_names(
    tokens: Sequence[str], titles: dict[int, _Says], *, is_mixed: bool, with_lists: bool
) -> tuple[int | None, set[int]]:
    """Where the last name should be, and every place where it can be.

    A name can be turned, and more can stand behind it.
    """
    names = [
        place
        for place, token in enumerate(tokens)
        if place not in titles and not _has_only_initials(token)
    ]
    end = len(tokens) - 1
    found: set[int] = set()
    if end in titles and _is_a_word(tokens[end]):  # "Kim Ing", or "Sample Founder"
        is_certain = _is_certain_title(tokens[end], is_mixed=is_mixed)
        is_name_too = not _ALSO_LAST_NAMES.isdisjoint(_plain_words(tokens[end]))
        if len(names) < 2 and len(tokens) > 1:
            return end, {end, *(names if is_certain and not is_name_too else ())}
        if is_mixed or DEGREES.isdisjoint(_plain_words(tokens[end])):
            found.add(end)
    last = None
    while names and last is None:
        *others, place = names
        token = tokens[place]
        word = "".join(_plain_words(token))
        is_generation = _generation(token) is not None and (with_lists or not _is_a_word(token))
        if others and word in SURNAMES_TOO:
            found.add(place)  # "Sam Sample Junior" and "Kim Senior"
        elif others and (word in ("jr", "sr") or is_generation):
            titles[place] = _Says.NOTHING
        elif not (is_mixed and len(others) > 1 and (token.isupper() or token.islower())):
            last = place  # everything else was behind the name, as in "Sam Sample ETH"
            break
        names = others
    capitals = [place for place in names if is_mixed and tokens[place].isupper()]
    found.update(p for p in capitals if len(tokens[p]) > _LONGEST_ACRONYM or len(names) <= 2)
    return last, found if last is None else found | {last}


def _particles_of(tokens: Sequence[str], last: Iterable[int]) -> set[int]:
    """The places of "van der" in front of a last name."""
    found = set()
    for place in last:
        before = place - 1
        while before >= 0 and _PARTICLES.issuperset(_plain_words(tokens[before])):
            found.add(before)
            before -= 1
    return found


def _with_a_space(found: re.Match[str]) -> str:
    is_title = not (TITLES | _NEVER_A_FIRST_NAME).isdisjoint(_plain_words(found[1]))
    return f"{found[0]} " if is_title else found[0]


def _read(name: str, *, with_lists: bool) -> tuple[_Listed, ...]:
    text = "".join(char for char in name if unicodedata.category(char) != "Cf")
    text = _APOSTROPHES.sub("", " ".join(text.split()))
    is_mixed = not (text.isupper() or text.islower())
    text = text if is_mixed else text.title()
    for pattern, replacement in _PHRASES:
        text = pattern.sub(replacement, text)
    text = _WITHOUT_A_SPACE.sub(_with_a_space, text)
    parts = [part.split() for part in _ENDS_A_PART.split(text)]
    parts = [part for part in ([t for t in part if _PIECES.search(t)] for part in parts) if part]
    titles = [
        _titles_in(part, is_mixed=is_mixed, is_first=index == 0, with_lists=with_lists)
        for index, part in enumerate(parts)
    ]
    # The last name stands in the first part that has a name: "Sample, Sam".
    names = [
        [t for i, t in enumerate(part) if i not in found]
        for part, found in zip(parts, titles, strict=True)
    ]
    with_names = [index for index, tokens in enumerate(names) if tokens]
    first = next(
        (i for i in with_names if not (is_mixed and all(map(_looks_like_a_remark, names[i])))),
        with_names[0] if with_names else None,  # not the "(FH)" of "Dipl.-Ing. (FH) Sam Sample"
    )
    if first is None:  # "Dr. Herr"
        first = next((i for i, part in enumerate(parts) if len(part) > 1), None)
    if first is None:
        return ()
    main, last = _last_names(parts[first], titles[first], is_mixed=is_mixed, with_lists=with_lists)
    particles = _particles_of(parts[first], last)
    # "Herr, Sam"
    before = {(i, len(part) - 1) for i, part in enumerate(parts[:first]) if _is_a_word(part[-1])}
    words: list[_Listed] = []
    number = 0
    for index, tokens in enumerate(parts):
        has_name = False
        for place, token in enumerate(tokens):
            number += 1
            is_title = place in titles[index]
            salutes = _is_a_salutation(token)
            salutes = salutes and not (is_title and _SALUTATIONS.isdisjoint(_plain_words(token)))
            if has_name and place == len(tokens) - 1:
                salutes = False  # "Paul M." has a short last name
            has_name = has_name or not (is_title or salutes)
            is_here = index == first
            can_be_last = (is_here and place in last) or (index, place) in before
            is_behind = len(names[first]) > 1 and (not is_here or place == len(tokens) - 1)
            says = _Says.A_NAME
            if is_title:
                says = titles[index][place]
            elif is_here and place in particles:
                says = _Says.NOTHING
            elif _PARTICLES.issuperset(_plain_words(token)) and not can_be_last:
                is_name = _is_a_word(token) and not with_lists
                says = _Says.A_NAME if is_name else _Says.PERHAPS
            elif "".join(_plain_words(token)) in SURNAMES_TOO and (with_lists or is_behind):
                says = _Says.PERHAPS
            elif is_behind and len(_plain_words(token)) > 1 and _has_only_initials(token):
                # "Sam Sample, M.A.", or the first names of "Garcia Lopez". "i.R." is never one.
                says = _Says.PERHAPS if token.isupper() or not is_mixed else _Says.NOTHING
            elif is_mixed and not (is_here and place == main) and _looks_like_a_remark(token):
                says = _Says.PERHAPS
            words.extend(
                _Listed(_for_the_list(word), number, says, can_be_last, salutes)
                for word in _words_of(token)
            )
    return tuple(words)


_LINKS = _PARTICLES.union(*map(_spellings, SUBJECT_WORDS))  # "Lehrstuhl f\u00fcr Informatik"


def _is_a_function(text: str) -> bool:
    """ "Personalleiter", "Head of People" or "Recruiting", but neither "Anna" nor "Dean"."""
    if any(person_rank(kind, text) != OTHER for kind in ORDERED_KINDS):
        return True
    words = [forms for forms in map(_spellings, _PIECES.findall(text)) if forms.isdisjoint(_LINKS)]
    is_known = not any(map(_MAILBOX_WORDS.isdisjoint, words))
    return is_known and any(map(_MAILBOX_OR_NAME.isdisjoint, words))


def _without_functions(name: str) -> str:
    """ "Frau M\u00fcller" of "Frau M\u00fcller, Personalabteilung" and "Frau M\u00fcller (HR)"."""
    first, *others = _ENDS_A_PART.split(name)
    return ", ".join((first, *(part for part in others if not _is_a_function(part))))


@lru_cache(maxsize=4096)
def _readings(name: str) -> tuple[tuple[_Listed, ...], ...]:
    """The words of a name, with everything on the lists as a title and with it as a name.

    And once more without a function behind it. One reading that fits is enough, so another one
    can only make somebody count as listed.
    """
    found = [_read(name, with_lists=with_lists) for with_lists in (True, False)]
    if (shorter := _without_functions(name)) != name:
        found += [_read(shorter, with_lists=with_lists) for with_lists in (True, False)]
    return tuple(dict.fromkeys(found))


def _looks_like_a_remark(token: str) -> bool:
    """ "founder" or "CTO" in a name that is not written like this as a whole."""
    is_acronym = token.isupper() and token.isalpha() and len(token) <= _LONGEST_ACRONYM
    return len(token) > 1 and (token.islower() or is_acronym)


def _joined(words: Sequence[_Listed]) -> _Word:
    """In every spelling of the first few parts. All of them would be too many for a long name."""
    spelled = {""}
    for place, word in enumerate(words):
        forms = word.word.spelled if place < _PARTS_IN_EVERY_SPELLING else {min(word.word.spelled)}
        spelled = {start + form for start in spelled for form in forms}
    return _Word(frozenset(spelled))


def _without(name: Sequence[_Listed], places: range) -> list[_Listed]:
    """What is left of a name that can be a first name."""
    tokens = {name[place].token for place in places}
    return [w for w in name if w.says != _Says.NOTHING and w.token not in tokens]


def _has_a_first_name(words: Iterable[_Listed]) -> bool:
    return any(word.says == _Says.A_NAME and not word.salutes for word in words)


def _have_a_common_first_name(one: Sequence[_Listed], two: Sequence[_Listed]) -> bool:
    """Whether any word of one fits any word of the other. Without a word nothing speaks for two."""

    def forms(words: Sequence[_Listed]) -> list[tuple[_Word, _Says]]:
        # "Xiao Ming" is "Xiaoming".
        pairs = [(_joined(pair), min(word.says for word in pair)) for pair in pairwise(words)]
        return [*((word.word, word.says) for word in words), *pairs]

    if not (_has_a_first_name(one) and _has_a_first_name(two)):
        return True
    return any(
        _Says.A_NAME in (says, other_says) and (word.fits(other) or _is_short_form(word, other))
        for word, says in forms(one)
        for other, other_says in forms(two)
    )


def _shares_last_name(one: Sequence[_Listed], two: Sequence[_Listed]) -> bool:
    """Whether the last name of the first is anywhere in the second, and the rest fits."""
    for place, last in enumerate(one):
        if not last.can_be_last or last.word.short:
            continue
        rest = _without(one, range(place, place + 1))
        for start in range(len(two)):
            for end in range(start + 1, min(start + _JOINED_WORDS, len(two)) + 1):
                run = two[start:end]
                if not last.word.equals(_joined(run)):
                    continue
                others = _without(two, range(start, end))
                names = {w.token for w in run if _IN_ONE_WORD.isdisjoint(w.word.spelled)}
                if len(names) > 1 and not others:
                    continue  # "Sam Berg" is not "Anna Samberg"
                if _have_a_common_first_name(rest, others):
                    return True
    return False


def can_be_listed_as(listed: str, name: str) -> bool:
    """Whether two names at one place can be one person, for the do-not-contact list.

    They share a word that is the last name of at least one of them, and of the other words any
    one fits any other: it is equal, an initial, or the beginning with at least three letters. So
    a title or a function that nobody knows never hides somebody whose first name is there too.
    With only a salutation in front of the last name, as in "M. Dupont", or a function behind it,
    as in "Frau M\u00fcller, Personalabteilung", nothing tells two apart.
    Relatives and namesakes can count as listed, which is better than a message to somebody who
    does not want one.
    """
    return any(
        _shares_last_name(one, two) or _shares_last_name(two, one)
        for one in _readings(listed)
        for two in _readings(name)
    )


def has_only_a_salutation(name: str) -> bool:
    """ "M. Dupont" and "Herrn M\u00fcller". "Dear M. Dupont," reads as if M. were a first name.

    Not "Dr. Sample", which a greeting can have, and not "Don Sample" or "Th. Sample": those can
    be first names. An unknown short word counts as a salutation only for the list.
    """
    others = _beside_the_last_name(name)
    known = {
        word.token
        for word in others
        if word.salutes and not _KNOWN_SALUTATIONS.isdisjoint(word.word.spelled)
    }
    if not others or others[0].token not in known:
        return False
    return all(
        word.says != _Says.A_NAME or (word.token in known and max(map(len, word.word.spelled)) <= 2)
        for word in others
    )


def has_only_initials(name: str) -> bool:
    """ "M. Huber", who can be a Martin behind "Professor", but not "Hr. Huber"."""
    others = _beside_the_last_name(name)
    return bool(others) and all(max(map(len, word.word.spelled)) == 1 for word in others)


def _beside_the_last_name(name: str) -> list[_Listed]:
    words = next(iter(_readings(name)), ())
    return [word for word in words if word.salutes or not word.can_be_last]


# --- people ---------------------------------------------------------------------------------


def identify(name: str, other: str, clues: Clues) -> Identity:
    """Whether a person who was found is the stored one.

    The same address or page is proof when the names allow it. A page that is merely among the
    evidence is not, because it can list both. Without proof only the full name in the same
    group counts, and not when page and address both speak against it.

    A page can be the list of the staff, so for a shorter name another address there speaks
    against it. "S. Sample" can be Sam and Sara, and the page is no proof at all: only an address
    that is named after them is.
    """
    one, two = _parse(name), _parse(other)
    if one is None or two is None:
        return Identity.DIFFERENT
    names = _compare(one, two)
    if names == Names.DIFFERENT:
        # One address of two people: a relative, a mistake, or a name that has changed.
        is_unexplained = clues.address and _have_a_common_word(one, two)
        return Identity.UNCLEAR if is_unexplained else Identity.DIFFERENT
    if names == Names.CLOSE:
        return Identity.UNCLEAR if clues.address or clues.page else Identity.DIFFERENT
    if names == Names.POSSIBLE:
        is_proven = clues.address and clues.named
        is_contradicted = clues.address is False or clues.apart
        if clues.page and not is_contradicted and _have_first_names(one, two):
            is_proven = True
        return Identity.SAME if is_proven else Identity.UNCLEAR
    if clues.address or clues.page:
        return Identity.SAME
    is_contradicted = clues.address is False and clues.page is False
    return Identity.SAME if clues.group and not is_contradicted else Identity.UNCLEAR


def _have_first_names(one: _Name, two: _Name) -> bool:
    """Whether two names that can be one both start with the same written out first name.

    Not "S. Sample", "J. Robin Sample" or "Prof. Sample". "Sample Sam" is only turned. A remark
    behind one of them can be there because the page has two people of that name.
    """
    if one.remark != two.remark:
        return False
    if not one.last.equals(two.last):
        return not any(word.short for word in (*one.words, *two.words))
    if not one.given or not two.given:
        return False
    first, second = one.given[0], two.given[0]
    return first.equals(second) and not (first.short or second.short)


def _have_a_common_word(one: _Name, two: _Name) -> bool:
    """Whether they share a first or last name, not only an initial or a "van"."""
    return any(
        word.equals(other) and not word.short and _PARTICLES.isdisjoint(word.spelled)
        for word in one.words
        for other in two.words
    )


def _is_named_after(value: str, name: _Name | None) -> bool:
    """ "sam@", "s.sample@" and "samsample2@" for Sam Sample."""
    if name is None or is_office_address(value):
        return False
    words = re.split(r"[\W\d_]+", value.partition("@")[0].casefold())
    if any(not word.short and not word.spelled.isdisjoint(words) for word in name.words):
        return True
    return _has_last_name(value, name)


def _is_clearly_named_after(value: str, name: _Name | None) -> bool:
    """The same, but only digits may follow the last name: "bergbau@" is not that of Sam Berg."""
    if name is None or is_office_address(value):
        return False
    words = _local_words(value)
    joined = "".join(words)
    if any(not own.short and not own.spelled.isdisjoint(words) for own in name.given):
        return True
    return any(
        words[-1:] == [spelled] or (len(spelled) >= _LONG_ENOUGH and joined.endswith(spelled))
        for word in (*name.last_words[-1:], name.last)
        for spelled in word.spelled
    )


def _has_last_name(value: str, name: _Name) -> bool:
    words = re.split(r"[\W\d_]+", value.partition("@")[0].casefold())
    joined = "".join(words)
    for spelled in name.last.spelled:
        if spelled in words:
            return True
        _, found, rest = joined.partition(spelled)
        # "samplelab@" is that of the lab, but "golab@" is that of Lukasz Golab.
        if found and len(spelled) >= _LONG_ENOUGH and rest not in OFFICE_WORDS:
            return True
    return False


def compare_addresses(
    name: str, addresses: Iterable[Address], other: str, others: Iterable[Address]
) -> Clues:
    """What the published addresses of two people say about whether they are one.

    Only their own count: those that were published as a person's, and those named after them.
    Everybody at an institute can have "informatik@" next to it. So when each of them has an
    address with the own name, and not the same one, nothing else they share is proof.
    """
    people = (_parse(name), _parse(other))
    published = [
        [a for a in given if not is_office_address(a.value)] for given in (addresses, others)
    ]
    named = [
        {a.value for a in given if _is_clearly_named_after(a.value, person)}
        for given, person in zip(published, people, strict=True)
    ]
    own = [
        {a.value for a in given if a.is_personal or _is_named_after(a.value, person)}
        for given, person in zip(published, people, strict=True)
    ]
    mine, theirs = ({a.value for a in given} for given in published)
    apart = bool(mine - theirs and theirs - mine)
    if all(named) and named[0].isdisjoint(named[1]):
        return Clues(address=False, apart=apart)
    if common := own[0] & own[1]:
        is_named = not common.isdisjoint(named[0] | named[1])
        return Clues(address=True, named=is_named, apart=apart)
    return Clues(address=False if all(own) else None, apart=apart)


def _local_words(value: str) -> list[str]:
    return [word for word in re.split(r"[\W\d_]+", value.partition("@")[0].casefold()) if word]


def _with_umlauts(word: _Word) -> _Word:
    """ "muller" as "mueller" as well, and the other way round: a page can forget an umlaut."""
    spelled = {_WRITTEN_UMLAUT_IN_LAST.sub(r"\1", form) for form in word.spelled} | word.spelled
    spelled |= {
        f"{form[: index + 1]}e{form[index + 1 :]}"
        for form in word.spelled
        for index, letter in enumerate(form)
        if letter in "aou"
    }
    return replace(word, spelled=frozenset(spelled))


# --- names in texts -------------------------------------------------------------------------


@dataclass(frozen=True)
class WrittenName:
    """The words by which a text can name somebody on the list, in one reading of their name."""

    last: frozenset[str]
    first: tuple[frozenset[str], ...]  # first and middle names that are written out
    initials: frozenset[str]  # of first names of which only the first letter is known
    is_certain: bool  # not only when a word of a title is taken for a name


def spellings(word: str) -> frozenset[str]:
    """ "mueller" and "muller" for "Müller"."""
    return _spellings(word)


@lru_cache(maxsize=4096)
def written_names(name: str) -> tuple[WrittenName, ...]:
    """The best reading comes first. Umlauts are written in every way."""
    found: dict[WrittenName, None] = {}
    for number, words in enumerate(_readings(name)):
        for place, word in enumerate(words):
            if not word.can_be_last or word.word.short:
                continue
            rest = _without(words, range(place, place + 1))
            rest = [w for w in rest if w.says == _Says.A_NAME] or rest
            names = [w.word for w in rest if not w.word.short]
            found[
                WrittenName(
                    last=_with_umlauts(word.word).spelled,
                    first=tuple(_with_umlauts(own).spelled for own in names),
                    initials=frozenset(f[0] for w in rest if w.word.short for f in w.word.spelled),
                    is_certain=not number and word.says == _Says.A_NAME,
                )
            ] = None
    if found and not any(one.is_certain for one in found):
        return tuple(replace(one, is_certain=True) for one in found)
    return tuple(found)


def is_known_by_an_initial(name: str) -> bool:
    """ "S. Sample", of whom no first name is written out. In a text "a young" is not A. Young."""
    found = written_names(name)
    return any(one.initials for one in found) and not any(one.first for one in found)


# --- whose mailbox it is --------------------------------------------------------------------


class Mailbox(StrEnum):
    """What the part of an address before the "@" says about who reads it."""

    KNOWN_PERSON = "known_person"  # somebody known at the place has this name
    OFFICE = "office"  # an office word, or what a team works on
    PERSON = "person"  # written like a first and a last name, and nobody knows whose
    UNCLEAR = "unclear"


# "drsample@" is that of Dr. Sample. The rest must be a name, so "drost@" stays what it is.
_JOINED_TITLES = ("prof", "dr", "mrs", "mr", "ms", "herr", "frau")
# "hr@" is that of human resources.
_TITLES_IN_AN_ADDRESS = (_NEVER_A_FIRST_NAME - {"hr"}) | {
    "ms", "mx", "mag", "ing", "phd", "msc", "univ",
}  # fmt: skip


@dataclass(frozen=True)
class _Owner:
    """One way to read the name of a person whose address is looked for."""

    last: frozenset[str]  # "sample", and also "vansample" of "van Sample"
    given: tuple[_Word, ...]  # everything else that can be a name
    certain: tuple[_Word, ...]  # of these the words that do not look like a title or remark


def _words_before_at(value: str) -> list[list[str]]:
    """The words of an address without "+tag", and once more without titles."""
    local = value.partition("@")[0].partition("+")[0].casefold()
    words = [word for word in re.split(r"[\W\d_]+", local) if word]
    without = [word for word in words if word not in _TITLES_IN_AN_ADDRESS]
    if len(words) == 1:
        rests = (words[0].removeprefix(title) for title in _JOINED_TITLES)
        found = [[rest] for rest in rests if rest != words[0] and len(rest) >= _SHORT_FORM]
        return [words, *found]
    return [words, without] if without and without != words else [words]


@lru_cache(maxsize=4096)
def _owners(name: str) -> tuple[_Owner, ...]:
    """In doubt an address is that of this person, so umlauts count in every spelling."""
    found: dict[_Owner, None] = {}
    for words in _readings(name):
        for place, word in enumerate(words):
            if not word.can_be_last or word.word.short:
                continue
            last = _with_umlauts(word.word).spelled
            token = [other for other in words if other.token == word.token]
            forms = set(last) | (_joined(token).spelled if len(token) > 1 else set())
            start = place
            while start and not _PARTICLES.isdisjoint(words[start - 1].word.spelled):
                start -= 1
                before = _joined(words[start:place]).spelled
                forms |= {particles + form for particles in before for form in last}
            rest = _without(words, range(place, place + 1))
            given = tuple(_with_umlauts(other.word) for other in rest)
            certain = tuple(_with_umlauts(o.word) for o in rest if o.says == _Says.A_NAME)
            found[_Owner(frozenset(forms), given, certain)] = None
            if not _has_a_first_name(rest):
                found[_Owner(frozenset(forms), (), ())] = None  # "paul.dupont@" of "M. Dupont"
    return tuple(found)


def _is_first(word: str, given: Sequence[_Word]) -> bool:
    """Whether a word is one of these names. One for a mailbox only when it is the first name:
    "dev@" is that of Dev Patel, but "data@" is not that of "Sam Sample - Head of Data"."""
    names = given[:1] if word in _MAILBOX_WORDS else given
    return any(not own.short and word in own.spelled for own in names)


def _is_made_of(text: str, names: Sequence[_Word]) -> bool:
    """Whether it consists of the beginnings of these names, in order: "s", "sam" or "hp"."""
    if not text or not names:
        return not text
    first, *others = names
    return _is_made_of(text, others) or any(
        long.startswith(text[:count]) and _is_made_of(text[count:], others)
        for long in first.spelled
        for count in range(1, len(text) + 1)
    )


def _stands_for_given(text: str, given: Sequence[_Word]) -> bool:
    """Whether a part of an address can stand for the first names: "s", "samuel" or "robin"."""
    if text in _MAILBOX_WORDS:
        return _is_first(text, given)
    word = _Word(frozenset({text}), short=len(text) == 1)
    if any(own.fits(word) or _is_short_form(word, own) for own in given):
        return True
    # The first few are enough, and more would take long for a name of a hundred letters.
    return _is_made_of(text, given[:3])


def _around(word: str, last: Iterable[str]) -> set[str]:
    """ "s" for "ssample" and "samples"."""
    rests = {rest for own in last for rest in (word.removesuffix(own), word.removeprefix(own))}
    return rests - {word, ""}


def _can_be_read_by(words: Sequence[str], owner: _Owner) -> bool:
    given, last = owner.given, owner.last
    if len(words) == 1:
        (word,) = words
        rests = _around(word, last) & _MAILBOX_WORDS
        if any(not _is_first(rest, given) for rest in rests):
            return False  # "samplelab@", which begins like Sam as well
        if word in last or _is_first(word, given):
            return True
        longer = _Word(frozenset({word}))
        if word not in _MAILBOX_WORDS and any(
            not own.short and _is_short_form(longer, own) for own in given
        ):
            return True
    # In "mgarcia@" of Maria Garcia Lopez the middle word is the last name.
    middle = {form for own in given[1:] if not own.short for form in own.spelled}
    if given and any(
        _stands_for_given(rest, given)
        for word in words
        for rest in _around(word, last | (middle - _MAILBOX_WORDS))
    ):
        return True
    initials = {own[0] for own in last}
    for place, word in enumerate(words):
        others = [w for i, w in enumerate(words) if i != place and w not in _PARTICLES]
        is_plain = word not in _MAILBOX_WORDS
        is_first = _is_first(word, given)
        if is_plain and (word in last or is_first) and _MAILBOX_WORDS.issuperset(others):
            return True  # "sam.jobs@"
        if word in last and (not given or any(_stands_for_given(o, given) for o in others)):
            return True
        is_like_first = is_plain and any(
            not own.short and _is_short_form(_Word(frozenset({word})), own) for own in given
        )
        if (is_first or is_like_first) and all(
            # "sam.s@", and "anna.maria@" for Anna Maria Weber, but not "anna.maria.huber@"
            other in last or other in initials or _stands_for_given(other, given)
            for other in others
        ):
            return True
    return False


def can_be_address_of(value: str, name: str) -> bool:
    """Whether an address can be that of this person: "sam@", "s.sample@" or "ssample2@".

    This is the broad question of the do-not-contact list. "robin.sample@" is not that of Sam
    Sample, but "samuel.sample@" is, as in `can_be_listed_as`.
    """
    if is_office_address(value):
        return False
    return any(
        _can_be_read_by(words, owner)
        for words in _words_before_at(value)
        if words
        for owner in _owners(name)
    )


def _is_written_for(words: Sequence[str], owner: _Owner) -> bool:
    """Whether an address is made of this name and of nothing else that could be somebody."""
    given, last = owner.certain, owner.last
    initials = {own[0] for word in given for own in word.spelled}

    def is_given(word: str) -> bool:
        return word in initials or _is_first(word, given)

    if len(words) == 1:
        (word,) = words
        first_and_initial = {
            f"{own}{letter}"
            for name in given
            if not name.short
            for own in name.spelled
            for letter in {form[0] for form in last}
        }
        in_a_row = _joined_initials(given)
        return (
            word in last
            or _is_first(word, given)
            or word in first_and_initial
            or any(is_given(rest) or rest in in_a_row for rest in _around(word, last))
        )
    has_last = any(word in last for word in words)
    others = [word for word in words if word not in last and word not in _PARTICLES]
    if has_last and all(map(is_given, others)):
        return True
    if has_last and any(map(is_given, others)):
        return _MAILBOX_WORDS.isdisjoint(others)  # "sam.sample.extern@"
    return any(_is_first(word, given) for word in words) and all(
        is_given(word) or word in {own[0] for own in last} for word in words
    )


def _joined_initials(given: Sequence[_Word]) -> set[str]:
    """ "hp" for Hans-Peter."""
    found = {""}
    for word in given[:3]:
        found = {start + letter for start in found for letter in {own[0] for own in word.spelled}}
    return found


def _is_a_mailbox(name: str) -> bool:
    """A result can call a team a person: "Recruiting Team"."""
    words = [form for word in _PIECES.findall(name) for form in _spellings(word)]
    return bool(words) and all(word in _MAILBOX_WORDS for word in words)


def mailbox_of(value: str, names: Iterable[str]) -> Mailbox:
    """Who reads an address, by these names of everybody who is known at the place.

    The beginning of a first name is not enough: "math@" is not that of Mathias. The list has a
    broader question, `can_be_address_of`.
    """
    readings = [words for words in _words_before_at(value) if words]
    if not readings:
        return Mailbox.UNCLEAR
    is_only_office = is_office_address(value) and len(readings[0]) == 1
    if not is_only_office and any(
        _is_written_for(words, owner)
        for name in names
        if not _is_a_mailbox(name)
        for owner in _owners(name)
        for words in readings
    ):
        return Mailbox.KNOWN_PERSON
    if is_office_address(value):
        return Mailbox.OFFICE
    words = readings[-1] if len(readings[0]) > 1 else readings[0]
    about = [word for word in words if word in _MAILBOX_WORDS]
    if about and (len(about) == len(words) or not _MAILBOX_OR_NAME.issuperset(about)):
        return Mailbox.OFFICE
    local = value.partition("@")[0].partition("+")[0].casefold()
    return Mailbox.PERSON if _FIRST_AND_LAST.fullmatch(local) else Mailbox.UNCLEAR


def is_private_address(value: str, names: Iterable[str]) -> bool:
    """Whether an email address looks like that of one person: by its form, or by these names."""
    return mailbox_of(value, names) in (Mailbox.KNOWN_PERSON, Mailbox.PERSON)


def _have_one_last_name(name: str, other: str) -> bool:
    """Whatever the first names are. "Sam Sample Jr." is not his father."""
    parsed = [found.generation for text in (name, other) if (found := _parse(text))]
    return len(set(parsed)) < 2 and any(
        mine.can_be_last and theirs.can_be_last and mine.word.equals(theirs.word)
        for one in _readings(name)
        for two in _readings(other)
        for mine in one
        for theirs in two
    )


def share_an_own_address(
    name: str, addresses: Iterable[Address], other: str, others: Iterable[Address]
) -> bool:
    """Whether two people of one last name have the same address: "Michael" and "Mike" Example.

    It must be an address of each of them, not one of an office or a subject.
    """
    mine, theirs = (
        {a.value for a in given if a.is_personal or can_be_address_of(a.value, own)}
        for own, given in ((name, addresses), (other, others))
    )
    common = {v for v in mine & theirs if mailbox_of(v, (name, other)) != Mailbox.OFFICE}
    return bool(common) and _have_one_last_name(name, other)


def name_in_address(value: str) -> str | None:
    """ "sam sample" for "sam.sample@", to compare it with other addresses. None for an office,
    for one that only says what it is about, and for a phrase such as "get.in.touch@"."""
    words = next(reversed([words for words in _words_before_at(value) if words]), [])
    about = [word for word in words if word in _MAILBOX_WORDS]
    is_phrase = len(words) > 1 and not _PHRASE_WORDS.isdisjoint(words)
    if is_office_address(value) or is_phrase or len(about) == len(words):
        return None
    return " ".join(words) if _MAILBOX_OR_NAME.issuperset(about) else None


def words_beyond_name(text: str, name: str) -> set[str]:
    """The words of a text that are neither titles nor part of a person's name.

    "Chair of Prof. Sample" says "chair" and "of" beyond Sam Sample, and "SampleLab" says "lab".
    """
    parsed = _parse(name)
    own = {spelled for word in (parsed.words if parsed else ()) for spelled in word.spelled}
    last = tuple(s for s in (parsed.last.spelled if parsed else ()) if len(s) >= _LONG_ENOUGH)
    beyond = set()
    for piece in _PIECES.findall(_POSSESSIVE.sub("", text)):
        spelled = _spellings(piece)
        if not own.isdisjoint(spelled) or not TITLES.isdisjoint(spelled):
            continue
        rests = {word.removeprefix(start) for word in spelled for start in last}
        rest = min(rests | {_fold(piece.casefold(), _PLAIN)}, key=len)
        beyond.add(rest)
    return beyond
