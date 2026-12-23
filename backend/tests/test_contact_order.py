import time

import pytest

from prospectai.db.enums import ChannelType, ProspectKind
from prospectai.db.models import Contact
from prospectai.services.contact_order import (
    ORDERED_KINDS,
    OTHER,
    channel_rank,
    person_rank,
    person_to_greet,
    rank_label,
)

STARTUP = {
    1: [
        "CTO", "Co-founder & CTO", "Chief Technology Officer", "VP Engineering",
        "Head of Engineering", "Director of Engineering", "Directeur technique",
        "Directrice technique", "Technischer Leiter", "Leiterin Softwareentwicklung",
    ],
    2: [
        "CEO", "Founder", "Co-Founder", "CEO, ex-Example", "Managing Director", "Director",
        "Geschäftsführer", "Geschaeftsfuehrerin", "Gründerin", "Fondateur", "Cofondatrice",
        "Président de SAS", "Directeur général", "Gérant",
    ],
    3: [
        "Head of Product", "Chief Product Officer", "Lead Data Scientist", "Head of AI",
        "Engineering Manager", "Team Lead Backend", "Tech Lead", "Talent Acquisition Manager",
        "HR Manager", "Responsable recrutement", "Personalleiterin",
    ],
    OTHER: [
        "Vice President Marketing", "Head of Sales", "Assistant to the CEO",
        "Assistentin der Geschäftsführung", "Founder's Associate", "ex-CTO",
        "Former Managing Director", "Ancien directeur technique", "Werkstudent", None, "",
    ],
}  # fmt: skip
PROFESSOR = {
    1: [
        "Professor of Computer Science", "Prof. Dr.", "Associate Professor",
        "Assistant Professor", "Juniorprofessorin", "Professeure des universités",
        "Maître de conférences", "Directeur de recherche", "Group Leader",
        "Principal Investigator", "Head of the Data Systems Group", "Lehrstuhlinhaber",
        "Arbeitsgruppenleiterin",
    ],
    2: [
        "Contact for applications", "PhD Coordinator", "Doctoral admissions",
        "Secretary to Prof. Sample", "Sekretariat", "Ansprechpartner für Bewerbungen",
        "Secrétariat de l'équipe",
    ],
    OTHER: [
        "PhD student of Prof. Sample", "Postdoc", "Doktorandin", "Doctorant",
        "Professor emeritus", "Former group leader", "Webmaster", None,
    ],
}  # fmt: skip


def cases(table):
    return [(title, rank) for rank, titles in table.items() for title in titles]


@pytest.mark.parametrize(("title", "rank"), cases(STARTUP))
def test_startup_titles(title, rank):
    assert person_rank(ProspectKind.STARTUP, title) == rank
    assert person_rank(ProspectKind.CLIENT, title) == rank


@pytest.mark.parametrize(("title", "rank"), cases(PROFESSOR))
def test_professor_titles(title, rank):
    assert person_rank(ProspectKind.PROFESSOR, title) == rank


@pytest.mark.parametrize(
    ("title", "rank"),
    [
        ("Former Vice President Engineering", OTHER),
        ("Former Managing Director", OTHER),
        ("Formerly Head of Engineering", OTHER),
        ("Previously CTO at Example", OTHER),
        ("Ehemaliger Geschäftsführer", OTHER),
        ("Ehemals technischer Leiter", OTHER),
        ("Ancienne directrice générale", OTHER),
        ("CEO and former CTO", 2),
        ("Geschäftsführer und ehemaliger technischer Leiter", 2),
        ("Gérant et ancien directeur technique", 2),
        ("Former CEO, now CTO at Example", 1),
        ("Former CEO / CTO", OTHER),
        ("Former CEO & CTO", OTHER),
        ("Former Co-Founder & CTO", OTHER),
        ("former CEO/CTO", OTHER),
        ("Former CEO and now CTO", 1),
        ("Former\nCTO", OTHER),
        ("Former CEO | CTO", 1),
        ("Former CEO; CTO", 1),
        ("Former CEO - CTO", 1),
        ("Former CEO \u2013 CTO", 1),
        ("ex-CTO", OTHER),
        ("ex-Co-Founder", OTHER),
        ("Ex-Vice-President Engineering", OTHER),
        ("ex-Managing Director", OTHER),
        ("CEO, ex-Example", 2),
    ],
)
def test_former_titles_are_ignored(title, rank):
    assert person_rank(ProspectKind.STARTUP, title) == rank


