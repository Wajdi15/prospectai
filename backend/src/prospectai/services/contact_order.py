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

# Former roles. Such a word drops the rest of its part; "ex" drops one word. "&", "/" and
# "and" end that part only before a word for "now": "Former CEO & CTO" held both.
FORMER_WORDS = (
    r"former|formerly|previously|previous|past|prior|then|outgoing|incoming|designated|"
    r"ehemals|ehem|ehemalige[rnsm]?|frühere?[rns]?|vormals|"
    r"ancien(?:ne)?(?:ment)?|précédemment|precedent"
)
NOW_WORDS = r"now|currently|today|jetzt|aktuell|heute|maintenant|actuellement"
PART_ENDS = r"[,;|()•·\u2013\u2014]|\s-\s"
JOINERS = r"[&/+]|\b(?:and|und|et)\b"
# Anywhere in the title these mean that the person no longer holds any of it.
GONE_MARKS = (
    r"\b[ai]\. ?[dr]\.|\bem(?:er)?\.|\(em\)|\((?:former|formerly|ex|ehem\.?|ehemals|ancien)\)"
    r"|\buntil\b|\b\d{4} ?[-\u2013] ?\d{4}\b"
)
RETIRED = (
    "emeritus", "emerita", "émérite", "emeritiert", "retired", "in retirement", "im ruhestand",
    "honoraire", "retraité", "retraitée", "seniorprofessor", "deceased", "in memoriam",
)  # fmt: skip

ENGINEERING_HEADS = (
    "cto", "ctpo", "cpto", "chief technology officer", "chief technical officer",
    "vp engineering", "vp of engineering", "vp eng", "svp engineering", "vp technology",
    "vp software engineering", "vp rd", "vice president engineering",
    "vice president of engineering",
    "head of engineering", "head of software engineering", "head of technology", "head of tech",
    "head of software", "head of software development", "head of development", "head of rd",
    "head of platform engineering", "head of backend engineering",
    "director of engineering", "director engineering", "director of software engineering",
    "director of technology", "engineering director", "technical director",
    "directeur technique", "directrice technique", "responsable technique", "directeur rd",
    "directeur de la technologie", "directeur des technologies",
    "directeur de l ingénierie", "directrice de l ingénierie",
    "technischer leiter", "technische leiterin", "technische leitung",
    "technischer geschäftsführer", "geschäftsführer technik",
    "leiter entwicklung", "leiterin entwicklung", "leiter der entwicklung",
    "entwicklungsleiter", "entwicklungsleiterin", "leitung softwareentwicklung",
    "leiter softwareentwicklung", "leiterin softwareentwicklung",
    "leiter der softwareentwicklung", "leiterin der softwareentwicklung",
    "bereichsleiter softwareentwicklung", "leiter it", "it leiter",
)  # fmt: skip
COMPANY_HEADS = (
    "ceo", "chief executive", "chief executive officer", "pdg", "managing director",
    "managing partner", "executive director", "general manager", "owner",
    "founder", "cofounder", "founding partner",
    "gründer", "gründerin", "mitgründer", "mitgründerin", "cogründer", "cogründerin",
    "mitbegründer", "mitbegründerin", "gründungsgesellschafter", "inhaber", "inhaberin",
    "geschäftsführer", "geschäftsführerin", "geschäftsführung", "geschäftsleitung",
    "mitglied der geschäftsleitung", "geschäftsführender gesellschafter",
    "geschäftsführende gesellschafterin", "vorstand", "vorstandsvorsitzender",
    "vorstandsvorsitzende",
    "fondateur", "fondatrice", "cofondateur", "cofondatrice", "dirigeant", "dirigeante",
    "directeur général", "directrice générale", "gérant", "gérante", "président directeur général",
    "président de sas", "présidente de sas", "président de la sas", "présidente de la sas",
)  # fmt: skip
# Company heads only when nothing else is in the title ("Art Director", "Vice President").
COMPANY_HEADS_ALONE = ("director", "president", "présidente", "md", "dg")
# A company head counts only with these words before it, and these (or another head) after it.
BEFORE_A_HEAD = (
    "co", "founding", "interim", "acting", "fractional", "technical", "serial", "group", "global",
    "kaufmännischer", "kaufmännische", "président", "associé", "dr", "prof",
    "now", "currently", "today", "jetzt", "aktuell", "heute", "maintenant", "actuellement",
)  # fmt: skip
AFTER_A_HEAD = (
    "at", "of", "bei", "von", "chez", "de", "du", "der", "in", "associé", "gmbh",
    "phd", "dr", "mba", "msc",
)  # fmt: skip

