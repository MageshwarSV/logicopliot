"""Self-learning ERP phase 7: skill_job_checks (one approved skill on one job - what it would set or
did set, and whether the ERP's final value agreed) and tenants.skills_apply_enabled (off: skills
are only previewed; on: approved skills set values in that customer's ERP Excel).
Every tenant starts OFF, so nothing changes until the Cargora team switches a customer on.

Revision ID: s1skilluse01
Revises: r1learn01
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision = "s1skilluse01"
down_revision = "r1learn01"
branch_labels = None
depends_on = None


def _s(name: str, length: int, **kw) -> sa.Column:
    return sa.Column(name, sa.String(length), nullable=False, server_default="", **kw)


def upgrade() -> None:
    op.create_table(
        "skill_job_checks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False, index=True),
        sa.Column("rule_id", sa.String(36), nullable=False, index=True),
        sa.Column("job_id", sa.String(36), nullable=False, index=True),
        _s("job_reference", 255), _s("job_field", 100),
        sa.Column("before_value", sa.Text(), nullable=False, server_default=""),
        sa.Column("skill_value", sa.Text(), nullable=False, server_default=""),
        sa.Column("final_value", sa.Text(), nullable=False, server_default=""),
        sa.Column("applied", sa.Boolean(), nullable=False, server_default=sa.false()),
        _s("verdict", 10),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("rule_id", "job_id", name="uq_skill_job_check"),
    )
    op.add_column("tenants", sa.Column("skills_apply_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("tenants", "skills_apply_enabled")
    op.drop_table("skill_job_checks")
