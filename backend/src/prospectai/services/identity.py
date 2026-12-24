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
from enum import StrEnum
from functools import lru_cache
from itertools import pairwise

from prospectai.services.contact_order import OFFICE_WORDS, is_office_address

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
# What a mailbox is about. "human.resources@" and "robotics@" are neither written after somebody
# nor after Rob.
_SUBJECTS = frozenset(
    {
        "accounting", "accounts", "affairs", "billing", "business", "care", "client", "clients",
        "communication", "communications", "community", "compliance", "computer", "computing",
        "customer", "customers", "data", "desk", "developer", "developers", "development",
        "engineering", "events", "finance", "front", "human", "innovation", "investor",
        "investors", "legal", "marketing", "media", "network", "new", "news", "open",
        "operations", "orders", "partner", "partners", "partnerships", "people", "press",
        "privacy", "procurement", "product", "products", "protection", "public", "relations",
        "research", "resources", "robotics", "robotik", "sales", "science", "sciences",
        "security", "software", "source", "startup", "startups", "student", "students",
        "systems", "technology", "ventures", "web",
    }
)  # fmt: skip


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


def can_be_one_name(name: str, other: str) -> bool:
    """Whether both can be the full name of one person, as it is or with initials."""
    return compare_names(name, other) in (Names.EQUAL, Names.POSSIBLE)


# --- the do-not-contact list ----------------------------------------------------------------

# Says nothing about who somebody is, on the list only: `identify` keeps to the words above.
_SAYS_NOTHING = (
    TITLES
    | (DEGREES - {"meng"})  # also a last name
    | {
        "miss", "missus", "madam", "madame", "monsieur", "mlle", "mademoiselle", "messrs", "senor",
        "senora", "senorita", "signor", "signora", "sig", "dhr", "mevr", "mevrouw", "rev",
        "reverend", "hon", "univ", "di", "mag", "lic", "kfm", "kffr", "kaufmann", "wirtsch",
        "betriebsw", "volksw", "inform", "oec", "oek", "psych", "soz", "geogr", "geol", "biol",
        "phys", "chem", "math", "stat", "jur", "techn", "dott", "dottssa", "dottoressa", "eng",
        "engr", "mgr", "bc", "mudr", "judr", "rndr", "csc", "docteur", "maitre",
        "cfa", "cpa", "pmp", "acca", "fca", "aca", "frm", "emba", "llb", "edd", "psyd", "dba",
        "jd", "bba", "bcom", "mcom", "mfa", "mpa", "mph", "mps", "msw", "rn", "pe",
        "ceo", "cto", "cfo", "coo", "cio", "cmo", "cpo", "cso", "cro", "ciso", "chro", "svp",
        "evp", "vp", "avp", "founder", "cofounder", "gruender", "grunder", "gruenderin",
        "grunderin",
    }
)  # fmt: skip
# "Robin Sample, M.S." has no other first names, but "Sample, M.S." has.
_DOTTED_BEHIND = frozenset({"ma", "ba", "ms", "bs", "bsc", "msc", "md", "jd", "sj", "mm", "mps"})
_ENDS_A_PART = re.compile(
    r"[,;|/\u2022\u00b7&+()\[\]{}\"\u201c\u201d\u201e\u00ab\u00bb]|\s[-\u2013\u2014]+\s"
)
_IN_ONE_WORD = _PARTICLES | {"o", "d", "l"}  # "O Brien" is "O'Brien"
_TITLES_AND_FIRST_NAMES = frozenset({"mag", "di"})
_LONGEST_ACRONYM = 4  # "SAMPLE Sam" has a last name in capitals, and "CTO Sam Sample" a function
_JOINED_WORDS = 3  # "van der Berg" is "Vanderberg"


@dataclass(frozen=True)
class _Listed:
    """A word of a name, for the list."""

    word: _Word
    token: int  # "Hans-Peter" is one token with two words
    tells: bool  # False for a title, a degree, a "von", and everything that looks like one
    can_be_last: bool = False
    can_be_first: bool = False  # it tells something, or it is "Mag" and not "Mag."


def _is_initial(word: str) -> bool:
    """One letter, but not a whole name in a script without capital letters."""
    return len(word) == 1 and word.upper() != word.lower()


def _for_the_list(word: _Word) -> _Word:
    """Without the "e" of a written umlaut as well: "Mueller", "Müller" and "Muller" are one."""
    shorter = {_WRITTEN_UMLAUT_IN_LAST.sub(r"\1", form).replace("aa", "a") for form in word.spelled}
    is_whole = not any(map(_is_initial, word.spelled)) and max(map(len, word.spelled)) == 1
    return _Word(word.spelled | shorter, short=word.short and not is_whole)


