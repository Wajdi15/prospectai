"""Whom an entry on the do-not-contact list can mean: one broad rule, which needs no table of
titles to be safe. An unknown word never tells two people apart."""

from __future__ import annotations

import random
import time
from collections.abc import Iterator
from itertools import product

import pytest

from prospectai.services import identity
from prospectai.services.identity import can_be_listed_as

SAM = "Sam Sample"
ONLY_A_LAST_NAME = [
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
]
# Everybody here counts as Sam Sample.
SPELLINGS = [
    *ONLY_A_LAST_NAME,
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
    "Robin Sample, M.A.",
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
    # A degree with only initials can also be the first names, as in "Garcia Lopez, M.S.".
    ("Garcia Lopez, M.S.", "Maria Lopez", True),
    ("Robin Sample, M.S.", "Sam Sample", True),
    ("Robin Sample, M.S.", "Kim Sample", False),
    ("Robin Sample, M.A.", "Sam Sample, M.A.", False),
    # A title that both have is nothing in common.
    ("Mag. Robin Sample", "Mag. Sam Sample", False),
    ("Dr. Med. Robin Sample", "Dr. Med. Sam Sample", False),
    ("Dipl. Kfm. Robin Sample", "Dipl. Kfm. Sam Sample", False),
    ("Assistant Professor Robin Sample", "Assistant Professor Sam Sample", False),
    ("Miss Robin Sample", "Miss Sam Sample", False),
    ("CTO Robin Sample", "CTO Sam Sample", False),
    ("Robin Sample Junior", "Sam Sample Junior", True),  # "Junior" can be the last name
    ("Robin Sample Jr.", "Sam Sample Jr.", False),
    ("Dr. Herr", "Sam Herr", True),
    ("Kaufmann, Sam", "Samuel Kaufmann", True),
    ("Kaufmann, Robin", "Samuel Kaufmann", False),
    ("Sam Kaufmann", "Sam Berg", False),
    ("Sam Sample i.R.", "Robin Sample", False),
    ("Van Berg, Robin", "Van Berg, Sam", False),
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
    "Don", "Heer",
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


# --- only a salutation -----------------------------------------------------------------------

# In front of a last name in English, French, German, Spanish, Italian, Portuguese and Dutch.
SALUTATIONS = {
    "en": "Mr Mr. Mrs Mrs. Ms Ms. Mx. Miss Mister Messrs. Madam Sir Lord Lady Rev. Fr. Hon. Capt.",
    "fr": "M. M MM. MM Mme Mme. Mmes Mlle Mlle. M.me M.lle Mlles Monsieur Messieurs Madame "
    "Mesdames Mademoiselle Me Me. Pr. Pr Dr. Mtre. Ma\u00eetre",
    "de": "Herr Herrn Hr. Hr Hrn. Hrn Herren Frau Fr. Fr Frl. Fr\u00e4ulein Fam. Familie Prof. "
    "Dipl.-Ing.",
    "es": "Sr. Sr Sra. Sra Srta. Srta Sres. Sras. Se\u00f1or Se\u00f1ora Se\u00f1orita "
    "Se\u00f1ores Don Do\u00f1a D. D\u00f1a. D.\u00aa D\u00aa Sr.\u00aa Sr.a Lic. Ing. Arq. Abg. "
    "Dra. Dra",
    "it": "Sig. Sig.ra Sig.na Sig.rina Sigg. Signor Signore Signora Signorina Signori Dott. "
    "Dott.ssa Prof.ssa Avv. Arch. Geom. Rag. Egr. Gent.mo",
    "pt": "Sr. Sra. Srs. Senhor Senhora Dom Dona D. Exmo. Exma. Ilmo. Eng. Eng.\u00aa Profa. Dra.",
    "nl": "Dhr. Dhr Mw. Mw Mevr. Mevr Mevrouw Meneer Mijnheer Heer Mej. Drs. Ir. Ds. Jhr.",
}
ALONE = sorted({word for words in SALUTATIONS.values() for word in words.split()})


@pytest.mark.parametrize("salutation", ALONE)
def test_salutation_with_the_last_name_alone(salutation: str) -> None:
    """ "M. Dupont" says nothing about who of the Duponts it is."""
    for first, last in (("Paul", "Sample"), ("Claire", "Dupont"), ("Anna", "M\u00fcller")):
        ways = [
            f"{salutation} {last}", f"{salutation} {last.upper()}", f"{salutation} {last}".upper(),
            f"{last}, {salutation}", f"{salutation} Dr. {last}", f"{salutation} {last}, PhD",
            f"{salutation} {first} {last}", f"{salutation} {first[0]}. {last}",
            *([f"{salutation}{last}"] if salutation.endswith(".") else ()),
        ]  # fmt: skip
        for listed in (f"{first} {last}", f"{last}, {first}", f"Dr. {first} {last}"):
            wrong = [
                way
                for way in ways
                if not (can_be_listed_as(listed, way) and can_be_listed_as(way, listed))
            ]
            assert wrong == [], listed


@pytest.mark.parametrize(
    "given",
    [
        # Names that begin like a salutation, and a salutation with another first name.
        "Franz", "Fritz", "Hrvoje", "Donald", "Mia", "Mira", "Fr. Anna", "Fr. Dr. Anna",
        "Hr. Robin", "Herrn Robin", "Mw. Anna", "Sra. Anna", "Don Robin", "M. Robin",
        "Sr. D. Robin", "M. S.",
        # Every other single letter is an initial.
        "S.", "H.", "F.", "R", "S.B.", "D.A.", "H.-J.", "Dr. S.",
    ],
)  # fmt: skip
def test_a_salutation_hides_no_other_first_name(given: str) -> None:
    for name in (f"{given} M\u00fcller", f"M\u00fcller, {given}"):
        for paul in ("Paul", "Dr. Paul", "Hr. Paul"):
            listed = f"{paul} M\u00fcller"
            assert not can_be_listed_as(listed, name)
            assert not can_be_listed_as(name, listed)


FUNCTIONS = [
    "Personalabteilung", "Personalleiter", "Personalleiterin", "Recrutement", "Recruiter",
    "Recruiting", "HR", "DRH", "CEO", "Responsable RH", "Head of People", "Head of Engineering",
    "Directeur g\u00e9n\u00e9ral", "Gesch\u00e4ftsf\u00fchrerin", "Talent Acquisition",
    "Ressources Humaines", "Marketing", "Lehrstuhl f\u00fcr Informatik", "Sekretariat",
    "People & Culture", "Office Manager",
]  # fmt: skip


@pytest.mark.parametrize("function", FUNCTIONS)
def test_a_function_behind_the_last_name_alone(function: str) -> None:
    """ "Frau M\u00fcller, Personalabteilung" says as little as "Frau M\u00fcller"."""
    for before in ("Frau ", "M. ", "Dr. ", "Mr. ", ""):
        for name in (
            f"{before}M\u00fcller, {function}", f"{before}M\u00fcller ({function})",
            f"{before}M\u00fcller - {function}", f"{before}M\u00fcller, {function}, PhD",
        ):  # fmt: skip
            for listed in ("Paul M\u00fcller", "M\u00fcller, Paul", "Dr. Paul M\u00fcller, CEO"):
                assert can_be_listed_as(listed, name), name
                assert can_be_listed_as(name, listed), name
            assert identity.can_be_address_of("paul.mueller@acme.example.com", name), name
            assert not can_be_listed_as("Paul Berg", name)
            assert not identity.can_be_address_of("paul.berg@acme.example.com", name)
    for name in (f"Robin M\u00fcller, {function}", f"M\u00fcller, Robin ({function})"):
        assert not can_be_listed_as("Paul M\u00fcller", name)
        assert not can_be_listed_as(name, "Paul M\u00fcller")


@pytest.mark.parametrize("given", ["Anna", "Robin", "Dean", "May", "Paris", "Phil", "Grant", "R."])
def test_a_first_name_behind_a_comma_is_no_function(given: str) -> None:
    """Some words of an address are first names too."""
    for name in (f"Dr. M\u00fcller, {given}", f"M\u00fcller, {given}", f"M\u00fcller ({given})"):
        assert not can_be_listed_as("Max M\u00fcller", name)
        assert not can_be_listed_as(name, "Max M\u00fcller")


@pytest.mark.parametrize("name", ["Paul M.", "Paul Xy.", "Paul Don"])
def test_a_short_last_name_is_no_salutation(name: str) -> None:
    assert not can_be_listed_as("Paul Berg", name)
    assert not can_be_listed_as(name, "Paul Berg")


def test_a_last_name_like_a_salutation_is_one() -> None:
    assert can_be_listed_as("Kim Don", "K. Don")
    assert can_be_listed_as("Jan Heer", "J. Heer")
    assert not can_be_listed_as("Jan Heer", "Jan Berg")


def _abbreviation(chance: random.Random) -> str:
    """A short word with a full stop that nobody knows: "Xqz.", "Xq.ra" or "Xqz. Bw."."""
    letters = "abcdefghijklmnopqrstuvwxyz"

    def word(shortest: int, longest: int) -> str:
        return "".join(chance.choices(letters, k=chance.randint(shortest, longest)))

    one = f"{word(2, 5).title()}."
    return chance.choice([one, one, f"{one}{word(2, 3)}", f"{one} {word(2, 4).title()}."])


def test_an_unknown_abbreviation_and_the_last_name_alone() -> None:
    """In any language, and with anything around it that says no first name either."""
    chance = random.Random(10)  # noqa: S311 - only a choice of cases
    ways_to_add_a_function = [form.format(f) for f in FUNCTIONS for form in (", {}", " ({})")]
    unlisted = []
    for first, last in product(FIRST, LAST):
        for _ in range(40):
            short = chance.choice([_abbreviation(chance), _abbreviation(chance), "M.", "M", "Don"])
            title = chance.choice(["", "", "Dr. ", "Prof. Dr. "])
            behind = chance.choice(["", "", ", PhD", " (CTO)", *ways_to_add_a_function])
            name = chance.choice([f"{short} {title}{last}{behind}", f"{last}, {short}"])
            listed = f"{first} {chance.choice(MIDDLE)} {last}".replace("  ", " ")
            if not (can_be_listed_as(listed, name) and can_be_listed_as(name, listed)):
                unlisted.append((listed, name))
    assert unlisted == []


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("M. Dupont", True),
        ("M Dupont", True),
        ("MM. Dupont", True),
        ("Dupont, M.", True),
        ("Hr. M\u00fcller", True),
        ("Herrn M\u00fcller", True),
        ("Herrn Dr. M\u00fcller", True),
        ("Fr. Dr. M\u00fcller", True),
        ("Mw. Jansen", True),
        ("Sra. Garcia", True),
        ("Sig.ra Rossi", True),
        ("Sr. Garcia", True),
        ("Pr. Dupont", True),
        ("Fr. M\u00fcller", True),
        # Here is a first name or an initial, or a title that a greeting can have.
        ("Dr. Sample", False),
        ("Prof. Sample", False),
        ("Mr. Sample", False),
        ("Frau Sample", False),
        ("Sample", False),
        ("Sam Sample", False),
        ("S. Sample", False),
        ("M. Sam Sample", False),
        ("M. S. Sample", False),
        ("Dr. M. Sample", False),
        ("Hr. Sam Sample", False),
        ("Don Sample", False),
        ("Chr. Sample", False),
        # Short first names. Only for the list these can be anything.
        ("Th. Huber", False),
        ("Jo. Example", False),
        ("Ph. Lenoir", False),
        ("Ed. Young", False),
        ("Wm. Shaw", False),
        ("Huber, Th.", False),
        ("Th. M. Huber", False),
        ("Dr. Th. Huber", False),
        ("", False),
    ],
)
def test_who_has_only_a_salutation(name: str, expected: bool) -> None:
    """Nobody is greeted with "Dear M. Dupont," as if M. were a first name."""
    assert identity.has_only_a_salutation(name) is expected


