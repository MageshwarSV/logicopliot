"""Portal intake: the mailbox a portal mails its login code to, so the code need not be typed.

Revision ID: zzzzzzzzzzportal03
Revises: zzzzzzzzzzportal02
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzportal03"
down_revision = "zzzzzzzzzzportal02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("portal_sources", sa.Column("code_email", sa.String(255), nullable=False, server_default=""))
    op.add_column("portal_sources", sa.Column("code_host", sa.String(255), nullable=False, server_default=""))
    op.add_column("portal_sources", sa.Column("code_password_encrypted", sa.Text))


def downgrade() -> None:
    for col in ("code_password_encrypted", "code_host", "code_email"):
        op.drop_column("portal_sources", col)
