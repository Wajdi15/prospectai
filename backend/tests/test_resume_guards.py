"""Guards from the final review: demo isolation, stale facts, the review gate and build races."""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.enums import ResearchMode
from prospectai.db.models import FactEntry, FactStatement, Resume
from prospectai.schemas.resume import ResumeContent
from prospectai.services.resume.resumes import ResumeError, import_writer_result, start_resume
from prospectai.services.resume.review import build_review_task
from prospectai.services.resume.writer import build_resume_task, create_writer_run, resume_task
from prospectai.services.robots import RobotsCache
from tests.conftest import FakeWeb
from tests.test_resumes import NOW, POSTING, URL, result_for


def _demo_ids(session: Session) -> tuple[set[int], set[int]]:
    entries = set(session.scalars(sa.select(FactEntry.id).where(FactEntry.is_demo.is_(True))))
    statements = set(
        session.scalars(sa.select(FactStatement.id).where(FactStatement.is_demo.is_(True)))
    )
    return entries, statements


# --- C1: demo facts never reach a real résumé, real facts never reach a demo one -------------


def test_demo_facts_stay_out_of_real_resumes(
    resume_ready, onboarded: TestClient, session: Session, app_paths, fake_web: FakeWeb
) -> None:
    assert onboarded.post("/api/research/demo").status_code == 201
    session.expire_all()
    demo_entries, demo_statements = _demo_ids(session)
    assert demo_entries and demo_statements

    fake_web.add(URL, text=POSTING)
    http = fake_web.client()
    real = start_resume(
        session, app_paths, http, RobotsCache(http), resume_ready.prospect_id, now=NOW
    )
    assert not real.is_demo
    assert real.selection["statement_ids"]
    assert not set(real.selection["entry_ids"]) & demo_entries
    assert not set(real.selection["statement_ids"]) & demo_statements

    run = create_writer_run(session, app_paths, real, ResearchMode.MANUAL)
    task = resume_task(run)
    assert not {task.id_map[entry.id] for entry in task.entries} & demo_entries
    assert not {task.id_map[fact.id] for fact in task.facts} & demo_statements
    assert "PostgreSQL" not in task.skills  # a technology only the demo facts have
    with pytest.raises(ResumeError, match="Skill 'PostgreSQL'"):
        import_writer_result(session, run, result_for(run, skills=["PostgreSQL"]))


def test_demo_resume_uses_only_demo_facts(
    resume_ready, onboarded: TestClient, session: Session, app_paths
) -> None:
    assert onboarded.post("/api/research/demo").status_code == 201
    session.expire_all()
    demo_entries, demo_statements = _demo_ids(session)
    demo = session.scalars(sa.select(Resume).where(Resume.is_demo.is_(True))).one()
    real_statement = resume_ready.selection["statement_ids"][0]
    demo.selection = {
        "entry_ids": [*demo.selection["entry_ids"], resume_ready.selection["entry_ids"][0]],
        "statement_ids": [*demo.selection["statement_ids"], real_statement],
    }
    content = ResumeContent.model_validate(demo.content)
    content.entries[0].bullets[0].statement_ids.append(real_statement)
    demo.content = content.model_dump()
    session.commit()

    task = build_resume_task(session, app_paths, demo)
    assert {task.id_map[entry.id] for entry in task.entries} <= demo_entries
    assert {task.id_map[fact.id] for fact in task.facts} <= demo_statements
    review = build_review_task(session, demo)
    texts = [fact.text for bullet in review.bullets for fact in bullet.facts]
    assert texts and session.get(FactStatement, real_statement).text not in texts


def test_fact_output_marks_demo_facts(onboarded: TestClient) -> None:
    assert onboarded.post("/api/research/demo").status_code == 201
    facts = onboarded.get("/api/facts").json()
    demo = [entry for entry in facts if entry["is_demo"]]
    assert demo and all(s["is_demo"] for entry in demo for s in entry["statements"])
