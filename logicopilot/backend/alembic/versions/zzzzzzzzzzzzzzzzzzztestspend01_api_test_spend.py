"""API Cost & Usage: api_test_spend (2026-12-31) - OpenAI money spent on our own tests, kept out of the cost per page.
A new, empty table. Safe on prod.

Revision ID: zzzzzzzzzzzzzzzzzzztestspend01
Revises: zzzzzzzzzzzzzzzzzzpendbefore01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzzzzzzzzzztestspend01"
down_revision = "zzzzzzzzzzzzzzzzzzpendbefore01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "api_test_spend",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("usage_date", sa.Date(), nullable=False),
        sa.Column("amount_usd", sa.Float(), nullable=False),
        sa.Column("note", sa.String(255), nullable=False, server_default=""),
        sa.Column("by_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_api_test_spend_usage_date", "api_test_spend", ["usage_date"])


def downgrade() -> None:
    op.drop_table("api_test_spend")
