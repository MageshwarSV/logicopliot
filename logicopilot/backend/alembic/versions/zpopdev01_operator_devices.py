"""operator_devices - Expo push tokens of the operator phone app (Container Tracking T11)

Revision ID: zpopdev01
Revises: zomerge01
"""
import sqlalchemy as sa
from alembic import op

revision = "zpopdev01"
down_revision = "zomerge01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "operator_devices",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("push_token", sa.String(200), nullable=False, unique=True),
        sa.Column("platform", sa.String(10), nullable=False, server_default=""),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_operator_devices_user_id", "operator_devices", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_operator_devices_user_id", table_name="operator_devices")
    op.drop_table("operator_devices")
