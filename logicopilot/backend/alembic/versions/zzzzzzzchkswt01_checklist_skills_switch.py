"""tenants.checklist_skills_enabled: Skills from Checklists has its own switch, set only by the SaaS Admin

Until now the Skills from Checklists menu followed the Skills page switch (skills_customer_access).
It now has its own per-company switch in Skill Studio > Customer access; off for every company.

Revision ID: zzzzzzzchkswt01
Revises: zzzzchkcmp01 (production)
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzchkswt01"
down_revision = "zzzzchkcmp01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("checklist_skills_enabled", sa.Boolean(), nullable=False,
                                       server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("tenants", "checklist_skills_enabled")
