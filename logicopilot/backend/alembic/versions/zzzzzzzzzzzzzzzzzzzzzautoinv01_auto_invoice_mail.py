"""Finance: invoices and payment receipts that are emailed by themselves (2026-12-31). New empty columns only; both
are off until switched on in Invoice Settings. Safe on prod.

Revision ID: zzzzzzzzzzzzzzzzzzzzzautoinv01
Revises: zzzzzzzzzzzzzzzzzzzzsitcost01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzzzzzzzzzzzzautoinv01"
down_revision = "zzzzzzzzzzzzzzzzzzzzsitcost01"
branch_labels = None
depends_on = None

_INVOICE = (("receipt_emailed_at", sa.String(30)), ("receipt_emailed_to", sa.Text()), ("auto_email_error", sa.Text()))


def upgrade() -> None:
    for column in ("auto_invoice_since", "auto_receipt_since"):
        op.add_column("invoice_settings", sa.Column(column, sa.String(30), nullable=True))
    for table in ("invoices", "manual_invoices"):
        for column, kind in _INVOICE:
            op.add_column(table, sa.Column(column, kind, nullable=True))


def downgrade() -> None:
    for table in ("manual_invoices", "invoices"):
        for column, _ in reversed(_INVOICE):
            op.drop_column(table, column)
    for column in ("auto_receipt_since", "auto_invoice_since"):
        op.drop_column("invoice_settings", column)
