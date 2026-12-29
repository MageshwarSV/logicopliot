"""Other branches one ERP branch login also serves, one after another (erp_branch_sessions.extra_branches).

One new empty column; empty = the login serves its own branch only, as before.

Revision ID: zzzzzzzzzzbranchshare01
Revises: zzzzzzzzzzawbcharges03
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzbranchshare01"
down_revision = "zzzzzzzzzzawbcharges03"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("erp_branch_sessions", sa.Column("extra_branches", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("erp_branch_sessions", "extra_branches")
