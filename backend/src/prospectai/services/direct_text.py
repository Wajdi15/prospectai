"""The wording of messages to startups and professors, where no job is advertised.

* The template and its greeting. They state only what is stored: nobody claims that a job is
  advertised or that the user read something. Titles come from web pages, so they are cleaned and
  quoted, and a link is never copied.
* Warnings about sentences that do claim it, or that something is attached when no file goes out,
  whoever wrote them. The user may know better, so a sentence is only marked and must be confirmed
  (services/drafts.py).
* The do-not-contact list, for every kind of prospect: the names of the people on it are taken out
  of what Claude gets to see. services/named_in_text.py looks for them in the message itself.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Iterator, Sequence
from typing import TYPE_CHECKING, NamedTuple

from prospectai.db.enums import (
    ProspectKind,
    QualificationKind,
    ResumeLanguage,
    SignalType,
    WantedPosition,
)
from prospectai.db.models import Contact, UserProfile
from prospectai.schemas.direct import DirectSignal, read_request, read_signal
from prospectai.services import attachment_phrases
from prospectai.services.contact_order import is_professor
from prospectai.services.cv_extraction import SKILLS
from prospectai.services.direct import is_own_work
from prospectai.services.identity import is_known_by_an_initial, written_names
from prospectai.services.normalize import clean_text, domain_of, name_words, normalize_name
from prospectai.services.scoring import Terms

if TYPE_CHECKING:  # it builds on this module
    from prospectai.services.drafts import DraftTarget

POSITION_LABELS: dict[WantedPosition, str] = {
    WantedPosition.JUNIOR_JOB: "Junior full-time job",
    WantedPosition.ANY_SOFTWARE: "Any software role that fits",
    WantedPosition.INTERNSHIP: "Internship or graduate job",
    WantedPosition.DOCTORATE: "Doctorate",
    WantedPosition.RESEARCH_JOB: "Research job",
    WantedPosition.RESEARCH_STAY: "Research stay or internship",
}

# --- the user's side of a message -----------------------------------------------------------


def join_words(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} and {items[-1]}"


def background_sentence(profile: UserProfile | None) -> str:
    headline = (profile.headline or "").strip() if profile else ""
    return f"My background: {headline.rstrip('.')}." if headline else ""


def qualifications_sentence(profile: UserProfile | None) -> str:
    texts = [
        str(item.get("text", "")).strip()
        for item in (profile.qualifications if profile else None) or []
        if item.get("kind") != QualificationKind.EXPERIENCE
    ]
    shown = [text for text in texts if text][:2]
    return f"My qualifications include {join_words(shown)}." if shown else ""


# --- the template ---------------------------------------------------------------------------

MAX_TITLE = 160
MAX_SKILLS = 3
# Start of the subject, then the position with and without the user's target role.
_STARTUP = {
    WantedPosition.JUNIOR_JOB: (
        "Spontaneous application",
        "a junior full-time position as {role}",
        "a junior full-time software position",
    ),
    WantedPosition.ANY_SOFTWARE: (
        "Spontaneous application",
        "a software role such as {role}",
        "a software role",
    ),
    WantedPosition.INTERNSHIP: (
        "Internship request",
        "an internship or graduate position as {role}",
        "an internship or graduate position in software",
    ),
}
_PROFESSOR = {
    WantedPosition.DOCTORATE: ("PhD inquiry", "a doctorate"),
    WantedPosition.RESEARCH_JOB: ("Research position inquiry", "a research position"),
    WantedPosition.RESEARCH_STAY: ("Research stay inquiry", "a research stay or internship"),
}
# Without a readable request nothing is said about the kind of position.
_ANY_STARTUP = ("Spontaneous application", "a position as {role}", "a position")
_ANY_PROFESSOR = ("Research inquiry", "a place")
_WORKS = {SignalType.PUBLICATION: "publication", SignalType.PROJECT: "project"}
# In a text about a company these are mostly ordinary words, first names or parts of others
# ("go-to-market", "R&D", "Series C"), so "You work with Go" could be made up.
_UNCLEAR_SKILLS = frozenset(
    {
        "go", "r", "c", "d", "swift", "spark", "spring", "express", "rest", "node", "rust", "dash",
        "julia", "ada", "pascal", "ruby", "crystal",
    }
)  # fmt: skip
_SPELLINGS = {name.casefold(): name for name in SKILLS}

_QUOTES = re.compile('["“”„‟«»\u2039\u203a\u2033\uff02]')
# Links and addresses, also "example.org/apply" without "https://". A bare domain such as
# "Booking.com" is a name, and "Node.js/React" is no link: there is no domain ending "js".
_REST = r"[^\s()\[\]<>]"
_LINKS = re.compile(
    rf"\w+://{_REST}+|\bhttps?:{_REST}*|\bwww\.{_REST}+|[^\s(\[<]+@{_REST}+\.{_REST}+|"
    r"(?<![\w.-])(?:(?:[\w-]+\.)+(?!js\b)(?:xn--[\w-]+|[^\W\d_]{2,})|(?:\d{1,3}\.){3}\d{1,3})"
    rf"(?:[/\\]|:\d{{2,5}}(?!\d)|[?#](?=\w)){_REST}*",
    re.IGNORECASE,
)
_EMPTY_BRACKETS = re.compile(r"\(\s*\)|\[\s*\]|<\s*>")
# Soft hyphens, zero-width characters and direction marks: not visible, but in the way.
INVISIBLE = re.compile("[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")
_HOST = re.compile(r"[\w-]+(?:\.[\w-]+)+")
_PROF = re.compile(r"\bprof(?:\b|ess)", re.IGNORECASE)


def _published_title(title: str) -> str:
    """A title from a web page, safe to put between quotation marks. It may end up empty."""
    text = unicodedata.normalize("NFC", INVISIBLE.sub("", _QUOTES.sub("", title)))
    text = _EMPTY_BRACKETS.sub(" ", _LINKS.sub(" ", clean_text(text)))
    text = " ".join(text.split()).strip(" ,:;/\\-\u2013\u2014")
    if not text.endswith(".."):
        text = text.removesuffix(".")
    return text if len(text) <= MAX_TITLE else f"{text[: MAX_TITLE - 1].rstrip()}…"


def _domain(url: str) -> str | None:
    try:
        host = domain_of(url)
    except ValueError:
        return None
    return host if host and _HOST.fullmatch(host) else None


def _startup_signal(signal: DirectSignal) -> str:
    domain = _domain(signal.url)
    where = f" on {domain}" if domain else ""
    if signal.type == SignalType.GROWING_TEAM:
        return f"I saw{where} that your team is growing."
    title = _published_title(signal.title)
    if not title or signal.type not in (SignalType.FUNDING, SignalType.LAUNCH):
        return ""
    return f"I saw{where} the news “{title}”."


def _professor_signal(signal: DirectSignal) -> str:
    title = _published_title(signal.title)
    if not title or signal.type not in _WORKS:
        return ""
    domain = _domain(signal.url)
    where = f" on {domain}" if domain else ""
    year = signal.known_year
    return f"I saw the {_WORKS[signal.type]} “{title}”{f' ({year})' if year else ''}{where}."


def _starts_sentence(text: str, index: int) -> bool:
    before = text[:index].rstrip(" \t\"'“„«»([*•-")
    return not before or before[-1] in ".!?…\n"


def _is_named(skill: str, title: str, about: Sequence[str]) -> bool:
    """Whether the texts mean this skill, not an ordinary word such as "react" or "access".

    A single word must have the spelling of the skill. If only its first letter is a capital,
    the start of a sentence and a headline prove nothing, because any word is written so there.
    """
    if skill.casefold() in _UNCLEAR_SKILLS:
        return False
    if not skill.isalpha():  # "Machine Learning", "Node.js", "C++"
        return bool(Terms([skill]).found_in(" ".join((title, *about))))
    name = _SPELLINGS.get(skill.casefold(), skill)
    if name not in SKILLS and name.islower():
        name = name.capitalize()
    spelled = re.compile(rf"(?<!\w){re.escape(name)}(?!\w)")
    if not name.istitle():  # "FastAPI", "SQL", "pandas"
        return any(spelled.search(text) for text in (title, *about))
    return any(
        not _starts_sentence(text, found.start())
        for text in about
        for found in spelled.finditer(text)
    )


def is_readers_work(target: DraftTarget) -> bool:
    """Whether the text may say "your publication". Of an address without a name nobody knows."""
    is_professor = target.prospect.kind == ProspectKind.PROFESSOR
    if is_professor and target.channel.is_anybodys:
        return False
    return is_own_work(target.prospect, target.channel.greets)


def _skills_sentence(target: DraftTarget) -> str:
    """Skills of the user that the startup or group publishes about its own work.

    What is stored of a group is about its main contact, so a colleague is told that the group
    works with them.
    """
    prospect, profile = target.prospect, target.profile
    opportunity, organization = prospect.opportunity, prospect.organization
    title = opportunity.title if opportunity else ""
    about = [row.description for row in (opportunity, organization) if row and row.description]
    skills = (profile.skills if profile else None) or []
    shared = [skill for skill in skills if _is_named(skill, title, about)][:MAX_SKILLS]
    who = "You work" if is_readers_work(target) else "Your group works"
    return f"{who} with {join_words(shared)}, which I also use." if shared else ""


# A person, the title of a professor, a team, and nobody known. No form tells a gender.
_GREETINGS = {
    ResumeLanguage.EN: ("Dear {},", "Professor", "Dear {} team,", "Hello,"),
    ResumeLanguage.DE: ("Guten Tag {},", "Prof.", "Guten Tag an das Team von {},", "Guten Tag,"),
    ResumeLanguage.FR: ("Bonjour {},", "Prof.", "Bonjour à l'équipe {},", "Bonjour,"),
}


def greeting_line(
    language: ResumeLanguage, name: str | None, role: str | None, team: str | None
) -> str:
    """The full name as published: no guessed gender, and the title only for a professor."""
    person, title, group, nobody = _GREETINGS[language]
    if name:
        # The name may already carry the title.
        titled = _PROF.search(role or "") and is_professor(role) and not _PROF.search(name)
        return person.format(f"{title} {name}" if titled else name)
    return group.format(team) if team else nobody


def direct_greeting(target: DraftTarget) -> str:
    person: Contact | None = target.channel.greets
    organization = target.prospect.organization
    # An address of an unknown person is not that of the team either.
    has_team = organization is not None and not target.channel.is_anybodys
    return greeting_line(
        ResumeLanguage.EN,
        target.channel.greeted_name,
        person.role_title if person else None,
        organization.name if organization and has_team else None,
    )


def direct_template(target: DraftTarget) -> tuple[str, str]:
    """Subject and body from stored facts only. What is not known is left out."""
    prospect, profile = target.prospect, target.profile
    request = read_request(prospect)
    signal = read_signal(prospect.opportunity) if prospect.opportunity else None
    position = request.position if request else None
    name = prospect.organization.name if prospect.organization else "your organization"
    if prospect.kind == ProspectKind.PROFESSOR:
        label, wanted = _PROFESSOR.get(position, _ANY_PROFESSOR)
        fields = (" ".join(field.split()) for field in (request.fields if request else []))
        subject = f"{label}: {next(filter(None, fields), name)}"
        opening = [
            f"I am writing to ask about {wanted} in your group.",
            _professor_signal(signal) if signal else "",
        ]
        ask = "Would you have, or expect, a place that could fit my background?"
    else:
        label, with_role, without_role = _STARTUP.get(position, _ANY_STARTUP)
        role = next(iter((profile.target_roles if profile else None) or []), None)
        wanted = with_role.format(role=role) if role else without_role
        subject = f"{label}: {role}" if role else f"Spontaneous application to {name}"
        opening = [
            _startup_signal(signal) if signal else "",
            f"I am looking for {wanted}, and I am writing although you may not have an opening "
            "right now.",
        ]
        ask = "I would be glad to tell you more and to hear whether this could be useful to you."
    about = (
        background_sentence(profile),
        _skills_sentence(target),
        qualifications_sentence(profile),
    )
    paragraph = " ".join(filter(None, (*opening, *about)))
    lines = [direct_greeting(target), "", paragraph, "", ask, "", "Kind regards,"]
    return subject, "\n".join(lines)


# --- warnings -------------------------------------------------------------------------------

MAX_SENTENCE = 200
ADVERTISED = "This sentence says that a job is advertised: “{}”. Keep it only if it is true."
WAS_READ = "This sentence says that you read something: “{}”. Keep it only if it is true."
ATTACHED = (
    "This sentence says that something is attached: “{}”. This message goes out without a file. "
    "Keep it only if you add one yourself."
)

# Patterns are written without accents, in lower case and with "'": the text is brought into that
# form first. Every repetition has an upper limit, so that long texts stay fast. "¤" stands for a
# quoted title, which is not what the writer says but may be in the middle of a phrase.
_W = r"[\w/+#&.'¤-]+"

_EN_AD = (
    r"(?:job|position|vacancy|career|recruitment)[ -]"
    r"(?:postings?|posts?|adverts?|ads?|advertisements?|listings?|offers?|openings?|"
    r"announcements?|descriptions?)"
    r"(?! (?:platform|feature|tool|software|network|server|engine))"
)
_EN_SHORT_AD = (
    r"(?:postings?|adverts?|ads?(?! (?:hoc|platform|network|server|engine|tool|software))|"
    r"advertisements?|vacanc(?:y|ies)|calls? for applications)"
)
_EN_KIND = (
    r"(?:recent|current|latest|new|open|online|published|public|interesting|existing|job|career|"
    r"position|junior|senior|software|phd|doctoral|postdoc|research|student|internship|graduate|"
    r"company|[\w-]+'s|¤+)"
)
# Words that lead away from the thing somebody has: "your platform for job ads".
_EN_AWAY = r"(?!(?:for|of|to|and|with|that|which|helps|about|on|in) )"
_EN_JOB = (
    r"(?:positions?|roles?|jobs?(?! (?:queue|schedul|runner|system))|vacanc(?:y|ies)|"
    r"internships?|openings?)"
)
# Between the job and what was done with it: "the role of Backend Engineer you posted". The words
# excluded here start another thought: "a role and saw that you announced a seed round".
_EN_WORD = (
    r"(?!(?:not|never|no|i|we|my|saw|see|seen|noticed|heard|learned|think|believe|know|hope|"
    rf"because|since|while|when|if|where|(?:and|or|but|as) your?) ){_W} "
)
_EN_GAP = rf"(?:{_EN_WORD}){{0,6}}"
# Papers and tools are published or listed too: "a role in the work you published". Only the last
# word before the verb counts, because "Data Engineer" and "Project Coordinator" are jobs.
_EN_OTHER = (
    r"(?:papers?|articles?|publications?|works?|study|studies|blog|talk|news|code|projects?|"
    r"products?|data)"
)
_EN_AUX = r"(?:have|has|had|are|is|were|was|been|being|recently|currently|just|now|also|previously)"
_EN_YOU = (
    r"(?:you(?:'ve|'re|'d)?|"
    r"your (?:company|startup|team|group|lab|chair|department|institute|university))"
)
_EN_LISTED = (
    rf"(?:(?:that|which) )?(?:{_EN_AUX} ){{0,3}}(?:published|listed|announced) (?:on|at|via)"
)
_ENGLISH_AD = (
    rf"your (?:{_EN_AWAY}{_W} ){{0,4}}{_EN_AD}",
    rf"your (?:{_EN_KIND} ){{0,3}}{_EN_SHORT_AD}",
    rf"your (?:{_EN_KIND} ){{0,2}}(?:open(?! source| data)|vacant) (?:{_W} ){{0,3}}{_EN_JOB}",
    rf"your (?:{_EN_KIND} ){{0,3}}(?:openings|opening(?= for | as |[.,;:!?]|$))",
    rf"(?:the|this) (?:{_EN_KIND} ){{0,3}}(?:{_EN_AD}|vacancy|vacant {_EN_JOB})",
    # Not "advertised opening": the Email Writer is asked to say that there is none.
    rf"advertised (?:{_W} ){{0,3}}(?:positions?|roles?|jobs?|posts?|vacanc(?:y|ies)|internships?)",
    r"the posted (?:position|role|job)",
    rf"{_EN_JOB} {_EN_GAP}(?:(?:that|which) )?{_EN_YOU} (?:{_EN_AUX} ){{0,3}}"
    r"(?:advertis(?:e|es|ed|ing)|post(?:s|ed|ing)?)",
    # Not "access roles and the tools you published".
    rf"{_EN_JOB} (?:(?!(?:and|or|the|its|their) |{_EN_OTHER} (?:(?:that|which) )?your? )"
    rf"{_EN_WORD}){{0,6}}(?:(?:that|which) )?{_EN_YOU} "
    rf"(?:{_EN_AUX} ){{0,3}}(?:publish(?:es|ed|ing)?|list(?:s|ed|ing)?|announc(?:e|es|ed|ing))",
    rf"{_EN_JOB}(?: {_EN_GAP}(?!{_EN_OTHER},){_W})?, (?:that|which) {_EN_YOU} (?:{_EN_AUX} ){{0,3}}"
    r"(?:advertised|posted|published|listed|announced)",
    rf"[\w-]+'s (?:{_EN_KIND} ){{0,3}}(?:{_EN_AD}|vacanc(?:y|ies))",
    rf"(?:the|this|your|an?) (?:{_W} ){{0,3}}{_EN_JOB} {_EN_GAP}(?:(?:that|which) )?"
    rf"(?:{_EN_AUX} ){{0,3}}(?:advertised|posted)",
    rf"(?:the|this|your|an?) (?:{_W} ){{0,3}}{_EN_JOB} (?:(?!{_EN_OTHER} {_EN_LISTED}){_EN_WORD})"
    rf"{{0,6}}{_EN_LISTED}",
    rf"{_EN_YOU} (?:{_EN_AUX} ){{0,3}}(?:advertis(?:e|es|ed|ing)|post(?:ed|ing)) "
    rf"(?:an?|the|this|several|new|open) (?:{_W} ){{0,3}}{_EN_JOB}",
    r"as advertised",
)

_FR_YOUR = r"(?:votre|vos|ton|tes)"
_FR_KIND = r"(?:recentes?|derniere?s?|nouvelles?|actuelles?|interessantes?|petites?|premieres?|¤+)"
# "Votre annonce de levée de fonds" is the news, not a job.
_FR_NEWS = (
    r"(?! (?:(?:de|du|d'un|d'une|sur|concernant|la|le|votre|recente|nouvelle|premiere) ){0,4}"
    r"(?:d'une |d')?(?:levee|financement|lancement|tour|partenariat|investissement))"
)
_FR_ADVERB = r"(?:recemment|actuellement|deja|bien|aussi)"
_FR_OFFER = (
    r"offres? (?:d'(?:emploi|embauche|alternance)|"
    r"(?:de|pour (?:le|un|ce)) (?:stage|poste|these|doctorat|travail|recrutement|job))s?"
)
_FR_JOB = rf"(?:postes?|stages?|{_FR_OFFER})"
_FR_WORD = (
    r"(?!(?:n'\w+|ne|pas|jamais|aucun|et|je|vu|j'\w+|qui (?!est|sont|a ete|ont ete)\w+|"
    r"articles?|publications?|etudes?|travaux|projets?|levee|financement|lancement|"
    rf"resultats?|produits?) ){_W} "
)
_FR_GAP = rf"(?:{_FR_WORD}){{0,6}}"
_FR_IS = r"(?:est|sont|soit|soient|sera|seront|serait|ete)"
_FR_PUBLISHED = (
    r"(?:(?:publie|annonce|diffuse|affiche)e?s?|mis(?:es?)? en ligne|propose?e?s? sur votre)"
)
_FR_DONE = r"(?:(?:publi|post|diffus|annonc|propos)(?:e|ee|es|ees|ez|er)|mis(?:es?)? en ligne)"
_FRENCH_AD = (
    rf"{_FR_YOUR} (?:{_FR_KIND} ){{0,2}}annonces?{_FR_NEWS}",
    rf"(?:(?:{_FR_YOUR}|cette|ces) (?:{_FR_KIND} ){{0,2}}|l'){_FR_OFFER}",
    # "Le poste publié" is a fact, also after "si". "Un poste est publié" is a statement.
    rf"(?<!aucun )(?<!sans )(?:{_FR_JOB}|offres?) (?:(?!{_FR_IS} ){_FR_WORD}){{0,6}}"
    rf"{_FR_PUBLISHED}",
    rf"l'annonce{_FR_NEWS} (?:{_W} ){{0,3}}(?:publiee|parue|sur votre (?:site|page))",
    rf"(?:publication|parution) de {_FR_YOUR} offres?",
    r"(?:votre|vos|l') ?appels? a candidatures?",
    rf"(?:{_FR_JOB}|offres?|annonces?|theses?) {_FR_GAP}que (?:vous|{_FR_YOUR} \w+) "
    rf"(?:(?:avez|aviez|a|ont|venez de) )?(?:{_FR_ADVERB} )?{_FR_DONE}",
    rf"(?:{_FR_YOUR}|les?|ces?) postes? (?:vacants?|ouverts?|a pourvoir)",
)
_FRENCH_STATEMENT = (
    rf"(?<!aucun )(?<!sans )(?:{_FR_JOB}|offres?) {_FR_GAP}{_FR_PUBLISHED}",
    rf"vous (?:avez|aviez|venez de) (?:{_FR_ADVERB} )?{_FR_DONE} "
    rf"(?:une?|le|la|les|des|plusieurs|l') ?(?:{_W} )?(?:{_FR_JOB}|annonces?{_FR_NEWS})",
)

_DE_YOUR = r"(?:(?:ihr|dein|eur)(?:e[rnms]?)?|euer)"
_DE_NOT = r"(?!(?:nicht|nie|kein\w{0,2}) )"
_DE_AWAY = r"(?!(?:fur|fuer|von|zu|zur|zum|mit|und|uber|ueber|nicht|kein\w{0,2}) )"
_DE_AD = (
    r"(?:stellen|job|praktikums|promotions|doktoranden)[\w-]{0,20}?"
    r"(?:anzeige|ausschreibung|angebot|inserat|annonce|beschreibung)(?:e?[ns]|e)?"
)
_DE_SHORT_AD = r"(?:[\w-]{0,20}-)?(?:ausschreibung(?:en)?|anzeigen?|annoncen?|inserat(?:e?[ns]|e)?)"
_DE_JOB = (
    r"(?:(?<!anderer )(?<!erster )[\w-]{0,30}stellen?|position(?:en)?|rollen?|jobs?|praktikum|"
    r"praktika|promotion)"
)
_DE_THE = r"(?:die|der|den|dem|das|diese[rnms]?|eine?[rnms]?|mehrere|zwei|ihre?[rnms]?)"
_DE_WHICH = r"(?:die|das|den|welche[rns]?)"
_DE_DONE = r"(?:ausgeschrieben|inseriert|annonciert|gepostet)"
# "Veröffentlicht" is mostly said of papers: "In Ihrer Position haben Sie viel veröffentlicht".
_DE_PUBLISHED = (
    r"(?:(?<!anderer )(?<!erster )[\w-]{0,30}stellen?|jobs?|praktikum|praktika)"
    r"(?:,? (?!(?:nicht|nie|kein\w{0,2}|viele?|haben|und|code|artikel|arbeit(?:en)?|papers?|"
    rf"bucher|buch|beitrage?|studien?|daten|ergebnisse) ){_W}){{0,8}} veroe?ffentlicht"
)
_GERMAN_AD = (
    rf"{_DE_YOUR} (?:{_DE_AWAY}{_W} ){{0,4}}(?:{_DE_AD}|{_DE_SHORT_AD})",
    rf"(?:die|der|den|dem|das|diese[rnms]?) (?:{_DE_AWAY}{_W} ){{0,2}}{_DE_AD}",
    rf"ausgeschriebene[rnms]? (?:{_W} ){{0,3}}{_DE_JOB}",
    # "Die Stelle, die Sie … ausgeschrieben haben".
    rf"{_DE_JOB},? {_DE_WHICH} (?:{_DE_NOT}{_W} ){{0,7}}{_DE_DONE}",
    rf"{_DE_JOB}(?: {_DE_NOT}{_W}){{1,6}}, {_DE_WHICH} (?:sie|ihr|du) (?:{_DE_NOT}{_W} ){{0,6}}"
    rf"{_DE_DONE}",
    rf"{_DE_JOB}(?:, {_DE_WHICH}| {_DE_WHICH} (?:sie|ihr|du)) "
    rf"(?:(?!(?:ich|wir) ){_DE_NOT}{_W} ){{0,7}}veroe?ffentlicht",
    rf"{_DE_YOUR} (?:offene|freie|vakante)[rnms]? (?:{_W} ){{0,2}}{_DE_JOB}",
    rf"wie (?:(?:auf|bei|in) (?:{_W} ){{1,3}})?ausgeschrieben",
)
_GERMAN_STATEMENT = (
    # "Die Stelle ist … ausgeschrieben".
    rf"{_DE_THE} (?:{_DE_NOT}{_W} ){{0,3}}{_DE_JOB}(?: {_DE_NOT}{_W}){{0,6}}"
    rf"(?:, {_DE_WHICH})?(?: {_DE_NOT}{_W}){{0,6}} {_DE_DONE}",
    rf"{_DE_THE} (?:{_DE_NOT}{_W} ){{0,3}}{_DE_PUBLISHED}",
    rf"(?:sie|ihr|du) (?:{_DE_AWAY}{_W} ){{1,7}}{_DE_JOB} (?:{_DE_NOT}{_W} ){{0,6}}{_DE_DONE}",
)
# A statement in the same clause as one of these is a condition: "sobald eine Stelle
# ausgeschrieben wird". That is ordinary in a spontaneous application.
_CONDITION = re.compile(
    r"(?<![\w-])(?:ob|falls|wenn|sobald|sollten?|sofern|ohne dass|"
    r"si|s'ils?|quand|lorsque?|des que?(?=[ ']))(?![\w-])",
    re.IGNORECASE,
)

_EN_ADVERB = (
    r"(?:just|also|already|only|even|once|now|first|since|then|[a-z]{1,20}ly|"
    r"with (?:(?:great|much) )?(?:interest|pleasure|attention))"
)
_EN_WORK = (
    r"(?:papers?|articles?|publications?|preprints?|thesis|theses|dissertation|books?|chapters?|"
    r"blog|posts?|work|research|stud(?:y|ies)|website|pages?|abstract|reports?)"
)
# "After reading this, you may have questions" is about the message itself, "this paper" is not.
_EN_THEIRS = (
    r"(?! this(?: you\b|[^\w ]|$)| (?:this|my|these) (?:[\w-]+ )?"
    r"(?:messages?|e-?mails?|mails?|letters?|texts?|applications?|resume|cv)\b)"
)
_ENGLISH_READ = (
    rf"i(?:'ve|'d)?(?: (?:have|had|did))?(?: {_EN_ADVERB}){{0,3}} (?:re-?)?read",
    rf"i(?:'ve| have)?(?: {_EN_ADVERB}){{0,2}} (?:finished|studied|(?:went|gone|looked) through) "
    rf"your (?:{_W} ){{0,4}}{_EN_WORK}",
    rf"i(?:'ve|'m| am| was| have)(?: been)?(?: {_EN_ADVERB}){{0,2}} reading",
    rf"i(?:'ve| have)?(?: very much)?(?: {_EN_ADVERB}){{0,2}} "
    rf"(?:enjoyed|loved|liked|appreciated|finished)(?: {_EN_ADVERB})? reading",
    rf"(?:after|while|when|upon)(?: {_EN_ADVERB})? (?:reading|having read){_EN_THEIRS}",
    rf"having (?:{_EN_ADVERB} )?read{_EN_THEIRS}",
    rf"reading(?: through)?{_EN_THEIRS} (?:your|this) (?:{_W} ){{0,4}}{_EN_WORK}",
    rf"i(?:'ve| have)?(?: {_EN_ADVERB})? (?:had|got|took|found|managed)"
    r"(?: (?:the|a|some))?(?: (?:chance|opportunity|pleasure|time|occasion))? "
    rf"(?:to (?:{_EN_ADVERB} )?read|of reading)",
    rf"pleasure (?:to read|reading|of reading){_EN_THEIRS}",
)
_FR_HOW = (
    r"(?:\w{1,20}ment|bien|aussi|deja|juste|beaucoup|tout|hier|"
    r"avec (?:(?:grand|beaucoup) )?(?:d')?(?:interet|plaisir|attention))"
)
_FR_THEIRS = r"(?!(?: de)? (?:mon|ma|mes|ce (?:message|mail|courriel)|cet e-?mail)\b)"
_FRENCH_READ = (
    rf"j'(?:ai|avais) (?:{_FR_HOW} ){{0,3}}(?:re)?lue?s?",
    rf"j'(?:ai|avais) (?:{_W} ){{0,3}}"
    r"(?:plaisir|l'occasion|l'opportunite|chance|temps|pu|aime|adore|apprecie|fini) "
    r"(?:a |de |d'avoir )?(?:re)?(?:lire|lu)",
    r"je viens (?:juste )?de (?:re)?lire",
    r"je (?:re)?lis (?:\w+ )?(?:votre|vos)",
    rf"j'(?:ai|avais) (?:{_FR_HOW} ){{0,2}}(?:etudie|parcouru|devore) (?:votre|vos) "
    rf"(?:{_W} ){{0,2}}(?:articles?|publications?|travaux|theses?|livres?|memoires?|blog)",
    r"la (?:re)?lecture (?:\w+ )?(?:de|du) (?:votre|vos)",
    rf"a la (?:re)?lecture{_FR_THEIRS} (?:de|du|des|d'\w+)",
    rf"apres (?:avoir (?:\w+ ){{0,2}}(?:re)?lue?s?|(?:la )?lecture){_FR_THEIRS}",
    rf"ayant (?:{_FR_HOW} ){{0,2}}(?:re)?lue?s?{_FR_THEIRS}",
    r"en (?:re)?lisant (?:votre|vos|ton|tes|cet|cette|les?|la|l'\w+)",
)
_DE_READ = r"(?:durch|nach)?gelesen"
_GERMAN_READ = (
    # Run on one sentence at a time, so the two words belong together.
    rf"(?:habe?|hatte) (?:.{{0,300}}? )?{_DE_READ}",
    rf"{_DE_READ} (?:habe?|hatte)",
    r"ich (?:\w+ )?las|las ich",
    r"ich lese (?:gerade|derzeit|momentan|oft|regelma(?:ss|ß)ig) (?:ihr|dein|eur)\w{0,3}",
    r"(?:beim|nach dem|durch das) (?:\w+ )?(?:durch)?lesen (?:ihr|dein|eur|des|der|von)\w{0,3}",
    r"(?:bei|nach|wahrend|waehrend) der (?:\w+ )?lektue?re"
    r"(?! mein| diese[rs] (?:nachricht|e-?mail|mail|zeilen|textes|schreibens|bewerbung)\b)",
    r"lektue?re (?:ihr|dein|eur)\w{0,3}",
)


def _any(*phrases: Iterable[str]) -> re.Pattern[str]:
    """Whole words only. A hyphen joins words: "non-advertised" does not say "advertised"."""
    alternatives = "|".join(phrase for group in phrases for phrase in group)
    return re.compile(rf"(?<![\w-])(?:{alternatives})(?![\w-])", re.IGNORECASE)


class _Check(NamedTuple):
    message: str
    facts: re.Pattern[str]
    # These count only when no word of `unless` stands in the same clause.
    statements: re.Pattern[str] | None = None
    unless: re.Pattern[str] = _CONDITION


_CHECKS = (
    _Check(
        ADVERTISED,
        _any(_ENGLISH_AD, _FRENCH_AD, _GERMAN_AD),
        _any(_FRENCH_STATEMENT, _GERMAN_STATEMENT),
    ),
    _Check(WAS_READ, _any(_ENGLISH_READ, _FRENCH_READ, _GERMAN_READ)),
)
_FILE_CHECK = _Check(
    ATTACHED,
    _any(attachment_phrases.CLAIMS),
    _any(attachment_phrases.UNLESS_OFFERED),
    _any(attachment_phrases.OFFERS),
)
_APOSTROPHES = "\u2019\u2018\u02bc`\u00b4\u2032\uff07"
_SAME = str.maketrans(dict.fromkeys(_APOSTROPHES, "'") | dict.fromkeys("\u2010\u2011", "-"))
# A quotation opens at the start of a word, so the space between two of them is never taken for
# one. Guillemets point outwards in French and mostly inwards in German.
_QUOTED = re.compile(
    r"(?<![^\s(\['])(?:[“„][^“”„\n]{1,300}[“”]|«[^«»\n]{1,300}»|»[^«»\n]{1,300}«|"
    r"\"(?=\S)[^\"\n]{1,300}(?<=\S)\")(?!\w)"
)
MIN_TITLE_WORDS = 3
# What the template writes in front of a title, which can also be short.
_TITLE_FOLLOWS = ("the news ", "the publication ", "the project ")
_SKIPPED = frozenset('“”„«»"*()[]')

_SENTENCE_END = re.compile(r"([.!?…]['\")\]]{0,3}) (?=[^a-z ])|\n")
_ABBREVIATION = re.compile(
    r"\b(?:prof|dr|mr|mrs|ms|st|al|nr|kap|abschn|abb|tab|bd|hrsg|aufl|vol|proc|conf|trans|symp|"
    r"int|syst|univ|fig|sec|chap|inkl|incl|vgl|bzw|ca|vs|[a-z])\.$",
    re.IGNORECASE,
)
_NUMBER = re.compile(r"\b\d{1,2}\.$")
# "zur 12. Konferenz": the full stop makes it an ordinal number.
_ORDINAL = re.compile(
    r"\b(?:de[rmns]|die|das|zu[rm]|[iv]om|[ai]m|beim|(?:ihr|dein|eur)\w{0,2}) \d{1,2}\.$", re.I
)
_MONTH = re.compile(
    r" (?:jan(?:uary?|uar|ner)?|feb(?:ruary?|ruar)?|marz|maerz|mrz|march|apr(?:il)?|ma[iy]|"
    r"jun[ie]?|jul[iy]?|aug(?:ust)?|sept?(?:ember)?|o[ck]t(?:ober)?|nov(?:ember)?|"
    r"de[cz](?:ember)?)\b",
    re.IGNORECASE,
)


def _space(match: re.Match[str]) -> str:
    # An empty line ends a sentence, unless it is in the middle of one ("your\n\njob posting").
    before = match.string[match.start() - 1] if match.start() else "x"
    return "\n" if match[0].count("\n") > 1 and not before.isalnum() else " "


def _hide_title(match: re.Match[str]) -> str:
    """Quoted titles say nothing about the writer. Shorter quotations do: your “vacancy”."""
    is_title = len(re.findall(r"\w+", match[0])) >= MIN_TITLE_WORDS
    if is_title or match.string.endswith(_TITLE_FOLLOWS, 0, match.start()):
        return "¤" * len(match[0])
    return match[0]


def _comparable(text: str) -> str:
    """The form the patterns expect. Each character keeps its place."""
    plain = "".join(unicodedata.normalize("NFD", char)[0] for char in text).translate(_SAME)
    return _QUOTED.sub(_hide_title, plain)


def _ends_here(plain: str, start: int, stop: int) -> bool:
    """Whether the full stop before `stop` ends the sentence that began at `start`."""
    start = max(start, stop - 24)
    if _NUMBER.search(plain, start, stop) and _MONTH.match(plain, stop):
        return False
    return not (_ABBREVIATION.search(plain, start, stop) or _ORDINAL.search(plain, start, stop))


def sentences(text: str) -> Iterator[tuple[str, str]]:
    """Each sentence as it is written and in the form the patterns expect."""
    text = unicodedata.normalize("NFC", INVISIBLE.sub("", text)).strip()
    text = re.sub(r"\s+", _space, text)
    plain = _comparable(text)
    start = 0
    for end in _SENTENCE_END.finditer(plain):
        stop = end.end(1) if end[1] else end.start()
        if end[1] and not _ends_here(plain, start, stop):
            continue
        yield text[start:stop], plain[start:stop]
        start = end.end()
    yield text[start:], plain[start:]


def _is_condition(unless: re.Pattern[str], plain: str, phrase: re.Match[str]) -> bool:
    """Whether a word such as "falls" stands in the clause of the phrase, up to its end."""
    clause = max(plain.rfind(mark, 0, phrase.start()) for mark in ",;:") + 1
    return bool(unless.search(plain, clause, phrase.end()))


def _find(check: _Check, plain: str) -> tuple[int, int] | None:
    """Where the phrase is, also when a quotation mark or bracket is in the middle.

    A statement counts only without a condition: "sobald eine Stelle ausgeschrieben wird".
    """
    kept: list[int] = []
    for index, char in enumerate(plain):
        doubled = char == " " and (not kept or plain[kept[-1]] == " ")
        if char not in _SKIPPED and not doubled:
            kept.append(index)
    plain = "".join(plain[index] for index in kept)
    phrase = check.facts.search(plain)
    if phrase is None and check.statements is not None:
        found = check.statements.finditer(plain)
        phrase = next((m for m in found if not _is_condition(check.unless, plain, m)), None)
    return (kept[phrase.start()], kept[phrase.end() - 1] + 1) if phrase else None


def shown_part(sentence: str, start: int, end: int) -> str:
    """At most MAX_SENTENCE characters, with the phrase from `start` to `end` among them."""
    if len(sentence) > MAX_SENTENCE and end >= MAX_SENTENCE:
        sentence = f"…{sentence[start:]}"
    if len(sentence) <= MAX_SENTENCE:
        return sentence
    return f"{sentence[: MAX_SENTENCE - 1].rstrip()}…"


def text_warnings(subject: str, body: str, *, has_file: bool = True) -> list[str]:
    """One text per risky sentence and kind of claim, in the order of the message.

    `has_file`: whether a résumé goes out with the message, so that it may say so.
    """
    checks = _CHECKS if has_file else (*_CHECKS, _FILE_CHECK)
    found = []
    for text in (subject, body):
        for sentence, plain in sentences(text):
            for check in checks:
                if place := _find(check, plain):
                    found.append(check.message.format(shown_part(sentence, *place)))
    return list(dict.fromkeys(found))


# --- the do-not-contact list ----------------------------------------------------------------


NAME_REMOVED = "(name removed)"
# Shorter names without a space are part of other words: "Bo Li" of "symbolic".
MIN_JOINED = 8


def _folded(text: str) -> tuple[str, list[int]]:
    """The text as `normalize_name` writes it, and where each of its characters stands."""
    folded: list[str] = []
    places: list[int] = []
    for index, char in enumerate(text):
        if unicodedata.combining(char):
            continue
        for part in normalize_name(char) or " ":
            if part != " " or (folded and folded[-1] != " "):
                folded.append(part)
                places.append(index)
    return "".join(folded), places


# "@samlee", "https://example.org/samlee" and "samlee.example.org"
_IN_A_LINK = re.compile(r"://|\bwww\.|[\w-]\.[^\W\d_]{2,}\b", re.IGNORECASE)
_LOOK_AROUND = 200
_WORD = re.compile(r"[^\W\d_]+")


def _is_handle_or_link(text: str, start: int, stop: int) -> bool:
    before = re.split(r"\s", text[max(0, start - _LOOK_AROUND) : start])[-1]
    after = re.split(r"\s", text[stop : stop + _LOOK_AROUND], maxsplit=1)[0]
    return "@" in before or bool(_IN_A_LINK.search(before + text[start:stop] + after))


def _in_full(name: str) -> list[str]:
    """How a text can show the full name, in the form of `normalize_name`. The stored one first."""
    found = {name_words(name): None}
    for one in written_names(name):
        for last in sorted(one.last):
            for first in one.first:
                for word in sorted(first):
                    found |= {f"{word} {last}": None, f"{last} {word}": None}
    found.pop("", None)
    return list(found)


def _single_words(name: str) -> set[str]:
    """The last name and the first one, each in every spelling."""
    known = [one for one in written_names(name) if one.is_certain]
    words = {word for one in known for word in (*one.last, *(one.first[0] if one.first else ()))}
    return words or {word for word in name_words(name).split() if len(word) > 1}


class ListedNames:
    """Finds the people on the do-not-contact list in texts from web pages, and takes them out.

    `listed` are the full names of everybody on the list. `own` are those at the organization that
    is written to: of them a first or last name alone counts too, as in "Meet Sam, our CTO" or
    "Prof. Sample". It stays inside the names in `kept`, those of the organization and of others.

    A full name counts in both orders and in both spellings of an umlaut, without titles: "Sample,
    Sam" and "Joerg Mueller". Another first name does not, so "Samuel Sample" becomes "Samuel (name
    removed)", and a nickname stays.

    Of people elsewhere only the full name counts, and it stays inside a kept name as well: "Kim
    Example University". Written as one word it can be an ordinary word or somebody else's name,
    so there it counts only behind an "@" and in a link.
    """

    def __init__(self, listed: Iterable[str], own: Iterable[str], kept: Iterable[str]) -> None:
        near = {words: name for name in own for words in _in_full(name)}
        everybody = {words: name for name in listed for words in _in_full(name)}
        # One word alone is not a full name.
        people = {words: name for words, name in everybody.items() if " " in words} | near
        names = sorted(people, key=len, reverse=True)
        self._people = {words: people[words] for words in names}
        self._single = {word: name for name in own for word in _single_words(name)}
        self._by_initial = {name for name in people.values() if is_known_by_an_initial(name)}
        joined = {words.replace(" ", ""): words for words in names if " " in words}
        self._joined = {word: people[words] for word, words in joined.items()}
        self._own_joined = {word for word, words in joined.items() if words in near}

        # The whole name of a listed person is never kept, also when others have the same.
        stay = {normalize_name(name) for name in kept} - {""}
        stay = {o for o in stay if name_words(o) not in people}
        stay = {o for o in stay if not any(f" {name} " in f" {o} " for name in near)}
        around = {o for o in stay if any(f" {name} " in f" {o} " for name in names)}
        self._kept_words = {word for name in stay for word in name.split()}
        self._kept_joined = {name.replace(" ", "") for name in stay if " " in name}

        def longest_first(words: Iterable[str]) -> list[str]:
            return [f"{word}s?" for word in sorted(words, key=lambda word: (-len(word), word))]

        def anywhere(words: Iterable[str]) -> list[str]:
            """Long names count inside a word too, as in "teamsamsample"."""
            long = sorted(word for word in words if len(word) >= MIN_JOINED)
            return [rf"\S*(?:{'|'.join(long)})\S*"] if long else []

        short = {word for word in joined if len(word) < MIN_JOINED}
        groups = (
            f"(?P<{group}>{'|'.join(words)})"
            for group, words in (
                ("around", longest_first(around)),
                (
                    "whole",
                    [
                        *longest_first(names),
                        *longest_first(short & self._own_joined),
                        *anywhere(self._own_joined),
                    ],
                ),
                ("kept", longest_first(stay)),
                ("single", longest_first(self._single)),
                (
                    "joined",
                    [
                        *(rf"{word}\d*" for word in longest_first(short)),
                        *anywhere(set(joined) - self._own_joined),
                    ],
                ),
            )
            if words
        )
        # Names in this form have only letters and digits, so nothing needs to be escaped.
        self._pattern = re.compile(rf"(?<!\S)(?:{'|'.join(groups)})(?!\S)") if names else None

    def _in_one_word(self, found: str) -> str | None:
        """Whose name this handle or part of a link is."""
        handle = found.rstrip("0123456789")
        for word, name in self._joined.items():
            is_here = word in found if len(word) >= MIN_JOINED else handle in (word, f"{word}s")
            if is_here and (word in self._own_joined or not self._is_kept(handle, word)):
                return name
        return None

    def _is_kept(self, handle: str, word: str) -> bool:
        """As in "@christian" and "@christianmeyer": Christian Meyer, not Chris Tian."""
        return handle in self._kept_words or any(
            word in kept and kept in handle for kept in self._kept_joined
        )

    def _start_of_name(self, text: str, start: int, stop: int) -> int:
        """Where a name with an initial starts, or its end when it is none.

        "a young team" does not mean A. Young, and "a Young" has only the last name.
        """
        words = list(_WORD.finditer(text, start, stop))
        if len(words) < 2 or _is_handle_or_link(text, start, stop):
            return start
        *given, last = words
        if not last[0][0].isupper():
            return stop
        if all(word[0].isupper() for word in given if len(word[0]) == 1):
            return start
        return last.start() if normalize_name(last[0]) in self._single else stop

    def _find(
        self, text: str, in_path: bool = False, in_link: bool = False
    ) -> Iterator[tuple[int, int, str]]:
        """Start and end of each place in the text, and who is named there."""
        if self._pattern is None:
            return
        folded, places = _folded(text)
        for match in self._pattern.finditer(folded):
            start, stop, found = places[match.start()], places[match.end() - 1] + 1, match[0]
            name = None
            if match.lastgroup == "whole":
                name = next((n for words, n in self._people.items() if words in found), None)
                name = name or next(
                    n for w, n in self._joined.items() if w in self._own_joined and w in found
                )
                if name in self._by_initial and not (in_path or in_link):
                    start = self._start_of_name(text, start, stop)
                    name = None if start == stop else name
            elif match.lastgroup in ("single", "joined"):
                if match.lastgroup == "single" and (in_path or text[start].isupper()):
                    name = self._single.get(found) or self._single[found[:-1]]
                elif in_path or in_link or _is_handle_or_link(text, start, stop):
                    name = self._in_one_word(found)
            if name is not None:
                yield start, stop, name

    def named_in(self, text: str, *, in_path: bool = False, in_link: bool = False) -> str | None:
        """Who would be taken out of this text first, if anybody."""
        found = self._find(INVISIBLE.sub("", text), in_path, in_link)
        return next((name for _, _, name in found), None)

    def removed_from(self, text: str) -> str:
        if self._pattern is None:
            return text
        text = INVISIBLE.sub("", text)
        parts, end = [], 0
        for start, stop, _ in self._find(text):
            parts += [text[end:start], NAME_REMOVED]
            end = stop
        return "".join((*parts, text[end:]))
