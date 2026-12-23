from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from prospectai.db.enums import FactKind
from prospectai.db.models import FactEntry, FactStatement
from prospectai.schemas.resume import (
    ContentBullet,
    ContentEntry,
    ContentSummary,
    ResumeContent,
    ResumeResult,
    ResumeTask,
    ResumeTaskOutput,
    TaskEntry,
    TaskFact,
    TaskLimits,
    TaskPosting,
    TaskRequirement,
)
from prospectai.services.resume.checks import check_result, numbers_in, review_content, to_content

TASK_ID = "a1b2c3d4e5f60718293a4b5c6d7e8f90"


def make_task(blocks: list[str] | None = None) -> ResumeTask:
    return ResumeTask(
        task_id=TASK_ID,
        created_at=datetime(2026, 12, 22, tzinfo=UTC),
        resume_id=1,
        content_version=1,
        language="en",
        blocks=blocks or ["summary", "experience", "projects", "skills", "education"],
        limits=TaskLimits(),
        posting=TaskPosting(title="Backend Engineer", excerpt="Python services."),
        requirements=[
            TaskRequirement(id="R1", kind="skill", text="Python"),
            TaskRequirement(id="R2", kind="skill", text="Kubernetes"),
        ],
        entries=[
            TaskEntry(id="E1", kind="job", title="Engineer", dates="2019 - 2021"),
            TaskEntry(id="E2", kind="project", title="Tool", dates=None),
            TaskEntry(id="E3", kind="education", title="BSc"),
        ],
        facts=[
            TaskFact(
                id="F1",
                entry="E1",
                text="Reduced latency by 40% across 1,000 requests with Python.",
                technologies=["Python"],
            ),
            TaskFact(id="F2", entry="E1", text="Led a team of 5 people.", technologies=[]),
            TaskFact(id="F3", entry="E2", text="Built a CLI in Rust.", technologies=["Rust"]),
        ],
        skills=["Python"],
        rules=[],
        id_map={"R1": 11, "R2": 12, "E1": 21, "E2": 22, "E3": 23, "F1": 31, "F2": 32, "F3": 33},
        output=ResumeTaskOutput(result_file="result.json"),
    )


def make_result(**changes) -> ResumeResult:
    data = {
        "format": "prospectai.resume_result.v1",
        "task_id": TASK_ID,
        "status": "ok",
        "summary": {"text": "Engineer who led 5 people.", "facts": ["F2"]},
        "entries": [
            {
                "entry": "E1",
                "bullets": [
                    {"text": "Cut latency by 40% over 1000 requests in Python.", "facts": ["F1"]},
                    {"text": "Led a team of 5 from 2019.", "facts": ["F2"]},
                ],
            },
            {"entry": "E2", "bullets": [{"text": "Built a Rust CLI.", "facts": ["F3"]}]},
        ],
        "skills": ["Python", "rust"],
        "coverage": [
            {"requirement": "R1", "facts": ["F1"], "status": "covered"},
            {"requirement": "R2", "facts": [], "status": "gap"},
        ],
    }
    data.update(changes)
    return ResumeResult.model_validate(data)


def check(result: ResumeResult, task: ResumeTask | None = None) -> list[str]:
    return check_result(result, task or make_task(), {"Python"})


def bullet_result(text: str, facts: list[str] | None = None, entry: str = "E1") -> ResumeResult:
    return make_result(
        summary=None,
        entries=[
            {
                "entry": entry,
                "bullets": [{"text": text, "facts": ["F1"] if facts is None else facts}],
            }
        ],
        skills=[],
        coverage=[],
    )


def has(reasons: list[str], word: str) -> bool:
    return any(word in reason for reason in reasons)


def test_valid_result_passes() -> None:
    assert check(make_result()) == []


