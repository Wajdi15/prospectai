"""Contact details never become facts and never reach Claude.

Importers drop lines with an email address, a phone number (international or national), a
LinkedIn address or a `mailto:` link. The writer and reviewer tasks refuse facts that still
contain an email address or phone number, for example after a manual edit.
"""

from __future__ import annotations

import re
import unicodedata

from prospectai.logging_setup import EMAIL_PATTERN, PHONE_PATTERN

_DIGIT_RUN = re.compile(r"(?<!\d)\d+(?:[ .\-/]\d+)*")
_AREA_CODE_PHONE = re.compile(r"\(\d{2,5}\)[ .-]?\d[\d .-]{4,}\d")


def national_phone(text: str) -> bool:
    """True for a national phone number such as `020 7946 0123` or `(030) 123456`."""
    if _AREA_CODE_PHONE.search(text):
        return True
    for run in _DIGIT_RUN.finditer(text):
        groups = re.split(r"[ .\-/]", run.group(0))
        if sum(len(group) for group in groups) < 9:
            continue
        separators = set(re.findall(r"[ .\-/]", run.group(0)))
        grouped = len(separators) == 1 and separators <= {" ", "."}
        if grouped and len(groups[0]) <= 3 and all(len(group) == 3 for group in groups[1:]):
            continue  # 100 000 000 is a number, not a phone number
        return True
    return False


def has_email_or_phone(text: str) -> bool:
    text = unicodedata.normalize("NFKC", text)
    return bool(EMAIL_PATTERN.search(text) or PHONE_PATTERN.search(text) or national_phone(text))


def is_contact_line(line: str) -> bool:
    lowered = unicodedata.normalize("NFKC", line).casefold()
    return has_email_or_phone(line) or "linkedin.com" in lowered or "mailto:" in lowered
