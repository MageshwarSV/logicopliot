"""Field mark: "copy exactly from the PDF text" (2026-12-24) - a field ticked this is read once
more with the page pictures AND the PDF's own text, its characters copied from the text (a
picture read dropped digits of invoice numbers on MAA/AI/39114). One boolean column, false for
every existing field - nothing changes until a field is ticked. Safe on prod.

Revision ID: zzzzzzzzzpdftext01
Revises: zzzzzzzzzbisnaplib01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzpdftext01"
down_revision = "zzzzzzzzzbisnaplib01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("field_marks", sa.Column("copy_from_pdf_text", sa.Boolean(), nullable=False,
                                           server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("field_marks", "copy_from_pdf_text")