def test_valid_french_and_german_results_pass() -> None:
    task = make_task()
    task.facts[0].text = "Latence réduite de 40 % sur 1 000 requêtes avec Python (3,5 s)."
    task.facts[1].text = "Leitete 1.000 Anfragen mit Python."
    fr = bullet_result("Latence réduite de 40% sur 1000 requêtes, 3.5 s, avec Python.")
    de = bullet_result("Leitete 1000 Anfragen mit Python.", ["F2"])
    assert check(fr, task) == []
    assert check(de, task) == []


def test_schema_failure_is_a_validation_error() -> None:
    with pytest.raises(ValidationError):
        make_result(surprise="field")


def test_other_task_id() -> None:
    reasons = check(make_result(task_id="b1b2c3d4e5f60718293a4b5c6d7e8f90"))
    assert has(reasons, "different task")


def test_declined_result_only_checks_task_id() -> None:
    declined = ResumeResult.model_validate(
        {
            "format": "prospectai.resume_result.v1",
            "task_id": TASK_ID,
            "status": "declined",
            "decline_reason": "Nothing fits.",
        }
    )
    assert check(declined) == []


def test_unknown_ids() -> None:
    assert has(check(bullet_result("Did things.", ["F9"])), "unknown fact F9")
    assert has(check(bullet_result("Did things.", entry="E9")), "unknown entry E9")
    summary = make_result(summary={"text": "Hi.", "facts": ["F8"]})
    assert has(check(summary), "unknown fact F8")
    cover = make_result(coverage=[{"requirement": "R7", "facts": ["F7"], "status": "partial"}])
    reasons = check(cover)
    assert has(reasons, "unknown requirement R7") and has(reasons, "unknown fact F7")


def test_entry_not_in_blocks() -> None:
    task = make_task(["summary", "projects", "skills"])
    assert has(check(bullet_result("Cut latency by 40% in Python."), task), "not in the template")


def test_summary_and_skills_need_their_blocks() -> None:
    task = make_task(["experience", "projects"])
    reasons = check(make_result(), task)
    assert has(reasons, "no summary block") and has(reasons, "no skills block")


def test_entry_twice() -> None:
    result = make_result(
        entries=[
            {"entry": "E1", "bullets": [{"text": "Led 5 people.", "facts": ["F2"]}]},
            {"entry": "E1", "bullets": [{"text": "Led 5 people.", "facts": ["F2"]}]},
        ]
    )
    assert has(check(result), "more than once")


def test_uncited_bullet_and_summary() -> None:
    assert has(check(bullet_result("Did things.", [])), "cites no fact")
    assert has(
        check(make_result(summary={"text": "Hi.", "facts": []})), "The summary cites no fact"
    )


def test_fact_of_another_entry() -> None:
    assert has(check(bullet_result("Built a CLI.", ["F3"])), "another entry")


def test_invented_number() -> None:
    assert has(check(bullet_result("Cut latency by 45% in Python.")), "number 45%")
    assert has(check(make_result(summary={"text": "Led 6 people.", "facts": ["F2"]})), "number 6")


def test_summary_numbers_do_not_include_dates() -> None:
    summary = make_result(summary={"text": "Led 5 people since 2019.", "facts": ["F2"]})
    assert has(check(summary), "number 2019")


def test_years_from_entry_dates_are_allowed() -> None:
    assert check(bullet_result("Led 5 people from 2019 to 2021.", ["F2"])) == []
    assert has(check(bullet_result("Led 5 people in 2018.", ["F2"])), "number 2018")


def test_invented_technology() -> None:
    assert has(check(bullet_result("Cut latency with Python and Kubernetes.")), "kubernetes")
    summary = make_result(summary={"text": "Led 5 people in Go.", "facts": ["F2"]})
    assert has(check(summary), "names go")


def test_technology_of_fact_technologies_is_allowed() -> None:
    task = make_task()
    task.facts[1].technologies = ["Go"]
    assert check(bullet_result("Led 5 people in Go.", ["F2"]), task) == []


def test_skill_not_approved() -> None:
    assert has(check(make_result(skills=["Python", "Haskell"])), "Skill 'Haskell'")


