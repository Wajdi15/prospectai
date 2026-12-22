"""Local checks on the Résumé Writer's result (spec section 3.5).

The result is untrusted model output. `check_result` returns one plain reason per broken rule
and an empty list when the result may be stored. Schema failures are caught earlier, by
`ResumeResult.model_validate`.
"""

from __future__ import annotations

import re

from prospectai.db.models import FactStatement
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
# Digits with space-grouped thousands, or digits with `.`/`,` separators; then an optional
# suffix: `%` (a space may precede it), `k`, `M` or `+`.
_NUMBER = re.compile(
    rf"(?<![\d.,])(?:\d{{1,3}}(?:[{_SPACES}]\d{{3}}(?!\d))+(?:[.,]\d+)?|\d+(?:[.,]\d+)*)"
    rf"(?:[{_SPACES}]?%|[kM](?![A-Za-z])|\+)?"
)
_URL = re.compile(r"https?://|www\.", re.IGNORECASE)
_PLACEHOLDER = re.compile(
    r"\[[^\]\n]*\]|\{\{.*?\}\}|<[^<>\n]*>|\bTODO\b|\bXXX\b|\blorem\b", re.IGNORECASE
)
_BLOCK_OF_KIND = {
    "job": ("experience",),
    "project": ("projects",),
    "education": ("education",),
    "certification": ("education",),
    "other": ("experience", "projects", "education"),
}


def _normalize_number(raw: str) -> str:
    suffix = ""
    body = raw
    if body.endswith("+"):
        body, suffix = body[:-1], "+"
    elif body[-1] in "kM":
        body, suffix = body[:-1], body[-1]
    elif body.endswith("%"):
        body, suffix = body[:-1].rstrip(_SPACES), "%"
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
    as suffixes. Plain integers such as years are kept.
    """
    return {_normalize_number(match.group(0)) for match in _NUMBER.finditer(text)}


def _technologies(text: str) -> set[str]:
    return {name.casefold() for name in find_skills(text)}


def _text_problems(label: str, text: str) -> list[str]:
    reasons: list[str] = []
    if EMAIL_PATTERN.search(text):
        reasons.append(f"{label} contains an email address.")
    if PHONE_PATTERN.search(text):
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

    for row in result.coverage:
        if row.requirement not in requirements:
            reasons.append(f"Coverage uses an unknown requirement {row.requirement}.")
        for fact_id in row.facts:
            if fact_id not in facts:
                reasons.append(f"Coverage cites an unknown fact {fact_id}.")
    return list(dict.fromkeys(reasons))


def to_content(result: ResumeResult, task: ResumeTask) -> ResumeContent:
    """Stored content of a checked result: local ids become database ids, origin `claude`."""
    ids = task.id_map

    def mapped(local: list[str]) -> list[int]:
        return [ids[item] for item in local]

    summary = None
    if result.summary is not None:
        summary = ContentSummary(
            text=result.summary.text, statement_ids=mapped(result.summary.facts), origin="claude"
        )
    return ResumeContent(
        summary=summary,
        entries=[
            ContentEntry(
                entry_id=ids[item.entry],
                bullets=[
                    ContentBullet(text=b.text, statement_ids=mapped(b.facts), origin="claude")
                    for b in item.bullets
                ],
            )
            for item in result.entries
        ],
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


def edit_flags(content: ResumeContent, statements: dict[int, FactStatement]) -> list[dict]:
    """Numbers and technologies of user-written bullets that their facts do not contain.

    Each flag is `{"entry_id": int, "bullet_index": int, "kind": "number" | "technology",
    "value": str}` (bullet_index is zero-based). Bullets of origin `claude` are not examined.
    """
    flags: list[dict] = []
    for entry in content.entries:
        for index, bullet in enumerate(entry.bullets):
            if bullet.origin != "user":
                continue
            found = [statements[i] for i in bullet.statement_ids if i in statements]
            numbers: set[str] = set()
            tech: set[str] = set()
            for statement in found:
                numbers |= numbers_in(statement.text)
                tech |= _technologies(statement.text)
                tech |= {t.casefold() for t in statement.technologies or []}
            base = {"entry_id": entry.entry_id, "bullet_index": index}
            for number in sorted(numbers_in(bullet.text) - numbers):
                flags.append({**base, "kind": "number", "value": number})
            for name in find_skills(bullet.text):
                if name.casefold() not in tech:
                    flags.append({**base, "kind": "technology", "value": name})
    return flags
