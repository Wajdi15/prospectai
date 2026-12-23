"""Alembic environment.

Uses the connection passed by prospectai.db.migrate when available. Otherwise
(plain `alembic` CLI from backend/) it opens the database in the configured data root.
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from alembic import context

from prospectai.db import models  # noqa: F401  (registers tables on the metadata)
from prospectai.db.base import Base, UTCDateTime

target_metadata = Base.metadata


def render_item(type_: str, obj: Any, autogen_context: Any) -> str | bool:
    # Render the UTC wrapper as a plain DateTime so migrations do not import app code.
    if type_ == "type" and isinstance(obj, UTCDateTime):
        return "sa.DateTime()"
    return False


def _configure(connection: sa.Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=True,
        compare_type=True,
        render_item=render_item,
    )


def run_migrations_online() -> None:
    connection = context.config.attributes.get("connection")
    if connection is not None:
        _configure(connection)
        with context.begin_transaction():
            context.run_migrations()
        return

    from prospectai.config import Settings
    from prospectai.db.migrate import migration_connection
    from prospectai.db.session import create_db_engine
    from prospectai.paths import resolve_paths

    paths = resolve_paths(Settings.from_env())
    paths.ensure()
    engine = create_db_engine(paths.database_file)
    # Foreign keys off while tables are rebuilt, then checked (see migration_connection).
    with migration_connection(engine) as conn:
        _configure(conn)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    raise SystemExit("Offline SQL generation is not supported; run migrations online.")
run_migrations_online()