@pytest.mark.parametrize(
    ("text", "word"),
    [
        ("Email alex@example.com about Python.", "email"),
        ("Call +44 20 7946 0123 about Python.", "phone"),
        ("See https://example.com for Python.", "URL"),
        ("See www.example.com for Python.", "URL"),
        ("Cut latency [metric] in Python.", "placeholder"),
        ("Cut latency {{metric}} in Python.", "placeholder"),
        ("Cut latency <metric> in Python.", "placeholder"),
        ("TODO cut latency in Python.", "placeholder"),
        ("xxx cut latency in Python.", "placeholder"),
        ("Lorem ipsum in Python.", "placeholder"),
        ("Cut latency\\n in Python.", "backslash"),
    ],
)
def test_forbidden_content(text: str, word: str) -> None:
    assert has(check(bullet_result(text)), word)


def test_forbidden_content_in_summary_and_skills() -> None:
    assert has(
        check(make_result(summary={"text": "Mail alex@example.com", "facts": ["F2"]})), "email"
    )
    task = make_task()
    task.facts[0].technologies = ["https://example.com"]
    assert has(check(make_result(skills=["https://example.com"]), task), "URL")


def test_limits() -> None:
    long_bullet = "Led 5 people. " * 20
    assert has(check(bullet_result(long_bullet, ["F2"])), "220 characters")
    seven = make_result(
        entries=[
            {"entry": "E1", "bullets": [{"text": "Led 5 people.", "facts": ["F2"]}] * 7},
        ]
    )
    assert has(check(seven), "more than 6 bullets")
    long_summary = make_result(summary={"text": "Led 5 people. " * 40, "facts": ["F2"]})
    assert has(check(long_summary), "400 characters")
    task = make_task()
    task.skills = []
    many = [f"Skill{i}" for i in range(21)]
    assert has(check_result(make_result(skills=many), task, set(many)), "more than 20 skills")


def test_french_and_german_number_formats_match() -> None:  # Review focus 1
    assert numbers_in("réduit de 3,5 s sur 1 000 requêtes (40 %)") == numbers_in(
        "cut 3.5 s over 1000 requests (40%)"
    )
    assert numbers_in("1.000 Anfragen") == {"1000"}


def test_number_normalization_details() -> None:
    assert numbers_in("1\u202f000\u00a0000 users") == {"1000000"}
    assert numbers_in("1,000.5 and 5k, 2M, 10+ in 2021") == {"1000.5", "5k", "2M", "10+", "2021"}
    assert numbers_in("version 1.2.3, 5 10") == {"1.2.3", "5", "10"}


def test_to_content_maps_ids() -> None:
    content = to_content(make_result(), make_task())
    assert content.summary is not None
    assert content.summary.statement_ids == [32] and content.summary.origin == "claude"
    # The degree the result left out is kept, without bullets, while education is shown.
    assert [e.entry_id for e in content.entries] == [21, 22, 23]
    assert content.entries[2].bullets == []
    assert [e.entry_id for e in to_content(make_result(), make_task(), {21, 22}).entries] == [
        21,
        22,
    ]
    no_school = make_task(["summary", "experience", "projects", "skills"])
    assert [e.entry_id for e in to_content(make_result(), no_school).entries] == [21, 22]
    assert content.entries[0].bullets[0].statement_ids == [31]
    assert content.entries[0].bullets[0].origin == "claude"
    assert content.skills == ["Python", "rust"]
    assert content.coverage[1] == {"requirement_id": 12, "statement_ids": [], "status": "gap"}


def statement(
    statement_id: int, text: str, technologies: list[str], entry_id: int = 5
) -> FactStatement:
    item = FactStatement(text=text, technologies=technologies, entry_id=entry_id)
    item.id = statement_id
    return item


