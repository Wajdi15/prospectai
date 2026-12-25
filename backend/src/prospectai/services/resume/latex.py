"""Turn approved résumé content into LaTeX for the marked blocks of the user's template.

All text is escaped so nothing from a fact or from model output can run as LaTeX.
Entry titles, organizations, dates and locations come from the facts, never from content.
"""

from __future__ import annotations

import unicodedata
from urllib.parse import urlsplit

from prospectai.db.enums import FactKind, ResumeLanguage
from prospectai.db.models import FactEntry
from prospectai.schemas.resume import ResumeContent
from prospectai.services.preferences import DEFAULT_SECTION_TITLES
from prospectai.services.resume.template import find_markers

_BACKSLASH = "\x00BACKSLASH\x00"
_REPLACEMENTS = {
    "{": r"\{",
    "}": r"\}",
    "$": r"\$",
    "&": r"\&",
    "#": r"\#",
    "_": r"\_",
    "%": r"\%",
    "^": r"\textasciicircum{}",
    "~": r"\textasciitilde{}",
}
_KIND_BLOCK = {
    FactKind.JOB: "experience",
    FactKind.PROJECT: "projects",
    FactKind.EDUCATION: "education",
    FactKind.CERTIFICATION: "education",
}
_ENTRY_BLOCKS = ("experience", "projects", "education")


def _clean(text: str) -> str:
    out: list[str] = []
    for char in text:
        if char in "\n\r\t\u2028\u2029":
            out.append(" ")
        elif unicodedata.category(char) == "Cc":
            continue
        else:
            out.append(char)
    return "".join(out)


def escape(text: str) -> str:
    text = _clean(text).replace("\\", _BACKSLASH)
    for char, replacement in _REPLACEMENTS.items():
        text = text.replace(char, replacement)
    return text.replace(_BACKSLASH, r"\textbackslash{}")


_URL_FORBIDDEN = set('{}\\^`|"<>')


def safe_url(url: str) -> str | None:
    """Return the URL ready for ``\\url{}``, or None if it is not a plain http(s) URL."""
    if any(ord(c) < 33 or ord(c) > 126 or c in _URL_FORBIDDEN for c in url):
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not host:
        return None
    return url.replace("%", r"\%").replace("#", r"\#")


def _title(block: str, titles: dict[str, str]) -> str:
    return escape(titles.get(block) or DEFAULT_SECTION_TITLES["en"][block])


def _optional(value: str | None) -> str:
    return escape(value) if value else ""


def entry_line(fact: FactEntry) -> str:
    """The heading of a job, project or degree. All of it comes from the fact."""
    return (
        rf"\paEntry{{{escape(fact.title)}}}{{{_optional(fact.organization)}}}"
        rf"{{{_optional(fact.dates_text)}}}{{{_optional(fact.location)}}}"
    )


def render_blocks(
    content: ResumeContent,
    entries: dict[int, FactEntry],
    language: ResumeLanguage,
    titles: dict[str, str],
    blocks: list[str],
) -> dict[str, str]:
    rendered: dict[str, str] = {}
    for block in blocks:
        lines: list[str] = []
        if block == "summary":
            if content.summary is not None:
                lines = [
                    rf"\paSection{{{_title(block, titles)}}}",
                    rf"\paSummary{{{escape(content.summary.text)}}}",
                ]
        elif block == "skills":
            if content.skills:
                joined = ", ".join(escape(skill) for skill in content.skills)
                lines = [rf"\paSection{{{_title(block, titles)}}}", rf"\paSkills{{{joined}}}"]
        elif block in _ENTRY_BLOCKS:
            body: list[str] = []
            for item in content.entries:
                fact = entries.get(item.entry_id)
                if fact is None or _KIND_BLOCK.get(fact.kind) != block:
                    continue
                body.append(entry_line(fact))
                if item.bullets:
                    body.append(r"\paItemsBegin")
                    body.extend(rf"\paItem{{{escape(b.text)}}}" for b in item.bullets)
                    body.append(r"\paItemsEnd")
            if body:
                lines = [rf"\paSection{{{_title(block, titles)}}}", *body]
        rendered[block] = "\n".join(lines)
    return rendered


def fill_template(tex: str, filled: dict[str, str]) -> str:
    """Replace the lines strictly between each marker pair; keep everything else as it is."""
    markers = find_markers(tex)
    eol = "\r\n" if "\r\n" in tex else "\n"
    # begin line -> (end line, new lines)
    spans = {
        begin: (end, [line + eol for line in filled[block].splitlines()])
        for block, (begin, end) in markers.items()
        if block in filled
    }
    lines = tex.splitlines(keepends=True)
    out: list[str] = []
    number = 1
    while number <= len(lines):
        out.append(lines[number - 1])
        if number in spans:
            end, new = spans[number]
            out.extend(new)
            number = end
        else:
            number += 1
    return "".join(out)
