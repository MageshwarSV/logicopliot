"""mail intake: a rule can say "every mail in a thread is a new pre-alert" (the moment it was switched on).
Additive: one nullable column, empty (off) for every rule that exists - nothing changes until a Super Admin
switches it on for one rule.

Revision ID: zzzzzzzzzintknew01
Revises: zzzzzzzzzparty03
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzintknew01"
down_revision = "zzzzzzzzzparty03"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mail_intake_rules", sa.Column("each_mail_new_from", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("mail_intake_rules", "each_mail_new_from")