def job(entry_id: int = 5, dates: str | None = "2019 - 2021") -> FactEntry:
    item = FactEntry(kind=FactKind.JOB, title="Engineer", dates_text=dates)
    item.id = entry_id
    return item


def review(content: ResumeContent, statements: dict, entries: dict | None = None, blocks=None):
    entries = {5: job()} if entries is None else entries
    blocks = blocks or ["summary", "experience", "education"]
    return review_content(content, entries, statements, names={5: "Engineer"}, blocks=blocks)


def test_review_flags_unbacked_text_and_refuses_it_in_claude_text() -> None:
    statements = {1: statement(1, "Cut latency by 40% in Python.", ["Python"])}
    content = ResumeContent(
        entries=[
            ContentEntry(
                entry_id=5,
                bullets=[
                    ContentBullet(
                        text="Cut latency by 90% with Rust.", statement_ids=[1], origin="user"
                    ),
                    ContentBullet(
                        text="Cut latency by 40% in Python.", statement_ids=[1], origin="user"
                    ),
                    ContentBullet(text="Invented 99 with Go.", statement_ids=[1], origin="claude"),
                    ContentBullet(text="Since 2019 in Python.", statement_ids=[1], origin="claude"),
                ],
            )
        ]
    )
    result = review(content, statements)
    assert result.flags == [
        {"entry_id": 5, "bullet_index": 0, "kind": "number", "value": "90%"},
        {"entry_id": 5, "bullet_index": 0, "kind": "technology", "value": "Rust"},
        {"entry_id": 5, "bullet_index": 2, "kind": "number", "value": "99"},
        {"entry_id": 5, "bullet_index": 2, "kind": "technology", "value": "Go"},
    ]
    # The entry's dates back "2019"; only Claude's text that the facts no longer back refuses.
    assert result.problems == ["'Engineer', bullet 3: its facts no longer contain 99, Go."]


def test_review_flags_stale_facts_and_unshowable_entries() -> None:
    statements = {1: statement(1, "Cut latency by 40% in Python.", ["Python"])}
    content = ResumeContent(
        summary=ContentSummary(text="Cut latency by 40%.", statement_ids=[1, 7], origin="claude"),
        entries=[
            ContentEntry(
                entry_id=5,
                bullets=[ContentBullet(text="Cut latency.", statement_ids=[7], origin="user")],
            ),
            ContentEntry(entry_id=6, bullets=[]),
        ],
    )
    result = review(content, statements)
    assert {"kind": "stale_fact", "entry_id": None, "bullet_index": None, "value": 7} in (
        result.flags
    )
    assert {"kind": "stale_fact", "entry_id": 5, "bullet_index": 0, "value": 7} in result.flags
    assert {"kind": "stale_fact", "entry_id": 6, "bullet_index": None, "value": 6} in result.flags
    assert result.problems == [
        "The summary: a fact it cites was removed or rejected.",
        "'Engineer', bullet 1: a fact it cites was removed or rejected.",
        "Entry 6: this fact was removed or rejected.",
    ]
    project = FactEntry(kind=FactKind.PROJECT, title="Tool")
    project.id = 5
    unshown = review(
        ResumeContent(entries=[ContentEntry(entry_id=5, bullets=[])]), {}, {5: project}
    )
    assert unshown.problems == [
        "'Engineer' (project) has no block in your template. Remove it or change its kind."
    ]


# --- fix round 1 -------------------------------------------------------------------------------


def test_numbers_glued_after_separators_are_found() -> None:
    assert numbers_in("cut by .75 s") == {"75"}
    assert numbers_in("teams,5 projects") == {"5"}
    assert numbers_in("version 1.2") == {"1.2"}


