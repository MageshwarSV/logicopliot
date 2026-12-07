"""connected_mailboxes.exbond_subjects: subjects of mails that are not pre-alerts

Ex-Bond checklist approvals arrive in the Air Import and Sea Import mailboxes. A mail whose
subject matches one of these is recorded and set aside - no job (app/core/exbond.py).

Revises zlerpext01 - the newest migration on BOTH main and production - so this one file can
go to either. main also has zmengine01 on top of zlerpext01; zomerge01 joins the two there.

Revision ID: znexbond01
Revises: zlerpext01
"""
import sqlalchemy as sa
from alembic import op

revision = "znexbond01"
down_revision = "zlerpext01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("connected_mailboxes", sa.Column("exbond_subjects", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("connected_mailboxes", "exbond_subjects")
