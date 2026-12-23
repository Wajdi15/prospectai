"""Who to write to first when no job is advertised.

People are ordered by their published role title, channels by their type. The word lists are
fixed and cover English, French and German. A wrong match means a real email to the wrong
person, so the lists and the blocking words lean towards "Other" when in doubt.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

from prospectai.db.enums import ChannelType, ProspectKind
from prospectai.db.models import Contact

OTHER = 99
COMPANY_KINDS = frozenset({ProspectKind.STARTUP, ProspectKind.CLIENT})
ORDERED_KINDS = COMPANY_KINDS | {ProspectKind.PROFESSOR}

# Former titles. These words drop everything up to the next separator; "ex" drops one word.
FORMER_WORDS = r"former|formerly|previously|ehemals|ehemalige[rnsm]?|ancien(?:ne)?(?:ment)?"
SEPARATORS = r"[,/&|;]|\s[-\u2013\u2014]\s|\b(?:and|und|et)\b"

RETIRED = ("emeritus", "emerita", "émérite", "emeritiert", "prof em", "retired")

ENGINEERING_HEADS = (
    "cto", "chief technology officer", "chief technical officer",
    "vp engineering", "vp of engineering", "vp technology",
    "vice president engineering", "vice president of engineering",
    "head of engineering", "head of software engineering", "head of technology",
    "director of engineering", "engineering director", "technical director",
    "directeur technique", "directrice technique",
    "technischer leiter", "technische leiterin",
    "leiter softwareentwicklung", "leiterin softwareentwicklung",
    "leiter der softwareentwicklung", "leiterin der softwareentwicklung",
)  # fmt: skip
COMPANY_HEADS = (
    "ceo", "chief executive officer", "pdg", "managing director",
    "founder", "cofounder", "gründer", "gründerin", "mitgründer", "mitgründerin",
    "fondateur", "fondatrice", "cofondateur", "cofondatrice",
    "geschäftsführer", "geschäftsführerin",
    "directeur général", "directrice générale", "gérant", "gérante",
    "président de sas", "présidente de sas", "président de la sas", "présidente de la sas",
)  # fmt: skip
# Company heads only when nothing else is in the title ("Art Director", "Vice President").
COMPANY_HEADS_ALONE = ("director", "president", "présidente")
HIRING_INFLUENCERS = (
    "head of product", "chief product officer", "head of ai", "head of data",
    "head of machine learning", "ai lead", "data lead", "lead data scientist",
    "lead data engineer", "engineering manager", "team lead", "team leader", "tech lead",
    "technical lead", "teamleiter", "teamleiterin",
    "talent acquisition", "recruiter", "recruiting manager", "hiring manager",
    "hr manager", "head of hr", "human resources", "head of people", "head of talent",
    "chief people officer", "responsable recrutement", "responsable rh", "drh",
    "personalleiter", "personalleiterin",
)  # fmt: skip

PROFESSORS = (
    "professor", "professorin", "prof", "juniorprofessor", "juniorprofessorin",
    "professeur", "professeure", "maître de conférences", "maîtresse de conférences",
    "directeur de recherche", "directrice de recherche",
    "group leader", "group head", "principal investigator",
    "lehrstuhlinhaber", "lehrstuhlinhaberin",
    "gruppenleiter", "gruppenleiterin", "arbeitsgruppenleiter", "arbeitsgruppenleiterin",
    "forschungsgruppenleiter", "forschungsgruppenleiterin",
)  # fmt: skip
# "Head of the Data Systems Group": up to four words name the group.
HEAD_OF_GROUP = r"head of (?:\w+ ){0,4}(?:group|lab|laboratory|chair)"
APPLICATION_CONTACTS = (
    "contact for applications", "application contact", "phd coordinator",
    "doctoral coordinator", "group coordinator", "doctoral admissions", "phd admissions",
    "secretary", "secretariat", "secrétaire", "secrétariat", "sekretariat", "sekretärin",
    "group office", "ansprechpartner für bewerbungen", "ansprechpartnerin für bewerbungen",
    "contact pour les candidatures", "contact candidatures",
)  # fmt: skip

# Words of people who work for, study under or advise someone who holds the title.
SUPPORT_AND_STUDENT_WORDS = (
    "assistant", "assistante", "assistent", "assistentin", "assistenz",
    "secretary", "secretariat", "secrétaire", "secrétariat", "sekretariat", "sekretärin",
    "associate", "student", "studentin", "werkstudent", "werkstudentin",
    "doctoral", "doctorate", "phd", "doktorand", "doktorandin", "doctorant", "doctorante",
    "intern", "trainee", "praktikant", "praktikantin", "stagiaire",
)  # fmt: skip
NOT_THE_HEAD = (
    "office", "cabinet", "chief of staff", "advisor", "adviser", "coach", "mentor", "to the",
    "in residence", "founder relations", "founder success", "founder community",
)  # fmt: skip
NOT_THE_PROFESSOR = (
    "postdoc", "postdoctoral", "mitarbeiter", "mitarbeiterin",
    "of prof", "of professor", "to prof", "to professor", "for prof", "for professor",
)  # fmt: skip
# Academic ranks that contain a blocking word.
JUNIOR_PROFESSOR_RANKS = ("assistant professor", "associate professor")

APPLICATION_LOCAL_PARTS = frozenset(
    {
        "jobs", "job", "careers", "career", "hr", "recruiting", "recruitment", "recruit",
        "talent", "apply", "application", "applications", "bewerbung", "bewerbungen",
        "karriere", "personal", "recrutement", "emploi", "rh", "candidature", "candidatures",
    }
)  # fmt: skip
EMAIL_TYPES = frozenset(
    {
        ChannelType.PUBLISHED_PROFESSIONAL_EMAIL,
        ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL,
        ChannelType.VERIFIED_EMAIL,
        ChannelType.UNVERIFIED_EMAIL,
    }
)

COMPANY_LABELS = (
    "Head of engineering", "Company head", "Influences hiring", "Address for applications",
    "General address", "Application page", "Contact form",
)  # fmt: skip
PROFESSOR_LABELS = (
    "Professor or group leader", "Contact for applications", "Office address",
    "Application page", "Contact form",
)  # fmt: skip

UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue"})


def _fold(text: str) -> str:
    """Lower case, no accents or punctuation, so one spelling in the lists is enough."""
    text = unicodedata.normalize("NFC", text.casefold()).translate(UMLAUTS)
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    text = " ".join(re.sub(r"[\W_]+", " ", text).split())
    return re.sub(r"\bco (?=found|fond|gruend)", "co", text)


def _current(title: str) -> str:
    """The folded title without former roles. Needs the separators, so it runs before folding."""
    text = unicodedata.normalize("NFC", title.casefold())
    # "Professor, PhD" names a degree, not a doctoral student.
    text = re.sub(r",\s*ph\.?d\.?(?=\s*(?:,|$))", " ", text)
    text = re.sub(rf"\b(?:{FORMER_WORDS})\b.*?(?={SEPARATORS}|$)", " ", text)
    text = re.sub(r"\bex(?:\s*[-\u2010\u2011\u2013]\s*|\s+)\w+(?:-\w+)*", " ", text)
    return _fold(text)


def _any_of(phrases: Sequence[str], *patterns: str) -> re.Pattern[str]:
    alternatives = "|".join([*(re.escape(_fold(p)) for p in phrases), *patterns])
    return re.compile(rf"\b(?:{alternatives})\b")


_RETIRED = _any_of(RETIRED)
_ENGINEERING = _any_of(ENGINEERING_HEADS)
_COMPANY = _any_of(COMPANY_HEADS)
_ALONE = frozenset(_fold(p) for p in COMPANY_HEADS_ALONE)
_INFLUENCER = _any_of(HIRING_INFLUENCERS)
_PROFESSOR = _any_of(PROFESSORS, HEAD_OF_GROUP)
_APPLICATION_CONTACT = _any_of(APPLICATION_CONTACTS)
_NOT_COMPANY_HEAD = _any_of(SUPPORT_AND_STUDENT_WORDS + NOT_THE_HEAD)
_NOT_PROFESSOR = _any_of(SUPPORT_AND_STUDENT_WORDS + NOT_THE_PROFESSOR)
_JUNIOR_PROFESSOR = _any_of(JUNIOR_PROFESSOR_RANKS)


def person_rank(kind: ProspectKind, role_title: str | None) -> int:
    """1 is the best person to write to. A title that fits several groups takes the best."""
    if kind not in ORDERED_KINDS or not role_title:
        return OTHER
    title = _current(role_title)
    if _RETIRED.search(title):
        return OTHER
    if kind == ProspectKind.PROFESSOR:
        blocked = _NOT_PROFESSOR.search(_JUNIOR_PROFESSOR.sub("professor", title))
        if not blocked and _PROFESSOR.search(title):
            return 1
        return 2 if _APPLICATION_CONTACT.search(title) else OTHER
    if not _NOT_COMPANY_HEAD.search(title):
        if _ENGINEERING.search(title):
            return 1
        # "Alone" is judged on the whole published title, so "ex-Acme Director" is not enough.
        if _COMPANY.search(title) or _fold(role_title) in _ALONE:
            return 2
    return 3 if _INFLUENCER.search(title) else OTHER


def channel_rank(
    kind: ProspectKind,
    channel_type: ChannelType,
    value: str,
    *,
    named: bool,
    role_title: str | None,
) -> int:
    """Order of one way to write. Pages and forms keep their place even with a name on them."""
    if kind not in ORDERED_KINDS:
        return OTHER
    professor = kind == ProspectKind.PROFESSOR
    if channel_type == ChannelType.APPLICATION_URL:
        return 4 if professor else 6
    if channel_type == ChannelType.CONTACT_FORM:
        return 5 if professor else 7
    if channel_type not in EMAIL_TYPES:
        return OTHER
    if named:
        return person_rank(kind, role_title)
    if professor:
        return 3
    return 4 if value.partition("@")[0].casefold() in APPLICATION_LOCAL_PARTS else 5


def rank_label(kind: ProspectKind, rank: int) -> str:
    if kind not in ORDERED_KINDS:
        return "Other"
    labels = PROFESSOR_LABELS if kind == ProspectKind.PROFESSOR else COMPANY_LABELS
    return labels[rank - 1] if 1 <= rank <= len(labels) else "Other"


def person_to_greet(kind: ProspectKind, people: Sequence[Contact]) -> Contact | None:
    """The person to greet by name when the message goes to an organization address or page."""
    worst = {ProspectKind.STARTUP: 2, ProspectKind.PROFESSOR: 1}.get(kind, 0)
    ranked = [(person_rank(kind, person.role_title), person) for person in people]
    suitable = [entry for entry in ranked if entry[0] <= worst]
    return min(suitable, key=lambda entry: entry[0])[1] if suitable else None
