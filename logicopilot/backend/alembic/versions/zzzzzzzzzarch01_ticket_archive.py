"""Tickets archive (2026-12-20): archived_at on a support item - set when someone presses Archive on
a Fixed ticket. A Fixed ticket is also counted archived once it has been fixed for ARCHIVE_AFTER_DAYS
(app/models/support_item.py); moving it back to Open / In Progress clears it.

Revision ID: zzzzzzzzzarch01
Revises: zzzzzzzzzcustk01
Create Date: 2026-12-20
"""

import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzarch01"
down_revision = "zzzzzzzzzcustk01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("support_items", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("support_items", "archived_at")
