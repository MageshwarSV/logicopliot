"""ERP job register: the rest of the Pending / Completed Jobs report's columns (invoice date and header,
packages, weights, pending for, doc type, customer + customer branch, importer / exporter ref, party branch).

Revision ID: zzzzzzzzzregcols01
Revises: zzzzzzzzzooccopy03
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzregcols01"
down_revision = "zzzzzzzzzooccopy03"
branch_labels = None
depends_on = None

TEXT_COLS = [
    ("no_of_packages", 100), ("gross_wt", 100), ("net_wt", 100), ("pending_for", 255), ("doc_type", 100),
    ("customer", 255), ("customer_branch", 255), ("importer_ref_no", 255), ("party_branch", 255),
]


def upgrade() -> None:
    op.add_column("erp_job_register", sa.Column("invoice_date", sa.Date(), nullable=True))
    op.add_column("erp_job_register", sa.Column("invoice_header", sa.Text(), nullable=False, server_default=""))
    for name, n in TEXT_COLS:
        op.add_column("erp_job_register", sa.Column(name, sa.String(n), nullable=False, server_default=""))


def downgrade() -> None:
    for name, _n in reversed(TEXT_COLS):
        op.drop_column("erp_job_register", name)
    op.drop_column("erp_job_register", "invoice_header")
    op.drop_column("erp_job_register", "invoice_date")