HIRING_INFLUENCERS = (
    "head of product", "chief product officer", "cpo", "vp product", "director of product",
    "product lead", "leiter produkt", "leiter produktmanagement", "responsable produit",
    "directeur produit",
    "head of ai", "head of artificial intelligence", "head of ki", "leiter ki", "vp ai",
    "vp of ai", "chief ai officer", "director of ai", "responsable ia", "ai lead",
    "head of data", "head of data science", "vp data", "chief data officer", "data lead",
    "data science lead", "director of data science", "responsable data", "lead data scientist",
    "lead data engineer", "head of machine learning", "head of ml", "ml lead",
    "machine learning lead", "lead machine learning engineer", "lead ai engineer",
    "engineering manager", "engineering lead", "lead engineer", "lead developer", "team lead",
    "team leader", "tech lead", "lead tech", "technical lead", "lead technique",
    "lead développeur", "chef d équipe", "teamleiter", "teamleiterin", "teamleitung",
    "entwicklungsteamleiter",
    "talent acquisition", "head of talent", "talent manager", "recruiter", "recruiterin",
    "recruiting manager", "head of recruiting", "head of engineering recruiting",
    "hiring manager", "hr manager", "head of hr", "hr director", "hr business partner",
    "human resources", "head of people", "vp people", "chief people officer", "people lead",
    "people culture manager", "people operations manager",
    "responsable des ressources humaines", "directeur des ressources humaines",
    "directrice des ressources humaines", "responsable recrutement",
    "responsable du recrutement", "chargé de recrutement",
    "chargée de recrutement", "responsable rh", "drh", "ressources humaines",
    "personalleiter", "personalleiterin", "personalreferent", "personalreferentin",
    "personalmanager", "leiter personal", "leiterin personal", "leiter hr", "hr leiter",
    "hr leiterin",
)  # fmt: skip
HIRING_INFLUENCERS_ALONE = ("hr",)
NOT_AN_INFLUENCER = (
    "sales", "marketing", "support", "customer", "vertrieb", "kundenservice", "protection",
    "generation",
)  # fmt: skip

