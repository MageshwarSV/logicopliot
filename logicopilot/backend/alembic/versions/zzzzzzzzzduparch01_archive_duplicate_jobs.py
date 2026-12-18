"""jobs: a duplicate job can be archived (archived_at, archived_note).
Additive: two nullable columns, empty for every job that exists - nothing is archived until a
duplicate is flagged after this, or Production Support archives the waiting ones.

Revision ID: zzzzzzzzzduparch01
Revises: zzzzzzzzzlgdoc01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzduparch01"
down_revision = "zzzzzzzzzlgdoc01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("jobs", sa.Column("archived_note", sa.Text(), nullable=True))
    op.create_index("ix_jobs_archived_at", "jobs", ["archived_at"])


def downgrade() -> None:
    op.drop_index("ix_jobs_archived_at", table_name="jobs")
    op.drop_column("jobs", "archived_note")
    op.drop_column("jobs", "archived_at")
