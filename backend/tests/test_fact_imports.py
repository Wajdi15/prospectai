# ruff: noqa: RUF001
from prospectai.db.enums import FactKind, FactSource
from prospectai.services.resume.import_cv import split_cv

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
