"""Whom an entry on the do-not-contact list can mean: one broad rule, which needs no table of
titles to be safe. An unknown word never tells two people apart."""

from __future__ import annotations

import random
from itertools import product

import pytest

from prospectai.services.identity import can_be_listed_as

SAM = "Sam Sample"
# Everybody here counts as Sam Sample.
SPELLINGS = [
    SAM,
    "sam sample",
    "SAM SAMPLE",
    "Sam  Sample",
    # Titles that are known, and others.
    "Dr. Sam Sample",
    "Dipl.-Kfm. Sam Sample",
    "Dipl.-Wirtsch.-Ing. Sam Sample",
    "Dipl.-Ing. (FH) Sam Sample",
    "Dipl. Betriebsw. Sam Sample",
    "Univ.-Prof. DI Dr. techn. Sam Sample",
    "Miss Sam Sample",
    "Rev. Sam Sample",
    "Monsieur Sam Sample",
    "M. Sam Sample",
    "Se\u00f1or Sam Sample",
    "CTO Sam Sample",
    "Our Head of Data Sam Sample",
    "M.Sc. Sam Sample",
    # Something behind the name.
    "Sam Sample, CFA",
    "Sam Sample CFA",
    "Sam Sample MSc ETH",
    "Sam Sample, LL.M.",
    "Sam Sample M.S.",
    "Sam Sample (CTO)",
    "Sam Sample | CTO",
    "Sam Sample - Head of Data",
    "Sam Sample Jr.",
    "Sam Sample Junior",
    "Sam Sample i.R.",
    # Another order.
    "Sample Sam",
    "SAMPLE Sam",
    "Sam SAMPLE",
    "Sample, Sam",
    "Sample, Dr. Sam",
    "Sample Samuel",
    "Sample, Samuel",
    "Sample Sam Benjamin",
    "Sample S.",
    # Short and long forms, initials, middle names.
    "Samuel Sample",
    "Sammy Sample",
    "Samantha Sample",
    "S. Sample",
    "S Sample",
    "S.B. Sample",
    "SB Sample",
    "Sam B. Sample",
    "Samuel Benjamin Sample",
    "B. Sam Sample",
    "Benjamin Sam Sample",
    "Sam 'Sammy' Sample",
    "Benjamin \u201cSam\u201d Sample",
    "Benjamin (Sam) Sample",
    # No first name at all.
    "Sample",
    "Dr. Sample",
    "Prof. Dr. Sample",
    "Mr. Sample",
    "Miss Sample",
    "Monsieur Sample",
    "Dipl.-Kfm. Sample",
    "Dipl. Kfm. Sample",
    "CTO Sample",
    "Sample, CFA",
    # Two last names, a birth name, two people in one entry.
    "Sam Sample-Berg",
    "Sam Berg-Sample",
    "Sam Sample Berg",
    "Sam von Sample",
    "Sam Berg (geb. Sample)",
    "Sam Sample & Robin Berg",
    # Signs that nobody sees. A cleaned text has a space there.
    "Sam Sam\u00adple",
    "Sam Samp\u200ble",
    "Sam Sam ple",
    "Sa m Sample",
]
NOBODY_ELSE = [
    "Robin Sample",
    "R. Sample",
    "Sara Sample",
    "Dr. Robin Sample",
    "Robin Sample, CFA",
    "Robin Sample, M.S.",
    "Robin SAMPLE",
    "Sample Robin",
    "Sample, Robin",
    "Dipl.-Kfm. Robin Sample",
    "Jo Sample",
    "Sam Berg",
    "Berg, Sam",
    "Sam Berg, CFA",
    "S. Berg",
    "Sam Sampson",
    "Samuel Berg-Huber",
    "Robin Berg",
    "Dr. Robin",
    "",
    "Dr.",
]


@pytest.mark.parametrize("name", SPELLINGS)
def test_same_person_for_the_list(name: str) -> None:
    for listed in (SAM, "Dr. Sam Sample"):
        assert can_be_listed_as(listed, name)
        assert can_be_listed_as(name, listed)


@pytest.mark.parametrize("name", NOBODY_ELSE)
def test_somebody_else_for_the_list(name: str) -> None:
    for listed in (SAM, "Dr. Sam Sample", "Sam Sample, CFA"):
        assert not can_be_listed_as(listed, name)
        assert not can_be_listed_as(name, listed)


