"""Mail intake: a start date and time per customer mailbox (mail_intake_sources.start_from) - mail that
arrived before it is never copied; empty = from the first check, as before.

Revises zymintsw01 (production's head) so production can take it on its own; main joins it in zzmerge07.

Revision ID: zzmintst01
Revises: zxjobact01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzmintst01"
down_revision = "zxjobact01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mail_intake_sources", sa.Column("start_from", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("mail_intake_sources", "start_from")
