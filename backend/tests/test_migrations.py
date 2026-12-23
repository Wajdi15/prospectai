from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from prospectai.db.base import Base
from prospectai.db.migrate import (
    alembic_config,
    downgrade,
    downgrade_to_base,
    migration_connection,
    upgrade,
    upgrade_to_head,
)
from prospectai.db.models import Draft, Evidence, Prospect
from prospectai.db.session import create_db_engine


def test_upgrade_matches_models_and_downgrade_works(tmp_path: Path) -> None:
    engine = create_db_engine(tmp_path / "migrations.sqlite3")
    upgrade_to_head(engine)

    with engine.connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        diff = compare_metadata(context, Base.metadata)
    assert diff == [], f"Models and migrations differ: {diff}"

    downgrade_to_base(engine)
    remaining = set(sa.inspect(engine).get_table_names()) - {"alembic_version"}
    assert remaining == set()
    engine.dispose()


def test_upgrade_is_idempotent(tmp_path: Path) -> None:
    engine = create_db_engine(tmp_path / "twice.sqlite3")
    upgrade_to_head(engine)
    upgrade_to_head(engine)
    engine.dispose()


def test_enum_check_constraints_match_models(tmp_path: Path) -> None:
    """Autogenerate does not compare CHECK constraints, so enum values can drift silently."""
    engine = create_db_engine(tmp_path / "enums.sqlite3")
    upgrade_to_head(engine)
    with engine.connect() as connection:
        rows = connection.execute(sa.text("SELECT name, sql FROM sqlite_master WHERE type='table'"))
        table_sql = {name: sql for name, sql in rows}
    checked = 0
    for table in Base.metadata.sorted_tables:
        for column in table.columns:
            if isinstance(column.type, sa.Enum):
                for value in column.type.enums:
                    assert f"'{value}'" in table_sql[table.name], (table.name, column.name, value)
                checked += 1
    assert checked > 10
    engine.dispose()


def test_outreach_migration_keeps_runs_and_reverts(tmp_path: Path) -> None:
    def migrate(action, revision: str) -> None:
        with migration_connection(engine) as connection:
            action(alembic_config(connection), revision)

    engine = create_db_engine(tmp_path / "outreach.sqlite3")
    migrate(command.upgrade, "1d13b41fc693")
    insert = sa.text(
        "INSERT INTO research_runs (mode, agent, status, requested_count, imported_count, "
        "duplicate_count, rejected_count, is_demo, created_at, updated_at) VALUES "
        "('manual', :agent, 'pending', 1, 0, 0, 0, 0, '2026-12-01 00:00:00', "
        "'2026-12-01 00:00:00')"
    )
    with engine.begin() as connection:
        connection.execute(insert, {"agent": "job_hunter"})
    migrate(command.upgrade, "head")
    with engine.begin() as connection:
        connection.execute(insert, {"agent": "email_writer"})
    migrate(command.downgrade, "1d13b41fc693")
    with engine.connect() as connection:
        agents = connection.execute(sa.text("SELECT agent FROM research_runs")).scalars().all()
    assert agents == ["job_hunter"]
    engine.dispose()


def test_resume_tables_upgrade_and_downgrade(tmp_path: Path) -> None:
    def migrate(action, revision: str) -> None:
        with migration_connection(engine) as connection:
            action(alembic_config(connection), revision)

    new_tables = {"fact_entries", "fact_statements", "posting_snapshots", "resumes"}
    engine = create_db_engine(tmp_path / "resumes.sqlite3")
    upgrade_to_head(engine)
    inspector = sa.inspect(engine)
    assert new_tables <= set(inspector.get_table_names())
    assert "resume_id" in {col["name"] for col in inspector.get_columns("activities")}

    with engine.begin() as connection:
        connection.execute(
            sa.text(
                "INSERT INTO research_runs (mode, agent, status, requested_count, imported_count, "
                "duplicate_count, rejected_count, is_demo, created_at, updated_at) VALUES "
                "('manual', 'resume_writer', 'pending', 1, 0, 0, 0, 0, '2026-12-01 00:00:00', "
                "'2026-12-01 00:00:00')"
            )
        )

    migrate(command.downgrade, "26ed68b7dd57")
    with engine.connect() as connection:
        assert connection.execute(sa.text("SELECT count(*) FROM research_runs")).scalar() == 0
    inspector = sa.inspect(engine)
    assert not new_tables & set(inspector.get_table_names())
    assert "resume_id" not in {col["name"] for col in inspector.get_columns("activities")}
    engine.dispose()