@pytest.mark.parametrize(
    ("title", "rank"),
    [
        ("Mitgründer und Geschäftsführer", 2),
        ("Gründer:in", 2),
        ("Présidente", 2),
        ("President & CEO", 2),
        ("Chief Executive Officer", 2),
        ("Interim CTO", 1),
        ("Deputy CTO", OTHER),
        ("Vice President, Engineering", 1),
        ("Head of People", 3),
        ("CTO's assistant", OTHER),
        ("Office of the CEO", OTHER),
        ("Chief of Staff to the CEO", OTHER),
        ("Advisor to the CEO", OTHER),
        ("Founder Relations Manager", OTHER),
        ("Founder in Residence", OTHER),
        ("Founder Coach", OTHER),
        ("Executive to the CEO", OTHER),
        ("Chef de cabinet du PDG", OTHER),
        ("Vice-President", OTHER),
        ("President of the Student Council", OTHER),
        ("Marketing Director", OTHER),
        ("Directeur commercial", OTHER),
        ("Founding Engineer", OTHER),
        ("Product Owner", OTHER),
    ],
)
def test_other_startup_titles(title, rank):
    assert person_rank(ProspectKind.STARTUP, title) == rank


@pytest.mark.parametrize(
    ("title", "rank"),
    [
        ("Wissenschaftlicher Mitarbeiter am Lehrstuhl Prof. Sample", OTHER),
        ("Postdoc in the group of Prof. Sample", OTHER),
        ("Research engineer, team of Prof. Sample", OTHER),
        ("Prof. em. Dr.", OTHER),
        ("Head of the Department", OTHER),
    ],
)
def test_other_professor_titles(title, rank):
    assert person_rank(ProspectKind.PROFESSOR, title) == rank


@pytest.mark.parametrize("title", ["Professor, PhD", "Prof. Sample, Ph.D.", "Group Leader, PhD"])
def test_a_degree_is_not_a_doctoral_student(title):
    assert person_rank(ProspectKind.PROFESSOR, title) == 1


def titles(text):
    return text.split(" / ")


# Found by review: who works for the head, former and retired people, and common head titles.
MORE_STARTUP = {
    1: titles(
        "SVP Engineering / VP Software Engineering / VP Product & Engineering / VP R&D"
        " / Head of Software Development / Head of Product & Engineering / Leiter Entwicklung"
        " / Entwicklungsleiter / Leitung Softwareentwicklung / Responsable technique / C.T.O."
        " / Co-Founder & CTO, PhD in Physics / Co-Founder & CTO (PhD)"
    ),
    2: titles(
        "Co-Gr\u00fcnder / Co-Gr\u00fcnderin / Owner / Inhaber / Inhaberin"
        " / Gesch\u00e4ftsf\u00fchrender Gesellschafter / Gesch\u00e4ftsf\u00fchrung"
        " / Mitbegr\u00fcnder / Vorstand / Dirigeant / Gesch\u00e4ftsf\u00fchrer:in"
        " / Co-Founder, Assistant Professor at Example University"
    ),
    3: titles(
        "Head of Engineering Recruiting / Head of Recruiting / HR Director / VP People / CPO"
        " / VP Product / Machine Learning Lead / Responsable des ressources humaines"
        " / Charg\u00e9e de recrutement"
    ),
    OTHER: titles(
        "EA to CEO / EA to Founder / Right hand of the CEO / Referentin des CEO"
        " / Rechte Hand der Gr\u00fcnder / B\u00fcroleiterin des CEO / Berater des CEO"
        " / Bras droit du CEO / Conseiller du PDG / Attach\u00e9e de direction aupr\u00e8s du CEO"
        " / Adjointe au directeur g\u00e9n\u00e9ral / Reporting to CTO"
        " / Adjoint au directeur technique / Alternante aupr\u00e8s du CTO"
        " / Works with the founder / Executive Assistant to CEO & CTO / CEO Communications Manager"
        " / Ehem. Gesch\u00e4ftsf\u00fchrer / ehem. CTO / Fr\u00fcherer Gesch\u00e4ftsf\u00fchrer"
        " / Vormals CTO / Previous CTO / Past CEO / CTO (former) / CEO (ex) / CTO a.D."
        " / PA, CTO / Product Owner / Process Owner / VP Engineering Sales"
        " / Technischer Leiter Vertrieb"
        " / Sales Team Lead / Team Lead Customer Support / Head of Data Protection"
        " / Head of Product Marketing / HR Manager Assistant / Human Resources student"
    ),
}
MORE_PROFESSOR = {
    1: titles(
        "Associate Prof. / Assistant Prof. Dr. / Professor (PhD) / Professor and PhD supervisor"
        " / Nachwuchsgruppenleiter / Leiter der Arbeitsgruppe / Lehrstuhlleiter / Lab Director"
        " / Directeur du laboratoire / Responsable d'\u00e9quipe / PI / Chair of Data Systems"
    ),
    2: titles(
        "PhD Program Coordinator / Graduate Coordinator / Coordinator"
        " / Contact for PhD applications / Kontakt f\u00fcr Bewerbungen / Koordinatorin"
        " / Lehrstuhlsekretariat / Sekret\u00e4r"
    ),
    OTHER: titles(
        "Researcher, Prof. Sample's Group / Research Scientist (Prof. Sample)"
        " / Software Engineer with Prof. Sample / Research Fellow with Professor Sample"
        " / Laborant bei Prof. Sample / Technician, Prof. Sample"
        " / Akademischer Rat, Lehrstuhl Prof. Sample"
        " / Ing\u00e9nieur de recherche, \u00e9quipe du professeur Sample"
        " / Head of Administration, Data Systems Group / Head of Communications, Robotics Lab"
        " / Head of IT for the research group / Professor i.R. / Professor a.D."
        " / Professor im Ruhestand / Prof. Dr. em. / em. Prof. Dr. / Professeur honoraire"
        " / Professeur retrait\u00e9 / Ehem. Professor / Former Professor and Group Leader"
    ),
}


