"""Whether two published names belong to one professor.

All professors of a university share its website, its offices and often a surname. A wrong match
means a real email that praises somebody else's work, so when in doubt the answer is "unclear",
and the result is refused with a reason the user can read.

`identify` is the only place that decides. It compares the names, and `Clues` say what else the
two have in common. `compare_addresses` finds out what their addresses say. Everything here is
pure, with one row for each rule in tests/test_identity.py.

Names are folded here in a way of its own: "Müller" is "Mueller" and also "Muller". The keys of
`normalize_name` are stored and used by every agent, so they do not follow these rules.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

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
        "ing", "dipl", "mag", "mcf", "mr", "mrs", "ms", "mx", "mme", "herr", "frau", "sir", "dame",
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
DOTTED_GENERATIONS = {"sen": 1, "jun": 2}  # "Hans Smith jun.", but "Kim Sung Jun"
DOTTED_DEGREES = frozenset({"ma", "ba"})  # "Sam Sample, M.A.", but "Sam Ma"
_PHRASES = (
    (re.compile(r"\bph\.? ?d\b\.?", re.I), "PhD"),
    (re.compile(r"\bm\.? ?sc\b\.?", re.I), "MSc"),
    (re.compile(r"\bb\.? ?sc\b\.?", re.I), "BSc"),
    (re.compile(r"\bma[iî]tre(?:sse)? de conf[eé]rences\b", re.I), "Dr."),
    (re.compile(r"\b(dr|prof)\.(?=[^\W\d_]{2})", re.I), r"\1. "),
)
_REMARK = re.compile(r"\s*\([^()]*\)(?=\s*(?:,|$))")  # "(she/her)"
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


class Names(StrEnum):
    EQUAL = "equal"
    POSSIBLE = "possible"  # one of them has an initial, or a middle name more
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

    "Naoki Ii" and "Sam Junior" have such a last name, so a first and a last name must be left.
    """
    last = tokens[-1]
    if _is_degree(last) or ("." in last and _is_title(last)):
        return True
    is_never_a_name = "".join(_plain_words(last)) in ("jr", "sr")
    return _generation(last) is not None and (is_never_a_name or len(tokens) > 2)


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
    )


def _are_equal(one: Sequence[_Word], two: Sequence[_Word]) -> bool:
    return len(one) == len(two) and all(a.equals(b) for a, b in zip(one, two, strict=True))


def _is_within(few: Sequence[_Word], many: Sequence[_Word]) -> bool:
    """Whether each of the few names is one of the many, in the same order."""
    rest = iter(many)
    return all(any(word.fits(other) for other in rest) for word in few)


def _can_be_one(one: Sequence[_Word], two: Sequence[_Word]) -> bool:
    """Whether first and middle names do not contradict each other."""
    if not one or not two:
        return True
    if one[0].fits(two[0]):
        few, many = sorted((one[1:], two[1:]), key=len)
        return _is_within(few, many)
    # "J. Robin Sample" is known as Robin.
    for names, others in ((one, two), (two, one)):
        if names[0].short and len(names) > 1 and not others[0].short and names[1].equals(others[0]):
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
    if names == Names.DIFFERENT and (_are_close(one, two) or _are_close(two, one)):
        return Names.CLOSE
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
        if clues.page and clues.address is not False and _have_first_names(one, two):
            is_proven = True
        return Identity.SAME if is_proven else Identity.UNCLEAR
    if clues.address or clues.page:
        return Identity.SAME
    is_contradicted = clues.address is False and clues.page is False
    return Identity.SAME if clues.group and not is_contradicted else Identity.UNCLEAR


def _have_first_names(one: _Name, two: _Name) -> bool:
    """Whether two names that can be one both start with the same written out first name.

    Not "S. Sample", "J. Robin Sample" or "Prof. Sample". "Sample Sam" is only turned.
    """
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
    one, two = _parse(name), _parse(other)
    addresses, others = list(addresses), list(others)
    named = [
        {a.value for a in given if _is_named_after(a.value, person)}
        for given, person in ((addresses, one), (others, two))
    ]
    own = [
        {a.value for a in given if a.is_personal and not is_office_address(a.value)} | by_name
        for given, by_name in zip((addresses, others), named, strict=True)
    ]
    if all(named) and named[0].isdisjoint(named[1]):
        return Clues(address=False)
    if common := own[0] & own[1]:
        return Clues(address=True, named=not common.isdisjoint(named[0] | named[1]))
    return Clues(address=False if all(own) else None)


def is_private_address(value: str, names: Iterable[str]) -> bool:
    """Whether an email address looks like that of one person: by its form, or by these names."""
    if is_office_address(value):
        return False
    local = value.partition("@")[0].casefold()
    if _FIRST_AND_LAST.fullmatch(local):
        return True
    people = (parsed for name in names if (parsed := _parse(name)))
    return any(_has_last_name(value, person) for person in people)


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
