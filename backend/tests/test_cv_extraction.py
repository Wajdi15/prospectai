from __future__ import annotations

from prospectai.services.cv_extraction import extract_suggestions
from tests.conftest import FICTIONAL_CV_TEXT


def by_kind(kind: str) -> set[str]:
    return {s.text for s in extract_suggestions(FICTIONAL_CV_TEXT) if s.kind == kind}


def test_extracts_skills_with_canonical_names() -> None:
    skills = by_kind("skill")
    assert {
        "Python",
        "FastAPI",
        "React",
        "TypeScript",
        "PostgreSQL",
        "Docker",
        "Kubernetes",
        "AWS",
    } <= skills


def test_extracts_education_certification_and_languages() -> None:
    assert any("MSc in Computer Science" in text for text in by_kind("education"))
    assert any("AWS Certified" in text for text in by_kind("certification"))
    assert by_kind("language") == {"English", "Spanish"}


def test_every_suggestion_keeps_its_source_line() -> None:
    for suggestion in extract_suggestions(FICTIONAL_CV_TEXT):
        assert suggestion.source_line


def test_never_suggests_location_or_contact_details() -> None:
    everything = " ".join(
        f"{s.text} {s.source_line}" for s in extract_suggestions(FICTIONAL_CV_TEXT)
    )
    assert "Springfield" not in everything
    assert "Freedonia" not in everything
    assert "alex@example.com" not in everything
    assert "7946" not in everything


def test_short_ambiguous_names_are_case_sensitive() -> None:
    texts = {s.text for s in extract_suggestions("We go to the r&d office")}
    assert "Go" not in texts
    assert "R" not in texts
    assert "Go" in {s.text for s in extract_suggestions("Backend services in Go and Rust")}


def test_one_huge_line_is_handled_quickly() -> None:
    import time

    started = time.perf_counter()
    suggestions = extract_suggestions("Python " + "a" * 99_000 + " React")
    assert time.perf_counter() - started < 2
    assert {s.text for s in suggestions} >= {"Python", "React"}
    assert all(len(s.source_line) <= 160 for s in suggestions)
