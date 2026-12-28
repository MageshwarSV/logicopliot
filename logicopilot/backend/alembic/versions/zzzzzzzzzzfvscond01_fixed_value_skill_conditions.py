"""Fixed value skill: optional conditions on the job's own values ("Consignee Address contains MOOWR")

Revision ID: zzzzzzzzzzfvscond01
Revises: zzzzzzzzzzaicredit01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzfvscond01"
down_revision = "zzzzzzzzzzaicredit01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("fixed_value_skills", sa.Column("conditions", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("fixed_value_skills", "conditions")
