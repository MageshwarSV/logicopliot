"""Finance > Expenses (16 Dec 2026): expense categories, expenses, repeating expenses, staff (salaries) and the
bank balance for the runway. The standard categories are added by the app on first use.

Revision ID: zzzzzzzzzexpense01
Revises: zzzzzzzzzooclive01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzexpense01"
down_revision = "zzzzzzzzzooclive01"
branch_labels = None
depends_on = None


def _stamps():
    return [sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())]


def upgrade() -> None:
    op.create_table(
        "expense_categories",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(80), nullable=False, unique=True),
        sa.Column("kind", sa.String(10), nullable=False, server_default="other"),
        sa.Column("sort", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        *_stamps(),
    )
    op.create_table(
        "expenses",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("paid_on", sa.Date(), nullable=False, index=True),
        sa.Column("category_id", sa.String(36), nullable=False, index=True),
        sa.Column("payee", sa.String(255), nullable=False, server_default=""),
        sa.Column("description", sa.String(500), nullable=False, server_default=""),
        sa.Column("amount", sa.Float(), nullable=False, server_default="0"),
        sa.Column("gst_amount", sa.Float(), nullable=False, server_default="0"),
        sa.Column("total", sa.Float(), nullable=False, server_default="0"),
        sa.Column("payment_mode", sa.String(10), nullable=False, server_default="bank"),
        sa.Column("status", sa.String(10), nullable=False, server_default="paid", index=True),
        sa.Column("source", sa.String(10), nullable=False, server_default="manual"),
        sa.Column("month", sa.String(7), nullable=False, server_default="", index=True),
        sa.Column("recurring_id", sa.String(36), nullable=True, index=True),
        sa.Column("staff_id", sa.String(36), nullable=True, index=True),
        sa.Column("salary", sa.JSON(), nullable=True),
        sa.Column("bill_path", sa.String(500), nullable=False, server_default=""),
        sa.Column("bill_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(255), nullable=False, server_default=""),
        *_stamps(),
    )
    op.create_table(
        "recurring_expenses",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("category_id", sa.String(36), nullable=False),
        sa.Column("payee", sa.String(255), nullable=False, server_default=""),
        sa.Column("description", sa.String(500), nullable=False, server_default=""),
        sa.Column("amount", sa.Float(), nullable=False, server_default="0"),
        sa.Column("gst_amount", sa.Float(), nullable=False, server_default="0"),
        sa.Column("payment_mode", sa.String(10), nullable=False, server_default="bank"),
        sa.Column("day_of_month", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("start_month", sa.String(7), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        *_stamps(),
    )
    op.create_table(
        "finance_staff",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("role_title", sa.String(120), nullable=False, server_default=""),
        sa.Column("monthly_gross", sa.Float(), nullable=False, server_default="0"),
        sa.Column("joined_on", sa.Date(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("note", sa.String(500), nullable=False, server_default=""),
        *_stamps(),
    )
    op.create_table(
        "finance_cash",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("key", sa.String(20), nullable=False, server_default="bank"),
        sa.Column("amount", sa.Float(), nullable=False, server_default="0"),
        sa.Column("as_of", sa.Date(), nullable=True),
        sa.Column("updated_by", sa.String(255), nullable=False, server_default=""),
        *_stamps(),
        sa.UniqueConstraint("key", name="uq_finance_cash_key"),
    )


def downgrade() -> None:
    for t in ("finance_cash", "finance_staff", "recurring_expenses", "expenses", "expense_categories"):
        op.drop_table(t)
