"""mail intake: shipment check - a switch per customer mailbox (off by default) and a flag on each log row.

Revision ID: zzzzzzzzzshipchk01
Revises: zzzzzzzzzmailgap01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzshipchk01"
down_revision = "zzzzzzzzzmailgap01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mail_intake_sources", sa.Column("shipment_check", sa.String(10), nullable=False, server_default="off"))
    op.add_column("mail_intake_log", sa.Column("flag", sa.String(20), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("mail_intake_log", "flag")
    op.drop_column("mail_intake_sources", "shipment_check")
