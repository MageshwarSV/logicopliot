"""billable_page_events: not_billed - pages read for a duplicate job are not billed.

Additive: one nullable column. Backfill: the pages of every job flagged possible_duplicate right
now are marked "duplicate" (production, 18 Dec 2026: 20 jobs, 92 pages - all of them a second job
Cargora made for a shipment it already had). A person who approves such a job as a separate
shipment clears the mark, and its pages are billed again.

Revision ID: zzzzzzzzzdupbill01
Revises: zzzzzzzzzduparch01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzdupbill01"
down_revision = "zzzzzzzzzduparch01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("billable_page_events", sa.Column("not_billed", sa.String(length=40), nullable=True))
    op.execute(
        "UPDATE billable_page_events SET not_billed = 'duplicate' "
        "WHERE job_id IN (SELECT id FROM jobs WHERE status = 'possible_duplicate')"
    )


def downgrade() -> None:
    op.drop_column("billable_page_events", "not_billed")
