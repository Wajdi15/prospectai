# ruff: noqa: RUF001
from datetime import UTC, datetime

import pytest

from prospectai.db.enums import FactKind, FactSource
from prospectai.services.resume.facts import FactError
from prospectai.services.resume.import_cv import split_cv
from prospectai.services.resume.import_github import (
    GITHUB_API,
    GithubError,
    GithubLimitError,
    import_repositories,
    list_repositories,
)
from prospectai.services.resume.import_portfolio import split_portfolio

ENGLISH_CV = """Alex Example
alex@example.com | +44 20 7946 0001
linkedin.com/in/alex-example

Experience
Backend Engineer at Example Labs  2021 – Present
• Built the billing API in Python and FastAPI.
- Cut deployment time from 40 to 8 minutes.

Education
BSc Computer Science | Example University  2015 - 2018
* Graduated with first-class honours.
"""


def test_english_cv_is_split_into_entries_and_statements():
    entries = split_cv(ENGLISH_CV)
    assert [e.kind for e in entries] == [FactKind.JOB, FactKind.EDUCATION]
    job = entries[0]
    assert job.title == "Backend Engineer"
    assert job.organization == "Example Labs"
    assert job.dates_text == "2021 – Present"
    assert job.source == FactSource.CV
    assert [s.text for s in job.statements] == [
        "Built the billing API in Python and FastAPI.",
        "Cut deployment time from 40 to 8 minutes.",
    ]
    edu = entries[1]
    assert edu.title == "BSc Computer Science"
    assert edu.organization == "Example University"
    assert edu.dates_text == "2015 - 2018"
    assert len(edu.statements) == 1


def test_french_and_german_headings_and_dates():
    text = """EXPÉRIENCE PROFESSIONNELLE
Développeur @ Exemple SARL 03/2022 - aujourd'hui
• Développé une API.
Projets
Outil interne | Exemple SARL  Jan 2023 – Present
Berufserfahrung
Entwicklerin | Beispiel GmbH seit 2022
- Pflege der Datenbank.
Studium
Informatik - Beispiel Universität 2020 – heute
Ausbildung
Zertifikate
Cloud Practitioner | Example Cloud 2021–2023
"""
    entries = split_cv(text)
    assert [(e.kind, e.dates_text) for e in entries] == [
        (FactKind.JOB, "03/2022 - aujourd'hui"),
        (FactKind.PROJECT, "Jan 2023 – Present"),
        (FactKind.JOB, "seit 2022"),
        (FactKind.EDUCATION, "2020 – heute"),
        (FactKind.CERTIFICATION, "2021–2023"),
    ]
    assert entries[0].title == "Développeur"
    assert entries[0].organization == "Exemple SARL"
    assert entries[2].title == "Entwicklerin"
    assert entries[2].organization == "Beispiel GmbH"
    assert entries[0].statements[0].text == "Développé une API."


def test_pdf_bullet_glyphs_are_recognized():
    glyphs = ["\uf0b7", "◦", "o ", "➢", "▪", "●", "1. "]
    lines = ["Experience", "Engineer at Example Labs 2020 – 2022"]
    lines += [f"{g}Did thing number {i}" for i, g in enumerate(glyphs)]
    entries = split_cv("\n".join(lines))
    assert len(entries) == 1
    assert [s.text for s in entries[0].statements] == [f"Did thing number {i}" for i in range(7)]


def test_contact_lines_are_skipped():
    text = (
        ENGLISH_CV
        + "\nProjects\nTool 2022 – 2023\n- Mail alex@example.com\n- Call +44 20 7946 0001\n"
    )
    text += "- See https://example.com/tool\n- github.com/alex-example/tool\n- Real bullet\n"
    entries = split_cv(text)
    dump = repr(entries)
    for secret in ("alex@example.com", "7946", "linkedin.com", "https://", "github.com/"):
        assert secret not in dump
    assert [s.text for s in entries[-1].statements] == ["Real bullet"]


def test_every_suggestion_keeps_its_line():
    entries = split_cv(ENGLISH_CV)
    assert entries[0].source_ref == "Backend Engineer at Example Labs  2021 – Present"
    assert (
        entries[0].statements[0].source_excerpt == "• Built the billing API in Python and FastAPI."
    )
    for entry in entries:
        assert entry.source_ref and entry.source_ref in ENGLISH_CV
        for statement in entry.statements:
            assert statement.source_excerpt in ENGLISH_CV


