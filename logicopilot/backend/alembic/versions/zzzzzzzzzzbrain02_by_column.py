"""Cargora Brain: every compared job is compared again, now by sheet and column (its file name is forgotten).

Revision ID: zzzzzzzzzzbrain02
Revises: zzzzzzzzzzbrain01
"""
from alembic import op

revision = "zzzzzzzzzzbrain02"
down_revision = "zzzzzzzzzzbrain01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE brain_job_checks SET final_file = ''")


def downgrade() -> None:
    op.execute("UPDATE brain_job_checks SET final_file = ''")
