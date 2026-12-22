"""Local checks on the Résumé Writer's result (spec section 3.5).

The result is untrusted model output. `check_result` returns one plain reason per broken rule
and an empty list when the result may be stored. Schema failures are caught earlier, by
`ResumeResult.model_validate`.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Container
from dataclasses import dataclass, field

from prospectai.db.models import FactEntry, FactStatement
from prospectai.logging_setup import EMAIL_PATTERN, PHONE_PATTERN
from prospectai.schemas.resume import (
    ContentBullet,
    ContentEntry,
    ContentSummary,
    ResumeContent,
    ResumeResult,
    ResumeTask,
)
from prospectai.services.cv_extraction import find_skills

_SPACES = " \u00a0\u202f"
_MAGNITUDE_WORDS = (
    "thousand|millions?|billions?|Mio|Mrd|Millionen?|Milliarden?|milliers?|milliards?"
)
# Digits with space-grouped thousands, or digits with `.`/`,` separators (a separator only
# counts inside a number, so ".75" and "a,5" are numbers); then an optional suffix: `%` (a
# space may precede it), an attached magnitude letter (k, m, b, bn), a magnitude word (a space
# may precede it) or `+`. A lone "m" after a space stays plain (metres).
_NUMBER = re.compile(
    rf"(?<!\d)(?<!\d[.,])(?P<num>\d{{1,3}}(?:[{_SPACES}]\d{{3}}(?!\d))+(?:[.,]\d+)?"
    rf"|\d+(?:[.,]\d+)*)"
    rf"(?P<suf>[{_SPACES}]?%|(?i:bn|[kmb])(?![A-Za-z])|(?i:[{_SPACES}]?(?:{_MAGNITUDE_WORDS})\b)|\+)?"
)
_URL = re.compile(
    r"https?://|ftp://|mailto:|www\.|[A-Za-z0-9-]+\.(?:com|org|net|io|dev|app|me)/"
    r"|(?<![\w.-])[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.(?:com|org)\b",
    re.IGNORECASE,
)
_PLACEHOLDER = re.compile(
    r"\[[^\]\n]*\]|\{\{.*?\}\}|<[^<>\n]*>|\bTODO\b|\bXXX\b|\blorem\b", re.IGNORECASE
)
_DIGIT_RUN = re.compile(r"(?<!\d)\d+(?:[ .\-/]\d+)*")
_AREA_CODE_PHONE = re.compile(r"\(\d{2,5}\)[ .-]?\d[\d .-]{4,}\d")
_BLOCK_OF_KIND = {
    "job": ("experience",),
    "project": ("projects",),
    "education": ("education",),
    "certification": ("education",),
}


def _suffix(raw: str | None) -> str:
    word = (raw or "").strip(_SPACES).lower()
    if not word:
        return ""
    if word in ("%", "+"):
        return word
    if word in ("k", "thousand") or word.startswith("millie"):
        return "k"
    if word in ("m", "mio") or word.startswith("million"):
        return "M"
    return "B"  # b, bn, billion(s), Mrd, Milliarde(n), milliard(s)


def _normalize_number(body: str, raw_suffix: str | None) -> str:
    suffix = _suffix(raw_suffix)
    for space in _SPACES:
        body = body.replace(space, "")
    parts = re.split(r"([.,])", body)
    groups, seps = parts[0::2], parts[1::2]
    if not seps:
        return body + suffix
    if len(set(seps)) == 1 and len(seps) > 1:
        # 1.000.000 groups thousands; 1.2.3 is a version and stays as written.
        if all(len(g) == 3 for g in groups[1:]):
            return "".join(groups) + suffix
        return body + suffix
    if len(seps) == 1 and len(groups[1]) == 3:
        return "".join(groups) + suffix
    # One decimal mark (3,5) or mixed separators (1,000.5): the last one is the decimal mark.
    return f"{''.join(groups[:-1])}.{groups[-1]}{suffix}"


def numbers_in(text: str) -> set[str]:
    """Normalized numbers in the text, so "3,5", "3.5", "1 000", "1.000" and "40 %" compare equal.

    Thousands separators (space, no-break spaces, and `.` or `,` followed by exactly three
    digits) are removed, a decimal `,` becomes `.`, `%` is attached and `k`, `M` and `+` stay
    as suffixes. Plain integers such as years are kept. Attached `k`, `m`, `b`, `bn` and magnitude
    words (thousand, million, Mio, Millionen, milliard, ...) become the suffixes k, M and B.
    """
    return {_normalize_number(m.group("num"), m.group("suf")) for m in _NUMBER.finditer(text)}


def _technologies(text: str) -> set[str]:
    return {name.casefold() for name in find_skills(text)}


def _national_phone(text: str) -> bool:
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


def _mixed_script_word(text: str) -> bool:
    for word in re.findall(r"\w+", text):
        scripts = {unicodedata.name(char, "").split(" ")[0] for char in word if char.isalpha()}
        if "LATIN" in scripts and scripts & {"CYRILLIC", "GREEK"}:
            return True
    return False


def _text_problems(label: str, text: str) -> list[str]:
    reasons: list[str] = []
    if any(unicodedata.category(char) in ("Cc", "Cf") for char in text):
        reasons.append(f"{label} contains control or invisible characters.")
    text = unicodedata.normalize("NFKC", text)
    if _mixed_script_word(text):
        reasons.append(f"{label} mixes Latin letters with Cyrillic or Greek in one word.")
    if EMAIL_PATTERN.search(text):
        reasons.append(f"{label} contains an email address.")
    if PHONE_PATTERN.search(text) or _national_phone(text):
        reasons.append(f"{label} contains a phone number.")
    if _URL.search(text):
        reasons.append(f"{label} contains a URL.")
    if _PLACEHOLDER.search(text):
        reasons.append(f"{label} contains a placeholder.")
    if "\\" in text:
        reasons.append(f"{label} contains a backslash.")
    return reasons


def check_result(result: ResumeResult, task: ResumeTask, approved_skills: set[str]) -> list[str]:
    """Reasons the result must be rejected; an empty list means it passed."""
    reasons: list[str] = []
    if result.task_id != task.task_id:
        reasons.append("The result belongs to a different task.")
    if result.status == "declined":
        return reasons

    entries = {entry.id: entry for entry in task.entries}
    facts = {fact.id: fact for fact in task.facts}
    requirements = {req.id for req in task.requirements}
    limits = task.limits

    def cited(label: str, ids: list[str]) -> list:
        known = []
        for fact_id in ids:
            if fact_id in facts:
                known.append(facts[fact_id])
            else:
                reasons.append(f"{label} cites an unknown fact {fact_id}.")
        return known

    def check_claim(label: str, text: str, fact_ids: list[str], entry_id: str | None) -> None:
        reasons.extend(_text_problems(label, text))
        text = unicodedata.normalize("NFKC", text)
        if not fact_ids:
            reasons.append(f"{label} cites no fact.")
        known = cited(label, fact_ids)
        if entry_id is not None:
            for fact in known:
                if fact.entry != entry_id:
                    reasons.append(f"{label} cites {fact.id}, a fact of another entry.")
        if not known:
            return
        allowed_numbers: set[str] = set()
        allowed_tech: set[str] = set()
        for fact in known:
            allowed_numbers |= numbers_in(fact.text)
            allowed_tech |= _technologies(fact.text) | {t.casefold() for t in fact.technologies}
            if entry_id is not None and fact.entry in entries and entries[fact.entry].dates:
                allowed_numbers |= numbers_in(entries[fact.entry].dates or "")
        for number in sorted(numbers_in(text) - allowed_numbers):
            reasons.append(f"{label} uses the number {number}, which its facts do not contain.")
        for tech in sorted(_technologies(text) - allowed_tech):
            reasons.append(f"{label} names {tech}, which its facts do not mention.")

    if result.summary is not None:
        if "summary" not in task.blocks:
            reasons.append("The result has a summary, but the template has no summary block.")
        summary = result.summary
        if len(summary.text) > limits.summary_characters:
            reasons.append(f"The summary is longer than {limits.summary_characters} characters.")
        check_claim("The summary", summary.text, summary.facts, None)

    seen: set[str] = set()
    for item in result.entries:
        entry = entries.get(item.entry)
        if entry is None:
            reasons.append(f"The result uses an unknown entry {item.entry}.")
        else:
            blocks = _BLOCK_OF_KIND.get(entry.kind, ())
            if not any(block in task.blocks for block in blocks):
                reasons.append(
                    f"Entry {item.entry} ({entry.kind}) is not in the template's blocks."
                )
        if item.entry in seen:
            reasons.append(f"Entry {item.entry} appears more than once.")
        seen.add(item.entry)
        if len(item.bullets) > limits.bullets_per_entry:
            reasons.append(f"Entry {item.entry} has more than {limits.bullets_per_entry} bullets.")
        for number, bullet in enumerate(item.bullets, 1):
            label = f"Entry {item.entry}, bullet {number}"
            if len(bullet.text) > limits.characters_per_bullet:
                reasons.append(f"{label} is longer than {limits.characters_per_bullet} characters.")
            check_claim(label, bullet.text, bullet.facts, item.entry)

    if result.skills:
        if "skills" not in task.blocks:
            reasons.append("The result has skills, but the template has no skills block.")
        if len(result.skills) > limits.skills:
            reasons.append(f"The result lists more than {limits.skills} skills.")
        allowed = {skill.casefold() for skill in approved_skills}
        for fact in task.facts:
            allowed |= {tech.casefold() for tech in fact.technologies}
        for skill in result.skills:
            reasons.extend(_text_problems(f"Skill '{skill}'", skill))
            if skill.casefold() not in allowed:
                reasons.append(f"Skill '{skill}' is neither approved nor a technology of a fact.")

    covered_requirements: set[str] = set()
    for row in result.coverage:
        if row.requirement not in requirements:
            reasons.append(f"Coverage uses an unknown requirement {row.requirement}.")
        if row.requirement in covered_requirements:
            reasons.append(f"Coverage lists requirement {row.requirement} more than once.")
        covered_requirements.add(row.requirement)
        if row.status != "gap" and not row.facts:
            reasons.append(f"Coverage marks {row.requirement} {row.status} but cites no fact.")
        if row.status == "gap" and row.facts:
            reasons.append(f"Coverage marks {row.requirement} a gap but cites facts.")
        for fact_id in row.facts:
            if fact_id not in facts:
                reasons.append(f"Coverage cites an unknown fact {fact_id}.")
    return list(dict.fromkeys(reasons))


_EDUCATION_KINDS = ("education", "certification")


def to_content(
    result: ResumeResult, task: ResumeTask, approved: Container[int] | None = None
) -> ResumeContent:
    """Stored content of a checked result: local ids become database ids, origin `claude`.

    When the template shows education, the task's education and certification entries that
    the result left out are added without bullets (only those in `approved`, when given).
    """
    ids = task.id_map

    def mapped(local: list[str]) -> list[int]:
        return [ids[item] for item in local]

    summary = None
    if result.summary is not None:
        summary = ContentSummary(
            text=result.summary.text, statement_ids=mapped(result.summary.facts), origin="claude"
        )
    entries = [
        ContentEntry(
            entry_id=ids[item.entry],
            bullets=[
                ContentBullet(text=b.text, statement_ids=mapped(b.facts), origin="claude")
                for b in item.bullets
            ],
        )
        for item in result.entries
    ]
    if "education" in task.blocks:
        written = {item.entry for item in result.entries}
        entries += [
            ContentEntry(entry_id=ids[entry.id], bullets=[])
            for entry in task.entries
            if entry.kind in _EDUCATION_KINDS
            and entry.id not in written
            and (approved is None or ids[entry.id] in approved)
        ]
    return ResumeContent(
        summary=summary,
        entries=entries,
        skills=list(result.skills),
        coverage=[
            {
                "requirement_id": ids[row.requirement],
                "statement_ids": mapped(row.facts),
                "status": row.status,
            }
            for row in result.coverage
        ],
    )


STALE_FACT = "stale_fact"


@dataclass
class ContentReview:
    """Flags to show in the editor, and the problems that stop approval and builds."""

    flags: list[dict] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def unbacked(
    text: str, facts: list[FactStatement], dates: str | None = None
) -> tuple[list[str], list[str]]:
    """Numbers and technologies in the text that the facts (and the entry's dates) lack."""
    text = unicodedata.normalize("NFKC", text)
    numbers = numbers_in(dates or "")
    tech: set[str] = set()
    for fact in facts:
        numbers |= numbers_in(fact.text)
        tech |= _technologies(fact.text) | {t.casefold() for t in fact.technologies or []}
    missing_tech = [name for name in find_skills(text) if name.casefold() not in tech]
    return sorted(numbers_in(text) - numbers), missing_tech


def review_content(
    content: ResumeContent,
    entries: dict[int, FactEntry],
    statements: dict[int, FactStatement],
    *,
    names: dict[int, str],
    blocks: list[str],
) -> ContentReview:
    """Compare stored content with the facts as they are now.

    `entries` and `statements` are the approved facts the résumé may use. A citation of
    anything else is a stale fact (removed, rejected or moved). A number or technology that
    the cited facts do not contain is flagged; in Claude's text it also stops approval,
    because the facts changed after Claude wrote it. An entry the template cannot show stops
    approval and builds too. `names` gives entry titles for the messages.
    """
    review = ContentReview()

    def name(entry_id: int) -> str:
        return f"'{names[entry_id]}'" if entry_id in names else f"Entry {entry_id}"

    def check(
        label: str,
        text: str,
        cited: list[int],
        origin: str,
        entry_id: int | None,
        index: int | None,
        dates: str | None,
    ) -> None:
        base = {"entry_id": entry_id, "bullet_index": index}
        found: list[FactStatement] = []
        for statement_id in cited:
            statement = statements.get(statement_id)
            if statement is None or (entry_id is not None and statement.entry_id != entry_id):
                review.flags.append({"kind": STALE_FACT, **base, "value": statement_id})
            else:
                found.append(statement)
        if len(found) < len(cited):
            review.problems.append(f"{label}: a fact it cites was removed or rejected.")
        if not found:
            return
        numbers, technologies = unbacked(text, found, dates)
        review.flags += [{**base, "kind": "number", "value": value} for value in numbers]
        review.flags += [{**base, "kind": "technology", "value": value} for value in technologies]
        if origin == "claude" and (numbers or technologies):
            missing = ", ".join([*numbers, *technologies])
            review.problems.append(f"{label}: its facts no longer contain {missing}.")

    if content.summary is not None:
        summary = content.summary
        check("The summary", summary.text, summary.statement_ids, summary.origin, None, None, None)
    for item in content.entries:
        entry = entries.get(item.entry_id)
        if entry is None:
            review.flags.append(
                {
                    "kind": STALE_FACT,
                    "entry_id": item.entry_id,
                    "bullet_index": None,
                    "value": item.entry_id,
                }
            )
            review.problems.append(f"{name(item.entry_id)}: this fact was removed or rejected.")
        elif not any(block in blocks for block in _BLOCK_OF_KIND.get(entry.kind, ())):
            review.problems.append(
                f"{name(item.entry_id)} ({entry.kind}) has no block in your template. "
                "Remove it or change its kind."
            )
        dates = entry.dates_text if entry is not None else None
        for index, bullet in enumerate(item.bullets):
            label = f"{name(item.entry_id)}, bullet {index + 1}"
            check(
                label,
                bullet.text,
                bullet.statement_ids,
                bullet.origin,
                item.entry_id,
                index,
                dates,
            )
    return review
