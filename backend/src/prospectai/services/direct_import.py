"""Checks for results about startups and professors, where no job is advertised.

A startup is refused when its result lacks proof that it is growing, its website or a published
way to reach it. A professor is refused without a recent work and its page, the official profile
at the university, somebody who leads the group, or a published way to reach them. Of an accepted
item only what may be stored is kept: nothing from social networks and similar sites, no claim
about their application rules without the sentence, and nothing that belongs to an advertised job.

Everything here is pure. services/research_import.py stores what passed.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from urllib.parse import urlsplit

from prospectai.db.enums import ApplicationPolicy, ProspectKind, SignalType
from prospectai.db.models import Opportunity, Organization
from prospectai.schemas.direct import DirectSignal, is_undated, read_signal
from prospectai.schemas.research import (
    EMAIL_CHANNEL_TYPES,
    GROWTH_SIGNS,
    RESEARCH_WORK,
    ResultChannel,
    ResultContact,
    ResultEvidence,
    ResultGroup,
    ResultItem,
    ResultOrganization,
)
from prospectai.services.contact_order import leads_group
from prospectai.services.identity import (
    Mailbox,
    Names,
    compare_names,
    mailbox_of,
    words_beyond_name,
)
from prospectai.services.normalize import (
    LEGAL_SUFFIXES,
    domain_of,
    normalize_email,
    normalize_name,
    normalize_url,
)
from prospectai.services.page_address import (
    PAGE_FILE,
    is_language_directory,
    is_same_page,
    page_address,
)
from prospectai.services.sources.websites import SHARED_HOSTS, is_denied_host, same_site

MAX_SIGN_AGE_DAYS = 183
MAX_WORK_AGE_YEARS = 2
NOT_IN_EVIDENCE = "The page of the growth sign is not in the evidence."
NO_WAY_TO_WRITE = "No published way to contact them."
OTHER_OWNER = "The website is already stored for another organization."
UNCLEAR_WORK = "It is unclear whose work this is."
NOT_AN_OFFICE = (
    "An email address was left out: it looks like the address of a person, not of an office."
)
# Legal forms on top of those that `normalize_name` leaves out. That list is not extended, because
# it decides which stored organizations are the same.
LEGAL_FORMS = LEGAL_SUFFIXES | {
    "ug", "haftungsbeschrankt", "haftungsbeschraenkt", "mbh", "ggmbh", "gug", "gbr", "se", "ev",
    "eg", "ek", "ohg", "kgaa", "partg", "sasu", "eurl", "snc", "sca", "rl", "srls", "llp", "lp",
    "pbc", "pte", "pvt", "oyj", "ou", "sro", "doo", "sp", "z", "oo", "slu", "ltda",
}  # fmt: skip
# Words that do not tell which startup is meant.
FILLER_WORDS = LEGAL_FORMS | {
    "a", "the", "and", "of", "for", "der", "die", "das", "und", "le", "la", "de", "et",
    "ai", "ki", "io", "app", "apps", "data", "digital", "software", "solutions", "systems",
    "tech", "technologies", "technology", "group", "gruppe", "hub", "lab", "labs", "startup",
    "studio", "studios",
}  # fmt: skip
# A "Research Group" could be any of a university's, so such a name does not tell which one.
GENERIC_GROUP_WORDS = frozenset(
    {
        "a", "the", "our", "my", "of", "for", "and", "at", "in", "by", "s", "der", "die", "das",
        "des", "und", "am", "im", "von", "fur", "fuer", "de", "la", "le", "du", "l", "d", "et",
        "group", "groups", "research", "lab", "labs", "laboratory", "chair", "team", "unit",
        "working", "department", "institute", "faculty", "school", "people", "staff",
        "university", "professor", "professorship", "gruppe", "arbeitsgruppe", "ag",
        "forschungsgruppe", "forschung", "lehrstuhl", "fachgebiet", "professur", "labor",
        "institut", "abteilung", "fakultaet", "fakultat", "universitaet", "universitat",
        "mitarbeiter", "groupe", "recherche", "equipe", "laboratoire", "chaire", "unite",
        "departement", "faculte", "universite",
    }
)  # fmt: skip
# Names of a start page, on top of the index files that `page_address` leaves out.
START_PAGES = frozenset({
    "home", "homepage", "start", "startpage", "startseite", "index", "default", "welcome",
    "willkommen", "accueil", "bienvenue",
})  # fmt: skip
MIN_WORD_INSIDE = 5  # letters of a word that may stand in the middle of a host
# "S.A.S.", "e.V." or "A/S": single letters that are one word.
_ABBREVIATION = re.compile(r"(?<!\w)\w(?:[./] ?\w)+(?!\w)")
# Policies that stop the user from writing, so they must be proven.
RESTRICTIONS = frozenset({ApplicationPolicy.PAGE_ONLY, ApplicationPolicy.NO_UNSOLICITED})
PAGE_CHANNELS = frozenset({"application_url", "contact_form"})
# A phone number alone is not enough, and an unverified address was not published.
WAYS_TO_WRITE = PAGE_CHANNELS | {"published_professional_email", "published_organizational_email"}
CHANNEL_NAMES = {
    "published_professional_email": "An email address",
    "published_organizational_email": "An email address",
    "unverified_email": "An email address",
    "business_phone": "A phone number",
    "application_url": "An application page",
    "contact_form": "A contact form",
}


class DirectItemError(ValueError):
    """The item is refused. The text is the reason shown to the user."""


@dataclass(frozen=True)
class CheckedItem:
    """An item that passed, reduced to what may be stored.

    In `item`, `url` is the page that identifies the startup or group, `title` is the sign or
    work as published, and `posted_at` is the day its page says it was published, if it does.
    """

    item: ResultItem
    signal: DirectSignal
    warnings: list[str]


# --- shared by all direct kinds -------------------------------------------------------------


def denied_host(url: str) -> str | None:
    """The site of a page that is not accepted as a source (LinkedIn and the like), or None."""
    host = domain_of(url)
    return host if host and is_denied_host(host) else None


def _read_at(item: ResultItem, url: str) -> datetime | None:
    """When this page was read, or None if it is not in the evidence."""
    page = normalize_url(url)
    found = (e.retrieved_at for e in item.evidence if normalize_url(e.source_url) == page)
    return max(found, default=None)


def _left_out(what: str, host: str) -> str:
    return f"{what} was left out: pages on {host} are not accepted as a source."


def _allowed_channels(channels: list[ResultChannel], warnings: list[str]) -> list[ResultChannel]:
    allowed = []
    for channel in channels:
        pages = [channel.source_url]
        if channel.type in PAGE_CHANNELS:
            pages.append(channel.value)
        denied = next(filter(None, map(denied_host, pages)), None)
        if denied is None:
            allowed.append(channel)
        else:
            warnings.append(_left_out(CHANNEL_NAMES[channel.type], denied))
    return allowed


def _policy(item: ResultItem, warnings: list[str]) -> tuple[ApplicationPolicy | None, str | None]:
    """What they say about applications, and the sentence if its page can be shown too."""
    policy, page = item.application_policy, item.application_policy_url
    if policy is None:
        return None, None
    if item.application_policy_quote and page and denied_host(page) is None:
        return policy, item.application_policy_quote
    if policy in RESTRICTIONS:
        warnings.append(
            "What they say about applications was left out: a quote and its page are needed."
        )
        return None, None
    return policy, None


def _policy_evidence(item: ResultItem, url: str, quote: str) -> ResultEvidence:
    """The quoted sentence as evidence. Its page may be there already, for something else."""
    page = normalize_url(url)
    known = next((e for e in item.evidence if normalize_url(e.source_url) == page), None)
    if known is not None:
        return known.model_copy(update={"excerpt": quote})
    domain = item.organization.domain
    own_page = domain is not None and same_site(domain_of(url) or "", domain)
    return ResultEvidence(
        source_url=url,
        source_type="official_website" if own_page else "web_search",
        retrieved_at=max(e.retrieved_at for e in item.evidence),
        excerpt=quote,
    )


def allowed_item(item: ResultItem) -> tuple[ResultItem, list[str]]:
    """The item without what may not be stored, and a warning for everything the user may miss.

    Fields of an advertised job are dropped without one: the agent is told to leave them out.
    """
    warnings: list[str] = []
    contacts = []
    for person in item.contacts:
        denied = denied_host(person.source_url)
        if denied is not None:
            warnings.append(_left_out(person.full_name, denied))
            continue
        channels = _allowed_channels(person.channels, warnings)
        profile = person.profile_url
        if profile and denied_host(profile):
            profile = None  # no warning: the page that names the person is kept
        contacts.append(person.model_copy(update={"channels": channels, "profile_url": profile}))
    channels = _allowed_channels(item.channels, warnings)
    policy, quote = _policy(item, warnings)
    page = item.application_policy_url if quote else None
    evidence = item.evidence
    if quote and page:
        evidence = [*evidence, _policy_evidence(item, page, quote)]
    kept = {
        "contacts": contacts,
        "channels": channels,
        "evidence": evidence,
        "application_policy": policy,
        "application_policy_quote": quote,
        "application_policy_url": page,
        "requirements_text": None,
        "posted_at": None,
        "deadline_at": None,
    }
    return item.model_copy(update=kept), warnings


def without_private_addresses(
    item: ResultItem, names: Iterable[str]
) -> tuple[ResultItem, list[str]]:
    """The item without addresses of known people among those of the organization, and a warning
    for each.

    Claude may call the address of a person that of an office. A message there would greet the CTO
    or the professor and reach somebody else. One that a contact has too is given twice. An
    address that only looks like a person's is kept: services/eligibility.py offers it last.
    """
    names = list(names)
    known = {normalize_email(c.value) for person in item.contacts for c in person.channels}
    offices = [
        channel
        for channel in item.channels
        if channel.type not in EMAIL_CHANNEL_TYPES
        or normalize_email(channel.value) in known
        or mailbox_of(channel.value, names) != Mailbox.KNOWN_PERSON
    ]
    warnings = [NOT_AN_OFFICE] * (len(item.channels) - len(offices))
    return item.model_copy(update={"channels": offices}), warnings


def refuse_without_a_way_to_write(item: ResultItem, left_out: Iterable[str]) -> None:
    """`left_out` are the warnings about addresses. The reason repeats why nothing is left."""
    channels = [*item.channels, *(c for person in item.contacts for c in person.channels)]
    if not any(channel.type in WAYS_TO_WRITE for channel in channels):
        raise DirectItemError(" ".join([NO_WAY_TO_WRITE, *dict.fromkeys(left_out)]))


def is_newer(signal: DirectSignal, stored: DirectSignal | None) -> bool:
    """Compared by day, or by year when one of them has only that."""
    if stored is None:
        return True
    if signal.date and stored.date:
        return signal.date > stored.date
    return (signal.known_year or 0) > (stored.known_year or 0)


def replaces_stored(checked: CheckedItem, opportunity: Opportunity, today: date) -> bool:
    """Whether the sign or work that was found takes the place of the stored one.

    A sign with a date says more than a page about a growing team without one, which can be read
    again any day. So the latter only follows a sign that is too old by now.
    """
    signal, stored = checked.signal, read_signal(opportunity)
    if stored is None:
        return True
    undated = is_undated(signal, checked.item.posted_at)
    if undated == is_undated(stored, opportunity.posted_at):
        return is_newer(signal, stored)
    return not undated or stored.date is None or is_too_old(stored.date, today)


def _words_of(name: str) -> list[str]:
    """The words of a name without the legal form at its end."""
    joined = _ABBREVIATION.sub(lambda match: re.sub(r"[./ ]", "", match[0]), name)
    words = normalize_name(joined).split()
    while len(words) > 1 and words[-1] in LEGAL_FORMS:
        words.pop()
    return words


def is_same_name(name: str, other: str) -> bool:
    """Whether two names mean the same startup, for two pages on one host.

    One must say everything that the other one says: "Acme" and "Acme Example GmbH" are the same.
    A shared word is not enough, because "Alpha Health" and "Beta Health" have one too, and
    nothing may be ignored for it: "Digital Health" is not "Alpha Health". When in doubt they are
    two: a refused startup is reported, but a wrong match greets the wrong person.
    """
    one, two = _words_of(name), _words_of(other)
    if one and "".join(one) == "".join(two):  # "AcmeExample" and "Acme Example"
        return True
    telling, others = set(one) - FILLER_WORDS, set(two) - FILLER_WORDS
    if not telling or not others:
        return False
    return telling == others or set(one) <= set(two) or set(two) <= set(one)


def _route(url: str) -> str:
    """The page behind "#", if it is one: "startups/alpha" of "/#/startups/alpha".

    "#team" is only a place on the page.
    """
    fragment = urlsplit(url).fragment.removeprefix("!")
    return fragment.strip("/") if fragment.startswith("/") else ""


def page_key(url: str) -> str:
    """What the page of a startup is known by. An incubator can have all of them behind "#"."""
    route = _route(url)
    return f"{normalize_url(url)}#{route}" if route else normalize_url(url)


def is_same_organization(found: ResultOrganization, stored: Organization) -> bool:
    """Whether the stored organization with the same host is the one that was found.

    A host can have a page for every startup, such as that of an incubator. So another page
    there is only theirs when the name is the same too.
    """
    own_page = stored.website_url if domain_of(stored.website_url or "") == stored.domain else None
    website, own_page = found.website or "", own_page or f"https://{stored.domain}/"
    is_same = is_same_page(website, own_page) and _route(website) == _route(own_page)
    return is_same or is_same_name(found.name, stored.name)


def is_own_site(name: str, website: str) -> bool:
    """Whether the whole host of this website belongs to the startup.

    The page of a startup at an incubator shares its host with others, whose people and addresses
    must never be stored for this startup. So the host is only theirs when the website is its
    start page, or when the host has a word of their name. An address that cannot be taken apart
    counts as one page among others, and so does everything behind "#".
    """
    page = page_address(website)
    if page is not None and not page.query:
        behind = urlsplit(website).fragment.removeprefix("!").split("/")
        segments = (*page.segments, *filter(None, behind))
        names = (PAGE_FILE.sub("", segment).lower() for segment in segments)
        path = [name for name in names if name not in START_PAGES]
        if not path or (len(path) == 1 and is_language_directory(path[0])):
            return True
    # Without the ending: ".org" says nothing about "Alpha Org".
    host = (domain_of(website) or "").rpartition(".")[0]
    telling = set(_words_of(name)) - FILLER_WORDS
    return any(len(word) > 2 and _is_in_host(word, host) for word in telling)


def _is_in_host(word: str, host: str) -> bool:
    """A short word only at the start or end of a part: "startup" has nothing to do with "Art"."""
    parts = re.split(r"[.-]", host)
    is_at_an_edge = any(part.startswith(word) or part.endswith(word) for part in parts)
    return is_at_an_edge or (len(word) >= MIN_WORD_INSIDE and word in host)


# --- startups -------------------------------------------------------------------------------


def is_too_old(day: date, today: date) -> bool:
    return (today - day).days > MAX_SIGN_AGE_DAYS


def _growth_sign(item: ResultItem, today: date) -> DirectSignal:
    sign = item.signal
    if sign is None or sign.type not in GROWTH_SIGNS or denied_host(sign.url):
        raise DirectItemError("No growth sign with a source.")
    read_at = _read_at(item, sign.url)
    day = sign.date
    if day is None:
        if sign.type != SignalType.GROWING_TEAM:
            raise DirectItemError("The growth sign has no date.")
        if read_at is None:
            raise DirectItemError(NOT_IN_EVIDENCE)
        # Claude's clock may be ahead, but nobody has read the page after today.
        day = min(read_at.date(), today)
    if is_too_old(day, today):
        raise DirectItemError("The growth sign is older than 6 months.")
    if day > today:
        raise DirectItemError("The growth sign is dated in the future.")
    if read_at is None:
        raise DirectItemError(NOT_IN_EVIDENCE)
    return DirectSignal(type=sign.type, title=sign.title, url=sign.url, date=day)


def check_startup(item: ResultItem, *, today: date) -> CheckedItem:
    """Raises DirectItemError with the first reason that applies. `today` is the UTC date."""
    signal = _growth_sign(item, today)
    website = item.organization.website
    if website is None or denied_host(website) or domain_of(website) in SHARED_HOSTS:
        raise DirectItemError("No website is given.")
    allowed, warnings = allowed_item(item)
    # Compared with people who are left out, too: their addresses are not those of an office.
    allowed, private = without_private_addresses(allowed, [p.full_name for p in item.contacts])
    refuse_without_a_way_to_write(allowed, private)
    published = item.signal.date if item.signal else None
    # `item.url` is not used: it may be a news page that reports on several startups.
    stored = {
        "url": website,
        "title": signal.title,
        "posted_at": datetime.combine(published, time(), UTC) if published else None,
    }
    return CheckedItem(allowed.model_copy(update=stored), signal, [*warnings, *private])


# --- professors -----------------------------------------------------------------------------


def _research_work(item: ResultItem, today: date) -> DirectSignal:
    work = item.signal
    if work is None or work.type not in RESEARCH_WORK or denied_host(work.url):
        raise DirectItemError("No publication or project with a source.")
    # A journal can be a year ahead, but the page says nothing yet that a message could mention.
    year = work.year or (work.date.year if work.date else None)
    if year is None or year > today.year:
        raise DirectItemError("No publication or project with a source.")
    if year < today.year - MAX_WORK_AGE_YEARS:
        raise DirectItemError("The publication or project is older than two years.")
    return DirectSignal(type=work.type, title=work.title, url=work.url, year=year)


def _has_official_profile(item: ResultItem) -> bool:
    """Whether the page that identifies the professor was read on the university's own site."""
    website = item.organization.website
    if website is None or denied_host(website) or domain_of(website) in SHARED_HOSTS:
        return False
    on_site = same_site(domain_of(item.url) or "", item.organization.domain or "")
    return on_site and denied_host(item.url) is None and _read_at(item, item.url) is not None


