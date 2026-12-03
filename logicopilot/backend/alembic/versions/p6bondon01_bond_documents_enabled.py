"""Bond documents: a per-tenant on/off switch, off until it is turned on.

Follows the switches already on tenants - print_allowed, auto_erp_allowed - which are all off
by default: a customer who has not asked for the feature should not find it on their screens.

Revision ID: p6bondon01
Revises: q1screenmap01
Create Date: 2026-12-03

Re-pointed onto q1screenmap01: that landed from another branch while this was being written
and both had been written against p5bondhead01, which left alembic with two heads and nothing
able to upgrade. Theirs was already applied, so this one moves - a colleague's migration that
has run somewhere is never rewritten.
"""

import sqlalchemy as sa
from alembic import op

revision = "p6bondon01"
down_revision = "q1screenmap01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("bond_documents_enabled", sa.Boolean(), nullable=False,
                                       server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("tenants", "bond_documents_enabled")
