"""Sales lead stage_at (2026-12-22): when the lead entered its stage - the phone Pipeline's "days in stage".

Backfill (safe on production data): the time of the lead's latest stage change in its activity log; a lead
never moved keeps it empty and is counted from when it was added.

Revision ID: zzzzzzzzzsalesstage01
Revises: zzzzzzzzzsalescontact01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzsalesstage01"
down_revision = "zzzzzzzzzsalescontact01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sales_leads", sa.Column("stage_at", sa.DateTime(timezone=True), nullable=True))
    bind = op.get_bind()
    for lead_id, at in bind.execute(sa.text(
            "SELECT lead_id, MAX(created_at) FROM sales_activities WHERE kind = 'stage' GROUP BY lead_id")).fetchall():
        bind.execute(sa.text("UPDATE sales_leads SET stage_at = :at WHERE id = :id"), {"at": at, "id": lead_id})


def downgrade() -> None:
    op.drop_column("sales_leads", "stage_at")
