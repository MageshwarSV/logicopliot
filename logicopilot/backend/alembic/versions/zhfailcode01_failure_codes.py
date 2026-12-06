"""Self-healing level 2: jobs.failure_code / failure_code_at (the kind of ERP failure).

Revision ID: zhfailcode01
Revises: zgportalthemes01
Create Date: 2026-12-06
"""
import sqlalchemy as sa
from alembic import op

revision = "zhfailcode01"
down_revision = "zgportalthemes01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("failure_code", sa.String(40), nullable=True))
    op.add_column("jobs", sa.Column("failure_code_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_jobs_failure_code", "jobs", ["failure_code"])


def downgrade() -> None:
    op.drop_index("ix_jobs_failure_code", "jobs")
    op.drop_column("jobs", "failure_code_at")
    op.drop_column("jobs", "failure_code")
