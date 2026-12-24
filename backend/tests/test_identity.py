"""Whether two published names are one professor: the rules, one row each."""

from __future__ import annotations

import pytest

from prospectai.services.identity import (
    Clues,
    Identity,
    Names,
    compare_names,
    identify,
    is_private_address,
)

EQUAL, POSSIBLE, OTHER = Names.EQUAL, Names.POSSIBLE, Names.DIFFERENT
SAME, DIFFERENT, UNCLEAR = Identity.SAME, Identity.DIFFERENT, Identity.UNCLEAR

NAMES = [
    # Titles, in every place and spelling.
    ("Sam Sample", "Sam Sample", EQUAL),
    ("Prof. Dr. Sam Sample", "Sam Sample", EQUAL),
    ("Jun.-Prof. Dr. Sam Sample", "Sam Sample", EQUAL),
    ("Juniorprofessorin Dr. Sam Sample", "Sam Sample", EQUAL),
    ("Priv.-Doz. Dr. Sam Sample", "Sam Sample", EQUAL),
    ("PD Dr. Sam Sample", "Sam Sample", EQUAL),
    ("Apl. Prof. Dr. Sam Sample", "Sam Sample", EQUAL),
    ("Au\u00dferplanm\u00e4\u00dfiger Professor Dr. Sam Sample", "Sam Sample", EQUAL),
    ("Univ.-Prof. Dipl.-Ing. Dr. techn. Sam Sample", "Sam Sample", EQUAL),
    ("Ao. Univ.-Prof. Dr. Sam Sample", "Sam Sample", EQUAL),
    ("Associate Prof. Sam Sample", "Sam Sample", EQUAL),
    ("Assistant Professor Sam Sample", "Sam Sample", EQUAL),
    ("Prof. ir. Sam Sample", "Sam Sample", EQUAL),
    ("Prof. dr. ir. Sam Sample", "Sam Sample", EQUAL),
    ("Prof. em. Sam Sample", "Sam Sample", EQUAL),
    ("Prof. Dr.-Ing. habil. Sam Sample", "Sam Sample", EQUAL),
    ("Prof. Dr. Dres. h. c. Sam Sample", "Sam Sample", EQUAL),
    ("Prof. Dr. Dr. h.c. mult. Sam Sample", "Sam Sample", EQUAL),
    ("Dr. rer. nat. Sam Sample", "Sam Sample", EQUAL),
    ("Dr rer nat Sam Sample", "Sam Sample", EQUAL),
    ("Dr. phil. Sam Sample", "Sam Sample", EQUAL),
    ("Ma\u00eetre de conf\u00e9rences Sam Sample", "Sam Sample", EQUAL),
    ("Sam Sample, Ph.D.", "Sam Sample", EQUAL),
    ("Sam Sample Ph. D.", "Sam Sample", EQUAL),
    ("Sam Sample PhD", "Sam Sample", EQUAL),
    ("Prof. Sam Sample, M.Sc., MBA", "Sam Sample", EQUAL),
    ("Sam Sample, M.A.", "Sam Sample", EQUAL),
    # Words that are titles elsewhere, but are names here.
    ("Dr. Phil Sample", "Phil Sample", EQUAL),
    ("Jun Sample", "Sam Sample", OTHER),
    ("Prof. Jun Sample", "Jun Sample", EQUAL),
    ("Prof. H. Sample", "Hans Sample", POSSIBLE),
    ("Dr. H. C. Sample", "Hans Sample", POSSIBLE),
    ("M. A. Sample", "Mia Sample", POSSIBLE),
    # Spellings.
    ("J\u00f6rg M\u00fcller", "Joerg Mueller", EQUAL),
    ("J\u00f6rg M\u00fcller", "Jorg Muller", EQUAL),
    ("Ren\u00e9e Sample", "Renee Sample", EQUAL),
    ("S\u00f8ren \u00c5kesson", "Soeren Aakesson", EQUAL),
    ("Sam Stra\u00df", "Sam Strass", EQUAL),
    ("SAM SAMPLE", "Sam Sample", EQUAL),
    ("Sample, Sam", "Sam Sample", EQUAL),
    ("Sample, Sam, Prof. Dr.", "Dr. Sam Sample", EQUAL),
    ("Sam O\u2019Sample", "Sam O'Sample", EQUAL),
    ("Hans-Peter Sample", "Hans Peter Sample", EQUAL),
    ("Robin Example-Sample", "Robin Example Sample", EQUAL),
    ("Sam A. Sample", "Sam A. Sample", EQUAL),
    # An initial or a missing middle name is only possible, also when it is the same twice.
    ("S. Sample", "Sam Sample", POSSIBLE),
    ("S. Sample", "S. Sample", POSSIBLE),
    ("Sam A. Sample", "Sam Sample", POSSIBLE),
    ("Sam A. Sample", "Sam Alex Sample", POSSIBLE),
    ("S. A. Sample", "Sam Sample", POSSIBLE),
    ("H.-P. Sample", "Hans-Peter Sample", POSSIBLE),
    ("Hans Sample", "Hans-Peter Sample", POSSIBLE),
    ("Chr. Sample", "Christian Sample", POSSIBLE),
    ("\u00d6. Sample", "\u00d6zg\u00fcr Sample", POSSIBLE),
    ("J. Robin Sample", "Robin Sample", POSSIBLE),
    ("Robin van der Sample", "Robin Sample", POSSIBLE),
    ("Prof. Sample", "Sam Sample", POSSIBLE),
    ("Sample Sam", "Sam Sample", POSSIBLE),
    # Contradictions.
    ("Robin Sample", "Sam Sample", OTHER),
    ("Sara Sample", "Sam Sample", OTHER),
    ("R. Sample", "Sam Sample", OTHER),
    ("Sam A. Sample", "Sam B. Sample", OTHER),
    ("Sam A. Sample", "Sam Bob Sample", OTHER),
    ("Sam Alex Sample", "Sam Bob Sample", OTHER),
    ("Sam A. Sample", "A. Sample", OTHER),
    ("Hans Peter Sample", "Peter Sample", OTHER),
    ("J. Robin Sample", "R. Sample", OTHER),
    ("Robin Example-Sample", "Robin Sample", OTHER),
    ("Sam Example", "Sam Sample", OTHER),
    ("Sam Baur", "Sam Bauer", OTHER),
    ("Michal Sample", "Michael Sample", OTHER),
    ("", "Sam Sample", OTHER),
]


