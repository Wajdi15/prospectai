"""Whether a message greets or names somebody on the do-not-contact list.

It looks at the text that goes out, whoever wrote it: the template, the user or Claude. A person
can be written in every way in which services/identity.py finds them again: "Sample, Sam",
"S. Sample", "Samuel Sample", or "Mueller" for "Müller". There are three answers:

* The full name anywhere, or any name of theirs in the greeting: the message is refused.
* The last name alone, further down: a sentence to confirm, because it can be somebody else.
* A name that the greeted person or somebody else at the organization has too says nothing.

services/direct_text.py takes the same people out of what Claude gets to see.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from prospectai.services.direct_text import INVISIBLE, sentences, shown_part
from prospectai.services.identity import (
    WrittenName,
    is_known_by_an_initial,
    spellings,
    written_names,
)
from prospectai.services.mailbox_words import SUBJECTS
from prospectai.services.normalize import name_words, normalize_name

LAST_NAME = (
    "“{}” can mean {}, who is on your do-not-contact list: “{}”. "
    "Keep it only if you mean somebody else."
)
# A first line with more words is not only a greeting: "Dear Sam, I would like to …".
MAX_GREETING_WORDS = 12
_SHORT_FORM = 3  # letters: "Sam" for Samuel, but "Al" is also part of "Alle"
_SHORT_WITH_DOT = 3  # letters: "Chr. Klein" is one name, "in Berlin. Klein" are two sentences
_MAX_BEFORE, _MAX_BEHIND = 4, 3  # "Sam J. van der Sample", "Sample, Sam J."

_SALUTATION_WORDS = """
    dear hello hi hey good greetings howdy welcome respected esteemed
    hallo liebe lieber liebes sehr guten gruezi servus moin werte werter gruess
    bonjour bonsoir salut cher chere chers cheres madame monsieur mesdames messieurs
"""
_TITLE_WORDS = """
    mr mrs ms mx miss sir madam herr herrn frau professor professorin prof dr doctor doktor pd
    madame monsieur mme mlle m
"""
_GREETING_WORDS = """
    morning afternoon evening day all everyone everybody everybodys folks colleagues colleague
    ladies gentlemen to whom it may concern the and of at in from for your our hiring team
    teams manager managers committee department group whole entire recruiting
    geehrte geehrter geehrten geehrtes damen herren tag morgen abend alle zusammen und an das
    die der dem den kolleginnen kollegen mitarbeiter
    equipe toute tous toutes le la les et de du des responsable recrutement
