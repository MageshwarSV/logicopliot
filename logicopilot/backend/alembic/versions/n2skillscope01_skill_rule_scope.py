"""Skill rules: where a rule applies, as four answers - applies_in (cargora / erp), stream
(one mode or all), party_name (one importer / party or all); the customer is the existing
tenant_id and the ERP the existing erp_name. Additive, with defaults.

Revision ID: n2skillscope01
Revises: n1skills01
Create Date: 2026-12-02
"""

from alembic import op
import sqlalchemy as sa

revision = "n2skillscope01"
down_revision = "n1skills01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("skill_rules", sa.Column("applies_in", sa.String(10), nullable=False, server_default="cargora"))
    op.add_column("skill_rules", sa.Column("stream", sa.String(50), nullable=False, server_default=""))
    op.add_column("skill_rules", sa.Column("party_name", sa.String(255), nullable=False, server_default=""))


def downgrade() -> None:
    for c in ("party_name", "stream", "applies_in"):
        op.drop_column("skill_rules", c)
