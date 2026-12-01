"""Skill rules: the exact job-screen field a Cargora rule sets (job_field = template label_name,
job_field_display = its screen name) and a real job as the rule's example (example_job_id).
Additive, with defaults.

Revision ID: n3skillexample01
Revises: n2skillscope01
Create Date: 2026-12-02
"""

from alembic import op
import sqlalchemy as sa

revision = "n3skillexample01"
down_revision = "n2skillscope01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("skill_rules", sa.Column("job_field", sa.String(100), nullable=False, server_default=""))
    op.add_column("skill_rules", sa.Column("job_field_display", sa.String(255), nullable=False, server_default=""))
    op.add_column("skill_rules", sa.Column("example_job_id", sa.String(36), nullable=True))


def downgrade() -> None:
    for c in ("example_job_id", "job_field_display", "job_field"):
        op.drop_column("skill_rules", c)
