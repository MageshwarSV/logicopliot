"""tracking: tracked_containers.terminal_site + stage_since (check engine)

Revision ID: t0003
Revises: t0002
"""
import sqlalchemy as sa
from alembic import op

revision = "t0003"
down_revision = "t0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tracked_containers", sa.Column("terminal_site", sa.String(30), nullable=False, server_default=""))
    op.add_column("tracked_containers", sa.Column("stage_since", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("tracked_containers", "stage_since")
    op.drop_column("tracked_containers", "terminal_site")