PROFESSORS = (
    "professor", "professorin", "prof", "jprof", "juniorprofessor", "juniorprofessorin",
    "professur", "juniorprofessur", "privatdozent", "privatdozentin", "pd dr", "lecturer",
    "professeur", "professeure", "maître de conférences", "maîtresse de conférences", "mcf",
    "enseignant chercheur", "chargé de recherche", "chargée de recherche",
    "directeur de recherche", "directrice de recherche", "dr cnrs",
    "group leader", "group lead", "group head", "team leader", "lab head", "lab director",
    "laboratory director", "lab leader", "lab lead", "principal investigator", "pi",
    "chair of", "chair holder", "chairholder",
    "lehrstuhlinhaber", "lehrstuhlinhaberin", "inhaber des lehrstuhls",
    "inhaberin des lehrstuhls", "lehrstuhlleiter", "lehrstuhlleiterin", "lehrstuhlleitung",
    "leiter des lehrstuhls", "leiterin des lehrstuhls",
    "gruppenleiter", "gruppenleiterin", "gruppenleitung", "arbeitsgruppenleiter",
    "arbeitsgruppenleiterin", "nachwuchsgruppenleiter", "nachwuchsgruppenleiterin",
    "forschungsgruppenleiter", "forschungsgruppenleiterin", "leiter der arbeitsgruppe",
    "leiterin der arbeitsgruppe", "leiter der forschungsgruppe", "leiterin der forschungsgruppe",
    "ag leiter", "ag leiterin", "ag leitung", "fachgebietsleiter", "fachgebietsleiterin",
    "leiter des fachgebiets",
    "directeur du laboratoire", "directrice du laboratoire", "directeur de laboratoire",
    "responsable d équipe", "responsable de l équipe", "responsable du groupe",
    "responsable scientifique", "chef d équipe", "cheffe d équipe", "chef de groupe",
    "investigateur principal", "titulaire de la chaire",
)  # fmt: skip
# "Head of the Data Systems Group": up to four words name the group, none of which turns it
# into another job ("Head of IT for the research group").
_NAMING_WORD = r"(?:(?!(?:for|of|administration|communications|operations|it) )\w+ )"
HEAD_OF_GROUP = rf"(?:head|director) of {_NAMING_WORD}{{0,4}}(?:group|lab|laboratory|chair)"
APPLICATION_CONTACTS = (
    "contact for applications", "application contact", "contact for phd applications",
    "phd applications contact", "contact for prospective students", "doctoral admissions",
    "phd admissions", "coordinator", "koordinator", "koordinatorin", "koordination",
    "coordinateur", "coordinatrice", "secretary", "secretariat", "secrétaire", "secrétariat",
    "sekretariat", "sekretär", "sekretärin", "lehrstuhlsekretariat", "lehrstuhlsekretärin",
    "group office", "office of prof", "office manager", "lab manager", "vorzimmer",
    "geschäftszimmer", "team assistant", "group assistant", "administrative assistant",
    "assistant to prof", "assistant to the professor", "assistentin von prof", "assistenz",
    "teamassistenz", "teamassistentin", "kontakt für bewerbungen", "ansprechpartner bewerbungen",
    "ansprechpartner für bewerbungen", "ansprechpartnerin für bewerbungen",
    "ansprechperson für bewerbungen", "contact pour les candidatures",
    "contact pour candidatures", "contact candidatures", "contact for prospective phd students",
    "admissions", "responsable des admissions", "personalstelle", "assistante du laboratoire",
    "assistante d équipe", "assistante de prof",
)  # fmt: skip

# Words of people who work for, study under or advise someone who holds the title. A part
# with one of them also blocks the parts after it ("Assistant to CEO & CTO").
SUPPORT_AND_STUDENT_WORDS = (
    "assistant", "assistante", "assistent", "assistentin", "assistenz", "ea", "pa",
    "secretary", "secretariat", "secrétaire", "secrétariat", "sekretariat", "sekretärin",
    "associate", "student", "studentin", "werkstudent", "werkstudentin",
    "phd candidate", "phd researcher", "phd fellow", "doctoral candidate", "doctoral researcher",
    "doktorand", "doktorandin", "doctorant", "doctorante",
    "intern", "trainee", "praktikant", "praktikantin", "stagiaire", "alternant", "alternante",
)  # fmt: skip
NOT_THE_HEAD = (
    "investor", "venture partner", "deputy", "adjoint", "adjointe", "stellvertretender",
    "stellvertretende", "in residence",
)  # fmt: skip
STAFF_WORDS = (
    "researcher", "research scientist", "research fellow", "research engineer", "scholar",
    "engineer", "ingénieur", "technician", "laborant", "laborantin", "hilfskraft", "hiwi",
    "collaborateur", "collaboratrice", "mitarbeiter", "mitarbeiterin", "wiss mit",
    "akademischer rat", "angestellter", "gastwissenschaftler", "administrator", "attaché",
    "postdoc", "post doc", "postdoctoral", "post doctoral", "postdoctorant",
    "postdoctorante", "post doctorant", "post doctorante", "postdoktorand",
)  # fmt: skip
# Before a head phrase these say whom the person works for or with.
RELATION_WORDS = (
    "to", "for", "of", "with", "by", "des", "der", "du", "de", "la", "au", "auprès", "von",
    "am", "bei", "sous", "reporting", "reports", "report", "supporting", "works", "working",
)  # fmt: skip
# Also before a professor's name or rank: whose group it is, or a lesser place in it.
NOT_BEFORE_A_PROFESSOR = (
    "lehrstuhl", "team", "équipe", "member", "supervisor", "deputy", "vice",
    "stellvertretender", "stellvertretende",
)  # fmt: skip
NOT_AFTER_A_PROFESSOR = (
    "assistant", "assistante", "secretary", "office", "coordinator", "with prof",
    "with professor", "bei prof",
)  # fmt: skip
# Academic ranks that contain a blocking word.
JUNIOR_RANK = (
    r"\b(?:assistant|associate|asst|assoc)(?= (?:teaching |research )?prof)"
    r"|(?<=professeur )assistant\b|(?<=professeure )assistante\b"
)

