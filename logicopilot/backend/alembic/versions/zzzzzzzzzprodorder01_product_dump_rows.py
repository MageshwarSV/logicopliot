"""Product Master: products.dump_rows - {group_id: row number in that Shipment Type's dump}, so the lookup
reads a template's products in its dump's order (a part's first MAX_PART_ROWS rows decide). Filled by the
next dump copy / re-sync.

Revision ID: zzzzzzzzzprodorder01
Revises: zzzzzzzzzprodshadow01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzprodorder01"
down_revision = "zzzzzzzzzprodshadow01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("products", sa.Column("dump_rows", sa.JSON(), nullable=False, server_default="{}"))


def downgrade() -> None:
    op.drop_column("products", "dump_rows")
