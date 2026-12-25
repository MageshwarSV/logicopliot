"""4S Air Import: freight and misc charges only from a freight certificate - on, with no switch to look for.

4S's own rule, asked for several times. No other tenant's template is changed.

Revision ID: zzzzzzzzzzawbcharges02
Revises: zzzzzzzzzzawbcharges01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzawbcharges02"
down_revision = "zzzzzzzzzzawbcharges01"
branch_labels = None
depends_on = None

_SET = """UPDATE template_groups SET charges_need_certificate = :on
          WHERE lower(trim(mode)) = 'air import'
            AND tenant_id IN (SELECT id FROM tenants WHERE lower(trim(name)) = '4s logistics')"""


def upgrade() -> None:
    op.execute(sa.text(_SET).bindparams(on=True))


def downgrade() -> None:
    op.execute(sa.text(_SET).bindparams(on=False))
