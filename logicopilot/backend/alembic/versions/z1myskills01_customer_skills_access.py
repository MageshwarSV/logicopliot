"""My Skills: a customer's Tenant Admin may see, test, approve and apply its own skills - once the
Cargora team allows it (Skill Studio > Apply to jobs). Off for every customer to start with.

Revision ID: z1myskills01
Revises: y1skipfield01
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision = "z1myskills01"
down_revision = "y1skipfield01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("skills_customer_access", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("tenants", "skills_customer_access")
