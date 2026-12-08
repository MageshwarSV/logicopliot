"""job owner rule (users) and Checklist sent (jobs) - the operator phone's To do list

users.job_owner_rule: which jobs this operator owns - {"clients": [...], "branches": [...], "streams": [...]};
an empty list = any (app/core/job_owner.py). jobs.checklist_sent_at / checklist_sent_by_id: the operator
swiped "Checklist sent" on the phone (or pressed it on the web). jobs.todo_pushed_at / needs_pushed_at: the
phone was told once ("new job in ERP" / "stopped - needs you"); users.todo_reminded: the last 2 PM / 6 PM
reminder slot sent (app/core/operator_todo.py).

Revises zpopdev01 (production's head) so production can take it without zmengine01; main joins it in
zsmerge03.

Revision ID: zrowner01
Revises: zpopdev01
"""
import sqlalchemy as sa
from alembic import op

revision = "zrowner01"
down_revision = "zpopdev01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("job_owner_rule", sa.JSON(), nullable=True))
    op.add_column("jobs", sa.Column("checklist_sent_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("jobs", sa.Column("checklist_sent_by_id", sa.String(36),
                                    sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True))
    op.create_index("ix_jobs_checklist_sent_at", "jobs", ["checklist_sent_at"])
    op.add_column("jobs", sa.Column("todo_pushed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("jobs", sa.Column("needs_pushed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("todo_reminded", sa.String(20), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "todo_reminded")
    op.drop_column("jobs", "needs_pushed_at")
    op.drop_column("jobs", "todo_pushed_at")
    op.drop_index("ix_jobs_checklist_sent_at", table_name="jobs")
    op.drop_column("jobs", "checklist_sent_by_id")
    op.drop_column("jobs", "checklist_sent_at")
    op.drop_column("users", "job_owner_rule")
