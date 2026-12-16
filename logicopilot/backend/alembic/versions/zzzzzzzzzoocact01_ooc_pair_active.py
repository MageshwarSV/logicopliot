"""OOC Copy Forwarding: an active flag on each quotation name + branch (16 Dec 2026). Every pair is listed
by default as not active; only active ones are forwarded. Pairs saved before stay active.

Revision ID: zzzzzzzzzoocact01
Revises: zzzzzzzzzoocfoot01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzoocact01"
down_revision = "zzzzzzzzzoocfoot01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ooc_quotation_emails", sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade() -> None:
    op.drop_column("ooc_quotation_emails", "active")
