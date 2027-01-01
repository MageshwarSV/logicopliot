"""A freight bill is filed as Freight only, never as the invoice (a template switch, off).

Revision ID: zzzzzfrtbill01
Revises: zzzzzzzzzzzzzzzzzzzzzzzintfrom01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzfrtbill01"
down_revision = "zzzzzzzzzzzzzzzzzzzzzzzintfrom01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("template_groups", sa.Column("freight_bills_apart", sa.Boolean(), nullable=False,
                                               server_default="false"))


def downgrade() -> None:
    op.drop_column("template_groups", "freight_bills_apart")
