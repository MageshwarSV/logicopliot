"""ERP job register: pending_before (2026-12-31) - the ERP's last "Pending for" word of a job, kept when the ERP empties it.
"" for every existing row. Safe on prod.

Revision ID: zzzzzzzzzzzzzzzzzzpendbefore01
Revises: zzzzzzzzzzzzzzzzzmanagerapp01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzzzzzzzzzpendbefore01"
down_revision = "zzzzzzzzzzzzzzzzzmanagerapp01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("erp_job_register", sa.Column("pending_before", sa.String(255), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("erp_job_register", "pending_before")
