"""How a copy goes out is chosen per branch: ooc_mailboxes.branch_how {"MAA": "reply" | "emails" | "off"}. send_how is
what a branch that is not in it gets. LEO mailboxes: the branches they already have copies of stay a reply-all, every
other branch is "off" until somebody chooses.

Revision ID: zzzzzzzzzzleobranch01
Revises: zzzzzzzzzzleoreply01
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzleobranch01"
down_revision = "zzzzzzzzzzleoreply01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ooc_mailboxes", sa.Column("branch_how", sa.JSON(), nullable=True))
    con = op.get_bind()
    for mid, how in con.execute(sa.text("SELECT id, send_how FROM ooc_mailboxes WHERE copy_kind = 'leo'")).all():
        got = con.execute(sa.text(
            "SELECT DISTINCT r.branch FROM ooc_copies c JOIN erp_job_register r ON r.tenant_id = c.tenant_id "
            "AND r.erp_job_no = c.erp_job_no WHERE c.mailbox_id = :m AND c.erp_job_no <> '' AND r.branch <> ''"), {"m": mid}).all()
        con.execute(sa.text("UPDATE ooc_mailboxes SET branch_how = :b, send_how = 'off' WHERE id = :m"),
                    {"m": mid, "b": json.dumps({b: how for (b,) in got})})


def downgrade() -> None:
    op.execute("UPDATE ooc_copies SET status = 'no_quotation' WHERE status = 'branch_off'")
    op.execute("UPDATE ooc_mailboxes SET send_how = 'reply' WHERE copy_kind = 'leo'")
    op.drop_column("ooc_mailboxes", "branch_how")
