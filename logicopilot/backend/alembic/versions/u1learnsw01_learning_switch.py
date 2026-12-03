"""Skill Studio > Learn & apply: the self-learning ERP run's on/off switch moves from the server's
.env (ERP_LEARNING_ENABLED) to the database, so the Cargora team flips it on screen. Starts OFF.

Revision ID: u1learnsw01
Revises: t1workpath01
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision = "u1learnsw01"
down_revision = "t1workpath01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("system_settings", sa.Column("erp_learning_on", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("system_settings", sa.Column("erp_learning_changed_by", sa.String(255), nullable=False, server_default=""))
    op.add_column("system_settings", sa.Column("erp_learning_changed_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("system_settings", "erp_learning_changed_at")
    op.drop_column("system_settings", "erp_learning_changed_by")
    op.drop_column("system_settings", "erp_learning_on")
