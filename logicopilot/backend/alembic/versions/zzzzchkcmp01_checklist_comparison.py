"""Acquire skills from checklist comparison: a comparison batch, its selected jobs and the uploaded
Live IMPEX checklists (app/models/checklist_compare.py).

Revises zzzmintab01 on main. Production: re-link down_revision to production's head when promoting.

Revision ID: zzzzchkcmp01
Revises: zzzzzsalescrm01 (production)
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzchkcmp01"
down_revision = "zzzzzsalescrm01"
branch_labels = None
depends_on = None


def _stamps():
    return [sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False)]


def upgrade() -> None:
    op.create_table(
        "checklist_batches",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("name", sa.String(255), nullable=False, server_default=""),
        sa.Column("stream", sa.String(50), nullable=False, server_default=""),
        sa.Column("client", sa.String(255), nullable=False, server_default=""),
        sa.Column("branch", sa.String(100), nullable=False, server_default=""),
        sa.Column("date_from", sa.Date(), nullable=True),
        sa.Column("date_to", sa.Date(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="uploading"),
        sa.Column("created_by_id", sa.String(36), nullable=True),
        sa.Column("created_by_name", sa.String(255), nullable=False, server_default=""),
        *_stamps(),
    )
    op.create_table(
        "checklist_batch_jobs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("batch_id", sa.String(36), sa.ForeignKey("checklist_batches.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("job_id", sa.String(36), sa.ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("erp_job_no", sa.String(100), nullable=False, server_default=""),
        sa.Column("before_source", sa.String(12), nullable=False, server_default="sent"),
        sa.Column("before_file", sa.String(500), nullable=True),
        sa.Column("upload_id", sa.String(36), nullable=True),
        sa.Column("before_data", sa.JSON(), nullable=True),
        sa.Column("after_data", sa.JSON(), nullable=True),
        sa.Column("diff", sa.JSON(), nullable=True),
        sa.Column("compare_error", sa.Text(), nullable=True),
        sa.Column("compared_at", sa.DateTime(timezone=True), nullable=True),
        *_stamps(),
    )
    op.create_table(
        "checklist_uploads",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("batch_id", sa.String(36), sa.ForeignKey("checklist_batches.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("path", sa.String(500), nullable=False),
        sa.Column("erp_job_no", sa.String(100), nullable=False, server_default=""),
        sa.Column("batch_job_id", sa.String(36), nullable=True),
        sa.Column("matched_by", sa.String(10), nullable=False, server_default=""),
        sa.Column("uploaded_by_name", sa.String(255), nullable=False, server_default=""),
        *_stamps(),
    )


def downgrade() -> None:
    op.drop_table("checklist_uploads")
    op.drop_table("checklist_batch_jobs")
    op.drop_table("checklist_batches")