def _silent_words(tokens: Sequence[str]) -> set[int]:
    """The places of the titles and degrees in a part of a name, and of what belongs to them."""
    silent: set[int] = set()
    after_title = False
    for place, token in enumerate(tokens):
        words = _plain_words(token)
        is_glued = any(f"{title}." in token.casefold() for title in words if title in TITLES)
        is_title = _SAYS_NOTHING.issuperset(words) or _is_title(token) or _is_degree(token)
        is_title = is_title or "".join(words) in _SAYS_NOTHING or (is_glued and "-" in token)
        if not is_title and after_title:
            is_title = len(words[0]) > 1 and token.endswith(".")  # "Dipl. Forstw."
            for count in (1, 2):
                if _plain_words(" ".join(tokens[place : place + count])) in HONORARY:
                    silent.update(range(place, place + count))
                    is_title = True
        if is_title:
            silent.add(place)
            before = place - 1 if not TITLES.isdisjoint(words) else -1  # "Sample, Jun PhD"
            while before >= 0 and BEFORE_A_TITLE.issuperset(_plain_words(tokens[before])):
                silent.add(before)
                before -= 1
        after_title = place in silent
    return silent


def _last_names(
    tokens: Sequence[str], silent: set[int], *, is_mixed: bool
) -> tuple[int | None, set[int]]:
    """Where the last name should be, and every place where it can be.

    A name can be turned, and more can stand behind it.
    """
    names = [
        place
        for place, token in enumerate(tokens)
        if place not in silent and not all(map(_is_initial, _plain_words(token)))
    ]
    end = len(tokens) - 1
    is_title = end in silent and TITLES.issuperset(_plain_words(tokens[end]))
    if (
        is_title
        and len(names) < 2
        and len(silent) < len(tokens)
        and tokens[end].isalpha()
        and not tokens[end].islower()
    ):
        return end, {end}  # "Kim Ing"
    found: set[int] = set()
    last = None
    while names and last is None:
        *others, place = names
        token = tokens[place]
        if "".join(_plain_words(token)) in SURNAMES_TOO and others:
            found.add(place)  # "Sam Sample Junior" and "Kim Senior"
        elif _generation(token) is not None and others:
            silent.add(place)
        elif not (is_mixed and len(others) > 1 and (token.isupper() or token.islower())):
            last = place  # everything else was behind the name, as in "Sam Sample ETH"
            break
        names = others
    capitals = [place for place in names if is_mixed and tokens[place].isupper()]
    found.update(p for p in capitals if len(tokens[p]) > _LONGEST_ACRONYM or len(names) <= 2)
    return last, found if last is None else found | {last}


@lru_cache(maxsize=4096)
def _parse_for_list(name: str) -> tuple[_Listed, ...]:
    text = "".join(char for char in name if unicodedata.category(char) != "Cf")
    text = _APOSTROPHES.sub("", " ".join(text.split()))
    is_mixed = not (text.isupper() or text.islower())
    text = text if is_mixed else text.title()
    for pattern, replacement in _PHRASES:
        text = pattern.sub(replacement, text)
    parts = [part.split() for part in _ENDS_A_PART.split(text)]
    parts = [[t for t in part if _PIECES.search(t)] for part in parts]
    silent = [_silent_words(part) for part in parts]
    # The last name stands in the first part that has a name: "Sample, Sam".
    names = [
        [t for i, t in enumerate(part) if i not in quiet]
        for part, quiet in zip(parts, silent, strict=True)
    ]
    with_names = [index for index, tokens in enumerate(names) if tokens]
    first = next(
        (i for i in with_names if not (is_mixed and all(map(_looks_like_a_remark, names[i])))),
        with_names[0] if with_names else None,  # not the "(FH)" of "Dipl.-Ing. (FH) Sam Sample"
    )
    if first is None:
        return ()
    main, last = _last_names(parts[first], silent[first], is_mixed=is_mixed)
    is_complete = len(names[first]) > 1
    found: list[_Listed] = []
    number = 0
    for index, tokens in enumerate(parts):
        for place, token in enumerate(tokens):
            number += 1
            can_be_last = index == first and place in last
            joined = "".join(_plain_words(token))
            is_behind = index > first or place == len(tokens) - 1
            says_nothing = (
                place in silent[index]
                or joined in SURNAMES_TOO
                or (is_complete and is_behind and "." in token and joined in _DOTTED_BEHIND)
                or (is_mixed and (index, place) != (first, main) and _looks_like_a_remark(token))
            )
            for word in map(_for_the_list, _words_of(token)):
                is_particle = not can_be_last and not _PARTICLES.isdisjoint(word.spelled)
                tells = not says_nothing and not is_particle
                can_be_first = tells or (
                    token.istitle() and token.isalpha() and joined in _TITLES_AND_FIRST_NAMES
                )
                found.append(_Listed(word, number, tells, can_be_last, can_be_first))
    return tuple(found)


def _looks_like_a_remark(token: str) -> bool:
    """ "founder" or "CTO" in a name that is not written like this as a whole."""
    is_acronym = token.isupper() and token.isalpha() and len(token) <= _LONGEST_ACRONYM
    return len(token) > 1 and (token.islower() or is_acronym)


def _fits_on_the_list(one: _Word, two: _Word) -> bool:
    return one.fits(two) or _is_short_form(one, two)