def test_other_headings_end_the_section():
    text = "Experience\nEngineer at Example Labs 2020 – 2022\n- One\nSkills\n- Python\n"
    entries = split_cv(text)
    assert [s.text for s in entries[0].statements] == ["One"]


def test_location_line_under_an_entry_is_its_location():
    text = (
        "Experience\nEngineer at Example Labs 2020 – 2022\nBerlin, Germany\n- One\n"
        "QA at Sample GmbH 2018 – 2020\n- Two\n"
    )
    first, second = split_cv(text)
    assert first.location == "Berlin, Germany"
    assert [s.text for s in first.statements] == ["One"]
    assert second.title == "QA"
    assert [s.text for s in second.statements] == ["Two"]


def test_wrapped_bullet_with_short_tail_is_one_statement():
    text = (
        "Experience\nEngineer at Example Labs 2020 – 2022\n"
        "- Reduced deploy time by 80% across\nthree teams\n- Two\n"
        "QA at Sample GmbH 2018 – 2020\n- Three\n"
    )
    first, second = split_cv(text)
    assert [s.text for s in first.statements] == [
        "Reduced deploy time by 80% across three teams",
        "Two",
    ]
    assert first.statements[0].source_excerpt == "- Reduced deploy time by 80% across three teams"
    assert [s.text for s in second.statements] == ["Three"]


def test_title_line_followed_by_date_only_line():
    text = "Experience\nEngineer at Example Labs\n2020 – 2022\n- One\n"
    (entry,) = split_cv(text)
    assert (entry.title, entry.organization) == ("Engineer", "Example Labs")
    assert entry.dates_text == "2020 – 2022"
    assert entry.source_ref == "Engineer at Example Labs 2020 – 2022"
    assert [s.text for s in entry.statements] == ["One"]


def test_date_only_line_without_title_is_ignored():
    assert split_cv("Experience\n2020 – 2022\n- One\n") == []


def test_unknown_short_line_does_not_drop_later_entries():
    text = (
        "Experience\nEngineer at Example Labs 2020 – 2022\nRemote\n- One\n"
        "Open source work\nQA at Sample GmbH 2018 – 2020\n- Two\n"
    )
    entries = split_cv(text)
    assert [e.title for e in entries] == ["Engineer", "QA"]
    assert [s.text for e in entries for s in e.statements] == ["One Open source work", "Two"]


def test_skills_heading_ends_the_section():
    text = "Experience\nEngineer at Example Labs 2020 – 2022\n- One\nSkills\nPython\n- FastAPI\n"
    (entry,) = split_cv(text)
    assert [s.text for s in entry.statements] == ["One"]


def test_decomposed_heading_still_matches():
    text = "Expe\u0301rience professionnelle\nDéveloppeur @ Exemple SARL 2020 – 2022\n- Un\n"
    (entry,) = split_cv(text)
    assert entry.kind == FactKind.JOB
    assert entry.statements[0].text == "Un"


# --- GitHub import ---

GH_USER = "alex-example"
REPOS_URL = f"{GITHUB_API}/users/{GH_USER}/repos"


def _repo(name, **extra):
    return {
        "name": name,
        "html_url": f"https://github.com/alex-example/{name}",
        "description": extra.pop("description", None),
        "language": extra.pop("language", None),
        "topics": extra.pop("topics", []),
        "fork": extra.pop("fork", False),
        "archived": extra.pop("archived", False),
        "created_at": extra.pop("created_at", "2022-03-01T10:00:00Z"),
        "pushed_at": extra.pop("pushed_at", "2024-05-02T10:00:00Z"),
    }


def _readme(name):
    return f"{GITHUB_API}/repos/alex-example/{name}/readme"


def test_lists_own_repositories_and_marks_forks(fake_web):
    fake_web.add(
        REPOS_URL,
        json_body=[_repo("demo", language="Python"), _repo("copy", fork=True, archived=True)],
        headers={"X-RateLimit-Remaining": "58", "X-RateLimit-Reset": "1767225600"},
    )
    repos, allowance = list_repositories(fake_web.client(), "alex-example")
    assert [r.name for r in repos] == ["demo", "copy"]
    assert [(r.fork, r.archived) for r in repos] == [(False, False), (True, True)]
    assert repos[0].created_at == datetime(2022, 3, 1, 10, tzinfo=UTC)
    assert allowance.remaining == 58
    assert allowance.reset_at == datetime(2026, 1, 1, tzinfo=UTC)
    assert "per_page=100" in fake_web.urls()[0] and "type=owner" in fake_web.urls()[0]
    assert fake_web.requests[0].headers["accept"] == "application/vnd.github+json"


