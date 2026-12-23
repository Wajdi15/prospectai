"""Contact details never become facts and never reach Claude.

Importers drop lines with an email address, a phone number (international or national), a
LinkedIn address or a `mailto:` link. The writer and reviewer tasks refuse facts that still
contain an email address or phone number, for example after a manual edit. Text quoted from web
pages is not refused: what it contains is taken out before a task is written.
"""

from __future__ import annotations

import re
import unicodedata

from prospectai.logging_setup import EMAIL_PATTERN, PHONE_PATTERN

_DIGIT_RUN = re.compile(r"(?<!\d)\d+(?:[ .\-/]\d+)*")
_AREA_CODE_PHONE = re.compile(r"\(\d{2,5}\)[ .-]?\d[\d .-]{4,}\d")

# --- what is taken out of quoted text -------------------------------------------------------

ADDRESS_REMOVED = "(address removed)"
NUMBER_REMOVED = "(number removed)"
# A local part has at most 64 characters. The bound also keeps long runs of letters fast.
WRITTEN_EMAIL = re.compile(r"[\w.+-]{1,64}@[\w-]+(?:\.[\w-]+)+")
# "sam.sample (at) example (dot) com" and "sam.sample @ example.com" are published addresses too.
_AT = r"(?:@|[\[({<] {0,3}(?:at|ät|@) {0,3}[\])}>])"
_DOT = r"(?:\.| {0,3}[\[({<] {0,3}(?:dot|punkt|point|\.) {0,3}[\])}>] {0,3})"
_DISGUISED_EMAIL = re.compile(
    rf"[\w.+-]{{1,64}} {{0,3}}{_AT} {{0,3}}[\w-]{{1,63}}(?:{_DOT}[\w-]{{1,63}})+", re.IGNORECASE
)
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


def without_contact_details(text: str) -> str:
    """The text with a mark in place of every email address and phone number.

    Everything `has_email_or_phone` finds is taken out, and more. A long identifier such as a
    DOI goes too: losing one costs nothing, showing somebody's number would.
    """
    text = unicodedata.normalize("NFKC", text)
    for pattern in (WRITTEN_EMAIL, _DISGUISED_EMAIL, EMAIL_PATTERN):
        text = pattern.sub(ADDRESS_REMOVED, text)
    for pattern in (_PHONE_ON_PAGE, PHONE_PATTERN, _AREA_CODE_PHONE):
        text = pattern.sub(NUMBER_REMOVED, text)
    return _DIGIT_RUN.sub(lambda run: NUMBER_REMOVED if _is_phone(run[0]) else run[0], text)
