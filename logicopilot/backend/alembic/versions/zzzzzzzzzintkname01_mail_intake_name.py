"""mail intake: a name for each customer mailbox (shown above its address). Additive: one column, "" for the
mailboxes that exist.

Revision ID: zzzzzzzzzintkname01
Revises: zzzzzzzzzprodmast05
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzintkname01"
down_revision = "zzzzzzzzzprodmast05"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mail_intake_sources", sa.Column("name", sa.String(255), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("mail_intake_sources", "name")
