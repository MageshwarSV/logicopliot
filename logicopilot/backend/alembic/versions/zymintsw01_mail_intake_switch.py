"""Mail intake master switch on the screen (Super Admin > Mail intake): on / off for every customer
mailbox at once, who changed it and when. On by default - nothing changes until someone turns it off.
mail_intake_sources.check_every_minutes: how often each customer mailbox is checked (null = the server's
MAIL_INTAKE_MINUTES).

Revises zwcdbr01 (production's head) so production can take it on its own; main joins it in zymerge06.

Revision ID: zymintsw01
Revises: zwcdbr01
"""
import sqlalchemy as sa
from alembic import op

revision = "zymintsw01"
down_revision = "zwcdbr01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("system_settings", sa.Column("mail_intake_on", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column("system_settings", sa.Column("mail_intake_changed_by", sa.String(255), nullable=False, server_default=""))
    op.add_column("system_settings", sa.Column("mail_intake_changed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("mail_intake_sources", sa.Column("check_every_minutes", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("mail_intake_sources", "check_every_minutes")
    op.drop_column("system_settings", "mail_intake_changed_at")
    op.drop_column("system_settings", "mail_intake_changed_by")
    op.drop_column("system_settings", "mail_intake_on")
