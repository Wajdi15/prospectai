import time

import pytest

from prospectai.db.enums import ChannelType, ProspectKind
from prospectai.db.models import Contact
from prospectai.services.contact_order import (
    ORDERED_KINDS,
    OTHER,
    channel_rank,
    is_application_address,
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


# One table per matching rule.
RULES_STARTUP = {
    "former parts": {
        "Former Chief Technology Officer (CTO)": OTHER,
        "Former CTO (now CEO)": 2,
        "Former Co\u2013Founder": OTHER,
        "Ehemaliger CTO\u2014Gr\u00fcnder": OTHER,
        "Ancien PDG \u2022 Fondateur": OTHER,
        "Ancien CTO et aujourd'hui PDG": OTHER,
        "Ancien CTO et maintenant PDG": 2,
        "Ehemals CTO, jetzt CEO": 2,
    },
    "ended roles": {
        "CTO (bis 2023)": OTHER,
        "CEO (2015 to 2020)": OTHER,
        "CTO (previous)": OTHER,
        "CTO until March 2022": OTHER,
        "Gesch\u00e4ftsf\u00fchrer 2019 bis 2022": OTHER,
        "PDG jusqu'en 2021": OTHER,
        "Fondateur \u2020": OTHER,
        "CTO, ausgeschieden": OTHER,
        "Gesch\u00e4ftsf\u00fchrer (pensioniert)": OTHER,
        "CTO since 2023": 1,
        "CTO 2020\u2013present": OTHER,
        "CTO (2020\u2013present)": 1,
    },
    "support people": {
        "Chief of Staff (CEO)": OTHER,
        "Office Manager, CEO": OTHER,
        "Referent, Gesch\u00e4ftsf\u00fchrung": OTHER,
        "Teamassistenz, Gesch\u00e4ftsf\u00fchrung": OTHER,
        "CEO & CTO Assistant": OTHER,
        "Founder & CEO's Assistant": OTHER,
        "Gr\u00fcnder, Empfang": OTHER,
        "PDG | Conseiller": OTHER,
        "CTO, Berater": OTHER,
        "Investor, Founder & CEO": 2,
        "Board Member, CTO": 1,
        "Speaker | Gr\u00fcnderin": 2,
    },
    "around a head": {
        "Executive Director of Sales": OTHER,
        "Technical Owner": OTHER,
        "Owner of the Sales Process": OTHER,
        "General Manager of Marketing": OTHER,
        "Senior VP of Engineering": 1,
        "Senior Director of Engineering": 1,
        "CEO seit 2020": 2,
        "G\u00e9rant depuis 2019": 2,
        "Managing Director Germany": 2,
        "Gesch\u00e4ftsf\u00fchrerin \u00d6sterreich": 2,
        "Gesch\u00e4ftsf\u00fchrer Example GmbH": 2,
        "Managing Director Example Ltd": 2,
        "Fondateur d'Example": 2,
        "Gesellschafter-Gesch\u00e4ftsf\u00fchrer": 2,
        "Alleinige Gesch\u00e4ftsf\u00fchrerin": 2,
        "Solo Founder": 2,
        "CEO Example": OTHER,
    },
    "department names": {
        "Marketing, Gesch\u00e4ftsf\u00fchrung": OTHER,
        "Vertrieb | Vorstand": OTHER,
        "Finanzen, Gesch\u00e4ftsleitung": OTHER,
        "Gesch\u00e4ftsleitung, Vertrieb": 2,
        "Mitglied der Gesch\u00e4ftsf\u00fchrung, CTO": 1,
        "Personal, Sprecherin der Gesch\u00e4ftsf\u00fchrung": 2,
        "Vorsitzender der Gesch\u00e4ftsf\u00fchrung": 2,
    },
    "added heads": {
        "Chief Product & Technology Officer": 1,
        "Chief Product and Technology Officer": 1,
        "Directeur g\u00e9n\u00e9ral d\u00e9l\u00e9gu\u00e9": 2,
    },
}
RULES_PROFESSOR = {
    "a name": {
        "Vorzimmer Prof. Sample": 2,
        "AG Prof. Sample": OTHER,
        "Wissenschaftler, Prof. Sample": OTHER,
        "Data Scientist, Prof. Sample's lab": OTHER,
        "Chimiste, Professeur Sample": OTHER,
        "Honorary Professor": OTHER,
        "Prof. Sam Sample": 1,
        "Universit\u00e4ts-Professor Dr. Sample": 1,
        "Institute of Examples, Professor of Databases": 1,
        "Informatik, Professorin f\u00fcr Datenbanken": 1,
        "Universit\u00e9 Example, Professeur de chimie": 1,
    },
    "group titles": {
        "Head of Lab Operations": OTHER,
        "Gruppenleiter Verwaltung": OTHER,
        "Group Leader IT Services": OTHER,
        "Laborleiter Betrieb": OTHER,
        "Informatics, Group Leader": 1,
        "Laborleiterin": 1,
        "Leitung der Arbeitsgruppe Datenbanken": 1,
        "Leiterin der AG Datenbanken": 1,
    },
    "chairs and lecturers": {
        "Scientific Staff, Chair of Data Systems": OTHER,
        "Chair of the Works Council": OTHER,
        "Chair of Examination Board": OTHER,
        "Guest Lecturer": OTHER,
        "Visiting Lecturer": OTHER,
        "Informatik, Senior Lecturer": OTHER,
        "Chair for Database Systems": 1,
        "Senior Lecturer in Databases": 1,
        "Team Leader": OTHER,
        "Teamleiterin": OTHER,
        "Team Lead Research": OTHER,
    },
    "students and staff": {
        "Sekret\u00e4r, Prof. Sample": 2,
        "Professor, Studentin": OTHER,
        "Group Leader, Assistant": OTHER,
        "Senior Researcher and Group Leader": 1,
        "Researcher, Associate Professor": 1,
        "Ing\u00e9nieur, Ma\u00eetre de conf\u00e9rences": 1,
        "Researcher, Prof. Sample's Group": OTHER,
        "Pensionierter Professor": OTHER,
        "Prof. (emerit.)": OTHER,
        "Professorin, verstorben": OTHER,
    },
    "added titles": {
        "Universit\u00e4tsprofessorin": 1,
        "Assistenzprofessor": 1,
        "Gastprofessorin": 1,
        "Stiftungsprofessor": 1,
    },
}


def rule_cases(tables):
    return [
        pytest.param(title, rank, id=f"{rule}: {title}")
        for rule, table in tables.items()
        for title, rank in table.items()
    ]


@pytest.mark.parametrize(("title", "rank"), rule_cases(RULES_STARTUP))
def test_startup_rules(title, rank):
    assert person_rank(ProspectKind.STARTUP, title) == rank


@pytest.mark.parametrize(("title", "rank"), rule_cases(RULES_PROFESSOR))
def test_professor_rules(title, rank):
    assert person_rank(ProspectKind.PROFESSOR, title) == rank


# Fix round 3.
PATTERNS_STARTUP = {
    "a department after a comma": {
        "Managing Director, Sales": OTHER,
        "General Manager, Marketing": OTHER,
        "Managing Director (Vertrieb)": OTHER,
        "Executive Director, Human Resources": 3,
        "Managing Director, Germany": 2,
        "CEO, Sales": 2,
        "Founder & General Manager, Marketing": 2,
    },
    "engineering by level and field": {
        "SVP of Engineering": 1,
        "EVP Engineering": 1,
        "VP of Software Engineering": 1,
        "VP of Technology": 1,
        "VP of R&D": 1,
        "Director of R&D": 1,
        "Head of Research and Development": 1,
        "Head of Data Engineering": 1,
        "Leiter Forschung und Entwicklung": 1,
        "Leiterin F&E": 1,
        "Leiter Technik": 1,
        "Technischer Direktor": 1,
        "VP of Technology Partnerships": OTHER,
        "Director of R&D Sales": OTHER,
    },
    "more company heads": {
        "Gesch\u00e4ftsf\u00fchrender Inhaber": 2,
        "Gesch\u00e4ftsf\u00fchrende Inhaberin": 2,
        "Gesch\u00e4ftsf\u00fchrender Direktor": 2,
        "Gesch\u00e4ftsf\u00fchrende Direktorin": 2,
        "Vorstandsmitglied": 2,
        "Mitglied des Vorstands": 2,
        "Mitinhaber": 2,
        "Mitinhaberin": 2,
        "Gr\u00fcndungsgesch\u00e4ftsf\u00fchrer": 2,
        "Cog\u00e9rant": 2,
        "Cog\u00e9rante": 2,
    },
}
PATTERNS_PROFESSOR = {
    "a professorship names a chair": {
        "Wissenschaftlicher Mitarbeiter, Professur f\u00fcr Datenbanken": OTHER,
        "Postdoc, Juniorprofessur Informatik": OTHER,
        "Doktorand | W3-Professur f\u00fcr Statistik": OTHER,
        "W3-Professur f\u00fcr Informatik": 1,
        "Juniorprofessur f\u00fcr Datenbanken": 1,
        "Inhaberin der Professur f\u00fcr Statistik": 1,
        "Informatik, Inhaber der Professur": 1,
    },
    "a named group leader": {
        "Postdoc (PI: Prof. Sample)": OTHER,
        "Postdoctoral researcher (group leader: Prof. Sample)": OTHER,
        "Research Engineer (PI Sam Sample)": OTHER,
        "Ing\u00e9nieur (responsable du groupe : Dr. Sample)": OTHER,
        "Researcher, Group Leader at Example Institute": 1,
        "Senior Researcher and Principal Investigator of the Data Project": 1,
        "PI: Sam Sample": 1,
    },
    "running the place": {
        "Gruppenleiter Haustechnik": OTHER,
        "Gruppenleiterin Personal": OTHER,
        "Gruppenleiter Einkauf": OTHER,
        "Group Leader Facility Management": OTHER,
        "Group Leader Human Resources": OTHER,
        "Head of Lab Management": OTHER,
        "Head of Lab Support": OTHER,
        "Group Leader Procurement": OTHER,
        "Group Leader Safety": OTHER,
        "Group Leader Infrastructure": OTHER,
        "Group Leader Technicians": OTHER,
        "Gruppenleiterin \u00d6ffentlichkeitsarbeit": OTHER,
        "Stellv. Gruppenleiter": OTHER,
        "stv. Gruppenleiterin": OTHER,
        "Prof. Sample's group": OTHER,
        "Prof. Sample's lab manager": 2,
        "Professor Sample Team": OTHER,
    },
    "more professor titles": {
        "Distinguished Professor": 1,
        "University Professor": 1,
        "Ordentlicher Professor": 1,
        "Tenured Professor": 1,
        "Endowed Professor": 1,
        "Leitung des Lehrstuhls": 1,
        "Arbeitsgruppenleitung": 1,
        "Hochschulprofessorin": 1,
    },
    "associate roles": {
        "Professor and Associate Dean": 1,
        "Professor & Associate Chair": 1,
        "Professor, Associate Director": 1,
        "Professor, Associate Head": 1,
        "Professor, Associate Editor": 1,
        "Research Associate, Professor Sample": OTHER,
        "Associate, Chair of Data Systems": OTHER,
    },
}


@pytest.mark.parametrize(("title", "rank"), rule_cases(PATTERNS_STARTUP))
def test_startup_patterns(title, rank):
    assert person_rank(ProspectKind.STARTUP, title) == rank


@pytest.mark.parametrize(("title", "rank"), rule_cases(PATTERNS_PROFESSOR))
def test_professor_patterns(title, rank):
    assert person_rank(ProspectKind.PROFESSOR, title) == rank


# The person in charge of hiring, and a lead with the field after the word.
PATTERNS_HIRING = {
    "a contact for applications": {
        "Contact for applications": 3,
        "Contact person for job applications": 3,
        "Point of contact for candidates": 3,
        "Application contact": 3,
        "Office Manager, contact for applications": 3,
        "Ansprechpartnerin f\u00fcr Bewerbungen": 3,
        "Ansprechpartner:in Bewerbungen": 3,
        "Ansprechperson f\u00fcr Bewerbungen": 3,
        "Kontakt f\u00fcr Bewerberinnen": 3,
        "Contact pour les candidatures": 3,
        "Interlocutrice candidatures": 3,
        "Contact for press": OTHER,
        "Contact for grant applications": OTHER,
        "Applications Engineer": OTHER,
        "Ansprechpartner f\u00fcr Presse": OTHER,
        "Assistant to the contact for applications": OTHER,
        "Former contact for applications": OTHER,
    },
    "a role in the people team": {
        "Talent Partner": 3,
        "Senior Talent Partner (Tech)": 3,
        "People Partner": 3,
        "People & Culture Partner": 3,
        "HR Partnerin": 3,
        "People Business Partner": 3,
        "People Operations": 3,
        "People Ops Manager": 3,
        "Hiring Lead": 3,
        "Recruiting Lead": 3,
        "Leitung Recruiting": 3,
        "Personalleitung": 3,
        "HR-Leitung": 3,
        "Partenaire RH": 3,
        "Responsable des talents": 3,
        "Charg\u00e9e des candidatures": 3,
        "Engineering Recruiter": 3,
        "Head of Engineering Recruiting": 3,
        "Talent Acquisition Manager": 3,
        # Not in the people team, or not in that of this company.
        "People Operations Platform Engineer": OTHER,
        "HR Product Manager": OTHER,
        "HR Business Partner Success": OTHER,
        "Account Talent Partner": OTHER,
        "Agency Recruiter": OTHER,
        "Talent Partner Example Ventures": OTHER,
        "Talent Partner at Example Ventures": OTHER,
        "Recruiting Partner at Hays": OTHER,
        "Recruiter @ Hays": OTHER,
        "HR Manager bei Beta Example": OTHER,
        "Partner": OTHER,
        "Channel Partner Manager": OTHER,
        "Operations": OTHER,
        "Head of Operations": OTHER,
        "People Operations Intern": OTHER,
        "Talent Partner Assistant": OTHER,
        "Reports to the Talent Partner": OTHER,
        "ex-Talent Partner": OTHER,
        "Leitung Vertrieb": OTHER,
        "Responsable commercial": OTHER,
        "CEO & Hiring Lead": 2,
        "CTO, Hiring Lead": 1,
    },
    "a lead of AI or data": {
        "Lead AI": 3,
        "Lead AI at Example": 3,
        "Lead KI": 3,
        "Lead IA": 3,
        "KI-Lead": 3,
        "Lead Data": 3,
        "Lead AI & Automation": 3,
        "Lead AI Trainer": OTHER,
        "Lead AI Sales": OTHER,
        "Lead": OTHER,
        "Lead Designer": OTHER,
        "Lead Generation": OTHER,
        "AI Engineer": OTHER,
    },
}


@pytest.mark.parametrize(("title", "rank"), rule_cases(PATTERNS_HIRING))
def test_hiring_patterns(title, rank):
    assert person_rank(ProspectKind.STARTUP, title) == rank
    assert person_rank(ProspectKind.CLIENT, title) == rank


@pytest.mark.parametrize(
    ("title", "organization", "rank"),
    [
        ("Talent Partner at Acme", "Acme Example GmbH", 3),
        ("Recruiter @ Acme Example", "Acme Example GmbH", 3),
        ("Recruiter at ACME Example GmbH, Berlin", "Acme Example", 3),
        ("HR Manager bei Acme Example Berlin", "Acme Example", 3),
        ("Chargée de recrutement chez Älpha", "Aelpha SAS", 3),
        ("Talent Partner at Alpha Ventures", "Alpha Ventures GmbH", 3),
        ("Talent Partner at Example Ventures", "Acme Example GmbH", OTHER),
        ("Recruiting Partner at Hays", "Acme Example GmbH", OTHER),
        ("Talent Partner at Acme Ventures", "Acme Example GmbH", OTHER),
        ("Recruiter at", "Acme Example GmbH", OTHER),
        # A lead of a team is never from outside, and heads keep their own rule.
        ("Lead AI at Hays", "Acme Example GmbH", 3),
        ("CTO at Acme", "Acme Example GmbH", 1),
    ],
)
def test_people_team_of_this_company(title, organization, rank):
    for kind in (ProspectKind.STARTUP, ProspectKind.CLIENT):
        assert person_rank(kind, title, organization) == rank


def test_hiring_words_do_not_change_a_professor():
    for title in ("Talent Partner", "People Operations", "Hiring Lead", "Lead AI"):
        assert person_rank(ProspectKind.PROFESSOR, title) == OTHER
    assert person_rank(ProspectKind.PROFESSOR, "Contact for applications") == 2
    assert person_rank(ProspectKind.PROFESSOR, "Contact person for candidates") == OTHER


@pytest.mark.parametrize(
    ("title", "rank"),
    [
        ("Associate Director of the Robotics Lab", OTHER),
        ("Associate Director of the Vision Laboratory", OTHER),
        ("Associate Head of the Robotics Group", OTHER),
        ("Professor and Associate Dean", 1),
        ("Professor, Associate Director of the Robotics Lab", 1),
        ("Head of the Data Management Group", 1),
        ("Head of the AI Safety Group", 1),
        ("Head of the IT Security Group", 1),
        ("Head of Lab Management", OTHER),
        ("Head of Lab Support", OTHER),
        ("Head of Group Administration", OTHER),
    ],
)
def test_associate_offices_and_named_groups(title, rank):
    assert person_rank(ProspectKind.PROFESSOR, title) == rank


@pytest.mark.parametrize(
    "local", ["jobs-de", "jobs.berlin", "hr-team", "jobs+dev", "hiring", "stellen", "carrieres"]
)
def test_application_addresses_with_a_suffix(local):
    assert is_application_address(f"{local}@example.com")
    assert rank_of(ProspectKind.STARTUP, f"{local}@example.com") == 4


@pytest.mark.parametrize("local", ["info", "sam.sample", "jobsen", "sam-jobs", ""])
def test_other_addresses_are_not_for_applications(local):
    assert not is_application_address(f"{local}@jobs.example.com")


@pytest.mark.parametrize(
    "word",
    [
        "former ",
        "prof ",
        "ceo of ",
        "ceo ",
        "bis ",
        "c.",
        "head of x ",
        "contact for the ",
        "people ",
        "responsable des ",
        "lead ",
    ],
)
def test_long_titles_stay_fast(word):
    start = time.monotonic()
    for kind in (ProspectKind.STARTUP, ProspectKind.PROFESSOR):
        person_rank(kind, word * 20_000)
    assert time.monotonic() - start < 5


# Who leads an institute, chair, lab or group, and who is named for applications.
LEADERS = {
    "institutes": {
        "Director of the Institute for Information Systems": 1,
        "Head of the Institute of Computer Science": 1,
        "Institute Director": 1,
        "Director at the Max Planck Institute for Examples": 1,
        "Institutsleiterin": 1,
        "Institutsdirektor": 1,
        "Leiter des Instituts f\u00fcr Informatik": 1,
        "Direktorin des Instituts f\u00fcr Technische Informatik": 1,
        "Direktor am Institut f\u00fcr Informatik": 1,
        "Direktorin des Max-Planck-Instituts f\u00fcr Beispiele": 1,
        "Komm. Leiterin des Instituts": 1,
        "Dean, Director of the Institute for Data Science": 1,
        "Directrice de l'Institut d'informatique": 1,
        "Directeur de l'institut": 1,
        "Leiterin Institut f\u00fcr Informatik": 1,
        "Direktor Institut f\u00fcr Informatik": 1,
        "Vorstand des Instituts": 1,
        "Vorstand des Instituts f\u00fcr Informatik": 1,
        "Vorst\u00e4ndin des Instituts": 1,
        "Director, Institute for Data Science": 1,
        "Director - Institute of Computer Science": 1,
        "Scientific Director, Max Planck Institute for Examples": 1,
        "Leiterin, Institut f\u00fcr Informatik": 1,
        "Director of the Management Institute": 1,
    },
    "chairs, labs and groups": {
        "Head of the Data Systems Lab": 1,
        "Head of the Chair of Databases": 1,
        "Leader of the Data Systems Group": 1,
        "Leiterin des Fachgebiets": 1,
        "Leiterin des Fachgebiets Datenbanken": 1,
        "Leitung des Fachgebiets IT-Sicherheit": 1,
        "Leiterin des Labors f\u00fcr Robotik": 1,
        "Leiter der Nachwuchsgruppe": 1,
        "Leitung der Forschungsgruppe Datenbanken": 1,
        "Responsable du laboratoire": 1,
        "Responsable de la chaire": 1,
        "Directrice de l'unit\u00e9 de recherche": 1,
        "Cheffe de groupe": 1,
    },
    "not the leader of one": {
        "Dean": OTHER,
        "Dekanin": OTHER,
        "Doyen": OTHER,
        "Head of Department": OTHER,
        "Head of the Department of Computer Science": OTHER,
        "Leiter der Abteilung Informatik": OTHER,
        "Directeur du d\u00e9partement": OTHER,
        "Managing Director": OTHER,
        "Managing Director of the Institute": OTHER,
        "Managing Director of the Data Systems Lab": OTHER,
        "Gesch\u00e4ftsf\u00fchrender Direktor des Instituts f\u00fcr Informatik": OTHER,
        "Administrative Director of the Institute": OTHER,
        "Head of the Institute Office": OTHER,
        "Head of Institute Administration": OTHER,
        "Head of Administration of the Institute": OTHER,
        "Leiterin des Institutsb\u00fcros": OTHER,
        "Leiter der Verwaltung des Instituts": OTHER,
        "Leiterin der Institutsbibliothek": OTHER,
        "Leiterin Bibliothek Fachgebiet Informatik": OTHER,
        "Leiter Verwaltung des Instituts": OTHER,
        "Deputy Director of the Institute": OTHER,
        "Associate Director of the Institute": OTHER,
        "Stellvertretende Institutsleiterin": OTHER,
        "Directeur adjoint de l'institut": OTHER,
        "Mitarbeiterin der Institutsleitung": OTHER,
        "Referent der Institutsleitung": OTHER,
        "Programme Director at the Institute": OTHER,
        "Director of Graduate Studies Institute of Computer Science": OTHER,
        "Director of Graduate Studies, Institute of Computer Science": OTHER,
        "Head of Finance Institute of Physics": OTHER,
        "Head of IT Services Institute of Physics": OTHER,
        "Head of the Library Institute of Physics": OTHER,
        "Director of Graduate Studies Chair of Databases": OTHER,
        "Director, Finance, Institute of Physics": OTHER,
        "Managing Director, Institute for Data Science": OTHER,
        "Programme Director, Institute for Data Science": OTHER,
        "Deputy Director, Institute for Data Science": OTHER,
        "Director, Institute Administration": OTHER,
        "Director, Chair of the Examination Committee": OTHER,
        "Mitglied im Vorstand des Instituts": OTHER,
        "Vorstand": OTHER,
        "Vorstand der Institutsbibliothek": OTHER,
        "Leiterin Verwaltung Institut f\u00fcr Informatik": OTHER,
        "Leiter Institut Verwaltung": OTHER,
        "IT Director of the Institute": OTHER,
        "Former Director of the Institute for Data Science": OTHER,
        "Institute for Information Systems": OTHER,
        "Assistant to the Institute Director": OTHER,
    },
    "applications": {
        "Contact person for applications": 2,
        "Contact for doctoral applications": 2,
        "Contact person for PhD applications": 2,
        "Kontaktperson f\u00fcr Bewerbungen": 2,
        "Ansprechpartner:in f\u00fcr Bewerbungen": 2,
        "Ansprechpartnerin f\u00fcr Promotionsbewerbungen": 2,
        "Kontakt f\u00fcr Bewerbungen zur Promotion": 2,
        "Personne de contact pour les candidatures": 2,
        "Contact pour les candidatures en doctorat": 2,
        "Interlocutrice pour les candidatures": 2,
        "Responsable des candidatures": 2,
        "Postdoc, contact person for applications": 2,
        "Contact person for applications of machine learning": OTHER,
        "Contact person for industry": OTHER,
        "Contact person for candidates": OTHER,
    },
}


@pytest.mark.parametrize(("title", "rank"), rule_cases(LEADERS))
def test_leaders_and_application_contacts(title, rank):
    assert person_rank(ProspectKind.PROFESSOR, title) == rank


@pytest.mark.parametrize(
    "word",
    [
        "head of the ", "direktor des ", "leiter des x ", "institut ", "contact person for ",
        "personne de contact pour les ", "director at x ",
    ],
)  # fmt: skip
def test_long_leader_titles_stay_fast(word):
    start = time.monotonic()
    person_rank(ProspectKind.PROFESSOR, word * 20_000)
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


@pytest.mark.parametrize(
    ("address", "rank"),
    [
        ("info@uni.example.org", OTHER),
        ("Kontakt@uni.example.org", OTHER),
        ("contact@uni.example.org", OTHER),
        ("mail@uni.example.org", OTHER),
        ("poststelle@uni.example.org", OTHER),
        ("info-en@uni.example.org", OTHER),
        ("jobs@uni.example.org", OTHER),
        ("bewerbung@uni.example.org", OTHER),
        ("office@uni.example.org", 3),
        ("dbis-office@uni.example.org", 3),
        ("info-dbis@uni.example.org", 3),
        ("jobs-dbis@uni.example.org", 3),
        ("info@dbis.uni.example.org", 3),
        ("jobs@cs.uni.example.org", 3),
        ("info@other.example.com", 3),
    ],
)
def test_general_address_of_a_university(address, rank):
    """It reaches nobody who knows the professor."""

    def rank_at(kind, university):
        return channel_rank(
            kind,
            ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL,
            address,
            named=False,
            role_title=None,
            university=university,
        )

    assert rank_at(ProspectKind.PROFESSOR, "uni.example.org") == rank
    # The university may be known by a subdomain. Without any domain nobody can tell.
    assert rank_at(ProspectKind.PROFESSOR, "www2.uni.example.org") == rank
    assert rank_at(ProspectKind.PROFESSOR, None) == 3
    assert rank_at(ProspectKind.STARTUP, "uni.example.org") in (4, 5)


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


def test_phone_number_of_a_person_uses_the_role():
    phone = {"value": "+49 30 5550100", "channel": ChannelType.BUSINESS_PHONE, "named": True}
    assert rank_of(ProspectKind.STARTUP, role="CTO", **phone) == 1
    assert rank_of(ProspectKind.JOB, role="CTO", **phone) == OTHER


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
