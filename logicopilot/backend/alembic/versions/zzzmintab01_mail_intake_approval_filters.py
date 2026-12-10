"""Mail intake: forwarding approval per customer mailbox (approved_at / approved_by / approved_hash = the rule set
that was approved) and more rule conditions (body words, has an attachment, attachment name / type, to / cc).

Revises zzmerge07 on main. Production: re-link down_revision to production's head when promoting.

Revision ID: zzzmintab01
Revises: zzmintst01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzmintab01"
down_revision = "zzmintst01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mail_intake_sources", sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("mail_intake_sources", sa.Column("approved_by", sa.String(255), nullable=False, server_default=""))
    op.add_column("mail_intake_sources", sa.Column("approved_hash", sa.String(64), nullable=True))
    for col in ("body_contains", "attachment_name_contains", "attachment_types", "to_contains"):
        op.add_column("mail_intake_rules", sa.Column(col, sa.JSON(), nullable=True))
    op.add_column("mail_intake_rules", sa.Column("has_attachment", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("mail_intake_rules", "has_attachment")
    for col in ("body_contains", "attachment_name_contains", "attachment_types", "to_contains"):
        op.drop_column("mail_intake_rules", col)
    op.drop_column("mail_intake_sources", "approved_hash")
    op.drop_column("mail_intake_sources", "approved_by")
    op.drop_column("mail_intake_sources", "approved_at")
