"""product master, phase 5: product_lookup_checks (old dump lookup vs Product Master engine, per
Shipment Type). Additive: one new table.

Revision ID: zzzzzzzzzprodmast04
Revises: zzzzzzzzzprodmast03
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzprodmast04"
down_revision = "zzzzzzzzzprodmast03"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "product_lookup_checks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("group_id", sa.String(36), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="running"),
        sa.Column("counts", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("samples", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.Column("by_name", sa.String(255), nullable=False, server_default=""),
    )
    op.create_index("ix_product_lookup_checks_tenant_id", "product_lookup_checks", ["tenant_id"])
    op.create_index("ix_product_lookup_checks_group_id", "product_lookup_checks", ["group_id"])


def downgrade() -> None:
    op.drop_table("product_lookup_checks")
