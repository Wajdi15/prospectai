"""Whether two published names are one professor: the rules, one row each."""

from __future__ import annotations

import pytest

from prospectai.services.identity import (
    Address,
    Clues,
    Identity,
    Names,
    compare_addresses,
    compare_names,
    identify,
    is_private_address,
)

EQUAL, POSSIBLE, CLOSE = Names.EQUAL, Names.POSSIBLE, Names.CLOSE
OTHER = Names.DIFFERENT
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
    # "Dame" can be a title or a first name, so it is in doubt.
    ("Dame Wendy Sample", "Wendy Sample", POSSIBLE),
    ("Dame Sample", "Sam Sample", OTHER),
    ("Dame Sample", "D. Sample", POSSIBLE),
    # Endings, which say nothing about who it is.
    ("Robert Smith Jr.", "Robert Smith", EQUAL),
    ("Robert Smith, Jr.", "Robert Smith", EQUAL),
    ("Smith Jr., Robert", "Robert Smith", EQUAL),
    ("Robert Smith jun.", "Robert Smith Jr", EQUAL),
    ("Robert Smith Sr.", "Prof. Robert Smith", EQUAL),
    ("Robert Smith III", "Robert Smith", EQUAL),
    ("ROBERT SMITH III", "Robert Smith", EQUAL),
    ("Robert Smith IV, PhD", "Robert Smith", EQUAL),
    ("Sam Sample FRS", "Sam Sample", EQUAL),
    ("Sam Sample, FRS", "Sam Sample", EQUAL),
    ("Sir Sam Sample OBE FRS", "Sam Sample", EQUAL),
    ("Sam Sample, FREng, FIEEE", "Sam Sample", EQUAL),
    ("Sam Sample (she/her)", "Sam Sample", EQUAL),
    ("Sam Sample (they/them), PhD", "Sam Sample", EQUAL),
    ("Sam Sample (er/ihm)", "Sam Sample", EQUAL),
    ("Sam Sample (any pronouns)", "Sam Sample", EQUAL),
    ("Sam Sample (PhD)", "Sam Sample", EQUAL),
    ("Sam Sample (Prof. Dr.)", "Sam Sample", EQUAL),
    ("Sam Sample ()", "Sam Sample", EQUAL),
    # Any other remark can be there to tell two people of one name apart.
    ("Wei Zhang (Databases)", "Wei Zhang (Networks)", CLOSE),
    ("Wei Zhang (Databases)", "Prof. Wei Zhang (databases)", EQUAL),
    ("Wei Zhang (Databases)", "Wei Zhang", POSSIBLE),
    ("Wei Zhang (Databases)", "W. Zhang", POSSIBLE),
    ("Wei Zhang (Databases)", "Li Zhang (Databases)", OTHER),
    ("R. Smith Jr.", "Robert Smith", POSSIBLE),
    # Written out behind first names it is the surname, and behind a comma it is not.
    ("Robert Smith, Junior", "Robert Smith", EQUAL),
    ("Smith Senior, Robert", "Robert Smith", CLOSE),
    ("Robert Smith Junior", "Robert Smith", CLOSE),
    ("Robert Smith Junior", "Robert Smith Jr.", CLOSE),
    ("Robert Smith Junior", "Robert Smith Senior", OTHER),
    ("Sam Alex Senior", "Sam Alex", CLOSE),
    ("Sam Alex Senior", "Sam Senior", POSSIBLE),
    ("Jo\u00e3o Alex J\u00fanior", "Joao Junior", POSSIBLE),
    ("Jo\u00e3o Alex J\u00fanior", "Jo\u00e3o Alex Sample", OTHER),
    # But a father and a child are two people.
    ("Robert Smith Jr.", "Robert Smith Sr.", OTHER),
    ("Robert Smith II", "Robert Smith III", OTHER),
    ("Robert Smith Jr.", "Robert Smith III", OTHER),
    # Names that look like endings.
    ("Naoki Ii", "Naoki", OTHER),
    ("Sam Obe", "Sam Example", OTHER),
    ("Kim Sung Jun", "Kim Sung", CLOSE),
    ("Anil Kumar Sen", "Anil Sen", POSSIBLE),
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
    # So is a short form of the first name, which has at least three letters.
    ("Sam Sample", "Samuel Sample", POSSIBLE),
    ("Prof. Alex Sample", "Alexander Sample", POSSIBLE),
    ("Chris Sample", "Christopher A. Sample", POSSIBLE),
    ("J. Sam Sample", "Samuel Sample", POSSIBLE),
    ("Paul Sample", "Paula Sample", POSSIBLE),
    ("Sam Sample", "Samuel Sample-Example", CLOSE),
    ("Jo Sample", "Johanna Sample", OTHER),
    ("Robin Sam Sample", "Robin Samuel Sample", OTHER),
    ("Sam Berg", "Sam Bergmann", OTHER),
    # The last name of one is among the words of the other: another person or not.
    ("Maria Garcia Lopez", "Maria Garcia", CLOSE),
    ("M. Garcia Lopez", "Maria Garcia", CLOSE),
    ("Maria Garcia-Lopez", "Prof. Maria Garcia", CLOSE),
    ("Maria Garcia Lopez", "Garcia", CLOSE),
    ("Robin Example-Sample", "Robin Sample", CLOSE),
    ("Robin Example-Sample", "Robin Example", CLOSE),
    ("Robin Example Sample", "R. Example", CLOSE),
    ("Robin Example-Sample", "Robin Kim Example", CLOSE),
    ("Maria Garcia Lopez", "Maria Lopez", POSSIBLE),
    ("Maria Garcia Lopez", "Ana Garcia", OTHER),
    ("Robin Example-Sample", "Sam Sample", OTHER),
    ("Robin Example-Sample", "Robin Sample-Other", OTHER),
    ("Sam Thomas", "Thomas Sample", OTHER),
    # Umlauts that somebody forgot in one place.
    ("J\u00f6rg Muller", "Joerg Mueller", CLOSE),
    ("Jorg M\u00fcller", "Joerg Mueller", CLOSE),
    ("J. Muller", "J\u00f6rg Mueller", CLOSE),
    ("Anna Muller", "Joerg Mueller", OTHER),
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
    ("Sam Example", "Sam Sample", OTHER),
    ("Sam Baur", "Sam Bauer", OTHER),
    ("Michal Sample", "Michael Sample", OTHER),
    ("Robin van Sample", "Kim van Example", OTHER),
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
    ("S. Sample", "Sam Sample", {"address": True, "page": True}, SAME),
    ("Sam A. Sample", "Sam Sample", {"page": True}, SAME),
    ("Sam A. Sample", "Sam Alex Sample", {"page": True}, SAME),
    ("Hans Sample", "Hans-Peter Sample", {"page": True}, SAME),
    ("Sample Sam", "Sam Sample", {"page": True}, SAME),
    # The page of an initial can be a staff list, on which both stand. It needs the address.
    ("S. Sample", "Sam Sample", {"page": True}, UNCLEAR),
    ("S. Sample", "S. Sample", {"page": True}, UNCLEAR),
    ("S. Sample", "S. Sample", {"page": True, "group": True}, UNCLEAR),
    ("S. Sample", "S. Sample", {"address": True}, SAME),
    ("S. A. Sample", "Sam Alex Sample", {"page": True}, UNCLEAR),
    ("Chr. Sample", "Christian Sample", {"page": True}, UNCLEAR),
    ("J. Robin Sample", "Robin Sample", {"page": True}, UNCLEAR),
    ("Prof. Sample", "Sam Sample", {"page": True}, UNCLEAR),
    ("Sample S.", "S. Sample", {"page": True}, UNCLEAR),
    ("Sam Sample", "Samuel Sample", {"page": True}, UNCLEAR),
    ("Sam Sample", "Samuel Sample", {"address": True}, SAME),
    ("Sam Sample", "Samuel Sample", {"group": True}, UNCLEAR),
    ("Sam Sample", "Samuel Sample", {}, UNCLEAR),
    # A remark on one side only: the page can be a list with both.
    ("Wei Zhang (Databases)", "Wei Zhang", {"page": True}, UNCLEAR),
    ("Wei Zhang (Databases)", "Wei Zhang", {"address": True}, SAME),
    ("Wei Zhang (Databases)", "Wei Zhang (Networks)", {"address": True}, UNCLEAR),
    ("Wei Zhang (Databases)", "Wei Zhang (Networks)", {"group": True}, DIFFERENT),
    # On one page, but each with an address that the other one does not have.
    ("Sam Sample", "Sam B. Sample", {"page": True, "apart": True}, UNCLEAR),
    ("Sam Sample", "Sam B. Sample", {"page": True}, SAME),
    ("Sam Sample", "Sam Sample", {"page": True, "apart": True}, SAME),
    ("Sam Sample", "Sam Sample", {"group": True, "apart": True}, SAME),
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
    ("Robin Example", "Sam Sample", {"address": True}, DIFFERENT),
    ("Robin van Sample", "Kim van Example", {"address": True}, DIFFERENT),
    # But one address of two people with a common name cannot be explained.
    ("Robin Sample", "Sam Sample", {"address": True}, UNCLEAR),
    ("Robin Example", "Robin Sample", {"address": True}, UNCLEAR),
    ("Robin Sample", "R. Example", {"address": True}, DIFFERENT),
    ("Sam A. Sample", "Sam B. Sample", {"address": True, "group": True}, UNCLEAR),
    ("Robert Smith Jr.", "Robert Smith Sr.", {"address": True}, UNCLEAR),
    # A staff list is the page of everybody on it. Each has an address there.
    ("S. Sample", "Sam Sample", {"page": True, "address": False}, UNCLEAR),
    ("Sam A. Sample", "Sam Sample", {"page": True, "address": False}, UNCLEAR),
    # A mailbox that is named after neither can be that of a unit.
    ("Sam Sample", "Sam Sample", {"address": True, "named": False}, SAME),
    ("S. Sample", "Sam Sample", {"address": True, "named": False}, UNCLEAR),
    ("S. Sample", "Sam Sample", {"address": True, "named": False, "page": True}, UNCLEAR),
    ("Sam A. Sample", "Sam Sample", {"address": True, "named": False}, UNCLEAR),
    ("Sam A. Sample", "Sam Sample", {"address": True, "named": False, "page": True}, SAME),
    ("Robin Sample", "Sam Sample", {"address": True, "named": False}, UNCLEAR),
    # Close names are two people, until something else connects them.
    ("Maria Garcia Lopez", "Maria Garcia", {}, DIFFERENT),
    ("Maria Garcia Lopez", "Maria Garcia", {"group": True}, DIFFERENT),
    ("Maria Garcia Lopez", "Maria Garcia", BOTH_DIFFER, DIFFERENT),
    ("Maria Garcia Lopez", "Maria Garcia", {"address": True}, UNCLEAR),
    ("Maria Garcia Lopez", "Maria Garcia", {"address": True, "page": True}, UNCLEAR),
    ("Maria Garcia Lopez", "Maria Garcia", {"page": True}, UNCLEAR),
    ("Maria Garcia Lopez", "Maria Garcia", {"page": True, "address": False}, UNCLEAR),
    ("Robin Example-Sample", "Robin Sample", {"address": True}, UNCLEAR),
    ("J\u00f6rg Muller", "Joerg Mueller", {"address": True}, UNCLEAR),
    ("J\u00f6rg Muller", "Joerg Mueller", {"page": True}, UNCLEAR),
    # Endings are no contradiction.
    ("Robert Smith Jr.", "Robert Smith", {"address": True}, SAME),
    ("Sam Sample FRS", "Sam Sample", {"group": True}, SAME),
]


