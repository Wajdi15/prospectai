from __future__ import annotations

from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from prospectai.db.base import Base
from prospectai.db.migrate import alembic_config, downgrade_to_base, upgrade_to_head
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
        with engine.begin() as connection:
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
        with engine.begin() as connection:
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