PAIRS = [
    ("Hans Peter Sample", "Peter Sample", True),
    ("Hans-Peter Sample", "Hanspeter Sample", True),
    ("Hans-Peter Sample", "H.-P. Sample", True),
    ("Hans-Peter Sample", "HP Sample", True),
    ("James Robin Sample", "Robin Sample", True),
    ("James Robin Sample", "J. Robin Sample", True),
    ("Paul Sample", "Paula Sample", True),
    ("Christian Sample", "Chr. Sample", True),
    ("Robert Smith Jr.", "Robert Smith Sr.", True),
    ("Smith Junior", "Robert Smith", True),
    ("Wei Zhang (Databases)", "Wei Zhang (Networks)", True),
    # Two words that make one word joined.
    ("Zhang Xiaoming", "Xiao Ming Zhang", True),
    ("Zhang Xiaoming", "Xiao-Ming Zhang", True),
    ("Zhang Xiaoming", "Zhang Xiao Ming", True),
    ("Li Wei", "Wei Li", True),
    ("Zhang Xiaoming", "Zhang Wei", False),
    ("Li Wei", "Liwei Zhang", False),
    # Particles are left out, in one word too.
    ("Sam van der Berg", "Sam Berg", True),
    ("Sam van der Berg", "Sam Vanderberg", True),
    ("Sam De Luca", "Sam DeLuca", True),
    ("Sam De Luca", "Dr. Luca", True),
    ("Sam O'Brien", "Sam O Brien", True),
    ("Sam O\u2019Brien", "S. OBrien", True),
    ("van Sample", "Sam van Sample", True),
    ("Robin van Sample", "Kim van Example", False),
    ("Robin van Sample", "Robin van Example", False),
    ("Anh Do", "Do Anh", True),
    # Umlauts in both spellings, or forgotten in one place.
    ("J\u00f6rg M\u00fcller", "Joerg Mueller", True),
    ("J\u00f6rg M\u00fcller", "Jorg Muller", True),
    ("J\u00f6rg Muller", "Joerg M\u00fcller", True),
    ("J. Muller", "J\u00f6rg Mueller", True),
    ("Anna M\u00fcller", "Joerg Mueller", False),
    ("Zo\u00eb Stra\u00df", "Zoe Strass", True),
    ("S\u00f8ren \u00d8deg\u00e5rd", "Soren Odegaard", True),
    ("Sam Berg", "Anna Samberg", False),
    ("Kim Berg", "Robin Kimberg", False),
    # Whoever has two last names is known by each of them.
    ("Maria Garcia Lopez", "Maria Garcia", True),
    ("Maria Garcia Lopez", "M. Lopez", True),
    ("Maria Garcia Lopez", "Ana Garcia", False),
    ("Anna Schmidt-Berg", "Anna Berg", True),
    # The first names alone are never enough.
    ("Anna Maria Huber", "Anna Maria Weber", False),
    ("Huber, Anna Maria", "Weber, Anna Maria", False),
    ("Anna Maria Huber, PhD", "Anna Maria Weber, PhD", False),
    ("Sam Berg PhD", "Sam Sample PhD", False),
    ("Dr. Phil Sample", "Sam Sample", False),
    ("Dr. Phil Sample", "Philipp Sample", True),
    ("Jun Sample", "Sam Sample", False),
    ("Prof. Jun Sample", "J. Sample", True),
    ("Dr. phil. Sample", "Sam Sample", True),
    ("Jun.-Prof. Sample", "Sam Sample", True),
    ("Ing-Marie Sample", "Sam Sample", False),
    ("Kim Ing", "K. Ing", True),
    ("K. Ing", "K. Ing", True),
    ("Dipl.-Ing. (FH) Sam Sample", "Sam Sample Berg", True),
    ("Dipl.-Ing. (FH) Sam Sample", "Dipl.-Ing. (FH) Sam Berg", False),
    ("Kim SAMPLE", "Robin Kim", False),
    ("Sam LEE", "Sam BERG", False),
    ("Sam Sample ETH", "Sam Berg ETH", False),
    ("Dr. H. C. Sample", "Sam Sample", True),
    ("Dr. Berg-Sample", "Sam Sample", True),
    # A word of one letter is a whole name in some scripts.
    ("\u5f20 \u4f1f", "\u5f20 \u4f1f", True),
    ("\u5f20 \u4f1f", "\u674e \u4f1f", False),
    ("\u5f20\u4f1f", "\u5f20\u4f1f", True),
    # Too short for a beginning, and no initial.
    ("Jo Sample", "Johannes Sample", False),
    ("Al Berg", "Alan Berg", True),  # "Al" can be a particle, so it tells nothing
    # Something unknown on both sides.
    ("Sam Sample CFA", "Sam Sample MSc ETH", True),
    ("Sam Sample, CTO at Acme", "Sample Sam, advisor", True),
    ("Sam Sample | Acme", "Samuel Sample - Founder of Acme", True),
    ("Miss Sam Sample", "Monsieur Sample", True),
]


@pytest.mark.parametrize(("name", "other", "expected"), PAIRS)
def test_pairs_for_the_list(name: str, other: str, expected: bool) -> None:
    assert can_be_listed_as(name, other) is expected
    assert can_be_listed_as(other, name) is expected


