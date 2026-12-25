"""Who to write to first when no job is advertised.

People are ordered by their published role title, channels by their type. The word lists are
fixed and cover English, French and German. A wrong match means a real email to the wrong
person, so the lists and the blocking words lean towards "Other" when in doubt.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from itertools import pairwise

from prospectai.db.enums import ChannelType, ProspectKind
from prospectai.db.models import Contact

OTHER = 99
COMPANY_KINDS = frozenset({ProspectKind.STARTUP, ProspectKind.CLIENT})
ORDERED_KINDS = COMPANY_KINDS | {ProspectKind.PROFESSOR}

# Former roles. Such a word drops the rest of its part; "ex" drops one word. Only a comma,
# ";", "|" or a spaced dash always end that part. Everything else ends it only before a word
# for "now": "Former CEO & CTO" and "Former Officer (CTO)" held both.
FORMER_WORDS = (
    r"former|formerly|previously|previous|past|prior|then|outgoing|incoming|designated|"
    r"ehemals|ehem|ehemalige[rnsm]?|frühere?[rns]?|vormals|"
    r"ancien(?:ne)?(?:ment)?|précédemment|precedent"
)
# Those that say of a role that it is over, and not that it is still to come.
ENDED_WORDS = (
    r"former|formerly|previously|previous|past|prior|"
    r"ehemals|ehem|ehemalige[rnsm]?|frühere?[rns]?|vormals|"
    r"ancien(?:ne)?(?:ment)?|précédemment|precedent"
)
# Everybody who worked in a group, without saying where: "Ex-Google researcher" was elsewhere.
BELONGS_TO_A_GROUP = (
    r"(?:(?:team|group|staff|lab|wissenschaftlicher?|wissenschaftliche|research|doctoral|phd) )*"
    r"(?:member|mitglied|mitarbeiter(?:in)?|membre|employee|staff|colleague|collaborat(?:eur|rice)|"
    r"researcher|scientist|associate|assistant|student|candidate|postdoc|doktorand(?:in)?|"
    r"doctorante?|chercheu(?:r|se))"
    r"(?: (?:of|in|der|des|de|du)(?: (?:the|our|l|la|le))?(?: [\w-]+){0,3}?"
    r" ?(?:group|team|lab|institute|chair|gruppe|arbeitsgruppe|instituts?|lehrstuhls?|équipe))?"
)
NOW_WORDS = r"now|currently|today|jetzt|aktuell|heute|maintenant|actuellement"
HARD_ENDS = r"[,;|]| [-\u2013\u2014] "
SOFT_ENDS = r"[()•·\u2013\u2014&/+-]|\b(?:and|und|et)\b"
PART_SEPARATORS = rf"{HARD_ENDS}|[()•·\u2013\u2014&/+]|\b(?:and|und|et)\b"
# A role that has ended, anywhere in the title, means that none of it is taken.
_YEAR = r"\b(?:19|20)\d\d\b"
GONE_MARKS = (
    r"\b[ai]\. ?[dr]\.|\bem(?:er)?\.|\(em\)|†",
    rf"\( ?(?:{FORMER_WORDS}|ex)\.? ?\)",
    rf"\b(?:until|till|bis|jusqu['\u2019](?:en|à|au))\b[^,;|]{{0,20}}?(?:{_YEAR}|\d\.\d\d?\.\d\d)",
    rf"{_YEAR} ?(?:[-/\u2013\u2014]|to|bis|à|au) ?{_YEAR}",
)
RETIRED = (
    "retired", "in retirement", "im ruhestand", "honoraire", "retraité", "retraitée",
    "seniorprofessor", "deceased", "in memoriam",
)  # fmt: skip
RETIRED_STEMS = ("emerit", "pensionier", "entpflichtet", "ausgeschieden", "verstorben")

ENGINEERING_HEADS = (
    "cto", "ctpo", "cpto", "chief technology officer", "chief technical officer", "vp eng",
    "head of tech", "head of development", "engineering director",
    "technical director", "technischer direktor",
    "directeur technique", "directrice technique", "responsable technique", "directeur rd",
    "directeur de la technologie", "directeur des technologies",
    "directeur de l ingénierie", "directrice de l ingénierie",
    "technischer leiter", "technische leiterin", "technische leitung",
    "technischer geschäftsführer", "geschäftsführer technik", "technischer vorstand",
    "vorstand technik", "leiter technik", "leiterin technik", "leiter rd", "leiterin rd",
    "leiter entwicklung", "leiterin entwicklung", "leiter der entwicklung",
    "entwicklungsleiter", "entwicklungsleiterin", "leitung softwareentwicklung",
    "leiter softwareentwicklung", "leiterin softwareentwicklung",
    "leiter der softwareentwicklung", "leiterin der softwareentwicklung",
    "bereichsleiter softwareentwicklung", "leiter it", "it leiter",
)  # fmt: skip
# And in English any level with one of the fields: "SVP of Engineering", "Director of R&D".
ENGINEERING_LEVELS = r"(?:vp|svp|evp|vice president|head|director)(?: of)?"
ENGINEERING_FIELDS = (
    r"(?:(?:software|hardware|platform|product|backend|frontend|mobile|data|ai|ml) )?engineering|"
    r"technology|rd|software(?: development)?|product development"
)
COMPANY_HEADS = (
    "ceo", "chief executive", "chief executive officer", "pdg", "managing director",
    "managing partner", "executive director", "general manager", "owner",
    "founder", "cofounder", "founding partner",
    "gründer", "gründerin", "mitgründer", "mitgründerin", "cogründer", "cogründerin",
    "mitbegründer", "mitbegründerin", "gründungsgesellschafter", "inhaber", "inhaberin",
    "geschäftsführer", "geschäftsführerin", "geschäftsführung", "geschäftsleitung",
    "mitglied der geschäftsleitung", "mitglied der geschäftsführung",
    "vorsitzender der geschäftsführung", "vorsitzende der geschäftsführung",
    "sprecher der geschäftsführung", "sprecherin der geschäftsführung",
    "vorsitzender der geschäftsleitung", "vorsitzende der geschäftsleitung",
    "sprecher der geschäftsleitung", "sprecherin der geschäftsleitung",
    "geschäftsführender gesellschafter",
    "geschäftsführende gesellschafterin", "geschäftsführender inhaber",
    "geschäftsführende inhaberin", "geschäftsführender direktor",
    "geschäftsführende direktorin", "gründungsgeschäftsführer", "mitinhaber", "mitinhaberin",
    "vorstandsmitglied", "mitglied des vorstands", "cogérant", "cogérante",
    "vorstand", "vorstandsvorsitzender",
    "vorstandsvorsitzende",
    "fondateur", "fondatrice", "cofondateur", "cofondatrice", "dirigeant", "dirigeante",
    "directeur général", "directrice générale", "directeur général délégué",
    "directrice générale déléguée", "gérant", "gérante", "président directeur général",
    "président de sas", "présidente de sas", "président de la sas", "présidente de la sas",
)  # fmt: skip
# Company heads only when nothing else is in the title ("Art Director", "Vice President").
COMPANY_HEADS_ALONE = ("director", "president", "présidente", "md", "dg")
# Also names of departments, so they count only when they open the title.
HEADS_AS_FIRST_PART = ("geschäftsführung", "geschäftsleitung", "vorstand")
# These three may head a department: "Managing Director, Sales".
HEADS_OF_A_DEPARTMENT = ("managing director", "executive director", "general manager")
# A part that is only one of these, or one of FUNCTION_WORDS, names a department.
DEPARTMENTS = ("sales", "vertrieb", "marketing", "hr", "people", "legal")
# A company head counts only with these words before it.
BEFORE_A_HEAD = (
    "co", "founding", "interim", "acting", "fractional", "technical", "serial", "group", "global",
    "senior", "executive", "solo", "sole", "joint", "regional", "président", "associé", "dr",
    "prof", "gesellschafter", "gesellschafterin", "alleiniger", "alleinige",
    "kaufmännischer", "kaufmännische", "wissenschaftlicher", "wissenschaftliche",
    "now", "currently", "today", "jetzt", "aktuell", "heute", "maintenant", "actuellement",
)  # fmt: skip
# And after it: nothing, another head, or one of the following.
AFTER_A_HEAD = (  # first word
    "phd", "ph", "dr", "mba", "msc", "meng", "bsc", "associé", "since", "seit", "depuis",
    "at", "bei", "chez",
)  # fmt: skip
COUNTRIES = (  # the whole rest
    "germany", "deutschland", "france", "austria", "österreich", "switzerland", "schweiz",
    "suisse", "dach", "europe", "europa", "emea", "uk", "usa", "benelux", "nordics",
)  # fmt: skip
LEGAL_FORMS = ("gmbh", "ag", "ug", "se", "sas", "sarl", "sa", "ltd", "inc", "bv")  # last word
# "of Example" is only taken after a head that always means the whole company.
OF_WORDS = ("of", "von", "de", "du", "d")
WHOLE_COMPANY_HEADS = (
    "ceo", "chief executive", "chief executive officer", "pdg", "cto", "ctpo", "cpto",
    "chief technology officer", "chief technical officer",
    "founder", "cofounder", "gründer", "gründerin", "mitgründer", "mitgründerin",
    "cogründer", "cogründerin", "mitbegründer", "mitbegründerin",
    "fondateur", "fondatrice", "cofondateur", "cofondatrice",
    "geschäftsführer", "geschäftsführerin", "gérant", "gérante", "dirigeant", "dirigeante",
)  # fmt: skip
# Not even with a legal form at the end.
NEVER_OF_HEADS = ("executive director", "general manager", "owner")

TEAM_LEADS = (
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
)  # fmt: skip
HIRING_INFLUENCERS = (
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
# More of them by pattern, written as folded text (see _fold). Whom to ask about applications:
_CONTACT = (
    r"(?:(?:point of )?contact(?: person)?|kontakt(?:person)?|ansprech(?:partner(?:in)?|person)|"
    r"personne de contact|interlocut(?:eur|rice))"
)
_APPLICATIONS = (
    r"(?:applications|applicants|candidates|hiring|recruiting|recruitment|careers|"
    r"bewerbungen|bewerber(?:innen)?|karriere|candidatures|candidats|recrutement)"
)
_PEOPLE_TEAM = r"(?:talent|people(?: culture)?|hr|hiring|recruiting|recruitment)"
HIRING_PATTERNS = (
    rf"{_CONTACT}(?: (?:for|fuer|pour))?(?: (?:job|the|die|les))? {_APPLICATIONS}",
    r"applications? contact",
    # "Talent Partner", "People Operations", "Hiring Lead"
    rf"{_PEOPLE_TEAM} (?:(?:business )?partner(?:in)?|operations|ops|lead)",
    r"(?:leiter|leiterin|leitung) (?:recruiting|personal|hr)",
    r"(?:recruiting|personal|hr) ?(?:leiter|leiterin|leitung)",
    r"(?:responsable|chargee?|partenaire)(?: (?:des|du|de))? "
    r"(?:talents?|rh|recrutements?|candidatures)",
)
# "AI lead" the other way round, but not "Lead AI Trainer".
AI_LEADS = r"(?:ki|ia) lead|lead (?:ai|ki|ia|ml|machine learning|data)(?=$| (?:at|bei|chez)\b)"
HIRING_INFLUENCERS_ALONE = ("hr",)
NOT_AN_INFLUENCER = (
    "sales", "marketing", "support", "customer", "vertrieb", "kundenservice", "protection",
    "generation",
)  # fmt: skip
# In the title of somebody who hires these mean another team, or a company that finds staff.
NOT_IN_THE_PEOPLE_TEAM = (
    "engineer", "ingenieur", "ingenieurin", "ingénieur", "ingénieure", "architect", "success",
    "account", "accounts", "product", "produkt", "produit", "agency", "agentur", "agence",
    "venture", "ventures", "capital", "portfolio", "consulting", "staffing",
)  # fmt: skip

# Professor words are often part of somebody's name ("Technician, Prof. Sample"), so only rank
# words may stand before them.
PROFESSOR_WORDS = (
    "professor", "professorin", "prof", "jprof", "juniorprofessor", "juniorprofessorin",
    "professeur", "professeure", "hochschulprofessor", "hochschulprofessorin",
    "universitätsprofessor",
    "universitätsprofessorin", "assistenzprofessor", "assistenzprofessorin", "gastprofessor",
    "gastprofessorin", "stiftungsprofessor", "stiftungsprofessorin",
)  # fmt: skip
RANK_WORDS = (
    "full", "associate", "assistant", "asst", "assoc", "junior", "jun", "visiting", "adjunct",
    "research", "teaching", "tenure", "track", "univ", "universitäts", "w1", "w2", "w3", "dr",
    "apl", "außerplanmäßiger", "außerplanmäßige", "co", "now", "distinguished", "university",
    "tenured", "endowed", "ordentlicher", "ordentliche",
)  # fmt: skip
# Words that may follow a professor word that does not open the title ("Prof. Dr.-Ing.").
RANK_ENDINGS = ("dr", "ing", "habil", "phd", "associé", "associée", "adjoint", "adjointe")
SUBJECT_WORDS = ("of", "for", "für", "de", "des", "d")
# Titles of a rank or of a group that count in any part.
GROUP_TITLES = (
    "privatdozent", "privatdozentin", "pd dr", "maître de conférences",
    "maîtresse de conférences", "mcf", "enseignant chercheur", "chargé de recherche",
    "chargée de recherche", "directeur de recherche", "directrice de recherche", "dr cnrs",
    "group leader", "group lead", "group head", "lab head", "lab director",
    "laboratory director", "lab leader", "lab lead", "laborleiter", "laborleiterin",
    "principal investigator", "pi", "chair holder", "chairholder",
    "lehrstuhlinhaber", "lehrstuhlinhaberin", "inhaber des lehrstuhls",
    "inhaberin des lehrstuhls", "lehrstuhlleiter", "lehrstuhlleiterin", "lehrstuhlleitung",
    "leiter des lehrstuhls", "leiterin des lehrstuhls",
    "gruppenleiter", "gruppenleiterin", "gruppenleitung", "arbeitsgruppenleiter",
    "arbeitsgruppenleiterin", "nachwuchsgruppenleiter", "nachwuchsgruppenleiterin",
    "forschungsgruppenleiter", "forschungsgruppenleiterin", "leiter der arbeitsgruppe",
    "leiterin der arbeitsgruppe", "leitung der arbeitsgruppe", "leiter der forschungsgruppe",
    "leiterin der forschungsgruppe", "leiter der ag", "leiterin der ag", "ag leiter",
    "ag leiterin", "ag leitung", "fachgebietsleiter", "fachgebietsleiterin",
    "leiter des fachgebiets",
    "directeur du laboratoire", "directrice du laboratoire", "directeur de laboratoire",
    "responsable d équipe", "responsable de l équipe", "responsable du groupe",
    "responsable scientifique", "chef de groupe", "investigateur principal",
    "titulaire de la chaire", "inhaber der professur", "inhaberin der professur",
    "leitung des lehrstuhls", "arbeitsgruppenleitung", "forschungsgruppenleitung",
    "leitung der forschungsgruppe", "leitung der ag", "nachwuchsgruppenleitung",
    "leiter der nachwuchsgruppe", "leiterin der nachwuchsgruppe", "leitung der nachwuchsgruppe",
    "laborleitung", "leiter des labors", "leiterin des labors", "leitung des labors",
    "responsable du laboratoire", "responsable de laboratoire", "responsable de groupe",
    "directeur de l unité de recherche", "directrice de l unité de recherche",
    "cheffe de groupe", "investigatrice principale",
)  # fmt: skip
# "Head of the Data Systems Group": up to four words name the group.
HEAD_OF_GROUP = r"(?:head|director) of (?:(?!(?:for|of) )\w+ ){0,4}(?:group|lab|laboratory|chair)"
# "Director of the Institute for Data Science", "Leiterin des Fachgebiets Datenbanken". An
# institute also has directors of its library or office, so only the words in BEFORE_A_UNIT may
# stand before such a title, and what follows must be the name of the institute.
UNIT_HEADS_EN = (
    r"(?:head|director|leader) (?:of|at) (?:(?!(?:for|of|at) )\w+ ){0,4}(?:institute|chair)|"
    r"leader of (?:(?!(?:for|of|at) )\w+ ){0,4}(?:group|lab|laboratory)|"
    r"institute (?:head|director|leader)"
)
UNIT_HEADS = (
    r"instituts?(?:leit(?:er(?:in)?|ung)|direktor(?:in)?|vorst(?:and|eher(?:in)?))|"
    r"fachgebietsleitung|"
    r"(?:leit(?:er(?:in)?|ung)|direktor(?:in)?) "
    r"(?:des (?:(?!(?:am|der|des|fuer|im|und) )\w+ ){0,3})?"
    r"(?:instituts|fachgebiet(?:e?s)?|lehrstuhls?)|"
    r"vorst(?:and|aendin|eher(?:in)?) des (?:(?!(?:am|der|des|fuer|im|und) )\w+ ){0,3}instituts|"
    r"(?:leit(?:er(?:in)?|ung)|direktor(?:in)?|vorst(?:and|aendin|eher(?:in)?)) institut|"
    r"(?:leit(?:er(?:in)?|ung)) (?:der )?professur|"
    r"direktor(?:in)? (?:am|im) (?:(?!(?:am|der|des|fuer|im|und) )\w+ ){0,3}institut|"
    r"(?:directeur|directrice|responsable) (?:du|de la|de l|de|d) (?:institut|chaire)"
)
BEFORE_A_UNIT = (
    "founding", "acting", "interim", "scientific", "academic", "current", "kommissarischer",
    "kommissarische", "komm", "wissenschaftlicher", "wissenschaftliche",
)  # fmt: skip
# After "de l'institut" these make a deputy.
DEPUTIES_AFTER_A_UNIT = frozenset({"adjoint", "adjointe"})
# With one of these the group title is a job in running the place.
FUNCTION_WORDS = (
    "administration", "operations", "services", "it", "communications", "finance",
    "verwaltung", "finanzen", "technik", "betrieb", "management", "support", "technicians",
    "safety", "infrastructure", "human resources", "procurement", "facility", "personal",
    "einkauf", "haustechnik", "öffentlichkeitsarbeit",
)  # fmt: skip
# "Head of Finance Institute of Physics" names a job and then the place, without a comma.
JOBS_AT_A_UNIT = (
    *FUNCTION_WORDS, "studies", "teaching", "education", "admissions", "outreach", "library",
    "office", "secretariat", "marketing", "sales", "hr", "program", "programs", "programme",
    "programmes", "training", "bibliothek", "sekretariat",
)  # fmt: skip
# "The Management Institute" is the name of an institute, but these are jobs with "the" as well.
NEVER_A_UNIT = (
    "studies", "admissions", "library", "office", "secretariat", "administration", "services",
    "program", "programs", "programme", "programmes",
)  # fmt: skip
# "Director, Institute for Data Science": this word alone, and the unit in the next part.
HEADS_BEFORE_A_COMMA = (
    "head", "director", "leiter", "leiterin", "leitung", "direktor", "direktorin", "directeur",
    "directrice",
)  # fmt: skip
UNIT_AFTER_A_COMMA = (
    r"(?:the )?(?P<name>(?:(?!(?:for|of|at) )\w+ ){0,4})"
    r"(?:institute?|fachgebiet|lehrstuhl|chair(?= (?:of|for) (?!the\b)))\b"
)
# After a group title that does not open the title, anything else is taken for the name of
# whoever leads it: "Postdoc (PI: Prof. Sample)".
AFTER_A_GROUP_TITLE = (
    "of", "for", "für", "at", "de", "des", "d", "group", "lab", "team", "unit", "phd",
)  # fmt: skip
# "Prof. Sample's lab" says whose lab it is.
OWNED_WORDS = ("group", "lab", "team")
# Counted only when they open the title: a professorship (staff are listed under it), a chair
# of a subject, not of a body, and a lecturer who is neither a guest nor attached to a named
# professor.
CHAIR_OR_LECTURER = (
    r"(?:(?:senior )?lecturer\b(?!.*\bprof)|chair (?:of|for) (?!the\b)|"
    r"(?:w[123] )?(?:junior|stiftungs)?professur\b)"
)
BODIES = ("works council", "board", "committee")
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
    "assistante d équipe", "assistante de prof", "responsable des candidatures",
)  # fmt: skip
# And by pattern: "Contact person for doctoral applications", but not "for applications of AI".
NAMED_FOR_APPLICATIONS = (
    rf"{_CONTACT}(?: (?:for|fuer|pour))?(?: (?:the|die|les))?(?: (?:phd|doctoral|doctorate|open))?"
    r" (?:applications|(?:promotions|doktoranden|initiativ)?bewerbungen|candidatures)(?! of\b)"
)

# Words of people who work for, study under or advise someone who holds the title. One of
# them anywhere rules out a company head and a professor.
SUPPORT_AND_STUDENT_WORDS = (
    "assistant", "assistante", "assistent", "assistentin", "assistenz", "teamassistenz",
    "ea", "pa", "secretary", "secretariat", "secrétaire", "secrétariat", "sekretariat",
    "sekretär", "sekretärin", "office", "office management", "empfang", "büro", "büroleiter",
    "büroleiterin", "büroleitung", "chief of staff", "advisor", "adviser", "consultant to",
    "referent", "referentin", "conseiller", "conseillère", "berater", "beraterin",
    "associate", "student", "studentin", "werkstudent", "werkstudentin",
    "phd candidate", "phd researcher", "phd fellow", "doctoral candidate", "doctoral researcher",
    "doktorand", "doktorandin", "doctorant", "doctorante",
    "intern", "trainee", "praktikant", "praktikantin", "stagiaire", "alternant", "alternante",
)  # fmt: skip
# Before a head phrase these say whom the person works for or with.
RELATION_WORDS = (
    "to", "for", "of", "with", "by", "des", "der", "du", "de", "la", "au", "auprès", "von",
    "am", "bei", "sous", "reporting", "reports", "report", "supporting", "works", "working",
)  # fmt: skip
# Before a group title, also a lesser place in the group.
DEPUTY_WORDS = (
    "deputy", "vice", "member", "stellvertretender", "stellvertretende", "stellv", "stv",
)  # fmt: skip
# And these mean the business of the place, not its research.
MANAGING_WORDS = (
    "managing", "administrative", "geschäftsführender", "geschäftsführende", "kaufmännischer",
    "kaufmännische",
)  # fmt: skip
# Academic ranks that contain a blocking word.
JUNIOR_RANK = (
    r"\b(?:assistant|associate|asst|assoc)(?= (?:teaching |research )?prof)"
    r"|(?<=professeur )assistant\b|(?<=professeure )assistante\b"
)
# A professor's further office, not somebody's helper: "Professor and Associate Dean". It is
# read as "vice", so that an "Associate Director of the Lab" does not lead the lab.
ASSOCIATE_OFFICE = r"\bassociate (?=dean|chair|director|head|editor)"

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
# Addresses of a whole university on its main domain: these words, or one for applications, and
# at most a language or the university behind them. "dbis-office" and "info-dbis" say more.
GENERAL_LOCAL_PARTS = frozenset(
    {
        "info", "infos", "information", "contact", "contacts", "kontakt", "mail", "email", "post",
        "poststelle", "zentrale", "accueil", "hello", "webmaster",
    }
)  # fmt: skip
# Mailboxes that several people of a group read, also with a name in them: "office.sample".
OFFICE_WORDS = frozenset(
    {
        "office", "offices", "buero", "sekretariat", "sekr", "secretariat", "secretary", "admin",
        "administration", "verwaltung", "geschaeftsstelle", "coordination", "koordination",
        "admissions", "studies", "group", "gruppe", "ag", "team", "lab", "labor", "labo",
        "chair", "lehrstuhl", "institute", "institut", "department", "dept", "service", "support",
    }
)  # fmt: skip
OFFICE_ENDINGS = ("office", "sekretariat", "secretariat")
GENERAL_ADDITIONS = frozenset(
    {"de", "en", "fr", "uni", "university", "universitaet", "universite", "team", "central"}
)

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
    (r"\br ?& ?d\b|\bf ?& ?e\b", "rd"),
    (r"\b(?:research (?:&|and)|forschung (?:&|und)) (?:development|entwicklung)\b", "rd"),
    (r"@", " at "),
    (r"\bproduct ?(?:&|\band\b) ?(?=engineering|technology officer)", ""),
    (r"(?:&|\band\b) ?product (?=officer)", ""),
    (r"\bpeople ?& ?culture\b", "people culture"),
    (r"\b(vp|president|director|head) ?, ?(?=engineering)", r"\1 "),
    (
        rf"\b(?:{FORMER_WORDS})\b.*?"
        rf"(?={HARD_ENDS}|(?:{SOFT_ENDS}) ?(?:{NOW_WORDS})\b|$)",
        " ",
    ),
    (r"\bex(?: ?[-\u2010\u2011\u2013] ?| )\w+(?:-\w+)*", " "),
)


def _parts(title: str) -> list[str]:
    """The current roles in a title, one folded string each."""
    for pattern, replacement in REWRITES:
        title = re.sub(pattern, replacement, title)
    parts = (_fold(part) for part in re.split(PART_SEPARATORS, title))
    return [re.sub(JUNIOR_RANK, "", part).strip() for part in parts if part]


def _any_of(phrases: Sequence[str], *patterns: str) -> re.Pattern[str]:
    # Longest first: "chief executive officer" must not stop at "chief executive".
    folded = sorted((_fold(p) for p in phrases), key=len, reverse=True)
    alternatives = "|".join([*map(re.escape, folded), *patterns])
    return re.compile(rf"\b(?:{alternatives})\b")


def _words(phrases: Sequence[str]) -> frozenset[str]:
    return frozenset(_fold(p) for p in phrases)


_END = "\x00"  # stands for words that say that something is over
_ENDED = re.compile(
    "|".join((*GONE_MARKS, rf"\b(?:{ENDED_WORDS})\b\.?", r"\bex\b ?[-\u2010\u2011\u2013]? ?"))
)
_BELONGS_TO_A_GROUP = re.compile(BELONGS_TO_A_GROUP)
_RETIRED = _any_of(RETIRED, *(rf"{_fold(stem)}\w*" for stem in RETIRED_STEMS))
_LEVEL_AND_FIELD = rf"{ENGINEERING_LEVELS} (?:{ENGINEERING_FIELDS})"
_ENGINEERING = _any_of(ENGINEERING_HEADS, _LEVEL_AND_FIELD)
_HEAD = _any_of(ENGINEERING_HEADS + COMPANY_HEADS, _LEVEL_AND_FIELD)
_OF_A_DEPARTMENT = _words(HEADS_OF_A_DEPARTMENT)
_ALONE = _words(COMPANY_HEADS_ALONE)
_FIRST_PART_ONLY = _words(HEADS_AS_FIRST_PART)
_BEFORE = _words(BEFORE_A_HEAD)
_AFTER = _words(AFTER_A_HEAD)
_COUNTRIES = _words(COUNTRIES)
_LEGAL = _words(LEGAL_FORMS)
_OF = _words(OF_WORDS)
_WHOLE_COMPANY = _words(WHOLE_COMPANY_HEADS)
_NEVER_OF = _words(NEVER_OF_HEADS)
_TEAM_LEAD = _any_of(TEAM_LEADS, AI_LEADS)
_HIRES = _any_of(HIRING_INFLUENCERS, *HIRING_PATTERNS)
_OTHER_TEAM = _any_of(NOT_IN_THE_PEOPLE_TEAM)
_AT_A_PLACE = re.compile(r" (?:at|bei|chez)(?: |$)")
_INFLUENCER_ALONE = _words(HIRING_INFLUENCERS_ALONE)
_NOT_INFLUENCER = _any_of(SUPPORT_AND_STUDENT_WORDS + NOT_AN_INFLUENCER)
_PROFESSOR = _any_of(PROFESSOR_WORDS)
_RANK_WORDS = _words(RANK_WORDS)
_RANK_ENDINGS = _words(RANK_ENDINGS)
_SUBJECT = _words(SUBJECT_WORDS)
_GROUP = _any_of(GROUP_TITLES, HEAD_OF_GROUP)
_PROF = re.compile(r"\bprof(?:\b|ess)", re.IGNORECASE)
_FUNCTION = _any_of(FUNCTION_WORDS)
_DEPARTMENT = _any_of(DEPARTMENTS + FUNCTION_WORDS)
_JOB = _any_of(JOBS_AT_A_UNIT)
_NEVER_A_UNIT = _any_of(NEVER_A_UNIT)
_JOBS_ONLY = re.compile(rf"(?:{_JOB.pattern} ?)+")
_AFTER_GROUP = _words(AFTER_A_GROUP_TITLE)
_UNIT_EN = re.compile(rf"\b(?:{UNIT_HEADS_EN})\b")
_UNIT = re.compile(rf"\b(?:{UNIT_HEADS})\b")
_HEADS_BEFORE_A_COMMA = _words(HEADS_BEFORE_A_COMMA)
_UNIT_AFTER_A_COMMA = re.compile(UNIT_AFTER_A_COMMA)
_BEFORE_UNIT = _RANK_WORDS | _words(PROFESSOR_WORDS) | _words(BEFORE_A_UNIT)
_OWNED = _words(OWNED_WORDS)
_BODY = _any_of(BODIES)
_APPLICATION_CONTACT = _any_of(APPLICATION_CONTACTS, NAMED_FOR_APPLICATIONS)
_SUPPORT = _any_of(SUPPORT_AND_STUDENT_WORDS)
_RELATION = _any_of(RELATION_WORDS)
_NOT_BEFORE_GROUP = _any_of(RELATION_WORDS + DEPUTY_WORDS + MANAGING_WORDS)


def _may_follow(head: str, rest: list[str]) -> bool:
    if rest[0] in _AFTER or " ".join(rest) in _COUNTRIES:
        return True
    if rest[0] in _OF:
        return head in _WHOLE_COMPANY or (head not in _NEVER_OF and rest[-1] in _LEGAL)
    return rest[-1] in _LEGAL


def _rank_from(part: str, head: re.Match[str]) -> int:
    """Rank of a part from its first head on: further heads may follow, little else."""
    rank = 2
    while True:
        if _ENGINEERING.fullmatch(head[0]):
            rank = 1
        start = head.end() + 1  # parts are folded: one space between words
        if start >= len(part):
            return rank
        following = _HEAD.match(part, start)
        if not following:
            return rank if _may_follow(head[0], part[start:].split()) else OTHER
        head = following


def _head_rank(parts: list[str]) -> int:
    """1 or 2 for a part that is a head title and nothing else, otherwise OTHER."""
    best = OTHER
    for index, part in enumerate(parts):
        head = _HEAD.search(part)
        if not head:
            continue
        before = part[: head.start()]
        if _RELATION.search(before):
            break  # the parts after it belong to the same relation
        words = before.split()
        if not _BEFORE.issuperset(words) or (index and head[0] in _FIRST_PART_ONLY):
            continue
        if head[0] == "owner" and "technical" in words:
            continue
        following = parts[index + 1] if index + 1 < len(parts) else ""
        ends_part = head.end() == len(part)
        if ends_part and head[0] in _OF_A_DEPARTMENT and _DEPARTMENT.fullmatch(following):
            continue
        best = min(best, _rank_from(part, head))
    return best


def _names_professor(part: str, *, first: bool) -> bool:
    """Whether this part of a title is a professorship of the person who holds the title."""
    professor = _PROFESSOR.search(part)
    if not professor or not _RANK_WORDS.issuperset(part[: professor.start()].split()):
        return False
    after = part[professor.end() :].split()
    # Followed by a name it may say whose group this is, unless it opens the title.
    owned = after and after[0] not in _SUBJECT and not _OWNED.isdisjoint(after)
    return not owned and (
        first or not after or after[0] in _SUBJECT or _RANK_ENDINGS.issuperset(after)
    )


def _is_job_at_a_unit(title: str) -> bool:
    """Whether "head of finance institute" is the head of finance, not of the institute.

    A group is not meant: "Leader of Data Management Group" names it.
    """
    if not title.endswith((" institute", " chair")):
        return False
    _, *places = re.split(r" (?:of|at) ", title, maxsplit=1)
    name = places[0].rpartition(" ")[0] if places else ""
    return bool((_NEVER_A_UNIT if name.startswith("the ") else _JOB).search(name))


def _leads_unit(part: str, *, first: bool) -> bool:
    """Whether this part of a title is the head of an institute, a chair or a "Fachgebiet"."""
    in_english = _UNIT_EN.search(part)
    unit = in_english or _UNIT.search(part)
    if unit is None or not _BEFORE_UNIT.issuperset(part[: unit.start()].split()):
        return False
    if in_english and _is_job_at_a_unit(unit[0]):
        return False
    after = part[unit.end() :].split()
    if not after or after[0] in _AFTER_GROUP:
        return DEPUTIES_AFTER_A_UNIT.isdisjoint(after)
    # In German the name may follow at once: "Leiterin des Fachgebiets IT-Sicherheit".
    return (
        first
        and not in_english
        and DEPUTIES_AFTER_A_UNIT.isdisjoint(after)
        and not _JOBS_ONLY.fullmatch(" ".join(after))
    )


def _leads_next_unit(part: str, following: str) -> bool:
    """ "Director, Institute for Data Science" is one title in two parts."""
    *before, head = part.split()
    if head not in _HEADS_BEFORE_A_COMMA or not _BEFORE_UNIT.issuperset(before):
        return False
    unit = _UNIT_AFTER_A_COMMA.match(following)
    if unit is None or _JOB.search(unit["name"]) or _BODY.search(following):
        return False
    after = following[unit.end() :].split()
    return not after or after[0] in _AFTER_GROUP


def _leads(part: str, *, first: bool) -> bool:
    """Whether this part of a title names a professor or the leader of a group."""
    group = _GROUP.search(part)
    if group and _is_job_at_a_unit(group[0]):
        group = None
    if group and not _NOT_BEFORE_GROUP.search(part[: group.start()]):
        # "Head of the Data Management Group" names the group; only what follows it is a job.
        named = group[0].startswith(("head of ", "director of "))
        after = part[group.end() :].split()
        is_job = _FUNCTION.search(part[group.end() :] if named else part)
        if not is_job and (first or not after or after[0] in _AFTER_GROUP):
            return True
    if _names_professor(part, first=first) or _leads_unit(part, first=first):
        return True
    return first and bool(re.match(CHAIR_OR_LECTURER, part)) and not _BODY.search(part)


def _is_here(place: str, organization: str | None) -> bool:
    """Whether a place in a title is the organization itself, perhaps in short or with its city."""
    words, own = place.split(), _fold(organization or "").split()
    while len(own) > 1 and own[-1] in _LEGAL:
        own.pop()
    shorter, longer = sorted((words, own), key=len)
    return bool(shorter) and longer[: len(shorter)] == shorter


def _influences_hiring(part: str, organization: str | None) -> bool:
    if part in _INFLUENCER_ALONE:
        return True
    lead, hires = _TEAM_LEAD.search(part), _HIRES.search(part)
    if hires is not None:
        # "Recruiting Partner at Hays" finds staff for others, and nobody else is known by name.
        role, *place = _AT_A_PLACE.split(part, maxsplit=1)
        if _OTHER_TEAM.search(role) or (place and not _is_here(place[0], organization)):
            hires = None
    found = min(filter(None, (lead, hires)), key=re.Match.start, default=None)
    return bool(
        found and not _NOT_INFLUENCER.search(part) and not _RELATION.search(part[: found.start()])
    )


def _normalized(role_title: str) -> str:
    # Whitespace first: a line break must not end a former part, and patterns stay linear.
    return unicodedata.normalize("NFC", " ".join(role_title.split()).casefold())


def person_rank(kind: ProspectKind, role_title: str | None, organization: str | None = None) -> int:
    """1 is the best person to write to. A title that fits several groups takes the best.

    `organization` is the name of the company, for titles that say where somebody works.
    """
    if kind not in ORDERED_KINDS or not role_title:
        return OTHER
    title = _normalized(role_title)
    if any(re.search(mark, title) for mark in GONE_MARKS) or _RETIRED.search(_fold(title)):
        return OTHER
    parts = _parts(title)
    if kind == ProspectKind.PROFESSOR:
        parts = [re.sub(ASSOCIATE_OFFICE, "vice ", part) for part in parts]
    supports = any(map(_SUPPORT.search, parts))
    if kind == ProspectKind.PROFESSOR:
        if not supports and (
            any(_leads(part, first=not i) for i, part in enumerate(parts))
            or any(_leads_next_unit(*pair) for pair in pairwise(parts))
        ):
            return 1
        return 2 if any(map(_APPLICATION_CONTACT.search, parts)) else OTHER
    if not supports:
        # "Alone" is judged on the whole published title, so "ex-Acme Director" is not enough.
        rank = 2 if _fold(title) in _ALONE else _head_rank(parts)
        if rank != OTHER:
            return rank
    return 3 if any(_influences_hiring(part, organization) for part in parts) else OTHER


def leads_group(role_title: str | None) -> bool:
    """Whether somebody at a university is a professor or leads a group, institute or lab."""
    return person_rank(ProspectKind.PROFESSOR, role_title) == 1


def _has_ended(roles: str) -> bool:
    """Whether the end of these roles means that somebody at a university has left."""
    return not roles or leads_group(roles) or bool(_BELONGS_TO_A_GROUP.fullmatch(roles))


def has_left(role_title: str | None) -> bool:
    """Whether a title says that somebody left the university or no longer leads a group there.

    "Professor emeritus" and "Former group leader" do. The end of a function says nothing:
    "Former Dean", "Dean until 2024". Neither does a job somewhere else: "Ex-Acme Director".
    """
    if not role_title or leads_group(role_title):
        return False
    title = _normalized(role_title)
    if _RETIRED.search(_fold(title)):
        return True
    before = ""
    for part in re.split(HARD_ENDS, _ENDED.sub(_END, title)):
        roles = _fold(part.replace(_END, " "))
        # "Professor of Physics, until 2024": the mark is about the part before.
        if _END in part and _has_ended(roles or before):
            return True
        before = roles
    return False


def is_professor(role_title: str | None) -> bool:
    """Whether the title makes this person a professor now.

    "Group Leader, Chair of Prof. Sample" leads a group too, but only names somebody else's title.
    """
    if not role_title or person_rank(ProspectKind.PROFESSOR, role_title) != 1:
        return False
    parts = _parts(_normalized(role_title))
    return any(_names_professor(part, first=not i) for i, part in enumerate(parts))


def is_called_professor(role_title: str | None, name: str) -> bool:
    """Whether a greeting adds "Professor": the published title has the word, the name has not."""
    is_titled = _PROF.search(role_title or "") and is_professor(role_title)
    return bool(is_titled) and not _PROF.search(name)


def is_application_address(value: str) -> bool:
    """Whether an address is for applications. "jobs-de@", "jobs.berlin@" and "hr-team@" are."""
    return re.split(r"[._+-]", value.partition("@")[0].casefold())[0] in APPLICATION_LOCAL_PARTS


def is_office_address(value: str) -> bool:
    """Whether an address says that an office or a whole group reads it.

    "sam+team@" is Sam's: what follows a "+" only sorts the mail.
    """
    words = re.split(r"[._\d-]+", value.partition("@")[0].partition("+")[0].casefold())
    is_general = words[0] in GENERAL_LOCAL_PARTS or words[0] in APPLICATION_LOCAL_PARTS
    return (
        is_general
        or not OFFICE_WORDS.isdisjoint(words)
        or any(word.endswith(OFFICE_ENDINGS) for word in words)
    )


def is_general_address(value: str, university: str) -> bool:
    """Whether an address is for the whole university: "info@" or "jobs@" on its main domain.

    Nobody behind it knows the professor. The university may be stored with a subdomain, so a
    host above its own is the main domain too.
    """
    local, _, host = value.casefold().partition("@")
    if host != university and not university.endswith(f".{host}"):
        return False
    first, *others = re.split(r"[._+-]", local)
    is_general = first in GENERAL_LOCAL_PARTS or first in APPLICATION_LOCAL_PARTS
    return is_general and GENERAL_ADDITIONS.issuperset(others)


def channel_rank(
    kind: ProspectKind,
    channel_type: ChannelType,
    value: str,
    *,
    named: bool,
    role_title: str | None,
    university: str | None = None,
    organization: str | None = None,
) -> int:
    """Order of one way to write. Pages and forms keep their place even with a name on them.

    A person's phone number stands with the person, although no draft is ever written for it.
    `university` is the domain of the university of a professor, if it is known.
    """
    if kind not in ORDERED_KINDS:
        return OTHER
    professor = kind == ProspectKind.PROFESSOR
    if channel_type == ChannelType.APPLICATION_URL:
        return 4 if professor else 6
    if channel_type == ChannelType.CONTACT_FORM:
        return 5 if professor else 7
    if named:
        return person_rank(kind, role_title, organization)
    if channel_type not in EMAIL_TYPES:
        return OTHER
    if professor:
        return OTHER if university and is_general_address(value, university) else 3
    return 4 if is_application_address(value) else 5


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
