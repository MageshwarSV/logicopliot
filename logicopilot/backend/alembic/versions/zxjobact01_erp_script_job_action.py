"""ERP script as a JOB ACTION: a button on finished jobs of chosen templates ("Get checklist")

Revision ID: zxjobact01
Revises: zymintsw01
"""
import sqlalchemy as sa
from alembic import op

revision = "zxjobact01"
down_revision = "zymintsw01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("erp_scripts", sa.Column("action_label", sa.String(100), nullable=True))
    op.add_column("erp_scripts", sa.Column("action_template_ids", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("erp_scripts", "action_template_ids")
    op.drop_column("erp_scripts", "action_label")
