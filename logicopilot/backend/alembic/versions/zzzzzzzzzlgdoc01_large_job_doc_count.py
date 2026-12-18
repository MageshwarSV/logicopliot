"""Large-job lane by document count (template_groups.large_doc_count).

A template with the large-job lane on also sends a job with this many documents or more to the
lane, whatever way it arrived (mail with separate PDFs, Duplicate Emails, upload, Re-run) - not
only a mail with a zip over large_zip_mb. 18 Dec 2026: JOB-202CB1 (170 PDFs, 84 invoices) came as
separate files through Duplicate Emails and took a shared worker for over an hour.
Additive: one column, 30 for every template; it changes nothing where the lane is off.

Revision ID: zzzzzzzzzlgdoc01
Revises: zzzzzzzzzexb01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzlgdoc01"
down_revision = "zzzzzzzzzexb01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("template_groups", sa.Column("large_doc_count", sa.Integer(), nullable=False,
                                               server_default="30"))


def downgrade() -> None:
    op.drop_column("template_groups", "large_doc_count")