# --- anything around a name ------------------------------------------------------------------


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


def _unlisted(chance: random.Random) -> list[tuple[str, str]]:
    unlisted = []
    for first, last in product(FIRST, LAST):
        for _ in range(40):
            listed = f"{first} {chance.choice(MIDDLE)} {last}".replace("  ", " ")
            name = _written(chance, first, chance.choice(MIDDLE), last)
            if not (can_be_listed_as(listed, name) and can_be_listed_as(name, listed)):
                unlisted.append((listed, name))
    return unlisted


def test_nothing_around_a_name_makes_a_listed_person_unlisted() -> None:
    """Unknown words, titles, another order, a shorter first name and another spelling."""
    assert _unlisted(random.Random(7)) == []  # noqa: S311 - only a choice of cases


@pytest.mark.parametrize("name", [*SPELLINGS, *NOBODY_ELSE, *(name for name, _, _ in PAIRS)])
def test_everybody_is_the_same_as_themselves(name: str) -> None:
    assert can_be_listed_as(name, name) is (name not in ("", "Dr."))


LISTS = [
    "TITLES", "BEFORE_A_TITLE", "AFTER_A_TITLE", "DEGREES", "DOTTED_DEGREES", "GENERATIONS",
    "DOTTED_GENERATIONS", "SURNAMES_TOO", "_PARTICLES", "_SAYS_NOTHING", "_NEVER_A_FIRST_NAME",
    "_IN_ONE_WORD", "_NAMES_BEFORE_A_TITLE", "_ALSO_LAST_NAMES", "_SALUTATIONS",
    "_SALUTATIONS_OR_NAMES",
]  # fmt: skip
NO_NAMES = {"phd", "msc", "bsc", "jr", "sr"}
WORDS = sorted(
    {word for name in LISTS for word in getattr(identity, name) if len(word) > 1} - NO_NAMES
)


