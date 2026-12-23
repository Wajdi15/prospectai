"""The wording of messages to startups and professors, where no job is advertised.

* The template and its greeting. They state only what is stored: nobody claims that a job is
  advertised or that the user read something. Titles come from web pages, so they are cleaned and
  quoted, and a link is never copied.
* Warnings about sentences that do claim it, whoever wrote them. The user may know better, so a
  sentence is only marked and must be confirmed (services/drafts.py).
* The check for people who are on the do-not-contact list by the time a text is used.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Iterator
from typing import TYPE_CHECKING

from prospectai.db.enums import ProspectKind, QualificationKind, SignalType, WantedPosition
from prospectai.db.models import Contact, Prospect, UserProfile
from prospectai.schemas.direct import DirectSignal, read_request, read_signal
from prospectai.services.contact_order import is_professor
from prospectai.services.normalize import clean_text, domain_of, normalize_name
from prospectai.services.scoring import Terms

if TYPE_CHECKING:  # both build on this module or on what it serves
    from prospectai.services.drafts import DraftTarget
    from prospectai.services.eligibility import ProspectEligibility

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
# In a text about a company these are mostly ordinary words or parts of others ("go-to-market",
# "R&D", "Series C"), so "You work with Go" could be made up.
_UNCLEAR_SKILLS = frozenset(
    {"go", "r", "c", "d", "swift", "spark", "spring", "express", "rest", "node", "rust", "dash"}
)

_QUOTES = re.compile('["“”„‟«»\u2039\u203a\u2033\uff02]')
# Links and addresses, also "example.org/apply" without "https://".
_LINKS = re.compile(r"\w+://\S+|\bwww\.\S+|\S+@\S+\.\S+|(?<![\w.-])(?:[a-z0-9-]+\.)+[a-z]{2,}/\S*")
# Soft hyphens, zero-width characters and direction marks: not visible, but in the way.
_INVISIBLE = re.compile("[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")
_HOST = re.compile(r"[\w-]+(?:\.[\w-]+)+")
_PROF = re.compile(r"\bprof(?:\b|ess)", re.IGNORECASE)


def _published_title(title: str) -> str:
    """A title from a web page, safe to put between quotation marks. It may end up empty."""
    text = _LINKS.sub(" ", clean_text(_INVISIBLE.sub("", _QUOTES.sub("", title))))
    text = " ".join(text.split()).strip(" ,:;-\u2013\u2014")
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
    year = signal.year or (signal.date.year if signal.date else None)
    return f"I saw the {_WORKS[signal.type]} “{title}”{f' ({year})' if year else ''}{where}."


def _skills_sentence(prospect: Prospect, profile: UserProfile | None) -> str:
    """Skills of the user that the startup or group publishes about its own work."""
    opportunity, organization = prospect.opportunity, prospect.organization
    published = (
        opportunity.title if opportunity else None,
        opportunity.description if opportunity else None,
        organization.description if organization else None,
    )
    skills = [
        skill
        for skill in (profile.skills if profile else None) or []
        if skill.casefold() not in _UNCLEAR_SKILLS
    ]
    shared = Terms(skills).found_in(" ".join(filter(None, published)))[:MAX_SKILLS]
    return f"You work with {join_words(shared)}, which I also use." if shared else ""


def direct_greeting(target: DraftTarget) -> str:
    """The full name as published: no guessed gender, and "Professor" only for a professor."""
    person: Contact | None = target.channel.greets
    if person is not None:
        name, role = person.full_name, person.role_title or ""
        # The name may already carry the title.
        titled = _PROF.search(role) and is_professor(role) and not _PROF.search(name)
        return f"Dear {'Professor ' if titled else ''}{name},"
    organization = target.prospect.organization
    return f"Dear {organization.name} team," if organization else "Hello,"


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
        _skills_sentence(prospect, profile),
        qualifications_sentence(profile),
    )
    paragraph = " ".join(filter(None, (*opening, *about)))
    lines = [direct_greeting(target), "", paragraph, "", ask, "", "Kind regards,"]
    return subject, "\n".join(lines)


# --- warnings -------------------------------------------------------------------------------

MAX_SENTENCE = 200
ADVERTISED = "This sentence says that a job is advertised: “{}”. Keep it only if it is true."
WAS_READ = "This sentence says that you read something: “{}”. Keep it only if it is true."

# Patterns are written without accents, in lower case and with "'": the text is brought into that
# form first. Every repetition has an upper limit, so that long texts stay fast. "¤" stands for
# quoted words: a title is not what the writer says, but it may be in the middle of a phrase.
_W = r"[\w/+#&.'¤-]+"

_EN_AD = (
    r"(?:job|position|vacancy|career|recruitment)[ -]"
    r"(?:postings?|posts?|adverts?|ads?|advertisements?|listings?|offers?|openings?|"
    r"announcements?|descriptions?)"
)
_EN_SHORT_AD = r"(?:postings?|adverts?|ads?(?! hoc)|advertisements?|vacanc(?:y|ies))"
_EN_KIND = (
    r"(?:recent|current|latest|new|open|online|published|public|interesting|existing|job|career|"
    r"position|junior|senior|software|phd|doctoral|postdoc|research|student|internship|graduate|¤+)"
)
# Words that lead away from the thing somebody has: "your platform for job ads".
_EN_AWAY = r"(?!(?:for|of|to|and|with|that|which|helps|about|on|in) )"
_EN_JOB = r"(?:positions?|roles?|jobs?|vacanc(?:y|ies)|internships?|openings?)"
_EN_AUX = r"(?:have|has|had|are|is|were|was|been|being|recently|currently|just|now|also|previously)"
_EN_YOU = (
    r"(?:you(?:'ve|'re|'d)?|"
    r"your (?:company|startup|team|group|lab|chair|department|institute|university))"
)
_ENGLISH_AD = (
    rf"your (?:{_EN_AWAY}{_W} ){{0,4}}{_EN_AD}",
    rf"your (?:{_EN_KIND} ){{0,3}}{_EN_SHORT_AD}",
    rf"your (?:{_EN_KIND} ){{0,2}}(?:open(?! source| data)|vacant) (?:{_W} ){{0,3}}{_EN_JOB}",
    rf"(?:the|this) (?:{_EN_KIND} ){{0,3}}(?:{_EN_AD}|vacancy)",
    # Not "advertised opening": the Email Writer is asked to say that there is none.
    rf"advertised (?:{_W} ){{0,3}}(?:positions?|roles?|jobs?|posts?|vacanc(?:y|ies)|internships?)",
    r"the posted (?:position|role|job)",
    rf"{_EN_JOB},? (?:(?:that|which) )?{_EN_YOU} (?:{_EN_AUX} ){{0,3}}"
    r"(?:advertis(?:e|es|ed|ing)|post(?:s|ed|ing)?|publish(?:es|ed|ing)?|list(?:s|ed|ing)?|"
    r"announc(?:e|es|ed|ing))",
    rf"{_EN_JOB} (?:{_W} ){{1,5}}(?:(?:that|which) )?{_EN_YOU} (?:{_EN_AUX} ){{0,3}}"
    r"advertis(?:e|es|ed|ing)",
    rf"(?:the|this|your|an?) (?:{_W} ){{0,3}}{_EN_JOB} (?:(?:that|which) )?(?:{_EN_AUX} ){{0,3}}"
    r"(?:advertised|posted)",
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
_FRENCH_AD = (
    rf"{_FR_YOUR} (?:{_FR_KIND} ){{0,2}}annonces?{_FR_NEWS}",
    rf"(?:(?:{_FR_YOUR}|cette|ces) (?:{_FR_KIND} ){{0,2}}|l')offres? "
    r"(?:d'(?:emploi|embauche|alternance)|de (?:stage|poste|these|doctorat|travail|recrutement))s?",
    rf"(?:postes?|offres?) (?:{_FR_ADVERB} )?(?:publie|annonce|diffuse)e?s?",
    rf"(?:postes?|offres?|annonces?|stages?|theses?) que (?:vous|{_FR_YOUR} \w+) "
    rf"(?:(?:avez|aviez|a|ont|venez de) )?(?:{_FR_ADVERB} )?"
    r"(?:publi|post|diffus|annonc|propos)(?:e|ee|es|ees|ez|er)",
    rf"(?:{_FR_YOUR}|les?|ces?) postes? (?:vacants?|ouverts?|a pourvoir)",
)

_DE_YOUR = r"(?:(?:ihr|dein|eur)(?:e[rnms]?)?|euer)"
_DE_AWAY = r"(?!(?:fur|fuer|von|zu|zur|zum|mit|und|uber|ueber|nicht|kein\w{0,2}) )"
_DE_AD = (
    r"(?:stellen|job|praktikums|promotions|doktoranden)[\w-]{0,20}?"
    r"(?:anzeige|ausschreibung|angebot|inserat|annonce|beschreibung)(?:e?[ns]|e)?"
)
_DE_SHORT_AD = r"(?:[\w-]{0,20}-)?(?:ausschreibung(?:en)?|anzeigen?|annoncen?|inserat(?:e?[ns]|e)?)"
_DE_JOB = r"(?:[\w-]{0,30}stellen?|position(?:en)?|rollen?|jobs?|praktikum|praktika|promotion)"
_GERMAN_AD = (
    rf"{_DE_YOUR} (?:{_DE_AWAY}{_W} ){{0,4}}(?:{_DE_AD}|{_DE_SHORT_AD})",
    rf"(?:die|der|den|dem|das|diese[rnms]?) (?:{_DE_AWAY}{_W} ){{0,2}}{_DE_AD}",
    rf"ausgeschriebene[rnms]? (?:{_W} ){{0,3}}{_DE_JOB}",
    rf"{_DE_JOB},? (?:die|das|den|welche[rns]?) (?:{_DE_AWAY}{_W} ){{0,7}}"
    r"(?:ausgeschrieben|veroe?ffentlicht|inseriert)",
    rf"(?:sie|ihr|du) (?:{_DE_AWAY}{_W} ){{1,7}}{_DE_JOB} (?:(?!nicht ){_W} ){{0,4}}ausgeschrieben",
    r"wie ausgeschrieben",
)

_EN_ADVERB = (
    r"(?:just|also|already|only|even|once|now|first|since|then|[a-z]{1,20}ly|"
    r"with (?:(?:great|much) )?(?:interest|pleasure|attention))"
)
_EN_WORK = (
    r"(?:papers?|articles?|publications?|preprints?|thesis|theses|dissertation|books?|chapters?|"
    r"blog|posts?|work|research|stud(?:y|ies)|website|pages?|abstract|reports?)"
)
_ENGLISH_READ = (
    rf"i(?:'ve|'d)?(?: (?:have|had|did))?(?: {_EN_ADVERB}){{0,3}} read",
    rf"i(?:'ve|'m| am| was| have)(?: been)?(?: {_EN_ADVERB}){{0,2}} reading",
    rf"(?:enjoyed|loved|liked|appreciated|finished|after|while|when|upon)(?: {_EN_ADVERB})? "
    r"(?:reading|having read)",
    rf"having (?:{_EN_ADVERB} )?read",
    rf"reading (?:through )?(?:your|this) (?:{_W} ){{0,4}}{_EN_WORK}",
    rf"i(?:'ve| have)?(?: {_EN_ADVERB})? (?:had|got|took|found|managed)"
    r"(?: (?:the|a|some))?(?: (?:chance|opportunity|pleasure|time|occasion))? "
    rf"(?:to (?:{_EN_ADVERB} )?read|of reading)",
    r"pleasure (?:to read|reading|of reading)",
)
_FR_HOW = (
    r"(?:\w{1,20}ment|bien|aussi|deja|juste|beaucoup|tout|hier|"
    r"avec (?:(?:grand|beaucoup) )?(?:d')?(?:interet|plaisir|attention))"
)
_FRENCH_READ = (
    rf"j'(?:ai|avais) (?:{_FR_HOW} ){{0,3}}(?:re)?lue?s?",
    rf"j'(?:ai|avais) (?:{_W} ){{0,3}}"
    r"(?:plaisir|l'occasion|l'opportunite|chance|temps|pu|aime|adore|apprecie|fini) "
    r"(?:a |de |d'avoir )?(?:re)?(?:lire|lu)",
    r"je viens (?:juste )?de (?:re)?lire",
    r"je lis (?:votre|vos)",
    r"a la (?:re)?lecture (?:de|du|des|d'\w+)",
    r"apres (?:avoir (?:\w+ ){0,2}(?:re)?lue?s?|(?:la )?lecture)",
    r"en (?:re)?lisant (?:votre|vos|ton|tes|cet|cette|les?|la|l'\w+)",
)
_DE_READ = r"(?:durch|nach)?gelesen"
_GERMAN_READ = (
    # Run on one sentence at a time, so the two words belong together.
    rf"(?:habe?|hatte) (?:.{{0,300}}? )?{_DE_READ}",
    rf"{_DE_READ} (?:habe?|hatte)",
    r"ich (?:\w+ )?las|las ich",
    r"beim (?:\w+ )?(?:durch)?lesen (?:ihr|dein|eur|des|der|von)\w{0,3}",
    r"nach dem (?:\w+ )?(?:durch)?lesen (?:ihr|dein|eur|des|der|von)\w{0,3}",
    r"(?:bei|nach|wahrend|waehrend) der (?:\w+ )?lektue?re",
)


def _any(*phrases: Iterable[str]) -> re.Pattern[str]:
    """Whole words only. A hyphen joins words: "non-advertised" does not say "advertised"."""
    alternatives = "|".join(phrase for group in phrases for phrase in group)
    return re.compile(rf"(?<![\w-])(?:{alternatives})(?![\w-])", re.IGNORECASE)


_CHECKS = (
    (_any(_ENGLISH_AD, _FRENCH_AD, _GERMAN_AD), ADVERTISED),
    (_any(_ENGLISH_READ, _FRENCH_READ, _GERMAN_READ), WAS_READ),
)
_APOSTROPHES = "\u2019\u2018\u02bc`\u00b4\u2032\uff07"
_SAME = str.maketrans(dict.fromkeys(_APOSTROPHES, "'") | dict.fromkeys("\u2010\u2011", "-"))
_QUOTED = re.compile(
    r"“[^“”\n]{1,300}”|„[^„“”\n]{1,300}[“”]|«[^«»\n]{1,300}»|"
    r"(?<![^\s(])\"(?=\S)[^\"\n]{1,300}(?<=\S)\"(?!\w)"
)
_SENTENCE_END = re.compile(r"([.!?…]['\")\]]{0,3}) (?=[^a-z ])|\n")
_ABBREVIATION = re.compile(r"\b(?:prof|dr|mr|mrs|ms|st|nr|vol|proc|univ|vgl|bzw|ca|[a-z])\.$", re.I)


def _space(match: re.Match[str]) -> str:
    # An empty line ends a sentence, unless it is in the middle of one ("your\n\njob posting").
    before = match.string[match.start() - 1] if match.start() else "x"
    return "\n" if match[0].count("\n") > 1 and not before.isalnum() else " "


def _comparable(text: str) -> str:
    """The form the patterns expect. Each character keeps its place."""
    plain = "".join(unicodedata.normalize("NFD", char)[0] for char in text).translate(_SAME)
    return _QUOTED.sub(lambda match: "¤" * len(match[0]), plain)


def _sentences(text: str) -> Iterator[tuple[str, str]]:
    """Each sentence as it is written and in the form the patterns expect."""
    text = unicodedata.normalize("NFC", _INVISIBLE.sub("", text)).strip()
    text = re.sub(r"\s+", _space, text)
    plain = _comparable(text)
    start = 0
    for end in _SENTENCE_END.finditer(plain):
        stop = end.end(1) if end[1] else end.start()
        if end[1] and _ABBREVIATION.search(plain, max(start, stop - 6), stop):
            continue
        yield text[start:stop], plain[start:stop]
        start = end.end()
    yield text[start:], plain[start:]


def _shown(sentence: str, phrase: re.Match[str]) -> str:
    """At most MAX_SENTENCE characters, with the phrase among them."""
    if len(sentence) > MAX_SENTENCE and phrase.end() >= MAX_SENTENCE:
        sentence = f"…{sentence[phrase.start() :]}"
    if len(sentence) <= MAX_SENTENCE:
        return sentence
    return f"{sentence[: MAX_SENTENCE - 1].rstrip()}…"


def text_warnings(subject: str, body: str) -> list[str]:
    """One text per risky sentence and kind of claim, in the order of the message."""
    found = []
    for text in (subject, body):
        for sentence, plain in _sentences(text):
            for pattern, message in _CHECKS:
                if phrase := pattern.search(plain):
                    found.append(message.format(_shown(sentence, phrase)))
    return list(dict.fromkeys(found))


# --- the do-not-contact list ----------------------------------------------------------------

_NAME_TITLES = frozenset(
    {
        "prof", "professor", "professorin", "professeur", "professeure", "dr", "phd", "habil",
        "ing", "med", "rer", "nat", "h", "c", "univ", "pd", "msc", "mba", "mr", "mrs", "ms",
        "mme", "herr", "frau",
    }
)  # fmt: skip


def _name_words(name: str) -> str:
    """The name for comparison, without academic titles as long as two words remain."""
    words = normalize_name(name).split()
    while len(words) > 2 and words[0] in _NAME_TITLES:
        words.pop(0)
    while len(words) > 2 and words[-1] in _NAME_TITLES:
        words.pop()
    return " ".join(words)


def listed_name(eligibility: ProspectEligibility, subject: str, body: str) -> str | None:
    """A person on the do-not-contact list whose full name is in the text, if any.

    A greeting is stored with the draft, so it can outlive the moment the person was listed.
    """
    people = [*(channel.contact for channel in eligibility.channels), *eligibility.people]
    text = f" {normalize_name(_INVISIBLE.sub('', f'{subject} {body}'))} "
    for person in people:
        if person is not None and person.id in eligibility.do_not_contact:
            name = _name_words(person.full_name)
            if name and f" {name} " in text:
                return person.full_name
    return None
