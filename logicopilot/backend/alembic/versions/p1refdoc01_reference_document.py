"""Reference documents: field_marks.reference_document (which supporting document a field's
value calls for, read from Unclassified - Scheme Code 03 -> DEEC declaration), and used_for on
unmatched_upload_pages / unclassified_files (the file was read as one).

Additive, nullable - nothing existing changes.

Revision ID: p1refdoc01
Revises: o1linesets01
Create Date: 2026-12-02
"""

from alembic import op
import sqlalchemy as sa

revision = "p1refdoc01"
down_revision = "o1linesets01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("field_marks", sa.Column("reference_document", sa.JSON(), nullable=True))
    for table in ("unmatched_upload_pages", "unclassified_files"):
        op.add_column(table, sa.Column("used_for", sa.String(100), nullable=True))


def downgrade() -> None:
    for table in ("unmatched_upload_pages", "unclassified_files"):
        op.drop_column(table, "used_for")
    op.drop_column("field_marks", "reference_document")