APPLICATION_LOCAL_PARTS = frozenset(
    {
        "jobs", "job", "careers", "career", "hr", "recruiting", "recruitment", "recruit",
        "talent", "apply", "application", "applications", "bewerbung", "bewerbungen",
        "karriere", "personal", "recrutement", "emploi", "rh", "candidature", "candidatures",
        "hiring", "stellen", "carrieres", "join",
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


# Spellings that would otherwise be cut apart at a separator or missed, applied in order.
REWRITES = (
    (r"[/:*](?:in|innen)\b", ""),  # "Gründer:in"
    (r"\bph\. ?d\b\.?", "phd"),
    (r"\b(?:[^\W\d_]\.-?){2,}[^\W\d_]?", lambda m: re.sub(r"[.-]", "", m[0])),  # "C.T.O."
    (r"\br ?& ?d\b", "rd"),
    (r"@", " at "),
    (r"\bproduct ?(?:&|\band\b) ?(?=engineering)", ""),
    (r"(?:&|\band\b) ?product (?=officer)", ""),
    (r"\bpeople ?& ?culture\b", "people culture"),
    (r"\b(vp|president|director|head) ?, ?(?=engineering)", r"\1 "),
    (
        rf"\b(?:{FORMER_WORDS})\b.*?"
        rf"(?={PART_ENDS}|(?:{JOINERS}) ?(?:{NOW_WORDS})\b|$)",
        " ",
    ),
    (r"\bex(?: ?[-\u2010\u2011\u2013] ?| )\w+(?:-\w+)*", " "),
)


def _parts(title: str) -> list[str]:
    """The current roles in a title, one folded string each."""
    for pattern, replacement in REWRITES:
        title = re.sub(pattern, replacement, title)
    parts = (_fold(part) for part in re.split(f"{PART_ENDS}|{JOINERS}", title))
    return [re.sub(JUNIOR_RANK, "", part).strip() for part in parts if part]


def _any_of(phrases: Sequence[str], *patterns: str) -> re.Pattern[str]:
    # Longest first: "chief executive officer" must not stop at "chief executive".
    folded = sorted((_fold(p) for p in phrases), key=len, reverse=True)
    alternatives = "|".join([*map(re.escape, folded), *patterns])
    return re.compile(rf"\b(?:{alternatives})\b")


def _words(phrases: Sequence[str]) -> frozenset[str]:
    return frozenset(_fold(p) for p in phrases)


_RETIRED = _any_of(RETIRED)
_ENGINEERING = _any_of(ENGINEERING_HEADS)
_HEAD = _any_of(ENGINEERING_HEADS + COMPANY_HEADS)
_ALONE = _words(COMPANY_HEADS_ALONE)
_BEFORE = _words(BEFORE_A_HEAD)
_AFTER = _words(AFTER_A_HEAD)
_INFLUENCER = _any_of(HIRING_INFLUENCERS)
_INFLUENCER_ALONE = _words(HIRING_INFLUENCERS_ALONE)
_NOT_INFLUENCER = _any_of(SUPPORT_AND_STUDENT_WORDS + NOT_AN_INFLUENCER)
_PROFESSOR = _any_of(PROFESSORS, HEAD_OF_GROUP)
_APPLICATION_CONTACT = _any_of(APPLICATION_CONTACTS)
_SUPPORT = _any_of(SUPPORT_AND_STUDENT_WORDS)
_NOT_HEAD = _any_of(SUPPORT_AND_STUDENT_WORDS + NOT_THE_HEAD)
_STAFF = _any_of(SUPPORT_AND_STUDENT_WORDS + STAFF_WORDS)
_RELATION = _any_of(RELATION_WORDS)
_NOT_BEFORE_PROFESSOR = _any_of(
    RELATION_WORDS + NOT_BEFORE_A_PROFESSOR + SUPPORT_AND_STUDENT_WORDS + STAFF_WORDS
)
_NOT_AFTER_PROFESSOR = _any_of(NOT_AFTER_A_PROFESSOR)


def _head_rank(parts: list[str]) -> int:
    """1 or 2 for a part that is a head title and nothing else, otherwise OTHER."""
    best = OTHER
    for part in parts:
        head = _HEAD.search(part)
        if _NOT_HEAD.search(part) or (head and _RELATION.search(part[: head.start()])):
            break  # the parts after it belong to the same relation
        if not head or not _BEFORE.issuperset(part[: head.start()].split()):
            continue
        after = part[head.end() :].strip()
        if after and after.split()[0] not in _AFTER and not _HEAD.match(after):
            continue
        best = min(best, 1 if _ENGINEERING.search(part) else 2)
    return best


def _leads_a_group(parts: list[str]) -> bool:
    for part in parts:
        found = _PROFESSOR.search(part)
        if (
            found
            and not _NOT_BEFORE_PROFESSOR.search(part[: found.start()])
            and not _NOT_AFTER_PROFESSOR.search(part[found.end() :])
        ):
            return True
        if _STAFF.search(part):
            return False  # "Technician, Prof. Sample": the name says whose group it is
    return False


def _influences_hiring(part: str) -> bool:
    if part in _INFLUENCER_ALONE:
        return True
    found = _INFLUENCER.search(part)
    return bool(
        found and not _NOT_INFLUENCER.search(part) and not _RELATION.search(part[: found.start()])
    )


def person_rank(kind: ProspectKind, role_title: str | None) -> int:
    """1 is the best person to write to. A title that fits several groups takes the best."""
    if kind not in ORDERED_KINDS or not role_title:
        return OTHER
    # Whitespace first: a line break must not end a former part, and patterns stay linear.
    title = unicodedata.normalize("NFC", " ".join(role_title.split()).casefold())
    if re.search(GONE_MARKS, title) or _RETIRED.search(_fold(title)):
        return OTHER
    parts = _parts(title)
    if kind == ProspectKind.PROFESSOR:
        if _leads_a_group(parts):
            return 1
        return 2 if any(_APPLICATION_CONTACT.search(part) for part in parts) else OTHER
    # "Alone" is judged on the whole published title, so "ex-Acme Director" is not enough.
    rank = 2 if _fold(title) in _ALONE else _head_rank(parts)
    if rank != OTHER:
        return rank
    return 3 if any(map(_influences_hiring, parts)) else OTHER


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
    # "jobs-de@", "jobs.berlin@" and "hr-team@" are application addresses too.
    local = re.split(r"[._+-]", value.partition("@")[0].casefold())[0]
    return 4 if local in APPLICATION_LOCAL_PARTS else 5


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
