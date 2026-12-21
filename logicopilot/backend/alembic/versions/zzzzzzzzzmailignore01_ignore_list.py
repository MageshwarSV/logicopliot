"""mail intake: an ignore list per customer mailbox (subject words / senders never sent on, checked first).

Revision ID: zzzzzzzzzmailignore01
Revises: zzzzzzzzzsalesstage01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzmailignore01"
down_revision = "zzzzzzzzzsalesstage01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mail_intake_sources", sa.Column("ignore_list", sa.JSON(), nullable=False, server_default="[]"))


def downgrade() -> None:
    op.drop_column("mail_intake_sources", "ignore_list")
