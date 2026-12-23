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
_DOT = (
    r"(?:\.| {0,3}[\[({<] {0,3}(?:dot|punkt|point|\.) {0,3}[\])}>] {0,3}"
    r"| {1,3}(?:dot|punkt|point) {1,3})"
)
_ON_HOST = rf"[\w-]{{1,63}}(?:{_DOT}[\w-]{{1,63}})+"
# "sam.sample", but neither "3.12" nor "Node.js".
_DOTTED = rf"(?<![\w+-])[\w+-]{{1,64}}(?:{_DOT}(?!(?:js|net)\b)[^\W\d][\w+-]{{0,63}}){{1,8}}"
_DISGUISED_EMAILS = [
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        rf"\{{[^{{}}]{{1,200}}\}}(?:{_AT}|{_UNCLEAR_AT}){_ON_HOST}",  # {sam, robin}@example.com
        rf"{_DOTTED}(?:{_AT}|{_UNCLEAR_AT}){_ON_HOST}",
        rf"[\w.+-]{{1,64}}{_AT}{_ON_HOST}",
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


def without_addresses(text: str | None) -> str | None:
    """Claude never needs an address: ProspectAI adds the recipient itself."""
    return WRITTEN_EMAIL.sub(ADDRESS_REMOVED, text) if text else text


def _in_any_spelling(address: str) -> re.Pattern[str] | None:
    local, _, host = unicodedata.normalize("NFKC", address).strip().rpartition("@")
    if not local or not host:
        return None
    local, host = (_DOT.join(map(re.escape, part.split("."))) for part in (local, host))
    return re.compile(rf"(?<![\w.+-]){local}(?:{_AT}|{_UNCLEAR_AT}){host}(?!\w)", re.IGNORECASE)


def without_contact_details(text: str, known: Iterable[str] = ()) -> str:
    """The text with a mark in place of every email address and phone number.

    Everything `has_email_or_phone` finds is taken out, and more. A long identifier such as a
    DOI goes too: losing one costs nothing, showing somebody's number would. The `known`
    addresses are also found where the words alone could mean something else: "office at …".
    """
    text = unicodedata.normalize("NFKC", text)
    stored = [pattern for address in known if (pattern := _in_any_spelling(address))]
    for pattern in (*stored, *_DISGUISED_EMAILS, WRITTEN_EMAIL, EMAIL_PATTERN):
        text = pattern.sub(ADDRESS_REMOVED, text)
    for pattern in (_PHONE_ON_PAGE, PHONE_PATTERN, _AREA_CODE_PHONE):
        text = pattern.sub(NUMBER_REMOVED, text)
    return _DIGIT_RUN.sub(lambda run: NUMBER_REMOVED if _is_phone(run[0]) else run[0], text)