def _joined(words: Sequence[_Listed]) -> _Word:
    spelled = {""}
    for word in words:
        spelled = {start + form for start in spelled for form in word.word.spelled}
    return _Word(frozenset(spelled))


def _without(name: Sequence[_Listed], places: range) -> list[_Listed]:
    """What is left of a name that can be a first name."""
    tokens = {name[place].token for place in places}
    return [word for word in name if word.can_be_first and word.token not in tokens]


def _have_a_common_first_name(one: Sequence[_Listed], two: Sequence[_Listed]) -> bool:
    """Whether any word of one fits any word of the other. Without a word nothing speaks for two."""
    if not any(word.tells for word in one) or not any(word.tells for word in two):
        return True

    def forms(words: Sequence[_Listed]) -> list[_Word]:
        # "Xiao Ming" is "Xiaoming".
        pairs = [_joined(pair) for pair in pairwise(words)]
        return [*(word.word for word in words), *pairs]

    return any(_fits_on_the_list(a, b) for a in forms(one) for b in forms(two))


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
    a title or a function that nobody knows never hides somebody. Relatives and namesakes can
    count as listed, which is better than a message to somebody who does not want one.
    """
    one, two = _parse_for_list(listed), _parse_for_list(name)
    return _shares_last_name(one, two) or _shares_last_name(two, one)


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


def _is_first_name(word: str, person: _Name) -> bool:
    """Whether "sam@" is that of Sam Sample or of Samuel Sample."""
    if any(not own.short and word in own.spelled for own in person.given):
        return True
    is_long_enough = len(word) >= _SHORT_FORM and word not in _SUBJECTS
    return is_long_enough and any(
        long.startswith(word) for own in person.given[:1] for long in own.spelled
    )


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


@lru_cache(maxsize=4096)
def _parse_for_address(name: str) -> _Name | None:
    """A name whose address is looked for. In doubt it is that of this person."""
    found = _parse(name)
    if found is None:
        return None
    return replace(
        found,
        given=tuple(map(_with_umlauts, found.given)),
        last=_with_umlauts(found.last),
        last_words=tuple(map(_with_umlauts, found.last_words)),
    )


def is_private_address(value: str, names: Iterable[str]) -> bool:
    """Whether an email address looks like that of one person: by its form, or by these names."""
    if is_office_address(value):
        return False
    words = _local_words(value)
    is_subject = _SUBJECTS.issuperset(words)
    if not is_subject and _FIRST_AND_LAST.fullmatch(value.partition("@")[0].casefold()):
        return True
    people = [parsed for name in names if (parsed := _parse_for_address(name))]
    return any(
        _has_last_name(value, person) or (len(words) == 1 and _is_first_name(words[0], person))
        for person in people
    )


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
    if not given:
        return True  # "Prof. Sample" can have any
    if any(word.fits(_Word(frozenset({text}), short=len(text) == 1)) for word in given):
        return True
    # The first few are enough, and more would take long for a name of a hundred letters.
    return _is_made_of(text, given[:3]) or _is_short_form(_Word(frozenset({text})), given[0])


def can_be_address_of(value: str, name: str) -> bool:
    """Whether an address can be that of this person: "sam@", "s.sample@" or "ssample2@".

    `is_private_address` only says that it is somebody's. Here "robin.sample@" is not that of Sam
    Sample, but "samuel.sample@" is, as in `compare_names`.
    """
    person, words = _parse_for_address(name), _local_words(value)
    if person is None or not words or is_office_address(value):
        return False
    surnames = {
        spelled
        for word in (*person.given[1:], *person.last_words, person.last)
        if not word.short and _PARTICLES.isdisjoint(word.spelled)
        for spelled in word.spelled
    }
    if len(words) == 1 and any(words[0].removeprefix(own) in OFFICE_WORDS for own in surnames):
        return False  # "samplelab@"
    if len(words) == 1 and _can_be_first_name(words[0], person):
        return True
    for surname in surnames:
        if surname in words:
            others = list(words)
            others.remove(surname)
            if not others or any(_stands_for_given(other, person.given) for other in others):
                return True
        if any(_is_joined_name(word, surname, person.given) for word in words):
            return True
    return False


def name_in_address(value: str) -> str | None:
    """ "sam sample" for "sam.sample@", to compare it with other addresses. None for an office."""
    return " ".join(_local_words(value)) if is_private_address(value, ()) else None


def _can_be_first_name(word: str, person: _Name) -> bool:
    """ "samuel@" for Sam Sample, too. So "samberg@" counts: nobody has said whose it is."""
    is_longer = any(
        not own.short and _is_short_form(_Word(frozenset({word})), own) for own in person.given[:1]
    )
    return _is_first_name(word, person) or (is_longer and word not in _SUBJECTS)


def _is_joined_name(word: str, surname: str, given: Sequence[_Word]) -> bool:
    """ "ssample", "samuelsample" and "samples" for Sam Sample."""
    rests = {word.removesuffix(surname), word.removeprefix(surname)} - {word, ""}
    return bool(given) and any(_stands_for_given(rest, given) for rest in rests)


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
