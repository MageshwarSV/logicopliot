"""The robot's step-by-step log kept on each mail-table BOE (mail_table_run_items.run_log).
Additive: one nullable text column - so a "check the ERP" BOE shows exactly which step was
skipped or slow, instead of guessing afterwards.

Revision ID: zzzzzzzzzexblog01
Revises: zzzzzzzzzarch01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzexblog01"
down_revision = "zzzzzzzzzarch01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mail_table_run_items", sa.Column("run_log", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("mail_table_run_items", "run_log")
