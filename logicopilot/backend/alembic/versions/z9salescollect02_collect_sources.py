"""Sales collecting agent: which sources a run used (google / osm).

Revision ID: z9salescollect02
Revises: z8salescollect01
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op

revision = "z9salescollect02"
down_revision = "z8salescollect01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("sales_collect_runs") as batch:
        batch.add_column(sa.Column("sources", sa.JSON(), nullable=True))
    op.execute("UPDATE sales_collect_runs SET sources = '[\"google\"]' WHERE sources IS NULL")


def downgrade() -> None:
    with op.batch_alter_table("sales_collect_runs") as batch:
        batch.drop_column("sources")
