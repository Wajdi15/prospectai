"""Suggests project facts from the text of a pasted portfolio website.

The portfolio is a JavaScript app that cannot be fetched, so the user pastes its text. The pasted
text is untrusted data: it is only split into blocks and trimmed. Nothing in it is executed or
followed.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from prospectai.db.enums import FactKind, FactSource
from prospectai.services.resume.contact import is_contact_line
from prospectai.services.resume.facts import FactError, SuggestedEntry, SuggestedStatement

MAX_PASTE_BYTES = 50 * 1024
TITLE_MAX = 80
STATEMENT_MAX = 500
_BLANK_LINE = re.compile(r"\n\s*\n")


def _check_url(url: str) -> None:
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError as exc:
        raise FactError("The portfolio address is not a valid URL") from exc
    if parts.scheme not in ("http", "https") or not host:
        raise FactError("The portfolio address must be an http or https URL")


def split_portfolio(text: str, url: str) -> list[SuggestedEntry]:
    """A block with a short title line (no final full stop) and more text is one project."""
    if len(text.encode("utf-8")) > MAX_PASTE_BYTES:
        raise FactError("The pasted portfolio text is over 50 KB")
    _check_url(url)

    entries: list[SuggestedEntry] = []
    for block in _BLANK_LINE.split(text.replace("\r\n", "\n")):
        lines = [line.strip() for line in block.split("\n") if line.strip()]
        if len(lines) < 2 or is_contact_line(lines[0]):
            continue
        title = lines[0]
        lines = [title, *(line for line in lines[1:] if not is_contact_line(line))]
        if len(lines) < 2 or len(title) > TITLE_MAX or title.endswith("."):
            continue
        statement = " ".join(" ".join(lines[1:]).split())[:STATEMENT_MAX]
        entries.append(
            SuggestedEntry(
                kind=FactKind.PROJECT,
                title=title,
                source=FactSource.PORTFOLIO,
                source_ref=url,
                statements=[SuggestedStatement(text=statement, source_excerpt=statement)],
            )
        )
    return entries