"""
_SALUTATIONS = frozenset(_SALUTATION_WORDS.split())
_TITLES = frozenset(_TITLE_WORDS.split())
# Never the long or short form of a first name: "Manager" is not Man, "Damen" is not Dam.
_ORDINARY = _SALUTATIONS | _TITLES | SUBJECTS | frozenset(_GREETING_WORDS.split())
_PARTICLE_WORDS = "van von vom zu zur der den de di da do dos del della la le du ten ter"
_PARTICLES = frozenset(_PARTICLE_WORDS.split())

# "O'Sample" is one word, and "Sample's" is "Sample" and a letter.
_WORD = re.compile(r"[^\W\d_]+(?:['\u2019\u2018\u02bc\u00b4`][^\W\d_]{2,})*")
_APOSTROPHE = re.compile(r"['\u2019\u2018\u02bc\u00b4`]")
_NEXT_TO = re.compile(r"[ \t.\-\u2010-\u2013]*\n?[ \t.\-\u2010-\u2013]*")
_AFTER_A_COMMA = re.compile(r"[ \t.]*,[ \t]*\n?[ \t]*")
# At the start of a sentence these are words: "A Sample", "I Sample".
_LETTERS_THAT_ARE_WORDS = frozenset("aeiouy")


@dataclass(frozen=True)
class _Word:
    text: str
    start: int
    end: int
    forms: frozenset[str]
    gap: str  # what stands between the word before and this one
    has_dot: bool

    @property
    def is_capital(self) -> bool:
        return self.text[0].isupper()

    @property
    def initial(self) -> str | None:
        """ "s" for "S.", "J" and the like, but not for the "A" of "A sample"."""
        if len(self.text) > 1 or not self.is_capital:
            return None
        (letter, *_) = sorted(self.forms, key=len)
        return letter if self.has_dot or letter not in _LETTERS_THAT_ARE_WORDS else None


def _forms(text: str) -> frozenset[str]:
    parts = _APOSTROPHE.split(text)
    found = spellings("".join(parts))
    # "l'Exemple" and "d'Sample": the name behind the article.
    return found | spellings(parts[-1]) if len(parts) > 1 and len(parts[0]) <= 2 else found


def _words(text: str) -> list[_Word]:
    words, end = [], 0
    for match in _WORD.finditer(text):
        has_dot = text[match.end() : match.end() + 1] == "."
        gap = text[end : match.start()] if words else ""
        words.append(_Word(match[0], match.start(), match.end(), _forms(match[0]), gap, has_dot))
        end = match.end()
    return words


def _is_short_form(word: str, name: str) -> bool:
    short, long = sorted((word, name), key=len)
    return len(short) >= _SHORT_FORM and long.startswith(short)


def _is_form_of(forms: Iterable[str], names: Iterable[str]) -> bool:
    return any(_is_short_form(form, name) for form in forms for name in names)


@dataclass(frozen=True)
class _Person:
    shown: str
    written: tuple[WrittenName, ...]

    @classmethod
    def of(cls, name: str) -> _Person:
        return cls(name, written_names(name))

    @property
    def words(self) -> set[str]:
        """Every word of the name: a text that has it can mean this person."""
        return {form for one in self.written for group in (one.last, *one.first) for form in group}

    def has_last_name(self, word: _Word) -> bool:
        """The last name alone, also as "Samples"."""
        forms = word.forms | {form[:-1] for form in word.forms if form.endswith("s")}
        # What only a second reading takes for a last name can be a degree: "CFA".
        return bool(self.written) and any(
            not one.last.isdisjoint(forms) for one in self.written if one.is_certain
        )


def _is_first_name(word: _Word, one: WrittenName) -> bool:
    """Whether a word next to the last name is a first name of theirs, in short or in full."""
    if word.initial is not None:
        letters = {name[0] for forms in one.first for name in forms} | one.initials
        return word.initial in letters
    if any(not word.forms.isdisjoint(forms) for forms in one.first):
        return True
    if not word.is_capital or not _ORDINARY.isdisjoint(word.forms):
        return False
    return any(_is_form_of(word.forms, forms) for forms in one.first) or any(
        form[0] in one.initials for form in word.forms
    )


def _before(words: Sequence[_Word], place: int) -> list[int]:
    """The places of the words that belong to the last name at `place`: "Sam J. van der"."""
    found: list[int] = []
    while place and len(found) < _MAX_BEFORE and _NEXT_TO.fullmatch(words[place].gap):
        place -= 1
        found.append(place)
    return found


def _behind(words: Sequence[_Word], place: int) -> list[int]:
    found: list[int] = []
    while place + 1 < len(words) and len(found) < _MAX_BEHIND:
        gap = words[place + 1].gap
        if not _NEXT_TO.fullmatch(gap) and (found or not _AFTER_A_COMMA.fullmatch(gap)):
            break
        place += 1
        found.append(place)
    return found


def _is_between(word: _Word) -> bool:
    """A word that can stand between the first and the last name: "van", "J.", "Berg"."""
    return word.is_capital or not _PARTICLES.isdisjoint(word.forms)


def _is_written_out(word: _Word, one: WrittenName) -> bool:
    return any(
        not word.forms.isdisjoint(forms) or _is_form_of(word.forms, forms) for forms in one.first
    )


def _are_one_name(words: Sequence[_Word], last: int, first: int) -> bool:
    """Whether an initial and a last name belong together: "a young team" and "war klein. Mit"
    have only the same letters as A. Young and M. Klein."""

    def ends_a_sentence(place: int) -> bool:
        word = words[place]
        is_short = word.is_capital and len(word.text) <= _SHORT_WITH_DOT and place != last
        return "." in words[place + 1].gap and not is_short and _TITLES.isdisjoint(word.forms)

    between = range(min(last, first), max(last, first))
    return words[last].is_capital and not any(map(ends_a_sentence, between))


def _reach(
    words: Sequence[_Word], last: int, places: Iterable[int], one: WrittenName
) -> int | None:
    """The first of these places with a first name, before a word that cannot be in a name."""
    for place in places:
        if _is_first_name(words[place], one) and (
            _is_written_out(words[place], one) or _are_one_name(words, last, place)
        ):
            return place
        if not _is_between(words[place]):
            return None
    return None


class ListedInMessage:
    """Looks for people on the list in one message.

    `listed` are the names of everybody at the organization who counts as listed, `others` those
    of everybody else there. `greeted` is whom the message is for.
    """

    def __init__(
        self,
        listed: Iterable[str],
        others: Iterable[str] = (),
        organizations: Iterable[str] = (),
        greeted: str | None = None,
    ) -> None:
        self._listed = [_Person.of(name) for name in listed]
        self._others = [_Person.of(name) for name in others]
        self._greeted = _Person.of(greeted).words if greeted else set()
        self._companies = [_words(name) for name in organizations]
        self._not_theirs = {
            *self._greeted,
            *(form for person in self._others for form in person.words),
            *(form for name in self._companies for word in name for form in word.forms),
        }

    # --- the full name ---------------------------------------------------------------------

    def named(self, subject: str, body: str) -> str | None:
        """Who is named in full, as it is shown to the user."""
        if not self._listed:
            return None
        plain = f" {normalize_name(INVISIBLE.sub('', f'{subject} {body}'))} "
        for person in self._listed:
            name = name_words(person.shown)
            if name and not is_known_by_an_initial(person.shown) and f" {name} " in plain:
                return person.shown
        for text in (subject, body):
            words = _words(INVISIBLE.sub("", text))
            taken = self._names_of_others(words)
            for person in self._listed:
                if any(self._is_named_at(words, i, person, taken) for i in range(len(words))):
                    return person.shown
        return None

    @staticmethod
    def _is_named_at(words: Sequence[_Word], place: int, person: _Person, taken: set[int]) -> bool:
        for one in person.written:
            if one.last.isdisjoint(words[place].forms):
                continue
            if _reach(words, place, _before(words, place), one) is not None:
                return True
            # In "Kim Sample, Sam Berg" the last name is Kim's.
            behind = _behind(words, place)
            if place not in taken and _reach(words, place, behind, one) is not None:
                return True
        return False

    def _names_of_others(self, words: Sequence[_Word]) -> set[int]:
        """The places of the full names of people who may be named."""
        found: set[int] = set()
        for person in self._others:
            for one in person.written:
                for place, word in enumerate(words):
                    if one.last.isdisjoint(word.forms):
                        continue
                    for other in _before(words, place):
                        if any(not words[other].forms.isdisjoint(forms) for forms in one.first):
                            found |= set(range(other, place + 1))
                            break
                        if not _is_between(words[other]):
                            break
        return found

    # --- the greeting ----------------------------------------------------------------------

    def greeted(self, body: str) -> str | None:
        """Whom the first line can greet, although they are on the list."""
        words = _greeting(_words(_first_line(body)[0])) if self._listed else []
        taken = self._names_of_others(words) | self._names_of_companies(words)
        for place, word in enumerate(words):
            is_salutation = not place and not _SALUTATIONS.isdisjoint(word.forms)
            is_title = not _TITLES.isdisjoint(word.forms)
            if (is_salutation or is_title) and place + 1 < len(words):
                continue
            # "To whom it may concern" is not about May, but "hi sam" is about Sam.
            is_written_so = word.is_capital or len(words) <= 3
            if place in taken or not is_written_so or not self._greeted.isdisjoint(word.forms):
                continue
            for person in self._listed:
                if self._can_be_greeted_with(word, person):
                    return person.shown
        return None

    @staticmethod
    def _can_be_greeted_with(word: _Word, person: _Person) -> bool:
        if person.has_last_name(word) or not word.forms.isdisjoint(person.words):
            return True
        first = [forms for one in person.written for forms in one.first]
        return _ORDINARY.isdisjoint(word.forms) and any(
            _is_form_of(word.forms, forms) for forms in first
        )

    def _names_of_companies(self, words: Sequence[_Word]) -> set[int]:
        found: set[int] = set()
        for name in self._companies:
            for start in range(len(words) - len(name) + 1):
                places = range(start, start + len(name))
                if name and all(
                    not words[place].forms.isdisjoint(word.forms)
                    for place, word in zip(places, name, strict=True)
                ):
                    found |= set(places)
        return found

    # --- the last name alone ---------------------------------------------------------------

    def warnings(self, subject: str, body: str) -> list[str]:
        """One text for each sentence with the last name of somebody who is listed."""
        if not self._listed:
            return []
        line, rest = _first_line(body)
        found = []
        for text in (subject, rest if _greeting(_words(line)) else body):
            for sentence, _ in sentences(text):
                for word in _words(sentence):
                    if word.is_capital and self._not_theirs.isdisjoint(word.forms):
                        person = next((p for p in self._listed if p.has_last_name(word)), None)
                        if person is not None:
                            quoted = shown_part(sentence, word.start, word.end)
                            found.append(LAST_NAME.format(word.text, person.shown, quoted))
        return list(dict.fromkeys(found))


def _first_line(body: str) -> tuple[str, str]:
    line, _, rest = INVISIBLE.sub("", body).strip().partition("\n")
    return line, rest


def _greeting(words: list[_Word]) -> list[_Word]:
    """The words of the greeting in a first line. None in a sentence such as "I met Sam."."""
    if not words:
        return []
    has_salutation = not _SALUTATIONS.isdisjoint(words[0].forms)
    if len(words) > MAX_GREETING_WORDS:
        if not has_salutation:
            return []
        end = next((i for i, w in enumerate(words) if i and re.search(r"[,!:;]", w.gap)), None)
        return words[: min(end or MAX_GREETING_WORDS, MAX_GREETING_WORDS)]
    is_sentence = words[-1].has_dot and len(words) > 2
    return words if has_salutation or not is_sentence else []