def test_a_wrong_word_on_a_list_tells_nobody_apart() -> None:
    """ "Mag", "Math", "Junior" and "Al" are titles and other words, but also names."""
    apart = []
    for word in WORDS:
        name = word.title()
        as_last = [f"Samuel Benjamin {name}", f"Sam {name}", f"Dr. Sam {name}"]
        others = [f"S. {name}", f"{name}, Sam", f"{name} Sam", f"Sam A. {name}", f"Dr. {name}"]
        pairs = list(product(as_last, others))
        if word not in identity._NEVER_A_FIRST_NAME:
            as_first = [f"{name} Benjamin Sample", f"Dr. {name} Benjamin Sample"]
            others = [
                f"{name} A. Sample", f"Sample, {name}", f"Sample {name}", f"{name} Sample",
                f"Prof. {name} A. Sample, PhD", f"{name[0]}. Sample",
                *([f"{name}ander A. Sample"] if len(name) > 2 else []),
            ]  # fmt: skip
            pairs += product(as_first, others)
        apart += [
            (one, two)
            for one, two in pairs
            if not (can_be_listed_as(one, two) and can_be_listed_as(two, one))
        ]
    assert apart == []


@pytest.fixture
def no_lists(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """As if nobody had ever heard of a title."""
    identity._readings.cache_clear()
    for name in set(LISTS) - {"_PARTICLES", "_IN_ONE_WORD"}:
        empty: object = {} if name.endswith("GENERATIONS") else frozenset()
        monkeypatch.setattr(identity, name, empty)
    monkeypatch.setattr(identity, "HONORARY", ())
    yield
    identity._readings.cache_clear()


@pytest.mark.usefixtures("no_lists")
def test_a_word_missing_on_a_list_tells_nobody_apart() -> None:
    """As long as there is a first name. "Dr. Sample" would be somebody called "Dr."."""
    for name in set(SPELLINGS) - set(ONLY_A_LAST_NAME):
        assert can_be_listed_as(SAM, name), name
        assert can_be_listed_as(name, SAM), name
    assert _unlisted(random.Random(9)) == []  # noqa: S311 - only a choice of cases


def test_other_first_names_are_not_mixed_up() -> None:
    """The ordinary case: colleagues with one last name, or with one first name."""
    chance = random.Random(8)  # noqa: S311 - only a choice of cases
    firsts = ["Sam", "Robin", "Kim", "Alexandra", "Priya", "Max", "J\u00f6rg"]
    lasts = ["Sample", "Example", "Berg", "M\u00fcller", "Garcia", "Huber"]
    titles = ["", "Dr.", "Prof. Dr.", "Dipl.-Ing.", "Dipl.-Kfm."]
    behind = ["", ", PhD", " MSc", ", CFA", " Jr."]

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


@pytest.mark.parametrize("sign", ["-", " ", "'", "."])
@pytest.mark.parametrize("part", ["M\u00fcller", "Mueller", "\u00f6", "ae\u00f6", "von", "Z\u00fc"])
def test_a_hostile_name_stays_fast(part: str, sign: str) -> None:
    """Every umlaut has more than one spelling, so many parts have too many together."""
    name = f"Sam {sign.join([part] * 200)}"[:200]
    started = time.perf_counter()
    assert not identity.can_be_address_of("robin.berg@acme.example.com", name)
    assert not can_be_listed_as(name, "Robin Berg")
    identity.mailbox_of("robin.berg@acme.example.com", [name])
    identity.written_names(name)
    assert time.perf_counter() - started < 1


def test_a_name_of_four_parts_in_every_spelling() -> None:
    name = "Sam M\u00fcller-Sch\u00f6n-B\u00e4r-Gr\u00fcn"
    for local in (
        "sam.muellerschoenbaergruen", "sam.mullerschonbargrun", "s.mullerschoenbargruen",
        "sam.schoen", "gruen",
    ):  # fmt: skip
        assert identity.can_be_address_of(f"{local}@acme.example.com", name), local