def test_upgrade_keeps_research_run_links(tmp_path: Path) -> None:
    """Rebuilding research_runs must not fire ON DELETE SET NULL in the tables that point to it."""
    engine = create_db_engine(tmp_path / "links.sqlite3")
    upgrade(engine, "26ed68b7dd57")
    run_id = 1
    url = "https://jobs.example.com/links"
    with engine.begin() as connection:
        _insert(
            connection, "user_profiles", id=1, display_name="Alex Example",
            target_countries="[]", work_authorization="{}", target_roles="[]",
            target_industries="[]", services_offered="[]", skills="[]", qualifications="[]",
            daily_targets="{}", claude_mode="manual", is_demo=0,
        )  # fmt: skip
        _insert(
            connection, "campaigns", id=1, profile_id=1, name="Links", kind="job",
            status="active", daily_target=0, target_countries="[]", keywords="[]", is_demo=0,
        )  # fmt: skip
        _insert(
            connection, "research_runs", id=run_id, mode="manual", agent="job_hunter",
            status="pending", requested_count=0, imported_count=0, duplicate_count=0,
            rejected_count=0, is_demo=0,
        )  # fmt: skip
        _insert(
            connection, "prospects", id=1, campaign_id=1, kind="job", dedupe_key="links",
            research_run_id=run_id, status="new", eligibility_status="unknown",
            eligibility_reasons="[]", is_demo=0,
        )  # fmt: skip
        _insert(
            connection, "evidence", source_url=url, source_type="official_website",
            retrieved_at="2026-12-01 00:00:00", research_run_id=run_id, prospect_id=1,
            is_demo=0,
        )  # fmt: skip
        _insert(
            connection, "drafts", prospect_id=1, research_run_id=run_id, subject="Hi",
            body="Hello", status="draft", language="en", evidence_ids="[]", is_demo=0,
        )  # fmt: skip

    upgrade(engine, "head")
    with engine.connect() as connection:
        for table in (Prospect.__table__, Evidence.__table__, Draft.__table__):
            linked = connection.execute(sa.select(table.c.research_run_id)).scalars()
            assert linked.all() == [run_id], table.name
        assert connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall() == []
        assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
    engine.dispose()


STAMPS = {"created_at": "2026-12-01 00:00:00", "updated_at": "2026-12-01 00:00:00"}


def _insert(connection: sa.Connection, table: str, **values: Any) -> None:
    """One row written with plain SQL, because the models already have the newer columns."""
    row = {**values, **STAMPS}
    columns = ", ".join(row)
    params = ", ".join(f":{name}" for name in row)
    connection.execute(sa.text(f"INSERT INTO {table} ({columns}) VALUES ({params})"), row)  # noqa: S608