def test_listing_reads_at_most_three_pages(fake_web):
    fake_web.add(REPOS_URL, json_body=[_repo(f"r{i}") for i in range(100)])
    repos, _ = list_repositories(fake_web.client(), "alex-example")
    assert len(repos) == 300
    assert len(fake_web.urls()) == 3


def test_import_builds_projects_from_readme(fake_web):
    fake_web.add(
        REPOS_URL,
        json_body=[
            _repo("demo", description="Log tool", language="Python", topics=["fastapi", "zzz"]),
            _repo("other"),
        ],
    )
    fake_web.add(
        _readme("demo"),
        text="# Demo\n\n![b](x.png)\n\nA **small** tool for [parsing](x) logs.\n\nMore",
    )
    entries, _ = import_repositories(fake_web.client(), "alex-example", ["demo", "missing"])
    assert len(entries) == 1
    entry = entries[0]
    assert (entry.kind, entry.source) == (FactKind.PROJECT, FactSource.GITHUB)
    assert entry.title == "demo"
    assert entry.url == entry.source_ref == "https://github.com/alex-example/demo"
    assert entry.dates_text == "2022 – 2024"
    assert "Python" in entry.technologies and "FastAPI" in entry.technologies
    assert [s.text for s in entry.statements] == [
        "Log tool",
        "A small tool for parsing logs.",
    ]
    assert not any("missing" in u for u in fake_web.urls())


def test_missing_readme_still_builds_the_entry(fake_web):
    fake_web.add(
        REPOS_URL,
        json_body=[_repo("demo", description="Log tool", pushed_at="2022-12-01T00:00:00Z")],
    )
    entries, _ = import_repositories(fake_web.client(), "alex-example", ["demo"])
    assert entries[0].dates_text == "2022"
    assert [s.text for s in entries[0].statements] == ["Log tool"]


def test_stops_when_allowance_is_used(fake_web):
    fake_web.add(REPOS_URL, json_body=[_repo("one"), _repo("two")])
    fake_web.add(
        _readme("one"),
        text="Hello there.",
        headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1767225600"},
    )
    fake_web.add(_readme("two"), text="Never read.")
    with pytest.raises(GithubLimitError) as info:
        import_repositories(fake_web.client(), "alex-example", ["one", "two"])
    assert info.value.reset_at == datetime(2026, 1, 1, tzinfo=UTC)
    assert [e.title for e in info.value.entries] == ["one"]
    assert not any("/two/" in u for u in fake_web.urls())


def test_rate_limited_response_raises_limit_error(fake_web):
    fake_web.add(
        REPOS_URL,
        status=403,
        json_body={"message": "rate limit"},
        headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1767225600"},
    )
    with pytest.raises(GithubLimitError):
        list_repositories(fake_web.client(), "alex-example")


def test_unknown_user_and_server_errors(fake_web):
    with pytest.raises(GithubError, match="GitHub user not found"):
        list_repositories(fake_web.client(), "alex-example")
    fake_web.add(REPOS_URL, status=500, text="boom")
    with pytest.raises(GithubError):
        list_repositories(fake_web.client(), "alex-example")


@pytest.mark.parametrize("name", ["../x", "-bad", "a" * 40, "", "a/b"])
def test_invalid_username_is_refused(fake_web, name):
    with pytest.raises(GithubError):
        list_repositories(fake_web.client(), name)
    with pytest.raises(GithubError):
        import_repositories(fake_web.client(), name, ["x"])
    assert fake_web.urls() == []


def test_only_github_api_is_called(fake_web):
    fake_web.add(REPOS_URL, json_body=[_repo("demo")])
    fake_web.add(_readme("demo"), text="Hi.")
    import_repositories(fake_web.client(), "alex-example", ["demo"])
    assert fake_web.urls()
    assert all(u.startswith("https://api.github.com/") for u in fake_web.urls())


def test_readme_is_capped(fake_web):
    fake_web.add(REPOS_URL, json_body=[_repo("demo", description="Log tool")])
    fake_web.add(_readme("demo"), text="x" * (64 * 1024 + 10))
    entries, _ = import_repositories(fake_web.client(), "alex-example", ["demo"])
    assert [s.text for s in entries[0].statements] == ["Log tool"]


