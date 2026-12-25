"""Contact details never become facts and never reach Claude.

Importers drop lines with an email address, a phone number (international or national), a
LinkedIn address or a `mailto:` link. The writer and reviewer tasks refuse facts that still
contain an email address or phone number, for example after a manual edit. Text quoted from web
pages is not refused: what it contains is taken out before a task is written.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

from prospectai.logging_setup import EMAIL_PATTERN, PHONE_PATTERN

_DIGIT_RUN = re.compile(r"(?<!\d)\d+(?:[ .\-/]\d+)*")
_AREA_CODE_PHONE = re.compile(r"\(\d{2,5}\)[ .-]?\d[\d .-]{4,}\d")

# --- what is taken out of quoted text -------------------------------------------------------

ADDRESS_REMOVED = "(address removed)"
NUMBER_REMOVED = "(number removed)"
# A local part has at most 64 characters. The bound also keeps long runs of letters fast.
WRITTEN_EMAIL = re.compile(r"[\w.+-]{1,64}@[\w-]+(?:\.[\w-]+)+")
# "sam.sample (at) example (dot) com" and "sam.sample @ example.com" are published addresses too.
# These say "at" whatever stands before them, also with the host on the next line.
_AT = (
    r"(?:\s{0,3}(?:@|%40|[\[({<] {0,3}(?:at|ät|arobase|@) {0,3}[\])}>])\s{0,3}"
    r"|\s{1,3}arobase\s{1,3}|\(a\))"
)
# These are also ordinary words, list marks and parts of a link: "meet us at example.com".
_UNCLEAR_AT = r"(?:\s{1,3}at\s{1,3}|\s{0,3}\(a\)\s{0,3}|[-_]at[-_])"
_DOT = r"(?:\.| {0,3}[\[({<] {0,3}(?:dot|punkt|point|\.) {0,3}[\])}>] {0,3})"
# Without brackets "dot" and "point" are ordinary words: "Socket.io at some point in 2023". They
# count only in a host that ends like one. Endings that are English words ("at", "in", "it") and
# hosts such as "this point" do not.
_SPOKEN_DOT = r" {1,3}(?:dot|punkt|point) {1,3}"
_ANY_DOT = rf"(?:{_DOT}|{_SPOKEN_DOT})"
_ENDING = (
    r"(?:com|org|net|edu|gov|info|biz|io|ai|dev|app|tech|cloud|co|eu|uk|ie|de|ch|fr|lu|nl|dk|se|fi"
    r"|pl|cz|es|pt|gr|ro|hu|ca|au|nz|jp|cn|kr|br|il|sg)\b"
)
_SPOKEN_LABELS = (
    r"(?!(?:a|an|any|each|every|its|no|one|our|some|that|the|this|what|which)\b)"
    rf"[\w-]{{1,63}}(?:{_DOT}[\w-]{{1,63}}){{0,4}}{_SPOKEN_DOT}"
    rf"(?:[\w-]{{1,63}}{_ANY_DOT}){{0,4}}"
)
_SPOKEN_HOST = _SPOKEN_LABELS + _ENDING
# Behind "(at)" or "@" nobody means another word, so there every short ending counts.
_CLEAR_SPOKEN_HOST = rf"{_SPOKEN_LABELS}[^\W\d_]{{2,6}}\b"
_WRITTEN_HOST = rf"[\w-]{{1,63}}(?:{_DOT}[\w-]{{1,63}})+"
_AT_SPOKEN_HOST = rf"(?:{_AT}{_CLEAR_SPOKEN_HOST}|{_UNCLEAR_AT}{_SPOKEN_HOST})"
_AT_HOST = (
    rf"(?:{_AT}(?:{_CLEAR_SPOKEN_HOST}|{_WRITTEN_HOST})"
    rf"|{_UNCLEAR_AT}(?:{_SPOKEN_HOST}|{_WRITTEN_HOST}))"
)
# "sam.sample", but neither "3.12" nor "Node.js".
_NEXT_NAME = r"(?!(?:js|net)\b)[^\W\d][\w+-]{0,63}"
_DOTTED = rf"(?<![\w+-])[\w+-]{{1,64}}(?:{_DOT}{_NEXT_NAME}){{1,8}}"
_SPOKEN_DOTTED = rf"(?<![\w+-])[\w+-]{{1,64}}(?:{_ANY_DOT}{_NEXT_NAME}){{1,8}}"
_DISGUISED_EMAILS = [
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        rf"\{{[^{{}}]{{1,200}}\}}{_AT_HOST}",  # {sam, robin}@example.com
        rf"{_SPOKEN_DOTTED}{_AT_SPOKEN_HOST}",
        rf"{_DOTTED}{_AT_HOST}",
        rf"[\w.+-]{{1,64}}{_AT}(?:{_CLEAR_SPOKEN_HOST}|{_WRITTEN_HOST})",
    )
]
# Pages write numbers in more ways than a fact is refused for: "+49 (0)30 / 1234-56", or a few
# digits behind a label. A date such as 01.10.2026 has too few digits for the second form.
_GAP = r"[ ()./\-\u2010\u2013]{0,4}"
_PHONE_ON_PAGE = re.compile(
    rf"(?<![\w+.,])\+ ?\(?\d(?:{_GAP}\d){{7,}}"
    rf"|(?<![\w+.,])\(?0(?:{_GAP}\d){{8,}}"
    rf"|\b(?:tel(?:efon|ephone|efax)?|tél(?:éphone)?|phone|fon|fax)\b[ .:]{{0,4}}"
    rf"\+?\(?\d(?:{_GAP}\d){{3,}}",
    re.IGNORECASE,
)

# --- dates and reference numbers, which only look like phone numbers ------------------------

_ANY_YEAR = r"(?:19|20)\d\d"
_BETWEEN_DATES = r"(?: ?[-/\u2010-\u2014] ?| {1,3}(?:to|until|till|bis|au|et|and|und) {1,3})"
_DATE_FORMS = (
    rf"{_ANY_YEAR}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])",  # 2026-10-01
    r"(?:0?[1-9]|[12]\d|3[01])\.(?:0?[1-9]|1[0-2])\." + _ANY_YEAR,  # 01.10.2026
    r"(?:0?[1-9]|[12]\d|3[01])/(?:0?[1-9]|1[0-2])/" + _ANY_YEAR,  # 01/10/2026
    r"(?:0?[1-9]|1[0-2])/(?:0?[1-9]|[12]\d|3[01])/" + _ANY_YEAR,  # 10/01/2026
    r"(?:0?[1-9]|1[0-2])[./]" + _ANY_YEAR,  # 10/2026
    rf"{_ANY_YEAR}(?:/{_ANY_YEAR})*",  # 2024/2025
)
_SHORT_DATE = r"(?:0?[1-9]|[12]\d|3[01])([./])(?:0?[1-9]|1[0-2])\{}\d\d"  # 01.10.26
_DATE = f"(?:{'|'.join(_DATE_FORMS)})"
# Nothing that goes on: five pairs of digits are a phone number in France.
_NOT_FURTHER = r"(?!\d|[.\-/]\d)"
_DATES = re.compile(
    rf"(?<![\w+])(?:{_DATE}(?:{_BETWEEN_DATES}{_DATE})*"
    rf"|{_SHORT_DATE.format(1)}{_BETWEEN_DATES}{_SHORT_DATE.format(2)}){_NOT_FURTHER}",
    re.IGNORECASE,
)
# "030 01.10.2026" and "+49 30 …": the digits before belong to it. So do the area code and the first
# three digits of an American number, whose last four can look like a year.
_PHONE_BEFORE = re.compile(
    r"(?:\+ ?\(?\d|(?<![\d.,/-])\(?0\d)[\d ()./-]{0,20}[ ()./-]$"
    r"|(?<!\d)(?:\([2-9]\d\d\)[ .-]?|[2-9]\d\d[ ./-]{1,2})[2-9]\d\d[ .-]$"
)

_REFERENCE_WORDS = (
    r"(?:job|stellen|projekt|project|offer|vacancy|posting|grant|call|tender|req)?[ -]?"
    r"(?:ref(?:s|erence|erenz|erenzen|\u00e9rence)?|r\u00e9f(?:\u00e9rence)?|id|kennziffer|kennzahl|code|"
    r"requisition|req|aktenzeichen|doi|isbn|issn)"
    r"|(?:reference|job|project|vacancy|requisition|position|posting|grant|application) number"
    r"|(?:referenz|stellen|job|projekt|ausschreibungs|kenn|bewerbungs|vorgangs)nummer"
    r"|num\u00e9ro d[eu'\u2019] ?(?:offre|r\u00e9f\u00e9rence|poste)"
)
# These stand before every sort of number, so a phone word before them is looked for harder.
_NUMBER_WORDS = r"(?:no|nr|n[\u00b0\u00ba]|num)(?!\w)"
_REFERENCE = re.compile(
    rf"(?<![\w@])(?P<word>(?:{_REFERENCE_WORDS})(?![^\W\d_])(?:[ .:-]{{1,3}}{_NUMBER_WORDS})?"
    rf"|(?P<number>(?:(?:job|stellen|projekt|project)[ -])?{_NUMBER_WORDS})|(?:job ?)?#)"
    r"[ .:#(-]{0,4}"
    r"(?P<value>(?=[^\s\d]{0,12}\d)\w{1,40}(?:[.\-/_]\w{1,40}){0,12})",
    re.IGNORECASE,
)
_PHONE_WORDS = (
    r"(?:tel(?:efon|ephone|efax)?|t\u00e9l(?:\u00e9phone)?|(?:tele|smart)?phone|fon|(?:tele)?fax|mobile?"
    r"|cell|gsm|handy|portable|whats ?app|signal|telegram|sms|hotline|durchwahl|festnetz)"
)
_PHONE_WORD_BEFORE = re.compile(rf"(?<![^\W\d_]){_PHONE_WORDS}[ .:/(-]{{0,4}}$", re.IGNORECASE)
_CALL_BEFORE = re.compile(
    r"(?<![^\W\d_])(?:call|contact|dial|ring|kontakt|ruf|anruf|appel(?:ez)?|office)[ .:/(-]{0,4}$",
    re.IGNORECASE,
)
# "No. 020 7946 0123": a reference has no spaces after a zero.
_SPACED_PHONE = re.compile(r"0\d{1,4}(?:\) ?\d|\)?(?: [\d./-]{2,}){1,5})")
_LOOK_BACK = 24


def _is_phone(run: str) -> bool:
    groups = re.split(r"[ .\-/]", run)
    if sum(len(group) for group in groups) < 9:
        return False
    separators = set(re.findall(r"[ .\-/]", run))
    grouped = len(separators) == 1 and separators <= {" ", "."}
    # 100 000 000 is a number, not a phone number
    return not (grouped and len(groups[0]) <= 3 and all(len(group) == 3 for group in groups[1:]))


def national_phone(text: str) -> bool:
    """True for a national phone number such as `020 7946 0123` or `(030) 123456`."""
    if _AREA_CODE_PHONE.search(text):
        return True
    return any(_is_phone(run.group(0)) for run in _DIGIT_RUN.finditer(text))


def has_email_or_phone(text: str) -> bool:
    text = unicodedata.normalize("NFKC", text)
    return bool(EMAIL_PATTERN.search(text) or PHONE_PATTERN.search(text) or national_phone(text))


def is_contact_line(line: str) -> bool:
    lowered = unicodedata.normalize("NFKC", line).casefold()
    return has_email_or_phone(line) or "linkedin.com" in lowered or "mailto:" in lowered


def _in_any_spelling(address: str) -> re.Pattern[str] | None:
    local, _, host = unicodedata.normalize("NFKC", address).strip().rpartition("@")
    if not local or not host:
        return None
    local = _ANY_DOT.join(map(re.escape, local.split(".")))
    # The whole host is known, so it is also found when a line break takes it apart.
    labels = (r"-\s{0,3}".join(map(re.escape, label.split("-"))) for label in host.split("."))
    host = rf"(?:\s{{0,3}}{_DOT}\s{{0,3}}|\s{{1,3}}(?:dot|punkt|point)\s{{1,3}})".join(labels)
    names = rf"(?:(?<![\w.+-]){local}|\{{[^{{}}]{{1,200}}\}})"
    return re.compile(rf"{names}(?:{_AT}|{_UNCLEAR_AT}){host}(?!\w)", re.IGNORECASE)


def _without_emails(text: str, known: Iterable[str]) -> str:
    stored = [pattern for address in known if (pattern := _in_any_spelling(address))]
    for pattern in (*stored, *_DISGUISED_EMAILS, WRITTEN_EMAIL, EMAIL_PATTERN):
        text = pattern.sub(ADDRESS_REMOVED, text)
    return text


def has_email(text: str, known: Iterable[str] = ()) -> bool:
    """Whether `without_contact_details` finds an email address. Unlike it, this is also right
    for a link, where a long number is an identifier and not somebody's phone."""
    text = unicodedata.normalize("NFKC", text)
    return _without_emails(text, known) != text