def _job_rows(connection: sa.Connection) -> None:
    """A job prospect with a row in every table that points into the rebuilt ones."""
    url = "https://example.com/jobs/1"
    _insert(
        connection, "user_profiles", id=1, display_name="Alex Example", target_countries="[]",
        work_authorization="{}", target_roles="[]", target_industries="[]",
        services_offered="[]", skills="[]", qualifications="[]",
        daily_targets='{"job": 15, "client": 10, "research": 5}', claude_mode="manual", is_demo=0,
    )  # fmt: skip
    _insert(
        connection, "campaigns", id=1, profile_id=1, name="Jobs", kind="job", status="active",
        daily_target=15, target_countries="[]", keywords="[]", is_demo=0,
    )  # fmt: skip
    _insert(
        connection, "organizations", id=1, name="Example Labs",
        normalized_name="example labs", org_type="company", domain="example.com", is_demo=0,
    )  # fmt: skip
    _insert(
        connection, "contacts", id=1, organization_id=1, full_name="Sam Sample",
        normalized_name="sam sample", is_decision_maker=1, is_demo=0,
    )  # fmt: skip
    _insert(
        connection, "contact_channels", id=1, contact_id=1, organization_id=1,
        channel_type="published_professional_email", value="sam@example.com",
        value_normalized="sam@example.com", source_url=url, is_demo=0,
    )  # fmt: skip
    _insert(
        connection, "opportunities", id=1, organization_id=1, kind="job",
        title="Backend Engineer", remote_policy="remote", url=url, url_normalized=url,
        source_name="test", fingerprint="1" * 64, first_seen_at="2026-12-01 00:00:00",
        last_seen_at="2026-12-01 00:00:00", is_demo=0,
    )  # fmt: skip
    _insert(
        connection, "research_runs", id=1, campaign_id=1, mode="manual", agent="job_hunter",
        status="imported", requested_count=1, imported_count=1, duplicate_count=0,
        rejected_count=0, is_demo=0,
    )  # fmt: skip
    _insert(
        connection, "prospects", id=1, campaign_id=1, kind="job", opportunity_id=1,
        organization_id=1, contact_id=1, research_run_id=1, dedupe_key="one", status="new",
        eligibility_status="unknown", eligibility_reasons="[]", is_demo=0,
    )  # fmt: skip
    _insert(
        connection, "evidence", id=1, source_url=url, source_type="official_website",
        retrieved_at="2026-12-01 00:00:00", research_run_id=1, opportunity_id=1,
        organization_id=1, contact_id=1, contact_channel_id=1, prospect_id=1, is_demo=0,
    )  # fmt: skip
    _insert(
        connection, "drafts", id=1, prospect_id=1, contact_channel_id=1, research_run_id=1,
        subject="Hello", body="Hello Sam", status="draft", language="en", evidence_ids="[1]",
        is_demo=0,
    )  # fmt: skip
    _insert(
        connection, "posting_snapshots", id=1, opportunity_id=1, method="page",
        text="Backend Engineer at Example Labs.", sha256="2" * 64,
        fetched_at="2026-12-01 00:00:00", is_demo=0,
    )  # fmt: skip
    _insert(
        connection, "resumes", id=1, prospect_id=1, snapshot_id=1, version=1, language="en",
        status="draft", selection="{}", requirements="[]", content_version=0, flags="[]",
        is_demo=0,
    )  # fmt: skip
    _insert(
        connection, "activities", id=1, prospect_id=1, campaign_id=1, resume_id=1, kind="note",
        occurred_at="2026-12-01 00:00:00",
    )  # fmt: skip


def _all_rows(engine: sa.Engine) -> dict[str, list[dict[str, Any]]]:
    metadata = sa.MetaData()
    with engine.connect() as connection:
        metadata.reflect(connection)
        return {
            name: [
                dict(row)
                for row in connection.execute(sa.text(f"SELECT * FROM {name} ORDER BY id"))  # noqa: S608
                .mappings()
                .all()
            ]
            for name in metadata.tables
            if name != "alembic_version"
        }


def _assert_kept(before: dict[str, Any], after: dict[str, Any]) -> None:
    for table, rows in before.items():
        assert len(after[table]) == len(rows), table
        for old, new in zip(rows, after[table], strict=True):
            assert {key: new[key] for key in old} == old, table


def test_direct_migration_keeps_existing_rows(tmp_path: Path) -> None:
    engine = create_db_engine(tmp_path / "direct.sqlite3")
    upgrade(engine, "c7825e9c3072")
    with engine.begin() as connection:
        _job_rows(connection)
    before = _all_rows(engine)

    upgrade(engine, "head")
    after = _all_rows(engine)
    _assert_kept(before, after)
    assert after["drafts"][0]["resume_id"] is None
    assert after["drafts"][0]["warnings"] == "[]"
    assert after["organizations"][0]["parent_id"] is None
    with engine.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall() == []
    engine.dispose()


