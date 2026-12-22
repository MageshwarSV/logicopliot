"""Finance > Income & Expense: one-off income typed in by Finance (2026-12-22). One new, empty table -
safe on prod.

Revision ID: zzzzzzzzzincome01
Revises: zzzzzzzzzunreadtitle01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzincome01"
down_revision = "zzzzzzzzzunreadtitle01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "finance_income",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("received_on", sa.Date(), nullable=False),
        sa.Column("customer", sa.String(255), nullable=False, server_default=""),
        sa.Column("description", sa.String(500), nullable=False, server_default=""),
        sa.Column("amount", sa.Float(), nullable=False, server_default="0"),
        sa.Column("gst_amount", sa.Float(), nullable=False, server_default="0"),
        sa.Column("total", sa.Float(), nullable=False, server_default="0"),
        sa.Column("payment_mode", sa.String(10), nullable=False, server_default="bank"),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(255), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_finance_income_received_on", "finance_income", ["received_on"])


def downgrade() -> None:
    op.drop_index("ix_finance_income_received_on", table_name="finance_income")
    op.drop_table("finance_income")