def test_magnitude_suffixes_are_compared() -> None:
    assert numbers_in("5K users") == numbers_in("5k users") == {"5k"}
    assert numbers_in("5m users") == numbers_in("5 million users") == numbers_in("5M") == {"5M"}
    assert numbers_in("2 Mrd. Euro") == numbers_in("2 milliards") == numbers_in("2bn") == {"2B"}
    assert numbers_in("3 Millionen") == numbers_in("3 Mio") == {"3M"}
    assert numbers_in("4 thousand") == numbers_in("4 milliers") == {"4k"}
    assert numbers_in("a 5 m wall, 5 mm gap, 5 meters") == {"5"}
    assert has(check(bullet_result("Led 5 million people.", ["F2"])), "number 5M")


@pytest.mark.parametrize(
    "text",
    [
        "Cut latency with Kuber\u200bnetes in Python.",
        "Cut latency with Kubern\u0435tes in Python.",
        "Email alex\u200b@example.com about Python.",
        "Cut latency\u00adin Python.",
        "Cut latency\u202ein Python.",
    ],
)
def test_invisible_and_mixed_script_text_is_rejected(text: str) -> None:
    assert check(bullet_result(text))


def test_homoglyph_technology_is_found_after_normalization() -> None:
    reasons = check(bullet_result("Cut latency with \uff2bubernetes in Python."))
    assert has(reasons, "kubernetes")
    assert has(check(bullet_result("Cut latency with Kubern\u0435tes in Python.")), "mixes Latin")
    assert has(check(bullet_result("Cut\u200b latency in Python.")), "invisible")


def test_non_latin_text_is_not_rejected_as_such() -> None:
    task = make_task()
    task.facts[0].text = "Снизил задержку на 40% в Python."
    assert check(bullet_result("Снизил задержку на 40% в Python."), task) == []


@pytest.mark.parametrize(
    "text",
    [
        "See github.com/alex-example for Python.",
        "See linkedin.com/in/alex for Python.",
        "See example.org for Python.",
        "See Example.COM for Python.",
        "Mail mailto:alex for Python.",
        "Get ftp://files for Python.",
    ],
)
def test_wider_urls_are_rejected(text: str) -> None:
    assert has(check(bullet_result(text)), "URL")


@pytest.mark.parametrize(
    "text",
    ["Used Node.js with Python.", "Used ASP.NET with Python.", "Used React.js/Node.js and Python."],
)
def test_framework_names_are_not_urls(text: str) -> None:
    assert not has(check(bullet_result(text)), "URL")


def test_national_phone_numbers_are_rejected() -> None:
    assert has(check(bullet_result("Call 555-123-4567 about Python.")), "phone")
    assert has(check(bullet_result("Call (020) 7946 0123 about Python.")), "phone")
    assert has(check(bullet_result("Call 020 7946 0123 about Python.")), "phone")


def test_grouped_numbers_are_not_phone_numbers() -> None:
    task = make_task()
    task.facts[1].text = "Handled 1 000 000 and 10 000 000 requests and 100 000 000 rows."
    result = bullet_result(
        "Handled 1 000 000 and 10 000 000 requests and 100 000 000 rows.", ["F2"]
    )
    assert check(result, task) == []


def test_other_entries_are_not_in_the_template() -> None:
    task = make_task()
    task.entries.append(TaskEntry(id="E4", kind="other", title="Hobby"))
    task.facts.append(TaskFact(id="F4", entry="E4", text="Built 3 boats."))
    result = bullet_result("Built 3 boats.", ["F4"], entry="E4")
    assert has(check(result, task), "not in the template")


def test_coverage_rules() -> None:
    def cover(*rows: dict) -> list[str]:
        return check(make_result(coverage=list(rows)))

    assert has(cover({"requirement": "R1", "facts": [], "status": "covered"}), "cites no fact")
    assert has(cover({"requirement": "R1", "facts": [], "status": "partial"}), "cites no fact")
    assert has(cover({"requirement": "R2", "facts": ["F1"], "status": "gap"}), "a gap but cites")
    twice = cover(
        {"requirement": "R1", "facts": ["F1"], "status": "covered"},
        {"requirement": "R1", "facts": ["F1"], "status": "partial"},
    )
    assert has(twice, "more than once")
