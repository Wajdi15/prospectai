"""outreach

Revision ID: 26ed68b7dd57
Revises: 1d13b41fc693
Create Date: 2026-12-21 22:44:02.352013
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from prospectai.db.base import UTCDateTime

revision: str = "26ed68b7dd57"
down_revision: str | None = "1d13b41fc693"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_AGENTS = (
    "job_hunter",
    "client_hunter",
    "research_hunter",
    "company_researcher",
    "prospect_reviewer",
)
NEW_AGENTS = (*OLD_AGENTS, "email_writer")


def _agent_check(values: tuple[str, ...]) -> str:
    return "agent IN (" + ", ".join(f"'{value}'" for value in values) + ")"


def upgrade() -> None:
    # Enum values live in a CHECK constraint, which autogenerate does not compare.
    with op.batch_alter_table("research_runs", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_research_runs_research_agent"), type_="check")
        batch_op.create_check_constraint("research_agent", _agent_check(NEW_AGENTS))

    with op.batch_alter_table("drafts", schema=None) as batch_op:
        batch_op.add_column(sa.Column("research_run_id", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column(
                "origin",
                sa.Enum(
                    "template",
                    "claude",
                    name="draft_origin",
                    native_enum=False,
                    create_constraint=True,
                    length=40,
                ),
                server_default="template",
                nullable=False,
            )
        )
        batch_op.add_column(
            sa.Column(
                "purpose",
                sa.Enum(
                    "application",
                    "client",
                    name="outreach_purpose",
                    native_enum=False,
                    create_constraint=True,
                    length=40,
                ),
                server_default="application",
                nullable=False,
            )
        )
        batch_op.add_column(
            sa.Column("recipient", sa.String(length=2048), server_default="", nullable=False)
        )
        batch_op.add_column(sa.Column("recipient_name", sa.String(length=200), nullable=True))
        batch_op.add_column(
            sa.Column("requirements", sa.JSON(), server_default="[]", nullable=False)
        )
        batch_op.add_column(sa.Column("approved_at", UTCDateTime(), nullable=True))
        batch_op.add_column(sa.Column("exported_at", UTCDateTime(), nullable=True))
        batch_op.add_column(sa.Column("sent_at", UTCDateTime(), nullable=True))
        batch_op.create_index(batch_op.f("ix_drafts_research_run_id"), ["research_run_id"])
        batch_op.create_index(batch_op.f("ix_drafts_sent_at"), ["sent_at"])
        batch_op.create_foreign_key(
            batch_op.f("fk_drafts_research_run_id_research_runs"),
            "research_runs",
            ["research_run_id"],
            ["id"],
            ondelete="SET NULL",
        )

    with op.batch_alter_table("prospects", schema=None) as batch_op:
        batch_op.add_column(sa.Column("eligibility_checked_at", UTCDateTime(), nullable=True))
        batch_op.add_column(sa.Column("follow_up_at", UTCDateTime(), nullable=True))
        batch_op.create_index(batch_op.f("ix_prospects_follow_up_at"), ["follow_up_at"])

    with op.batch_alter_table("user_profiles", schema=None) as batch_op:
        batch_op.add_column(sa.Column("signature", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("postal_address", sa.String(length=300), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("user_profiles", schema=None) as batch_op:
        batch_op.drop_column("postal_address")
        batch_op.drop_column("signature")

    with op.batch_alter_table("prospects", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_prospects_follow_up_at"))
        batch_op.drop_column("follow_up_at")
        batch_op.drop_column("eligibility_checked_at")

    with op.batch_alter_table("drafts", schema=None) as batch_op:
        batch_op.drop_constraint(
            batch_op.f("fk_drafts_research_run_id_research_runs"), type_="foreignkey"
        )
        batch_op.drop_index(batch_op.f("ix_drafts_sent_at"))
        batch_op.drop_index(batch_op.f("ix_drafts_research_run_id"))
        batch_op.drop_constraint(op.f("ck_drafts_outreach_purpose"), type_="check")
        batch_op.drop_constraint(op.f("ck_drafts_draft_origin"), type_="check")
        for column in (
            "sent_at",
            "exported_at",
            "approved_at",
            "requirements",
            "recipient_name",
            "recipient",
            "purpose",
            "origin",
            "research_run_id",
        ):
            batch_op.drop_column(column)

    # Email Writer runs cannot exist under the old constraint.
    op.execute("DELETE FROM research_runs WHERE agent = 'email_writer'")
    with op.batch_alter_table("research_runs", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_research_runs_research_agent"), type_="check")
        batch_op.create_check_constraint("research_agent", _agent_check(OLD_AGENTS))