@pytest.mark.parametrize(("name", "other", "clues", "expected"), RULES)
def test_identity(name: str, other: str, clues: dict[str, bool], expected: Identity) -> None:
    assert identify(name, other, Clues(**clues)) == expected
    assert identify(other, name, Clues(**clues)) == expected


# Of each address: whether it was published as that of a person.
PERSONAL, SHARED = True, False
ADDRESSES = [
    # One address in common that is a person's own.
    ("Sam Sample", {"sam.sample": PERSONAL}, "Sam Sample", {"sam.sample": PERSONAL}, True, True),
    ("Sam Sample", {"sam.sample": SHARED}, "S. Sample", {"sam.sample": SHARED}, True, True),
    ("Sam Sample", {"sam": PERSONAL}, "S. Sample", {"sam": PERSONAL}, True, True),
    ("Maria Garcia Lopez", {"m.g": PERSONAL}, "Maria Garcia", {"m.g": PERSONAL}, True, False),
    ("Sam Sample", {"x12": PERSONAL}, "S. Sample", {"x12": PERSONAL}, True, False),
    (
        "Sam Sample", {"sam.sample": PERSONAL, "info-ai": SHARED},
        "Sam Sample", {"sam.sample": PERSONAL, "sample": PERSONAL}, True, True,
    ),
    # Nothing in common.
    ("Sam Sample", {"sam.sample": PERSONAL}, "S. Sample", {"sara.sample": SHARED}, False, True),
    ("Sam Sample", {"x12": PERSONAL}, "Sam Sample", {"x13": PERSONAL}, False, True),
    # The mailbox of the unit is nobody's own, whatever its type, when both have one by name.
    (
        "Sam Sample", {"sam.sample": PERSONAL, "informatik": SHARED},
        "S. Sample", {"sara.sample": PERSONAL, "informatik": SHARED}, False, True,
    ),
    (
        "Sam Sample", {"sam.sample": PERSONAL, "informatik": PERSONAL},
        "S. Sample", {"sara.sample": PERSONAL, "informatik": PERSONAL}, False, True,
    ),
    (
        "J\u00f6rg M\u00fcller", {"j": PERSONAL, "informatik": SHARED},
        "Anna M\u00fcller", {"a": PERSONAL, "informatik": SHARED}, False, True,
    ),
    # Without one by name it is not known whose it is, which proves nothing for "S. Sample".
    (
        "Sam Sample", {"sam.sample": PERSONAL, "informatik": PERSONAL},
        "S. Sample", {"informatik": PERSONAL}, True, False,
    ),
    # Nor is it named after somebody whose last name it begins with.
    (
        "Sam Berg", {"sam.berg": SHARED, "bergbau": SHARED},
        "S. Berg", {"sara.berg": SHARED, "bergbau": SHARED}, False, True,
    ),
    ("Sam Berg", {"bergbau": PERSONAL}, "S. Berg", {"bergbau": PERSONAL}, True, False),
    ("Sam Berg", {"berg-werke": PERSONAL}, "S. Berg", {"berg-werke": PERSONAL}, True, False),
    ("Sam Berg", {"samberg": PERSONAL}, "S. Berg", {"samberg": PERSONAL}, True, True),
    ("Sam Berg", {"s.berg2": PERSONAL}, "S. Berg", {"s.berg2": PERSONAL}, True, True),
    ("Sam Berg", {"berg.sam": PERSONAL}, "S. Berg", {"berg.sam": PERSONAL}, True, True),
    ("Sam Berg", {"berg": SHARED}, "S. Berg", {"berg": SHARED}, True, True),
    # Offices never count, also when they are named after somebody.
    ("Sam Sample", {"dbis-office": PERSONAL}, "S. Sample", {"dbis-office": PERSONAL}, None, True),
    ("Sam Sample", {"sample-lab": PERSONAL}, "S. Sample", {"sample-lab": PERSONAL}, None, True),
    ("Sam Sample", {"samplelab": SHARED}, "S. Sample", {"samplelab": SHARED}, None, True),
    ("Sam Sample", {"samplegroup": SHARED}, "S. Sample", {"samplegroup": SHARED}, None, True),
    ("Sam Sample", {"informatik": SHARED}, "S. Sample", {"informatik": SHARED}, None, True),
    ("Sam Sample", {"data.systems": SHARED}, "S. Sample", {"data.systems": SHARED}, None, True),
    # Only one of them has an address of their own.
    ("Sam Sample", {"sam.sample": PERSONAL}, "Sam Sample", {"informatik": SHARED}, None, True),
    ("Sam Sample", {}, "Sam Sample", {"sam.sample": PERSONAL}, None, True),
]  # fmt: skip