@pytest.mark.parametrize(("title", "rank"), cases(MORE_STARTUP))
def test_more_startup_titles(title, rank):
    assert person_rank(ProspectKind.STARTUP, title) == rank


@pytest.mark.parametrize(("title", "rank"), cases(MORE_PROFESSOR))
def test_more_professor_titles(title, rank):
    assert person_rank(ProspectKind.PROFESSOR, title) == rank


@pytest.mark.parametrize(
    "local", ["jobs-de", "jobs.berlin", "hr-team", "jobs+dev", "hiring", "stellen", "carrieres"]
)
def test_application_addresses_with_a_suffix(local):
    assert rank_of(ProspectKind.STARTUP, f"{local}@example.com") == 4


@pytest.mark.parametrize("word", ["former ", "prof ", "ceo of ", "c.", "head of x "])
def test_long_titles_stay_fast(word):
    start = time.monotonic()
    for kind in (ProspectKind.STARTUP, ProspectKind.PROFESSOR):
        person_rank(kind, word * 20_000)
    assert time.monotonic() - start < 5


def test_kinds_without_an_order():
    assert {ProspectKind.STARTUP, ProspectKind.PROFESSOR, ProspectKind.CLIENT} == ORDERED_KINDS
    assert person_rank(ProspectKind.JOB, "CTO") == OTHER
    assert person_rank(ProspectKind.RESEARCH, "Professor") == OTHER


def rank_of(kind, value="info@example.com", channel=ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL,
            named=False, role=None):  # fmt: skip
    return channel_rank(kind, channel, value, named=named, role_title=role)


def test_addresses():
    for local in ("jobs", "Bewerbung", "recrutement", "hr"):
        assert rank_of(ProspectKind.STARTUP, f"{local}@example.com") == 4
    for local in ("info", "press"):
        assert rank_of(ProspectKind.STARTUP, f"{local}@example.com") == 5
    assert rank_of(ProspectKind.PROFESSOR, "jobs@example.org") == 3


def test_pages_and_forms():
    for named in (False, True):
        page = {"value": "https://example.com/jobs", "named": named}
        for kind, first in ((ProspectKind.STARTUP, 6), (ProspectKind.PROFESSOR, 4)):
            assert rank_of(kind, channel=ChannelType.APPLICATION_URL, **page) == first
            assert rank_of(kind, channel=ChannelType.CONTACT_FORM, **page) == first + 1
    assert rank_of(ProspectKind.STARTUP, "switchboard", ChannelType.BUSINESS_PHONE) == OTHER
    assert rank_of(ProspectKind.JOB) == OTHER


def test_named_address_uses_the_role():
    assert rank_of(ProspectKind.STARTUP, "sam@example.com", named=True, role="CTO") == 1


def test_named_address_without_a_role_is_other():
    assert rank_of(ProspectKind.STARTUP, "jobs@example.com", named=True) == OTHER


def test_rank_labels():
    startup = [rank_label(ProspectKind.CLIENT, rank) for rank in (*range(1, 8), OTHER)]
    assert startup == [
        "Head of engineering", "Company head", "Influences hiring", "Address for applications",
        "General address", "Application page", "Contact form", "Other",
    ]  # fmt: skip
    professor = [rank_label(ProspectKind.PROFESSOR, rank) for rank in (*range(1, 6), OTHER)]
    assert professor == [
        "Professor or group leader", "Contact for applications", "Office address",
        "Application page", "Contact form", "Other",
    ]  # fmt: skip
    assert rank_label(ProspectKind.JOB, OTHER) == "Other"


def people(*titles):
    return [Contact(full_name=f"Person {i}", role_title=t) for i, t in enumerate(titles)]


def test_person_to_greet_takes_the_best_then_the_first():
    group = people("CEO", "CTO", "VP Engineering")
    assert person_to_greet(ProspectKind.STARTUP, group) is group[1]
    professors = people("Sekretariat", "Professor", "Group Leader")
    assert person_to_greet(ProspectKind.PROFESSOR, professors) is professors[1]


def test_person_to_greet_ignores_influencers():
    assert person_to_greet(ProspectKind.STARTUP, people("Head of Product", None)) is None
    assert person_to_greet(ProspectKind.PROFESSOR, people("PhD Coordinator")) is None
    assert person_to_greet(ProspectKind.CLIENT, people("CTO")) is None
