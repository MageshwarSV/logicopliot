"""Tenant: docket_letterhead (2026-12-24) - the company printed at the top of a tenant's job
dockets (name, address, e-mail, website, phone, logo). NULL for every existing tenant, which
keeps the docket's built-in letterhead exactly as before. Safe on prod.

Revision ID: zzzzzzzzzletterhead01
Revises: zzzzzzzzzpdftext01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzletterhead01"
down_revision = "zzzzzzzzzpdftext01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("docket_letterhead", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("tenants", "docket_letterhead")