@pytest.mark.parametrize(("name", "mine", "other", "theirs", "address", "named"), ADDRESSES)
def test_addresses(
    name: str, mine: dict[str, bool], other: str, theirs: dict[str, bool],
    address: bool | None, named: bool,
) -> None:  # fmt: skip
    one, two = (
        [Address(f"{local}@uni.example.org", personal) for local, personal in found.items()]
        for found in (mine, theirs)
    )
    for clues in (
        compare_addresses(name, one, other, two),
        compare_addresses(other, two, name, one),
    ):
        assert (clues.address, clues.named) == (address, named)


@pytest.mark.parametrize(
    ("mine", "theirs", "expected"),
    [
        (["x1"], ["x2"], True),
        (["x1", "informatik"], ["x2", "informatik"], True),
        (["x1"], ["x1"], False),
        (["x1", "x2"], ["x1"], False),
        (["x1"], [], False),
        (["dbis-office"], ["ai-office"], False),
        (["x1"], ["ai-office"], False),
    ],
)
def test_addresses_that_only_one_of_them_has(
    mine: list[str], theirs: list[str], expected: bool
) -> None:
    one, two = (
        [Address(f"{v}@uni.example.org", SHARED) for v in found] for found in (mine, theirs)
    )
    assert compare_addresses("Sam Sample", one, "Sam B. Sample", two).apart is expected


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
        ("samplelab@uni.example.org", False),
        ("samsample@uni.example.org", True),
        ("samplegroup2@uni.example.org", False),
        ("info@uni.example.org", False),
        ("jobs.berlin@uni.example.org", False),
        ("dbis@uni.example.org", False),
        ("li@uni.example.org", True),
        ("library@uni.example.org", False),
        # A first name alone, but not a subject that begins with it.
        ("sam@uni.example.org", True),
        ("sales@uni.example.org", False),
        ("samuel@uni.example.org", False),
        # Subjects that are written like a name.
        ("human.resources@uni.example.org", False),
        ("computer.science@uni.example.org", False),
        ("sam.press@uni.example.org", False),
    ],
)
def test_private_addresses(address: str, expected: bool) -> None:
    names = ["Prof. Dr. Sam Sample", "J\u00f6rg M\u00fcller", "Bo Li"]
    assert is_private_address(address, names) == expected


@pytest.mark.parametrize("name", ["J\u00f6rg Muller", "Jorg Muller", "Joerg Mueller"])
@pytest.mark.parametrize("local", ["jmueller", "jmuller", "mueller", "joerg"])
def test_private_address_with_a_forgotten_umlaut(name: str, local: str) -> None:
    assert is_private_address(f"{local}@uni.example.org", [name])
    assert not is_private_address(f"{local}-office@uni.example.org", [name])