def professor_of(item: ResultItem) -> ResultContact:
    """Whose work and profile page this is.

    An item can name several people who lead a group or an institute. The page tells them apart.
    Raises DirectItemError when it does not: the work must never be taken for somebody else's.
    """
    leaders = [person for person in item.contacts if leads_group(person.role_title)]
    if not leaders:
        raise DirectItemError("No professor or group leader is named.")
    page = normalize_url(item.url)
    on_the_page = [
        person
        for person in leaders
        if page in (normalize_url(person.source_url), normalize_url(person.profile_url or ""))
    ]
    first, *others = on_the_page or leaders
    if any(compare_names(first.full_name, other.full_name) != Names.EQUAL for other in others):
        raise DirectItemError(UNCLEAR_WORK)
    return first


def _named_group(item: ResultItem) -> ResultGroup | None:
    """The group, unless its name fits others at the university too or is just the professor's.

    Groups are found again by their name. "Research Group" or "Sample Lab" would put professors
    together who have nothing but a general name or a surname in common.
    """
    group = item.group
    if group is None or normalize_name(group.name) == normalize_name(item.organization.name):
        return None
    if GENERIC_GROUP_WORDS.issuperset(words_beyond_name(group.name, professor_of(item).full_name)):
        return None
    return group.model_copy(update={"url": item.url}) if denied_host(group.url) else group


def check_professor(item: ResultItem, *, today: date) -> CheckedItem:
    """Raises DirectItemError with the first reason that applies. `today` is the UTC date."""
    signal = _research_work(item, today)
    if not _has_official_profile(item):
        raise DirectItemError("No official page of the university is in the evidence.")
    if _read_at(item, signal.url) is None:
        raise DirectItemError("The page of the publication or project is not in the evidence.")
    allowed, warnings = allowed_item(item)
    professor_of(allowed)  # refuses an item that does not say who it is about
    allowed, private = without_private_addresses(allowed, [p.full_name for p in item.contacts])
    refuse_without_a_way_to_write(allowed, private)
    group = _named_group(allowed)
    return CheckedItem(allowed.model_copy(update={"group": group}), signal, [*warnings, *private])


DIRECT_CHECKS: dict[ProspectKind, Callable[..., CheckedItem]] = {
    ProspectKind.STARTUP: check_startup,
    ProspectKind.PROFESSOR: check_professor,
}
