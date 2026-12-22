"""resumes

Revision ID: c7825e9c3072
Revises: 26ed68b7dd57
Create Date: 2026-12-22 07:47:59.499084
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c7825e9c3072"
down_revision: str | None = "26ed68b7dd57"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_AGENTS = (
    "job_hunter",
    "client_hunter",
    "research_hunter",
    "company_researcher",
    "prospect_reviewer",
    "email_writer",
)
NEW_AGENTS = (*OLD_AGENTS, "resume_writer", "resume_reviewer")
OLD_KINDS = (
    "created",
    "status_change",
    "note",
    "application_submitted",
    "message_sent_manually",
    "reply_received",
    "interview",
    "follow_up_due",
)
NEW_KINDS = (*OLD_KINDS, "resume_prepared")


def _check(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{value}'" for value in values) + ")"


def upgrade() -> None:
    # Enum values live in CHECK constraints, which autogenerate does not compare.
    with op.batch_alter_table("research_runs", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_research_runs_research_agent"), type_="check")
        batch_op.create_check_constraint("research_agent", _check("agent", NEW_AGENTS))
    with op.batch_alter_table("activities", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_activities_activity_kind"), type_="check")
        batch_op.create_check_constraint("activity_kind", _check("kind", NEW_KINDS))

    op.create_table(
        "fact_entries",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("profile_id", sa.Integer(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "job",
                "project",
                "education",
                "certification",
                "other",
                name="fact_kind",
                native_enum=False,
                create_constraint=True,
                length=40,
            ),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("organization", sa.String(length=200), nullable=True),
        sa.Column("location", sa.String(length=120), nullable=True),
        sa.Column("dates_text", sa.String(length=80), nullable=True),
        sa.Column("url", sa.String(length=2048), nullable=True),
        sa.Column("technologies", sa.JSON(), nullable=False),
        sa.Column(
            "source",
            sa.Enum(
                "cv",
                "github",
                "portfolio",
                "manual",
                name="fact_source",
                native_enum=False,
                create_constraint=True,
                length=40,
            ),
            nullable=False,
        ),
        sa.Column("source_ref", sa.String(length=2048), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "suggested",
                "approved",
                "rejected",
                name="fact_status",
                native_enum=False,
                create_constraint=True,
                length=40,
            ),
            nullable=False,
        ),
        sa.Column("edited", sa.Boolean(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=500), nullable=False),
        sa.Column("is_demo", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["user_profiles.id"],
            name=op.f("fk_fact_entries_profile_id_user_profiles"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fact_entries")),
        sa.UniqueConstraint("profile_id", "key", name=op.f("uq_fact_entries_profile_id_key")),
    )
    with op.batch_alter_table("fact_entries", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_fact_entries_profile_id"), ["profile_id"], unique=False
        )

    op.create_table(
        "fact_statements",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("entry_id", sa.Integer(), nullable=False),
        sa.Column("text", sa.String(length=500), nullable=False),
        sa.Column("technologies", sa.JSON(), nullable=False),
        sa.Column(
            "source",
            sa.Enum(
                "cv",
                "github",
                "portfolio",
                "manual",
                name="fact_source",
                native_enum=False,
                create_constraint=True,
                length=40,
            ),
            nullable=False,
        ),
        sa.Column("source_ref", sa.String(length=2048), nullable=True),
        sa.Column("source_excerpt", sa.String(length=500), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "suggested",
                "approved",
                "rejected",
                name="fact_status",
                native_enum=False,
                create_constraint=True,
                length=40,
            ),
            nullable=False,
        ),
        sa.Column("edited", sa.Boolean(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=500), nullable=False),
        sa.Column("is_demo", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["entry_id"],
            ["fact_entries.id"],
            name=op.f("fk_fact_statements_entry_id_fact_entries"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fact_statements")),
        sa.UniqueConstraint("entry_id", "key", name=op.f("uq_fact_statements_entry_id_key")),
    )
    with op.batch_alter_table("fact_statements", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_fact_statements_entry_id"), ["entry_id"], unique=False)

    op.create_table(
        "posting_snapshots",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("opportunity_id", sa.Integer(), nullable=False),
        sa.Column(
            "method",
            sa.Enum(
                "page",
                "stored",
                name="snapshot_method",
                native_enum=False,
                create_constraint=True,
                length=40,
            ),
            nullable=False,
        ),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("fetched_at", sa.DateTime(), nullable=False),
        sa.Column("confirmed_open_at", sa.DateTime(), nullable=True),
        sa.Column(
            "language",
            sa.Enum(
                "en",
                "fr",
                "de",
                name="resume_language",
                native_enum=False,
                create_constraint=True,
                length=40,
            ),
            nullable=True,
        ),
        sa.Column("is_demo", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["opportunity_id"],
            ["opportunities.id"],
            name=op.f("fk_posting_snapshots_opportunity_id_opportunities"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_posting_snapshots")),
    )
    with op.batch_alter_table("posting_snapshots", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_posting_snapshots_opportunity_id"), ["opportunity_id"], unique=False
        )

    op.create_table(
        "resumes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("prospect_id", sa.Integer(), nullable=False),
        sa.Column("snapshot_id", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column(
            "language",
            sa.Enum(
                "en",
                "fr",
                "de",
                name="resume_language",
                native_enum=False,
                create_constraint=True,
                length=40,
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "draft",
                "approved",
                "prepared",
                "discarded",
                name="resume_status",
                native_enum=False,
                create_constraint=True,
                length=40,
            ),
            nullable=False,
        ),
        sa.Column("selection", sa.JSON(), nullable=False),
        sa.Column("requirements", sa.JSON(), nullable=False),
        sa.Column("content", sa.JSON(), nullable=True),
        sa.Column("writer_run_id", sa.Integer(), nullable=True),
        sa.Column("reviewer_run_id", sa.Integer(), nullable=True),
        sa.Column("writer_task_id", sa.String(length=32), nullable=True),
        sa.Column("content_version", sa.Integer(), nullable=False),
        sa.Column("review", sa.JSON(), nullable=True),
        sa.Column("flags", sa.JSON(), nullable=False),
        sa.Column("tex_sha256", sa.String(length=64), nullable=True),
        sa.Column("pdf_pages", sa.Integer(), nullable=True),
        sa.Column("prepared_at", sa.DateTime(), nullable=True),
        sa.Column("is_demo", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["prospect_id"],
            ["prospects.id"],
            name=op.f("fk_resumes_prospect_id_prospects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reviewer_run_id"],
            ["research_runs.id"],
            name=op.f("fk_resumes_reviewer_run_id_research_runs"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["snapshot_id"],
            ["posting_snapshots.id"],
            name=op.f("fk_resumes_snapshot_id_posting_snapshots"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["writer_run_id"],
            ["research_runs.id"],
            name=op.f("fk_resumes_writer_run_id_research_runs"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_resumes")),
        sa.UniqueConstraint("prospect_id", "version", name=op.f("uq_resumes_prospect_id_version")),
    )
    with op.batch_alter_table("resumes", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_resumes_prospect_id"), ["prospect_id"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_resumes_reviewer_run_id"), ["reviewer_run_id"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_resumes_snapshot_id"), ["snapshot_id"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_resumes_writer_run_id"), ["writer_run_id"], unique=False
        )

    with op.batch_alter_table("activities", schema=None) as batch_op:
        batch_op.add_column(sa.Column("resume_id", sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f("ix_activities_resume_id"), ["resume_id"], unique=False)
        batch_op.create_foreign_key(
            batch_op.f("fk_activities_resume_id_resumes"),
            "resumes",
            ["resume_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    with op.batch_alter_table("activities", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("fk_activities_resume_id_resumes"), type_="foreignkey")
        batch_op.drop_index(batch_op.f("ix_activities_resume_id"))
        batch_op.drop_column("resume_id")

    with op.batch_alter_table("resumes", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_resumes_writer_run_id"))
        batch_op.drop_index(batch_op.f("ix_resumes_snapshot_id"))
        batch_op.drop_index(batch_op.f("ix_resumes_reviewer_run_id"))
        batch_op.drop_index(batch_op.f("ix_resumes_prospect_id"))

    op.drop_table("resumes")
    with op.batch_alter_table("posting_snapshots", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_posting_snapshots_opportunity_id"))

    op.drop_table("posting_snapshots")
    with op.batch_alter_table("fact_statements", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_fact_statements_entry_id"))

    op.drop_table("fact_statements")
    with op.batch_alter_table("fact_entries", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_fact_entries_profile_id"))

    op.drop_table("fact_entries")

    # Rows using the new enum values cannot exist under the old constraints.
    op.execute("DELETE FROM activities WHERE kind = 'resume_prepared'")
    op.execute("DELETE FROM research_runs WHERE agent IN ('resume_writer', 'resume_reviewer')")
    with op.batch_alter_table("activities", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_activities_activity_kind"), type_="check")
        batch_op.create_check_constraint("activity_kind", _check("kind", OLD_KINDS))
    with op.batch_alter_table("research_runs", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_research_runs_research_agent"), type_="check")
        batch_op.create_check_constraint("research_agent", _check("agent", OLD_AGENTS))
