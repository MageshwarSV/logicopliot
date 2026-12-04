"""Sales portal phone app: push subscriptions and the "already sent" log.

Revision ID: zasalespush01
Revises: z9salescollect02
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op

revision = "zasalespush01"
down_revision = "z9salescollect02"
branch_labels = None
depends_on = None


def _ts():
    return [sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())]


def upgrade() -> None:
    op.create_table(
        "sales_push_subscriptions", *_ts(),
        sa.Column("user_id", sa.String(36), nullable=False),
        sa.Column("user_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("endpoint", sa.Text(), nullable=False),
        sa.Column("endpoint_hash", sa.String(64), nullable=False),
        sa.Column("p256dh", sa.String(255), nullable=False),
        sa.Column("auth", sa.String(64), nullable=False),
        sa.Column("user_agent", sa.String(255), nullable=False, server_default=""),
        sa.Column("fail_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_ok_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("endpoint_hash", name="uq_sales_push_subscriptions_endpoint_hash"),
    )
    op.create_index("ix_sales_push_subscriptions_user_id", "sales_push_subscriptions", ["user_id"])
    op.create_table(
        "sales_push_log", *_ts(),
        sa.Column("ref_key", sa.String(200), nullable=False),
        sa.UniqueConstraint("ref_key", name="uq_sales_push_log_ref"),
    )


def downgrade() -> None:
    op.drop_table("sales_push_log")
    op.drop_index("ix_sales_push_subscriptions_user_id", table_name="sales_push_subscriptions")
    op.drop_table("sales_push_subscriptions")
