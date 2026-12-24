"""TemplateGroup: party_suggest (2026-12-24) - how the job's ERP party (Party / Party Branch)
is suggested from the documents for this template: which document fields name the importer,
which hold its addresses and GSTIN. NULL for every existing template, which keeps the
suggestion exactly as before. Safe on prod.

Revision ID: zzzzzzzzzpartysug01
Revises: zzzzzzzzzletterhead01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzpartysug01"
down_revision = "zzzzzzzzzletterhead01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("template_groups", sa.Column("party_suggest", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("template_groups", "party_suggest")
