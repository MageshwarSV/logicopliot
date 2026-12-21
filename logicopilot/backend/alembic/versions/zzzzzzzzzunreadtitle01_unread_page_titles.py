"""Template: page titles kept on the job but never read (2026-12-21) - pharma EXPORT INVOICE /
TAX INVOICE beside the commercial INVOICE. One nullable JSON column, NULL for every existing
template - safe on prod.

Revision ID: zzzzzzzzzunreadtitle01
Revises: zzzzzzzzzretskip01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzunreadtitle01"
down_revision = "zzzzzzzzzretskip01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("template_groups", sa.Column("unread_page_titles", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("template_groups", "unread_page_titles")
