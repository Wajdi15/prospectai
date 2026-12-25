"""Pre-select the approved fact statements most relevant to a posting (spec 3.3).

Purely local and deterministic: statements are ranked by overlap with the posting's
requirements (or, without a posting, the organization's topics), then capped. The user can
change the selection before anything is written.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from prospectai.db.models import FactEntry, FactStatement
from prospectai.services.cv_extraction import find_skills
from prospectai.services.normalize import _ascii_fold
from prospectai.services.resume.requirements import Requirement

MAX_STATEMENTS = 40
MAX_ENTRIES = 12
MIN_WORD_CHARS = 4
TECHNOLOGY_POINTS = 2
WEIGHTS = {"required": 3, "responsibility": 2, "preferred": 1, "other": 0, "topic": 2}

_WORDS = re.compile(r"[^\W\d_]+")


@dataclass
class Selection:
    entry_ids: list[int]
    statement_ids: list[int]


def _words(text: str) -> set[str]:
    folded = _ascii_fold(text).casefold()
    return {w for w in _WORDS.findall(folded) if len(w) >= MIN_WORD_CHARS}


def _technologies(items: list[str]) -> set[str]:
    return {item.casefold() for item in items}


def select_facts(
    statements: list[FactStatement],
    requirements: list[Requirement],
    *,
    education_entries: list[FactEntry],
    max_statements: int = MAX_STATEMENTS,
    max_entries: int = MAX_ENTRIES,
) -> Selection:
    """Rank statements by requirement overlap and apply the statement and entry caps.

    Statements that match no requirement (score 0) are not pre-selected; the user can tick
    them. Education entries are always added.
    """
    prepared = [(r, _technologies(find_skills(r.text)), _words(r.text)) for r in requirements]

    entry_order: dict[int, int] = {}
    for statement in statements:
        entry_order.setdefault(statement.entry_id, len(entry_order))

    def score(statement: FactStatement) -> int:
        techs = _technologies(statement.technologies or [])
        words = _words(statement.text)
        total = 0
        for requirement, req_techs, req_words in prepared:
            weight = WEIGHTS[requirement.kind]
            total += weight * (len(techs & req_techs) * TECHNOLOGY_POINTS + len(words & req_words))
        return total

    scores = [score(statement) for statement in statements]
    ranked = sorted(
        (i for i in range(len(statements)) if scores[i] > 0),
        key=lambda i: (-scores[i], entry_order[statements[i].entry_id], i),
    )

    chosen_entries: set[int] = set()
    chosen: set[int] = set()
    for index in ranked:
        if len(chosen) >= max_statements:
            break
        entry_id = statements[index].entry_id
        if entry_id not in chosen_entries:
            if len(chosen_entries) >= max_entries:
                continue
            chosen_entries.add(entry_id)
        chosen.add(index)

    statement_ids = [statements[i].id for i in sorted(chosen)]
    entry_ids = sorted(chosen_entries, key=entry_order.__getitem__)
    entry_ids += [e.id for e in education_entries if e.id not in chosen_entries]
    return Selection(entry_ids=entry_ids, statement_ids=statement_ids)
