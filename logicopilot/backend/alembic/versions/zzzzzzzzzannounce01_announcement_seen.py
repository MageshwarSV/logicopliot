"""What's New announcements: who has seen / used which announcement (the announcements are files).

Revision ID: zzzzzzzzzannounce01
Revises: zzzzzzzzzmailai01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzannounce01"
down_revision = "zzzzzzzzzmailai01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "announcement_seen",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True),
        sa.Column("key", sa.String(150), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "key", "kind", name="uq_announcement_seen"),
    )
    op.create_index("ix_announcement_seen_user_id", "announcement_seen", ["user_id"])
    op.create_index("ix_announcement_seen_tenant_id", "announcement_seen", ["tenant_id"])
    op.create_index("ix_announcement_seen_key", "announcement_seen", ["key"])


def downgrade() -> None:
    op.drop_table("announcement_seen")
