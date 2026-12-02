"""Returnable packaging: per-customer defaults for the crate rows' own fields.

New table only - nothing existing is touched, and a customer with no rows in it behaves
exactly as before.

Revision ID: n6returnable01
Revises: n5skilltest01
Create Date: 2026-12-02
"""

import sqlalchemy as sa
from alembic import op

revision = "n6returnable01"
down_revision = "n5skilltest01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "returnable_row_defaults",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("group_id", sa.String(length=36), nullable=False),
        sa.Column("label_name", sa.String(length=100), nullable=False),
        sa.Column("value_pattern", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["group_id"], ["template_groups.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("group_id", "label_name", name="uq_returnable_row_defaults_field"),
    )
    op.create_index("ix_returnable_row_defaults_tenant_id", "returnable_row_defaults", ["tenant_id"])
    op.create_index("ix_returnable_row_defaults_group_id", "returnable_row_defaults", ["group_id"])


def downgrade() -> None:
    op.drop_index("ix_returnable_row_defaults_group_id", table_name="returnable_row_defaults")
    op.drop_index("ix_returnable_row_defaults_tenant_id", table_name="returnable_row_defaults")
    op.drop_table("returnable_row_defaults")
