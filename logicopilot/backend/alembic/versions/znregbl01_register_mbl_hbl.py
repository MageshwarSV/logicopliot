"""erp_job_register: mbl_no + hbl_no (from the Pending Jobs report, for Container Tracking)

Revises zlerpext01 - the newest migration on BOTH main and production (as znexbond01) - so it can go to
production without zmengine01 (2026-12-08; it revised zmengine01 before). zqmerge02 joins zmengine01 back on main.

Revision ID: znregbl01
Revises: zlerpext01
"""
import sqlalchemy as sa
from alembic import op

revision = "znregbl01"
down_revision = "zlerpext01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("erp_job_register", sa.Column("mbl_no", sa.String(100), nullable=False, server_default=""))
    op.add_column("erp_job_register", sa.Column("hbl_no", sa.String(100), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("erp_job_register", "hbl_no")
    op.drop_column("erp_job_register", "mbl_no")