FIRST = [
    "Sam", "Samuel", "Robin", "Alexandra", "J\u00f6rg", "Zo\u00eb", "Kim", "Max", "Priya",
    "Xiaoming", "Hans-Peter", "Ren\u00e9e", "S\u00f8ren", "Jo\u00e3o", "Phil", "Jun", "Mag",
]  # fmt: skip
LAST = [
    "Sample", "Example", "Berg", "M\u00fcller", "Bauer", "Garcia Lopez", "van der Berg", "O'Brien",
    "Example-Berg", "Li", "Zhang", "de Luca", "Schr\u00f6der", "Ma", "Do", "Senior", "Stra\u00df",
]  # fmt: skip
MIDDLE = ["", "A.", "Benjamin", "J\u00fcrgen", "Lee"]
# No table knows these.
BEFORE = [
    "", "Dr.", "Prof. Dr.", "Dipl.-Qrs.", "Miss", "Xyz.", "Qrs", "Grand Master", "CTO",
    "Our colleague", "Univ.-Prof. Dr. habil.", "Msgr.", "The Right Honourable",
]  # fmt: skip
BEHIND = [
    "", ", QRS", " QRS", ", Qrs of Example", " (Qrs)", " | Qrs", " - Qrs", ", PhD", " PhD", " Jr.",
    ", M.Q.", " M.Q.", " i.Q.", " [Qrs, Example]",
]  # fmt: skip


def _shorter(chance: random.Random, first: str) -> str:
    """An initial, or the beginning with at least three letters."""
    cut = chance.choice([0, 0, 1, *range(3, len(first))])
    return f"{first[0]}." if cut == 1 else first[:cut].rstrip("-") if cut else first


def _written(chance: random.Random, first: str, middle: str, last: str) -> str:
    umlauts = str.maketrans({"\u00f6": "oe", "\u00fc": "ue", "\u00df": "ss", "\u00f8": "oe"})
    plain = str.maketrans({"\u00f6": "o", "\u00fc": "u", "\u00df": "ss", "\u00f8": "o"})
    given = " ".join(filter(None, (_shorter(chance, first), middle)))
    name = chance.choice([f"{given} {last}", f"{last} {given}", f"{last}, {given}"])
    if name.startswith(f"{last}, "):
        name = f"{last}, {chance.choice(BEFORE)} {given}{chance.choice(BEHIND)}"
    else:
        name = f"{chance.choice(BEFORE)} {name}{chance.choice(BEHIND)}"
    return name.translate(chance.choice([{}, umlauts, plain])).strip()


def test_nothing_around_a_name_makes_a_listed_person_unlisted() -> None:
    """Unknown words, titles, another order, a shorter first name and another spelling."""
    chance = random.Random(7)  # noqa: S311 - only a choice of cases
    unlisted = []
    for first, last in product(FIRST, LAST):
        for _ in range(40):
            listed = f"{first} {chance.choice(MIDDLE)} {last}".replace("  ", " ")
            name = _written(chance, first, chance.choice(MIDDLE), last)
            if not (can_be_listed_as(listed, name) and can_be_listed_as(name, listed)):
                unlisted.append((listed, name))
    assert unlisted == []


@pytest.mark.parametrize("name", [*SPELLINGS, *NOBODY_ELSE, *(name for name, _, _ in PAIRS)])
def test_everybody_is_the_same_as_themselves(name: str) -> None:
    assert can_be_listed_as(name, name) is (name not in ("", "Dr."))


def test_other_first_names_are_not_mixed_up() -> None:
    """The ordinary case: colleagues with one last name, or with one first name."""
    chance = random.Random(8)  # noqa: S311 - only a choice of cases
    firsts = ["Sam", "Robin", "Kim", "Alexandra", "Priya", "Max", "J\u00f6rg"]
    lasts = ["Sample", "Example", "Berg", "M\u00fcller", "Garcia", "Huber"]
    titles = ["", "Dr.", "Prof. Dr.", "Dipl.-Ing.", "Dipl.-Kfm."]
    behind = ["", ", PhD", " MSc", ", M.S.", " Jr."]

    def written(first: str, last: str) -> str:
        orders = [f"{first} {last}", f"{last}, {first}", f"{last} {first}"]
        name = chance.choice(orders)
        ending = chance.choice(behind) if name == orders[0] else ""
        return f"{chance.choice(titles)} {name}{ending}".strip()

    people = list(product(firsts, lasts))
    mixed_up = [
        (one, two)
        for a, b in product(people, people)
        if a != b and can_be_listed_as(one := written(*a), two := written(*b))
    ]
    assert mixed_up == []


def test_long_names_stay_fast() -> None:
    long = " ".join(f"{chr(97 + i % 26)}{i % 7}n" for i in range(60))
    assert not can_be_listed_as(long, f"{long[::-1]} x")
