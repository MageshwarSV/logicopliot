"""Office printing (P2): the customer's printing switches.

  tenants.print_allowed        SaaS Admin: may this customer use office printing at all
  tenants.auto_print_enabled   Tenant Admin: automatic printing on / off
  tenants.print_cover_sheet    Tenant Admin: a cover sheet before each printed set

Additive only; everything off by default (cover sheet on, but nothing prints until allowed).

Revision ID: k2printsettings01
Revises: k1printagent01
Create Date: 2026-11-29
"""

from alembic import op
import sqlalchemy as sa

revision = "k2printsettings01"
down_revision = "k1printagent01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("print_allowed", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("tenants", sa.Column("auto_print_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("tenants", sa.Column("print_cover_sheet", sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade() -> None:
    op.drop_column("tenants", "print_cover_sheet")
    op.drop_column("tenants", "auto_print_enabled")
    op.drop_column("tenants", "print_allowed")