@pytest.mark.parametrize(("name", "other", "expected"), NAMES)
def test_names(name: str, other: str, expected: Names) -> None:
    assert compare_names(name, other) == expected
    assert compare_names(other, name) == expected


BOTH_DIFFER = {"address": False, "page": False}
RULES = [
    # Proof: the address or the page of the stored prospect.
    ("Sam Sample", "Sam Sample", {"address": True}, SAME),
    ("Sam Sample", "Sam Sample", {"page": True, "address": False}, SAME),
    ("S. Sample", "Sam Sample", {"address": True, "page": False}, SAME),
    ("S. Sample", "Sam Sample", {"page": True}, SAME),
    ("Sam A. Sample", "Sam Sample", {"address": True}, SAME),
    ("J. Robin Sample", "Robin Sample", {"address": True}, SAME),
    ("Joerg Mueller", "Prof. Dr. J\u00f6rg M\u00fcller", {"address": True}, SAME),
    # The full name in the same named group, unless page and address both differ.
    ("Sam Sample", "Sam Sample", {"group": True}, SAME),
    ("Sam Sample", "Sam Sample", {"group": True, "page": False}, SAME),
    ("Sam Sample", "Sam Sample", {"group": True, "address": False}, SAME),
    ("Sam Sample", "Sam Sample", {"group": True, **BOTH_DIFFER}, UNCLEAR),
    # Without proof a possible name is unclear, in the same group too.
    ("S. Sample", "Sam Sample", {"group": True}, UNCLEAR),
    ("S. Sample", "S. Sample", {"group": True}, UNCLEAR),
    ("Sam A. Sample", "Sam Sample", {"group": True, "page": False}, UNCLEAR),
    ("S. Sample", "Sara Sample", {"group": True, **BOTH_DIFFER}, UNCLEAR),
    ("S. Sample", "Sam Sample", {}, UNCLEAR),
    # The same name elsewhere at the university.
    ("Sam Sample", "Sam Sample", {}, UNCLEAR),
    ("Sam Sample", "Sam Sample", {"page": False}, UNCLEAR),
    ("Sam Sample", "Sam Sample", BOTH_DIFFER, UNCLEAR),
    # Contradicting names are two people, whatever page lists both.
    ("Robin Sample", "Sam Sample", {"group": True}, DIFFERENT),
    ("Robin Sample", "Sam Sample", {"page": True}, DIFFERENT),
    ("Sam A. Sample", "Sam B. Sample", {"group": True, "page": True}, DIFFERENT),
    ("Sam Example", "Sam Sample", {"address": True}, DIFFERENT),
    # But one address with two first names cannot be explained.
    ("Robin Sample", "Sam Sample", {"address": True}, UNCLEAR),
    ("Sam A. Sample", "Sam B. Sample", {"address": True, "group": True}, UNCLEAR),
]


@pytest.mark.parametrize(("name", "other", "clues", "expected"), RULES)
def test_identity(name: str, other: str, clues: dict[str, bool], expected: Identity) -> None:
    assert identify(name, other, Clues(**clues)) == expected
    assert identify(other, name, Clues(**clues)) == expected


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("sam.sample@uni.example.org", True),
        ("sample@uni.example.org", True),
        ("ssample2@uni.example.org", True),
        ("joerg.mueller@uni.example.org", True),
        ("muller@uni.example.org", True),
        # Nobody of that name is known, but it is written like a person's.
        ("kim.example@uni.example.org", True),
        ("k.example@uni.example.org", True),
        # Offices, also those that are named after somebody.
        ("hiring@uni.example.org", False),
        ("dbis-office@uni.example.org", False),
        ("cs.office@uni.example.org", False),
        ("office.sample@uni.example.org", False),
        ("sekretariat-mueller@uni.example.org", False),
        ("sample-lab@uni.example.org", False),
        ("info@uni.example.org", False),
        ("jobs.berlin@uni.example.org", False),
        ("dbis@uni.example.org", False),
        ("li@uni.example.org", True),
        ("library@uni.example.org", False),
    ],
)
def test_private_addresses(address: str, expected: bool) -> None:
    names = ["Prof. Dr. Sam Sample", "J\u00f6rg M\u00fcller", "Bo Li"]
    assert is_private_address(address, names) == expected