def test_long_readme_paragraph_is_cut_at_a_word(fake_web):
    fake_web.add(REPOS_URL, json_body=[_repo("demo")])
    fake_web.add(_readme("demo"), text=("word " * 200) + "\n\nnext")
    entries, _ = import_repositories(fake_web.client(), "alex-example", ["demo"])
    text = entries[0].statements[0].text
    assert len(text) <= 500 and text.endswith("word")


def test_oversized_listing_is_a_github_error(fake_web):
    fake_web.add(REPOS_URL, text="[" + " " * 2_100_000 + "]", content_type="application/json")
    with pytest.raises(GithubError, match="too much data"):
        list_repositories(fake_web.client(), GH_USER)


# --- Portfolio paste ---

PORTFOLIO_URL = "https://example.com/work"


def test_title_and_description_blocks_become_projects():
    text = "Example Tracker\nA web app that tracks example orders.\n\nHome\n\nContact"
    (entry,) = split_portfolio(text, PORTFOLIO_URL)
    assert (entry.kind, entry.source, entry.source_ref) == (
        FactKind.PROJECT,
        FactSource.PORTFOLIO,
        PORTFOLIO_URL,
    )
    assert entry.title == "Example Tracker"
    assert [(s.text, s.source_excerpt) for s in entry.statements] == [
        ("A web app that tracks example orders.", "A web app that tracks example orders.")
    ]


def test_block_lines_are_joined_and_whitespace_collapsed():
    text = "Example Tracker\r\nA web   app\r\n  that tracks orders.\r\n\r\nNext\r\nSome text."
    entries = split_portfolio(text, PORTFOLIO_URL)
    assert [e.title for e in entries] == ["Example Tracker", "Next"]
    assert entries[0].statements[0].text == "A web app that tracks orders."


def test_long_statement_is_cut_at_500_characters():
    text = "Example Tracker\n" + "word " * 300
    (entry,) = split_portfolio(text, PORTFOLIO_URL)
    assert len(entry.statements[0].text) == 500
    assert entry.statements[0].source_excerpt == entry.statements[0].text


def test_title_over_80_characters_or_ending_in_full_stop_is_ignored():
    long_title = "x" * 81
    text = f"{long_title}\nBody text.\n\nDone.\nBody text.\n\nFine\nBody text."
    assert [e.title for e in split_portfolio(text, PORTFOLIO_URL)] == ["Fine"]


@pytest.mark.parametrize("url", ["javascript:alert(1)", "ftp://example.com/x", "example.com", ""])
def test_url_must_be_http(url):
    with pytest.raises(FactError):
        split_portfolio("Example Tracker\nBody text.", url)


def test_paste_limit():
    assert split_portfolio("a" * (50 * 1024), PORTFOLIO_URL) == []
    with pytest.raises(FactError):
        split_portfolio("a" * (50 * 1024 + 1), PORTFOLIO_URL)


# --- Contact details never become facts ---


def test_portfolio_contact_block_is_dropped():
    text = (
        "Example Tracker\nA web app that tracks example orders.\n\n"
        "Contact\nWrite to alex@example.com\nor call +44 20 7946 0123\n\n"
        "Get in touch\nmailto:alex@example.com\n\n"
        "Parcel Board\nA board for parcels. Phone 020 7946 0123 for a demo.\nBuilt with Python."
    )
    entries = split_portfolio(text, PORTFOLIO_URL)
    assert [entry.title for entry in entries] == ["Example Tracker", "Parcel Board"]
    assert [s.text for s in entries[1].statements] == ["Built with Python."]
    for secret in ("alex@example.com", "7946", "mailto"):
        assert secret not in repr(entries)


def test_readme_contact_lines_are_dropped(fake_web):
    fake_web.add(REPOS_URL, json_body=[_repo("demo", description="Mail alex@example.com")])
    fake_web.add(
        _readme("demo"),
        text="# Demo\n\nQuestions: alex@example.com\n\nA tool for example logs.\n"
        "See linkedin.com/in/alex-example for more.",
    )
    (entry,), _ = import_repositories(fake_web.client(), "alex-example", ["demo"])
    assert [s.text for s in entry.statements] == ["A tool for example logs."]
    for secret in ("alex@example.com", "linkedin"):
        assert secret not in repr(entry)


def test_cv_national_phone_lines_are_dropped():
    text = ENGLISH_CV + "\nProjects\nTool 2022 – 2023\n- Call 020 7946 0123\n- Real bullet\n"
    entries = split_cv(text)
    assert "7946" not in repr(entries)
    assert [s.text for s in entries[-1].statements] == ["Real bullet"]
