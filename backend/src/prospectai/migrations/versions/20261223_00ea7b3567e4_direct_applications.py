"""direct applications

Revision ID: 00ea7b3567e4
Revises: c7825e9c3072
Create Date: 2026-12-23 16:27:57.347266
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "00ea7b3567e4"
down_revision: str | None = "c7825e9c3072"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_PROSPECT_KINDS = ("job", "client", "research")
NEW_PROSPECT_KINDS = (*OLD_PROSPECT_KINDS, "startup", "professor")
OLD_CAMPAIGN_KINDS = (*OLD_PROSPECT_KINDS, "mixed")
NEW_CAMPAIGN_KINDS = (*NEW_PROSPECT_KINDS, "mixed")
OLD_AGENTS = (
    "job_hunter",
    "client_hunter",
    "research_hunter",
    "company_researcher",
    "prospect_reviewer",
    "email_writer",
    "resume_writer",
    "resume_reviewer",
)
NEW_AGENTS = (*OLD_AGENTS, "startup_hunter", "professor_hunter")
OLD_ORG_TYPES = (
    "company",
    "university",
    "research_institute",
    "public_body",
    "nonprofit",
    "other",
)
NEW_ORG_TYPES = (*OLD_ORG_TYPES, "research_group")
OLD_CHANNEL_TYPES = (
    "published_professional_email",
    "published_organizational_email",
    "verified_email",
    "unverified_email",
    "application_url",
    "business_phone",
)
NEW_CHANNEL_TYPES = (*OLD_CHANNEL_TYPES, "contact_form")
OLD_METHODS = ("page", "stored")
NEW_METHODS = (*OLD_METHODS, "organization_pages")


def _check(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{value}'" for value in values) + ")"


def _replace_check(batch_op, table: str, name: str, column: str, values: tuple[str, ...]) -> None:
    batch_op.drop_constraint(op.f(f"ck_{table}_{name}"), type_="check")
    batch_op.create_check_constraint(name, _check(column, values))


def upgrade() -> None:
    # Enum values live in CHECK constraints, which autogenerate does not compare.
    with op.batch_alter_table("campaigns", schema=None) as batch_op:
        _replace_check(batch_op, "campaigns", "campaign_kind", "kind", NEW_CAMPAIGN_KINDS)

    with op.batch_alter_table("research_runs", schema=None) as batch_op:
        _replace_check(batch_op, "research_runs", "research_agent", "agent", NEW_AGENTS)

    with op.batch_alter_table("contact_channels", schema=None) as batch_op:
        _replace_check(
            batch_op, "contact_channels", "channel_type", "channel_type", NEW_CHANNEL_TYPES
        )

    with op.batch_alter_table("posting_snapshots", schema=None) as batch_op:
        _replace_check(batch_op, "posting_snapshots", "snapshot_method", "method", NEW_METHODS)

    with op.batch_alter_table("organizations", schema=None) as batch_op:
        _replace_check(batch_op, "organizations", "organization_type", "org_type", NEW_ORG_TYPES)
        batch_op.add_column(sa.Column("parent_id", sa.Integer(), nullable=True))
        batch_op.create_unique_constraint(
            batch_op.f("uq_organizations_parent_id_normalized_name"),
            ["parent_id", "normalized_name"],
        )
        batch_op.create_foreign_key(
            batch_op.f("fk_organizations_parent_id_organizations"),
            "organizations",
            ["parent_id"],
            ["id"],
            ondelete="SET NULL",
        )

    with op.batch_alter_table("opportunities", schema=None) as batch_op:
        _replace_check(batch_op, "opportunities", "prospect_kind", "kind", NEW_PROSPECT_KINDS)
        batch_op.add_column(sa.Column("signal", sa.JSON(), nullable=True))
        batch_op.add_column(
            sa.Column(
                "application_policy",
                sa.Enum(
                    "email_ok",
                    "page_only",
                    "no_unsolicited",
                    name="application_policy",
                    native_enum=False,
                    create_constraint=True,
                    length=40,
                ),
                nullable=True,
            )
        )
        batch_op.add_column(sa.Column("application_policy_quote", sa.Text(), nullable=True))

    with op.batch_alter_table("prospects", schema=None) as batch_op:
        _replace_check(batch_op, "prospects", "prospect_kind", "kind", NEW_PROSPECT_KINDS)
        batch_op.add_column(sa.Column("direct_request", sa.JSON(), nullable=True))

    with op.batch_alter_table("drafts", schema=None) as batch_op:
        batch_op.add_column(sa.Column("resume_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("warnings", sa.JSON(), server_default="[]", nullable=False))
        batch_op.create_index(batch_op.f("ix_drafts_resume_id"), ["resume_id"], unique=False)
        batch_op.create_foreign_key(
            batch_op.f("fk_drafts_resume_id_resumes"),
            "resumes",
            ["resume_id"],
            ["id"],
            ondelete="SET NULL",
        )


def _remove_new_values() -> None:
    """Make every row fit the old constraints.

    Foreign keys are off while migrating, so nothing cascades: references to deleted rows are
    cleared here. Rows that can be kept under an older value are changed, not deleted.
    """
    opportunities = "SELECT id FROM opportunities WHERE kind IN ('startup', 'professor')"
    runs = "SELECT id FROM research_runs WHERE agent IN ('startup_hunter', 'professor_hunter')"

    # S608: the statements are built from the two constants above only.
    # Evidence keeps its other subjects and is deleted only when it would have none.
    op.execute(
        f"DELETE FROM evidence WHERE opportunity_id IN ({opportunities}) "  # noqa: S608
        "AND organization_id IS NULL AND contact_id IS NULL "
        "AND contact_channel_id IS NULL AND prospect_id IS NULL"
    )
    op.execute(
        f"UPDATE evidence SET opportunity_id = NULL WHERE opportunity_id IN ({opportunities})"  # noqa: S608
    )
    op.execute(f"DELETE FROM posting_snapshots WHERE opportunity_id IN ({opportunities})")  # noqa: S608
    op.execute("DELETE FROM opportunities WHERE kind IN ('startup', 'professor')")

    for table in ("evidence", "prospects", "drafts"):
        clear = f"UPDATE {table} SET research_run_id = NULL WHERE research_run_id IN ({runs})"  # noqa: S608
        op.execute(clear)
    op.execute("DELETE FROM research_runs WHERE agent IN ('startup_hunter', 'professor_hunter')")

    op.execute("UPDATE campaigns SET kind = 'mixed' WHERE kind IN ('startup', 'professor')")
    op.execute("UPDATE organizations SET org_type = 'other' WHERE org_type = 'research_group'")
    op.execute(
        "UPDATE contact_channels SET channel_type = 'application_url' "
        "WHERE channel_type = 'contact_form'"
    )
    op.execute("UPDATE posting_snapshots SET method = 'page' WHERE method = 'organization_pages'")
    # The older profile model refuses targets it does not know.
    op.execute(
        "UPDATE user_profiles SET daily_targets = "
        "json_remove(daily_targets, '$.startup', '$.professor') "
        "WHERE json_extract(daily_targets, '$.startup') IS NOT NULL "
        "OR json_extract(daily_targets, '$.professor') IS NOT NULL"
    )


def downgrade() -> None:
    # Prospects hold the user's own work (status, notes, drafts), so they are never deleted here.
    direct = op.get_bind().execute(
        sa.text("SELECT count(*) FROM prospects WHERE kind IN ('startup', 'professor')")
    )
    if direct.scalar():
        raise RuntimeError("Delete startup and professor prospects before downgrading.")
    _remove_new_values()

    with op.batch_alter_table("drafts", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("fk_drafts_resume_id_resumes"), type_="foreignkey")
        batch_op.drop_index(batch_op.f("ix_drafts_resume_id"))
        batch_op.drop_column("warnings")
        batch_op.drop_column("resume_id")

    with op.batch_alter_table("prospects", schema=None) as batch_op:
        batch_op.drop_column("direct_request")
        _replace_check(batch_op, "prospects", "prospect_kind", "kind", OLD_PROSPECT_KINDS)

    with op.batch_alter_table("opportunities", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_opportunities_application_policy"), type_="check")
        batch_op.drop_column("application_policy_quote")
        batch_op.drop_column("application_policy")
        batch_op.drop_column("signal")
        _replace_check(batch_op, "opportunities", "prospect_kind", "kind", OLD_PROSPECT_KINDS)

    with op.batch_alter_table("organizations", schema=None) as batch_op:
        batch_op.drop_constraint(
            batch_op.f("fk_organizations_parent_id_organizations"), type_="foreignkey"
        )
        batch_op.drop_constraint(
            batch_op.f("uq_organizations_parent_id_normalized_name"), type_="unique"
        )
        batch_op.drop_column("parent_id")
        _replace_check(batch_op, "organizations", "organization_type", "org_type", OLD_ORG_TYPES)

    with op.batch_alter_table("posting_snapshots", schema=None) as batch_op:
        _replace_check(batch_op, "posting_snapshots", "snapshot_method", "method", OLD_METHODS)

    with op.batch_alter_table("contact_channels", schema=None) as batch_op:
        _replace_check(
            batch_op, "contact_channels", "channel_type", "channel_type", OLD_CHANNEL_TYPES
        )

    with op.batch_alter_table("research_runs", schema=None) as batch_op:
        _replace_check(batch_op, "research_runs", "research_agent", "agent", OLD_AGENTS)

    with op.batch_alter_table("campaigns", schema=None) as batch_op:
        _replace_check(batch_op, "campaigns", "campaign_kind", "kind", OLD_CAMPAIGN_KINDS)
