"""Air Import: freight and misc charges only from a freight certificate (a template switch, off).

Revision ID: zzzzzzzzzzawbcharges01
Revises: zzzzzzzzzzsparelogin01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzawbcharges01"
down_revision = "zzzzzzzzzzsparelogin01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("template_groups", sa.Column("charges_need_certificate", sa.Boolean(), nullable=False,
                                               server_default="false"))


def downgrade() -> None:
    op.drop_column("template_groups", "charges_need_certificate")
