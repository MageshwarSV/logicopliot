"""Questions asked to a customer in their WhatsApp group about one job (support_wa_questions). New table only.

Revision ID: zzzzzzzzzzwaquestion01
Revises: zzzzzzzzzzbranchshare01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzwaquestion01"
down_revision = "zzzzzzzzzzbranchshare01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "support_wa_questions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("group_id", sa.String(36), nullable=False, index=True),
        sa.Column("job_id", sa.String(36), nullable=False, index=True),
        sa.Column("topic", sa.String(60), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("asked_by", sa.String(255), nullable=False, server_default=""),
        sa.Column("status", sa.String(10), nullable=False, server_default="sending"),
        sa.Column("wa_id", sa.String(128), nullable=False, server_default="", index=True),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.Column("answers", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("support_wa_questions")
