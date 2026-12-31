"""Finance: SIT's own OpenAI cost as an expense of its own (2026-12-31). A new empty table, a new empty column, repeating
expenses paid every N months, a number of times, and laptops (all existing ones stay monthly, no end), and the category "AI / API" is called "Page Processing Cost" (only if nobody renamed it). Safe on prod.

Revision ID: zzzzzzzzzzzzzzzzzzzzsitcost01
Revises: zzzzzzzzzzzzzzzzzzztestspend01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzzzzzzzzzzzsitcost01"
down_revision = "zzzzzzzzzzzzzzzzzzztestspend01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sit_ai_cost_daily",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("usage_date", sa.Date(), nullable=False),
        sa.Column("cost_usd", sa.Float(), nullable=False),
        sa.Column("usd_inr_rate", sa.Float(), nullable=True),
        sa.Column("cost_inr", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_sit_ai_cost_daily_usage_date", "sit_ai_cost_daily", ["usage_date"], unique=True)
    op.add_column("system_settings", sa.Column("openai_sit_admin_key_encrypted", sa.Text(), nullable=True))
    op.add_column("recurring_expenses", sa.Column("every_months", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("recurring_expenses", sa.Column("times", sa.Integer(), nullable=True))
    op.add_column("recurring_expenses", sa.Column("is_laptop", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("recurring_expenses", sa.Column("person", sa.String(120), nullable=False, server_default=""))
    op.execute("UPDATE expense_categories SET name = 'Page Processing Cost' WHERE kind = 'ai' AND name = 'AI / API' "
               "AND NOT EXISTS (SELECT 1 FROM expense_categories c WHERE c.name = 'Page Processing Cost')")


def downgrade() -> None:
    op.execute("UPDATE expense_categories SET name = 'AI / API' WHERE kind = 'ai' AND name = 'Page Processing Cost'")
    for column in ("person", "is_laptop", "times", "every_months"):
        op.drop_column("recurring_expenses", column)
    op.drop_column("system_settings", "openai_sit_admin_key_encrypted")
    op.drop_index("ix_sit_ai_cost_daily_usage_date", table_name="sit_ai_cost_daily")
    op.drop_table("sit_ai_cost_daily")
