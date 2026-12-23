"""Add-on usage billing: addon_usage (one row per Ex-Bond ERP entry / Bond Documents pack), the
customer's add-on choice + start date + rates on tenant_billing_configs, and the two invoice lines.

Revision ID: zzzzzzzzzaddonbill01
Revises: zzzzzzzzzprodorder01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzaddonbill01"
down_revision = "zzzzzzzzzprodorder01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "addon_usage",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("ref", sa.String(64), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("kind", "ref", name="uq_addon_usage_kind_ref"),
    )
    op.create_index("ix_addon_usage_tenant_id", "addon_usage", ["tenant_id"])
    op.create_index("ix_addon_usage_used_at", "addon_usage", ["used_at"])
    op.add_column("tenant_billing_configs", sa.Column("addon_billing", sa.String(10), nullable=False, server_default="off"))
    op.add_column("tenant_billing_configs", sa.Column("addon_start_date", sa.String(10), nullable=True))
    op.add_column("tenant_billing_configs", sa.Column("exbond_entry_rate", sa.Float(), nullable=False, server_default="10"))
    op.add_column("tenant_billing_configs", sa.Column("bond_page_rate", sa.Float(), nullable=False, server_default="2.5"))
    for name, typ in (("exbond_entries", sa.Integer()), ("exbond_rate", sa.Float()), ("exbond_amount", sa.Float()),
                      ("bond_pages", sa.Integer()), ("bond_page_rate", sa.Float()), ("bond_amount", sa.Float())):
        op.add_column("invoices", sa.Column(name, typ, nullable=False, server_default="0"))


def downgrade() -> None:
    for name in ("exbond_entries", "exbond_rate", "exbond_amount", "bond_pages", "bond_page_rate", "bond_amount"):
        op.drop_column("invoices", name)
    for name in ("addon_billing", "addon_start_date", "exbond_entry_rate", "bond_page_rate"):
        op.drop_column("tenant_billing_configs", name)
    op.drop_index("ix_addon_usage_used_at", "addon_usage")
    op.drop_index("ix_addon_usage_tenant_id", "addon_usage")
    op.drop_table("addon_usage")
