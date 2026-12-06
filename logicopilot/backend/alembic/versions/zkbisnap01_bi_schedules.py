"""WhatsApp BI Snapshots, Batch 2: bi_schedules; limits on bi_settings; attempts on bi_sends.
Only the feature's own tables change.

Revision ID: zkbisnap01
Revises: zjbiwhatsapp01
Create Date: 2026-12-06
"""
import sqlalchemy as sa
from alembic import op

revision = "zkbisnap01"
down_revision = "zjbiwhatsapp01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "bi_schedules",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("tenant_id", sa.String(36), nullable=False, index=True),
        sa.Column("template", sa.String(40), nullable=False),
        sa.Column("title", sa.String(120), nullable=False, server_default=""),
        sa.Column("destination_ids", sa.JSON(), nullable=True),
        sa.Column("frequency", sa.String(10), nullable=False, server_default="daily"),
        sa.Column("send_time", sa.String(5), nullable=False, server_default="09:00"),
        sa.Column("weekday", sa.Integer(), nullable=True),
        sa.Column("monthday", sa.Integer(), nullable=True),
        sa.Column("timezone", sa.String(40), nullable=False, server_default="Asia/Kolkata"),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_period", sa.String(20), nullable=False, server_default=""),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_result", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by_name", sa.String(255), nullable=False, server_default=""),
    )
    op.add_column("bi_settings", sa.Column("max_groups", sa.Integer(), nullable=False, server_default="10"))
    op.add_column("bi_settings", sa.Column("max_schedules", sa.Integer(), nullable=False, server_default="10"))
    op.add_column("bi_settings", sa.Column("templates", sa.JSON(), nullable=True))
    op.add_column("bi_sends", sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("bi_sends", sa.Column("schedule_id", sa.String(36), nullable=True))


def downgrade() -> None:
    op.drop_column("bi_sends", "schedule_id")
    op.drop_column("bi_sends", "attempts")
    op.drop_column("bi_settings", "templates")
    op.drop_column("bi_settings", "max_schedules")
    op.drop_column("bi_settings", "max_groups")
    op.drop_table("bi_schedules")