def _without_phones(text: str) -> str:
    for pattern in (_PHONE_ON_PAGE, PHONE_PATTERN, _AREA_CODE_PHONE):
        text = pattern.sub(NUMBER_REMOVED, text)
    return _DIGIT_RUN.sub(lambda run: NUMBER_REMOVED if _is_phone(run[0]) else run[0], text)


def _is_date(found: re.Match[str]) -> bool:
    before = found.string[max(0, found.start() - _LOOK_BACK) : found.start()]
    return not (_PHONE_BEFORE.search(before) or _PHONE_WORD_BEFORE.search(before))


def _is_reference(found: re.Match[str]) -> bool:
    before = found.string[max(0, found.start() - _LOOK_BACK) : found.start()]
    return not (
        _PHONE_WORD_BEFORE.search(before)
        or (found["number"] and _CALL_BEFORE.search(before))
        or _SPACED_PHONE.match(found.string, found.start("value"))
    )


def _kept_places(text: str) -> list[tuple[int, int]]:
    """Where the dates and reference numbers are, in order."""
    places = [found.span() for found in _DATES.finditer(text) if _is_date(found)]
    places += [found.span() for found in _REFERENCE.finditer(text) if _is_reference(found)]
    return sorted(places)


def without_contact_details(text: str, known: Iterable[str] = ()) -> str:
    """The text with a mark in place of every email address and phone number.

    Everything `has_email_or_phone` finds is taken out, and more, except for calendar dates and
    the number behind a word such as "Ref." or "Job ID". Any other long number goes too: losing
    one costs little, showing somebody's phone number would not. The `known` addresses are also
    found where the words alone could mean something else: "office at …".
    """
    text = _without_emails(unicodedata.normalize("NFKC", text), known)
    parts, end = [], 0
    for start, stop in _kept_places(text):
        if start >= end:
            parts += [_without_phones(text[end:start]), text[start:stop]]
            end = stop
    return "".join((*parts, _without_phones(text[end:])))
