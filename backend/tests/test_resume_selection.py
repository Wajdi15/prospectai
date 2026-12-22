from __future__ import annotations

from prospectai.db.models import FactEntry, FactStatement
from prospectai.services.resume.requirements import Requirement
from prospectai.services.resume.selection import select_facts


def _st(sid: int, entry_id: int, text: str, techs: list[str] | None = None) -> FactStatement:
    return FactStatement(id=sid, entry_id=entry_id, text=text, technologies=techs or [])


def _edu(eid: int) -> FactEntry:
    return FactEntry(id=eid)


REQS = [
    Requirement("required", "Experience building REST services with Python and PostgreSQL"),
    Requirement("preferred", "Familiarity with deployment automation"),
]


def test_most_relevant_statement_ranks_first_when_capped() -> None:
    statements = [
        _st(1, 10, "Organised the office kitchen rota"),
        _st(2, 10, "Built REST services in Python", ["Python"]),
        _st(3, 11, "Automated deployment pipelines"),
    ]
    sel = select_facts(statements, REQS, education_entries=[], max_statements=2)
    assert sel.statement_ids == [2, 3]
    assert sel.entry_ids == [10, 11]


def test_statement_ids_keep_input_order() -> None:
    statements = [_st(1, 10, "Python work", ["Python"]), _st(2, 10, "PostgreSQL services")]
    sel = select_facts(statements, REQS, education_entries=[], max_statements=5)
    assert sel.statement_ids == [1, 2]
    capped = select_facts(statements, REQS, education_entries=[], max_statements=1)
    assert capped.statement_ids == [1]


def test_zero_scores_are_not_preselected() -> None:
    statements = [_st(1, 10, "Unrelated work"), _st(2, 11, "Python services", ["Python"])]
    sel = select_facts(statements, REQS, education_entries=[_edu(900)])
    assert sel.statement_ids == [2]
    assert sel.entry_ids == [11, 900]
    # Without requirements nothing matches: only education entries are pre-selected.
    assert select_facts(statements, [], education_entries=[_edu(900)]).statement_ids == []


def test_ties_break_by_entry_then_input_position() -> None:
    statements = [
        _st(1, 10, "Python here", ["Python"]),
        _st(2, 11, "Python here", ["Python"]),
        _st(3, 10, "Python", ["Python"]),
    ]
    sel = select_facts(statements, REQS, education_entries=[], max_statements=2)
    assert sel.statement_ids == [1, 3]


def test_entry_cap_skips_statements_of_new_entries() -> None:
    statements = [_st(i, 100 + i, "Python services", ["Python"]) for i in range(1, 15)]
    sel = select_facts(statements, REQS, education_entries=[], max_entries=12)
    assert len(sel.entry_ids) == 12
    assert len(sel.statement_ids) == 12
    extra = _st(99, 101, "More Python", ["Python"])
    sel = select_facts([*statements, extra], REQS, education_entries=[])
    assert 99 in sel.statement_ids


def test_statement_cap_respected() -> None:
    statements = [_st(i, 10, f"Python task {i}", ["Python"]) for i in range(1, 60)]
    sel = select_facts(statements, REQS, education_entries=[])
    assert len(sel.statement_ids) == 40


def test_education_always_appended_after_cap() -> None:
    statements = [_st(i, 100 + i, "Python services", ["Python"]) for i in range(1, 13)]
    sel = select_facts(statements, REQS, education_entries=[_edu(900), _edu(901)])
    assert len(sel.entry_ids) == 14
    assert sel.entry_ids[-2:] == [900, 901]
    assert sel.entry_ids[:12] == [101 + i for i in range(12)]


def test_education_already_chosen_is_not_duplicated() -> None:
    statements = [_st(1, 900, "Thesis on Python tooling", ["Python"])]
    sel = select_facts(statements, REQS, education_entries=[_edu(900)])
    assert sel.entry_ids == [900]


def test_words_ignore_accents_case_and_short_words() -> None:
    reqs = [Requirement("required", "Déploiement des SERVICES et API")]
    statements = [_st(1, 10, "Led deploiement of the api"), _st(2, 10, "Cooked soup")]
    sel = select_facts(statements, reqs, education_entries=[], max_statements=1)
    assert sel.statement_ids == [1]
