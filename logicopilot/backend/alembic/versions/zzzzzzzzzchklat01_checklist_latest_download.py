"""checklist_batch_jobs.latest_*: the robot downloads each selected job's latest checklist

Skills from Checklists, step 2: the selected jobs' latest Live IMPEX checklists are downloaded by a
separate ERP script on the branch's existing login, in their own queue, only while that branch has no
ERP entry waiting. tenants.checklist_latest_script_id = that script (SaaS Admin, Customer access).

Revision ID: zzzzzzzzzchklat01
Revises: zzzzzzzzintktyp01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzchklat01"
down_revision = "zzzzzzzzintktyp01"
branch_labels = None
depends_on = None

COLS = [
    sa.Column("latest_status", sa.String(10), nullable=False, server_default=""),
    sa.Column("latest_reason", sa.Text(), nullable=True),
    sa.Column("latest_file", sa.String(500), nullable=True),
    sa.Column("latest_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("latest_tries", sa.Integer(), nullable=False, server_default="0"),
    sa.Column("latest_queued_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("latest_started_at", sa.DateTime(timezone=True), nullable=True),
]


def upgrade() -> None:
    for c in COLS:
        op.add_column("checklist_batch_jobs", c)
    op.create_index("ix_checklist_batch_jobs_latest_status", "checklist_batch_jobs", ["latest_status"])
    op.add_column("tenants", sa.Column("checklist_latest_script_id", sa.String(36), nullable=True))


def downgrade() -> None:
    op.drop_column("tenants", "checklist_latest_script_id")
    op.drop_index("ix_checklist_batch_jobs_latest_status", table_name="checklist_batch_jobs")
    for c in reversed(COLS):
        op.drop_column("checklist_batch_jobs", c.name)
