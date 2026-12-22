from __future__ import annotations

import pytest
from pydantic import ValidationError
from sqlalchemy.orm import Session

from prospectai.db.enums import FactKind, FactSource, FactStatus
from prospectai.db.models import UserProfile
from prospectai.schemas.facts import EntryIn, EntryUpdate, StatementIn, StatementUpdate
from prospectai.services.cv_extraction import find_skills
from prospectai.services.resume import facts


@pytest.fixture
def profile(session: Session) -> UserProfile:
    profile = UserProfile(display_name="Alex Example", skills=["Rust"])
    session.add(profile)
    session.commit()
    return profile


def suggestion(**overrides) -> facts.SuggestedEntry:
    values = dict(
        kind=FactKind.JOB,
        title="Backend Engineer",
        organization="Example GmbH",
        source=FactSource.CV,
        source_ref=None,
        statements=[facts.SuggestedStatement("Built APIs with FastAPI", "- Built APIs")],
    )
    values.update(overrides)
    return facts.SuggestedEntry(**values)


def test_suggestions_are_added_once(session, profile):
    first = facts.add_suggestions(session, profile, [suggestion(statements=[])])
    second = facts.add_suggestions(session, profile, [suggestion(statements=[])])
    assert (first.entries_added, first.skipped) == (1, 0)
    assert (second.entries_added, second.skipped) == (0, 1)


def test_rejected_suggestion_is_not_suggested_again(session, profile):
    facts.add_suggestions(session, profile, [suggestion()])
    from prospectai.db.models import FactEntry, FactStatement

    row = session.query(FactEntry).one()
    stmt = session.query(FactStatement).one()
    facts.set_status(session, stmt, FactStatus.REJECTED)
    report = facts.add_suggestions(session, profile, [suggestion()])
    assert report.statements_added == 0 and report.entries_added == 0
    facts.set_status(session, row, FactStatus.REJECTED)
    report = facts.add_suggestions(
        session,
        profile,
        [suggestion(statements=[facts.SuggestedStatement("Something new")])],
    )
    assert report.statements_added == 0
    assert session.query(FactEntry).one().status == FactStatus.REJECTED


def test_reimport_never_changes_an_edited_fact(session, profile):
    from prospectai.db.models import FactStatement

    facts.add_suggestions(session, profile, [suggestion()])
    stmt = session.query(FactStatement).one()
    facts.update_statement(session, stmt, StatementUpdate(text="Designed APIs with FastAPI"))
    facts.add_suggestions(session, profile, [suggestion()])
    session.refresh(stmt)
    assert stmt.text == "Designed APIs with FastAPI"
    assert stmt.edited is True


def test_only_approved_statements_of_approved_entries_are_usable(session, profile):
    from prospectai.db.models import FactEntry, FactStatement

    facts.add_suggestions(session, profile, [suggestion()])
    stmt = session.query(FactStatement).one()
    facts.set_status(session, stmt, FactStatus.APPROVED)
    assert facts.approved_statements(session, profile.id, demo=False) == []
    facts.set_status(session, session.query(FactEntry).one(), FactStatus.APPROVED)
    usable = facts.approved_statements(session, profile.id, demo=False)
    assert [s.id for s in usable] == [stmt.id]
    assert usable[0].entry.title == "Backend Engineer"
    assert "fastapi" in facts.approved_skills(session, profile, demo=False)
    assert "rust" in facts.approved_skills(session, profile, demo=False)


def test_technologies_are_detected_from_text(session, profile):
    entry = facts.add_entry(session, profile, EntryIn(kind=FactKind.PROJECT, title="Side project"))
    stmt = facts.add_statement(
        session, entry, StatementIn(text="Built APIs with FastAPI and PostgreSQL")
    )
    assert stmt.technologies == ["FastAPI", "PostgreSQL"]
    assert stmt.status == FactStatus.APPROVED and entry.status == FactStatus.APPROVED


def test_statement_text_limit():
    with pytest.raises(ValidationError):
        StatementIn(text="x" * 501)
    with pytest.raises(ValidationError):
        EntryUpdate(url="ftp://example.com")


def test_duplicate_entry_and_key_normalization(session, profile):
    facts.add_entry(
        session, profile, EntryIn(kind=FactKind.JOB, title="Développeur", organization="Ex.")
    )
    with pytest.raises(facts.FactError):
        facts.add_entry(
            session, profile, EntryIn(kind=FactKind.JOB, title="developpeur!", organization="ex")
        )


def test_find_skills_order():
    assert find_skills("PostgreSQL then FastAPI, fastapi again") == ["PostgreSQL", "FastAPI"]


def _rows(session):
    from prospectai.db.models import FactEntry, FactStatement

    return session.query(FactEntry).all(), session.query(FactStatement).all()


def test_reimport_after_editing_a_statement_adds_no_duplicate(session, profile):
    facts.add_suggestions(session, profile, [suggestion()])
    _, statements = _rows(session)
    facts.update_statement(session, statements[0], StatementUpdate(text="Designed APIs"))
    report = facts.add_suggestions(session, profile, [suggestion()])
    _, statements = _rows(session)
    assert report.statements_added == 0
    assert [s.text for s in statements] == ["Designed APIs"]


def test_reimport_after_editing_an_entry_adds_no_duplicate(session, profile):
    facts.add_suggestions(session, profile, [suggestion()])
    entries, _ = _rows(session)
    facts.update_entry(session, entries[0], EntryUpdate(title="Senior Backend Engineer"))
    facts.add_suggestions(session, profile, [suggestion()])
    entries, statements = _rows(session)
    assert [e.title for e in entries] == ["Senior Backend Engineer"]
    assert len(statements) == 1


def test_rejection_survives_an_edit_and_reimport(session, profile):
    facts.add_suggestions(session, profile, [suggestion()])
    _, statements = _rows(session)
    facts.set_status(session, statements[0], FactStatus.REJECTED)
    facts.update_statement(session, statements[0], StatementUpdate(text="Something else"))
    facts.add_suggestions(session, profile, [suggestion()])
    _, statements = _rows(session)
    assert len(statements) == 1 and statements[0].status == FactStatus.REJECTED


def test_importer_data_is_sanitized(session, profile):
    item = suggestion(
        title="T" * 300,
        url="javascript:alert(1)",
        technologies=["FastAPI", "not-a-skill", "FastAPI"],
        statements=[],
    )
    facts.add_suggestions(session, profile, [item])
    entries, _ = _rows(session)
    assert entries[0].url is None
    assert entries[0].technologies == ["FastAPI"]
    assert len(entries[0].title) == 200