def test_direct_migration_downgrade(tmp_path: Path) -> None:
    engine = create_db_engine(tmp_path / "direct-down.sqlite3")
    upgrade(engine, "c7825e9c3072")
    with engine.begin() as connection:
        _job_rows(connection)
    before = _all_rows(engine)
    upgrade(engine, "head")

    # Everything the new searches leave behind, some of it without any prospect.
    url = "https://startup.example.org"
    with engine.begin() as connection:
        _insert(
            connection, "campaigns", id=2, profile_id=1, name="Startups", kind="startup",
            status="active", daily_target=5, target_countries="[]", keywords="[]", is_demo=0,
        )  # fmt: skip
        _insert(
            connection, "organizations", id=2, name="Sample Group",
            normalized_name="sample group", org_type="research_group", parent_id=1, is_demo=0,
        )  # fmt: skip
        _insert(
            connection, "contact_channels", id=2, organization_id=2,
            channel_type="contact_form", value=url, value_normalized=url, source_url=url,
            is_demo=0,
        )  # fmt: skip
        _insert(
            connection, "research_runs", id=2, campaign_id=2, mode="manual",
            agent="startup_hunter", status="imported", requested_count=5, imported_count=1,
            duplicate_count=0, rejected_count=0, is_demo=0,
        )  # fmt: skip
        _insert(
            connection, "opportunities", id=2, organization_id=2, kind="startup",
            title="New funding", remote_policy="unknown", url=url,
            url_normalized="startup:" + url, source_name="test", fingerprint="3" * 64,
            first_seen_at="2026-12-01 00:00:00", last_seen_at="2026-12-01 00:00:00", is_demo=0,
        )  # fmt: skip
        _insert(
            connection, "posting_snapshots", id=2, opportunity_id=2,
            method="organization_pages", text="Sample Group.", sha256="4" * 64,
            fetched_at="2026-12-01 00:00:00", is_demo=0,
        )  # fmt: skip
        _insert(
            connection, "evidence", id=2, source_url=url, source_type="official_website",
            retrieved_at="2026-12-01 00:00:00", research_run_id=2, opportunity_id=2,
            is_demo=0,
        )  # fmt: skip
        # Evidence of the job organization that the hunter run reported.
        _insert(
            connection, "evidence", id=3, source_url=url, source_type="official_website",
            retrieved_at="2026-12-01 00:00:00", research_run_id=2, organization_id=1,
            is_demo=0,
        )  # fmt: skip
        _insert(
            connection, "prospects", id=2, campaign_id=2, kind="startup", opportunity_id=2,
            organization_id=2, research_run_id=2, dedupe_key="two", status="new",
            eligibility_status="unknown", eligibility_reasons="[]", is_demo=0,
        )  # fmt: skip

    with pytest.raises(RuntimeError) as error:
        downgrade(engine, "c7825e9c3072")
    assert str(error.value) == "Delete startup and professor prospects before downgrading."

    with engine.begin() as connection:
        connection.execute(sa.text("DELETE FROM prospects WHERE id = 2"))
    downgrade(engine, "c7825e9c3072")
    after = _all_rows(engine)
    assert "resume_id" not in after["drafts"][0] and "parent_id" not in after["organizations"][0]
    for table, rows in before.items():
        kept = {row["id"]: row for row in after[table]}
        for row in rows:
            assert kept[row["id"]] == row, table
    assert [row["kind"] for row in after["campaigns"]] == ["job", "mixed"]
    assert [row["id"] for row in after["opportunities"]] == [1]
    assert [row["id"] for row in after["research_runs"]] == [1]
    assert [row["research_run_id"] for row in after["evidence"]] == [1, None]
    upgrade(engine, "head")
    engine.dispose()
