"""Run Alembic migrations from code (used at startup, by the CLI and by tests)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.config import Config

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"


class MigrationError(RuntimeError):
    pass


def alembic_config(connection: sa.Connection | None = None) -> Config:
    config = Config()
    # ConfigParser interpolation treats "%" as special.
    config.set_main_option("script_location", str(MIGRATIONS_DIR).replace("%", "%%"))
    if connection is not None:
        config.attributes["connection"] = connection
    return config


@contextmanager
def migration_connection(engine: sa.Engine) -> Iterator[sa.Connection]:
    """A connection in one transaction, with foreign key enforcement off while it runs.

    SQLite rebuilds a table in batch mode by copying it and dropping the old one. With foreign
    keys on, the drop deletes every row first and fires ON DELETE actions in the tables that
    point to it (research_run_id would become NULL everywhere). The pragma is a no-op inside a
    transaction, so it is set before the transaction begins. After the migration the foreign
    keys are checked, and any broken reference stops it.
    """
    with engine.connect() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        connection.commit()
        try:
            with connection.begin():
                yield connection
                broken = connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
                if broken:
                    tables = sorted({str(row[0]) for row in broken})
                    raise MigrationError(
                        "The migration left broken references in: " + ", ".join(tables)
                    )
        finally:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.commit()


def upgrade(engine: sa.Engine, revision: str = "head") -> None:
    with migration_connection(engine) as connection:
        command.upgrade(alembic_config(connection), revision)


def downgrade(engine: sa.Engine, revision: str = "base") -> None:
    with migration_connection(engine) as connection:
        command.downgrade(alembic_config(connection), revision)


def upgrade_to_head(engine: sa.Engine) -> None:
    upgrade(engine, "head")


def downgrade_to_base(engine: sa.Engine) -> None:
    downgrade(engine, "base")
