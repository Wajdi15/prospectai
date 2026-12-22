from __future__ import annotations

from prospectai.db.enums import FactKind, ResumeLanguage
from prospectai.db.models import FactEntry
from prospectai.schemas.resume import ResumeContent
from prospectai.services.resume.latex import escape, fill_template, render_blocks, safe_url


def test_special_characters_are_escaped():
    assert escape(r"50% of {x} & $y_1 # \input{/etc/passwd}") == (
        r"50\% of \{x\} \& \$y\_1 \# \textbackslash{}input\{/etc/passwd\}"
    )
    assert escape("a^b~c") == r"a\textasciicircum{}b\textasciitilde{}c"


def test_write18_is_inert():
    out = escape(r"\write18{rm -rf x}")
    assert out == r"\textbackslash{}write18\{rm -rf x\}"


def test_accents_are_kept():
    text = "Génie logiciel \u2013 Über Straße"
    assert escape(text) == text


def test_control_characters_are_removed():
    assert escape("a\x00b\x07c\nd\te\rf") == "abc d e f"


def test_only_http_urls():
    assert safe_url("file:///c:/x") is None
    assert safe_url("javascript:x") is None
    assert safe_url("https://") is None


def test_unsafe_urls_are_refused():
    for url in (
        "https://example.com/}\\input{x}",
        "https://example.com/{",
        "https://example.com/\\}",
        "https://example.com/a b",
        "https://example.com/\u00e9",
        "https://example.com/a^b",
        "https://example.com/a`b",
    ):
        assert safe_url(url) is None, url


def test_accepted_urls_cannot_leave_url_argument():
    out = safe_url("https://example.com/a%20b#top")
    assert out == r"https://example.com/a\%20b\#top"
    wrapped = "\\url{" + out + "}"
    assert wrapped.count("{") == 1 and wrapped.count("}") == 1


def test_line_separators_become_spaces():
    assert escape("a\u2028b\u2029c") == "a b c"


TEX = "head\n% prospectai:begin summary\nold\n% prospectai:end summary\ntail\n"


def test_fill_keeps_text_outside_markers():
    out = fill_template(TEX, {"summary": "new1\nnew2"})
    assert out == "head\n% prospectai:begin summary\nnew1\nnew2\n% prospectai:end summary\ntail\n"
    assert fill_template(TEX, {}) == TEX


def test_fill_keeps_line_endings_and_missing_final_newline():
    tex = TEX.replace("\n", "\r\n").rstrip("\r\n")
    out = fill_template(tex, {"summary": "new1\nnew2"})
    assert out == (
        "head\r\n% prospectai:begin summary\r\nnew1\r\nnew2\r\n% prospectai:end summary\r\ntail"
    )
    assert fill_template(TEX, {"summary": ""}).count("old") == 0


def _fact(entry_id, kind, title, organization=None, dates=None, location=None):
    fact = FactEntry(
        kind=kind, title=title, organization=organization, dates_text=dates, location=location
    )
    fact.id = entry_id
    return fact


def test_entry_fields_come_from_facts_not_content():
    entries = {
        1: _fact(1, FactKind.JOB, "Engineer_1", "Example & Co", "2020 \u2013 2022", None),
        2: _fact(2, FactKind.CERTIFICATION, "Cert", None, None, None),
        3: _fact(3, FactKind.OTHER, "Other"),
    }
    content = ResumeContent.model_validate(
        {
            "summary": {"text": "Builds 100% things", "statement_ids": [1]},
            "entries": [
                {
                    "entry_id": 1,
                    "bullets": [{"text": "Did $x", "statement_ids": [1], "origin": "user"}],
                },
                {"entry_id": 2, "bullets": []},
                {"entry_id": 3, "bullets": []},
                {"entry_id": 9, "bullets": []},
            ],
            "skills": ["Python", "C#"],
        }
    )
    titles = {"summary": "Profile", "experience": "Work_", "education": "Edu"}
    out = render_blocks(
        content,
        entries,
        ResumeLanguage.EN,
        titles,
        ["summary", "experience", "projects", "skills", "education"],
    )
    assert out["summary"] == "\\paSection{Profile}\n\\paSummary{Builds 100\\% things}"
    assert out["experience"] == (
        "\\paSection{Work\\_}\n"
        "\\paEntry{Engineer\\_1}{Example \\& Co}{2020 \u2013 2022}{}\n"
        "\\paItemsBegin\n\\paItem{Did \\$x}\n\\paItemsEnd"
    )
    assert out["projects"] == ""
    assert out["skills"] == "\\paSection{Skills}\n\\paSkills{Python, C\\#}"
    assert out["education"] == "\\paSection{Edu}\n\\paEntry{Cert}{}{}{}"


def test_only_requested_blocks_and_empty_summary():
    out = render_blocks(ResumeContent(), {}, ResumeLanguage.EN, {}, ["summary", "skills"])
    assert out == {"summary": "", "skills": ""}
