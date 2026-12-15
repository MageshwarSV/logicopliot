"""OOC Copy Automation: a test email per OOC mailbox (Test mode / Send test) and when a copy went there.

Revision ID: zzzzzzzzzooccopy03
Revises: zzzzzzzzzooccopy02
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzooccopy03"
down_revision = "zzzzzzzzzooccopy02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ooc_mailboxes", sa.Column("test_email", sa.String(320), nullable=False, server_default=""))
    op.add_column("ooc_copies", sa.Column("test_sent_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("ooc_copies", "test_sent_at")
    op.drop_column("ooc_mailboxes", "test_email")
