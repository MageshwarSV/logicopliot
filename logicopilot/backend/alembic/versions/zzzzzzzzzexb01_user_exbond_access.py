"""Super Admin's per-user switch for the "Ex-Bond Jobs" page (users.exbond_access).
Additive: one column, false for everyone - nobody sees the page until a Super Admin switches it on.

Revision ID: zzzzzzzzzexb01
Revises: zzzzzzzzzdsr01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzexb01"
down_revision = "zzzzzzzzzdsr01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("exbond_access", sa.Boolean(), nullable=False,
                                     server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("users", "exbond_access")
