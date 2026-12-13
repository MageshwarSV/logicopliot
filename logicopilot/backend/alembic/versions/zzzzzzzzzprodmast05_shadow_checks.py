"""product master, phase 7: product_lookup_checks gains kind ("dump" | "jobs") and options, for the
comparison against past jobs. Additive: two columns on a Product Master table, existing rows = "dump".

Revision ID: zzzzzzzzzprodmast05
Revises: zzzzzzzzzprodmast04
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzprodmast05"
down_revision = "zzzzzzzzzprodmast04"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("product_lookup_checks", sa.Column("kind", sa.String(10), nullable=False, server_default="dump"))
    op.add_column("product_lookup_checks", sa.Column("options", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("product_lookup_checks", "options")
    op.drop_column("product_lookup_checks", "kind")
