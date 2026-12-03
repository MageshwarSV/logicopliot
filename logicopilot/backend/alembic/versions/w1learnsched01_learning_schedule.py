"""Skill Studio > Switches: the learning run's schedule (hours, how often, jobs per run, which
streams and how many days after sending) is set on screen, kept in system_settings. NULL = the
.env defaults (ERP_LEARNING_HOURS, _EVERY_MINUTES, _BATCH, _WAIT_DAYS).

Revision ID: w1learnsched01
Revises: v1applykind01
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision = "w1learnsched01"
down_revision = "v1applykind01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("system_settings", sa.Column("erp_learning_schedule", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("system_settings", "erp_learning_schedule")
