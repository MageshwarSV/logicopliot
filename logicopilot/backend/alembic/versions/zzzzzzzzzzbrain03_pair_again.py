"""Cargora Brain: every compared job is compared again, with the lines paired better (its file name is forgotten).

Revision ID: zzzzzzzzzzbrain03
Revises: zzzzzzzzzzbrain02
"""
from alembic import op

revision = "zzzzzzzzzzbrain03"
down_revision = "zzzzzzzzzzbrain02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE brain_job_checks SET final_file = ''")


def downgrade() -> None:
    op.execute("UPDATE brain_job_checks SET final_file = ''")
