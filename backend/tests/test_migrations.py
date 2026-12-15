from __future__ import annotations

from pathlib import Path

import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from prospectai.db.base import Base
from prospectai.db.migrate import downgrade_to_base, upgrade_to_head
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
