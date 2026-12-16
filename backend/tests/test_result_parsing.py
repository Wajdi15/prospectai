"""Parsing pasted or file results: tolerant of chat formatting, safe on hostile input."""

from __future__ import annotations

import time

import pytest

from prospectai.services.research_import import ResultFileError, parse_result_text


def test_fenced_block_after_prose_with_braces() -> None:
    text = 'Here is {the} result:\n```json\n{"task_id": "abc", "items": []}\n```\nDone {ok}.'
    assert parse_result_text(text) == {"task_id": "abc", "items": []}


def test_hostile_fences_and_braces_are_rejected_quickly() -> None:
    text = "```{" * 20_000 + "}" * 20_000  # quadratic for a backtracking regex
    started = time.perf_counter()
    with pytest.raises(ResultFileError):
        parse_result_text(text)
    assert time.perf_counter() - started < 2


def test_deeply_nested_json_is_rejected_not_crashing() -> None:
    with pytest.raises(ResultFileError):
        parse_result_text('{"a": ' + "[" * 200_000 + "]" * 200_000 + "}")
