"""Office printing (P3): each user's printing settings, set by the Tenant Admin.

  print_profiles   per user (user_id NULL = the company's "Unassigned" row): auto print on/off,
                   when (ready_for_review | after_erp), printer, desk, copies, print hours

Additive only.

Revision ID: k3printprofiles01
Revises: k2printsettings01
Create Date: 2026-11-29
"""

from alembic import op
import sqlalchemy as sa

revision = "k3printprofiles01"
down_revision = "k2printsettings01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "print_profiles",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
        sa.Column("auto_print", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("print_when", sa.String(20), nullable=False, server_default="ready_for_review"),
        sa.Column("printer_id", sa.String(36), sa.ForeignKey("printers.id", ondelete="SET NULL"), nullable=True),
        sa.Column("desk", sa.String(120), nullable=False, server_default=""),
        sa.Column("copies", sa.Integer(), nullable=True),
        sa.Column("hours_from", sa.String(5), nullable=False, server_default=""),
        sa.Column("hours_to", sa.String(5), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_print_profiles_tenant_id", "print_profiles", ["tenant_id"])
    op.create_index("ix_print_profiles_user_id", "print_profiles", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_print_profiles_user_id", table_name="print_profiles")
    op.drop_index("ix_print_profiles_tenant_id", table_name="print_profiles")
    op.drop_table("print_profiles")
