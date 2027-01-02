"""One job per invoice, except for the exporters named (a template setting, off).

Revision ID: zzzzzinvsplit01
Revises: zzzzzfrtbill01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzinvsplit01"
down_revision = "zzzzzfrtbill01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("template_groups", sa.Column("invoice_split", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("template_groups", "invoice_split")
