"""connected_mailboxes.exception_senders: senders whose mails never become jobs

See app/core/exception_senders.py. Empty for every existing mailbox, so nothing changes until a
Super Admin adds an address.

Revision ID: zzzzzzzzzzzzzzzzzzzzzzexcmail01
Revises: zzzzzzzzzzzzzzzzzzzzzautoinv01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzzzzzzzzzzzzzexcmail01"
down_revision = "zzzzzzzzzzzzzzzzzzzzzautoinv01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("connected_mailboxes", sa.Column("exception_senders", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("connected_mailboxes", "exception_senders")
