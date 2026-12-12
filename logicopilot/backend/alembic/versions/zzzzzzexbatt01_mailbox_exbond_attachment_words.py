"""connected_mailboxes.exbond_attachment_words + prealert_subjects: Ex-Bond told apart by attachment

Foxconn's Ex-Bond requests arrive with the checklists as attached mails / Excel files named
"FATP - ..." and "MLB - ...", under subjects that do not always say Ex-Bond. The subject still
decides first (Ex-Bond subjects, then pre-alert subjects); only when it decides nothing does an
attachment name holding one of these words make the mail Ex-Bond (app/core/exbond.classify).

Revision ID: zzzzzzexbatt01
Revises: zzzzzzzzzchklat01 (production; zzzzzsalescrm01 on main)
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzexbatt01"
down_revision = "zzzzzzzzzchklat01"  # production: follows production's head (main: zzzzzsalescrm01)
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("connected_mailboxes", sa.Column("exbond_attachment_words", sa.JSON(), nullable=True))
    op.add_column("connected_mailboxes", sa.Column("prealert_subjects", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("connected_mailboxes", "prealert_subjects")
    op.drop_column("connected_mailboxes", "exbond_attachment_words")
