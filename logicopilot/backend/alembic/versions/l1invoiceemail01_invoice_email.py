"""Invoice email (1 Dec 2026): SaaS Finance emails an invoice with its PDF attached.

invoice_settings: the sender (email_from_name / email_from, default sales@axioralabs.ai), an
organisation CC list (email_cc) added to every invoice email, and the due date rule (due_rule:
next_month_first = the 1st of the month after the invoice date; days = invoice date + due_days).
tenants.billing_email_cc: each customer's own CC (their To is the existing billing_email).
invoices / manual_invoices: when an invoice was last emailed, and to whom.

Revision ID: l1invoiceemail01
Revises: k9specialprice01
"""
import sqlalchemy as sa
from alembic import op

revision = "l1invoiceemail01"
down_revision = "k9specialprice01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("invoice_settings", sa.Column("email_from_name", sa.String(120), nullable=True, server_default="Axiora Labs"))
    op.add_column("invoice_settings", sa.Column("email_from", sa.String(255), nullable=True, server_default="sales@axioralabs.ai"))
    op.add_column("invoice_settings", sa.Column("email_cc", sa.Text(), nullable=True))
    op.add_column("invoice_settings", sa.Column("due_rule", sa.String(20), nullable=False, server_default="next_month_first"))
    op.add_column("tenants", sa.Column("billing_email_cc", sa.Text(), nullable=True))
    for table in ("invoices", "manual_invoices"):
        op.add_column(table, sa.Column("emailed_at", sa.String(30), nullable=True))
        op.add_column(table, sa.Column("emailed_to", sa.Text(), nullable=True))


def downgrade() -> None:
    for table in ("invoices", "manual_invoices"):
        op.drop_column(table, "emailed_to")
        op.drop_column(table, "emailed_at")
    op.drop_column("tenants", "billing_email_cc")
    for col in ("due_rule", "email_cc", "email_from", "email_from_name"):
        op.drop_column("invoice_settings", col)
