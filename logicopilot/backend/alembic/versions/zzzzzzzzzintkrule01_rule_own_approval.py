"""mail intake: each rule carries its own approval (approved_version / approved_at / approved_by).

Before, one approval covered every rule of a mailbox and any rule change put the whole mailbox back to Watch
only. Now forwarding uses each rule's approved copy; a new or edited rule only waits for its own approval.

Nothing stops on deploy: every active rule of a mailbox whose rules are approved today (its fingerprint still
matches, or it was On from before approvals existed) gets its current version as its approved copy, with that
mailbox's approver and time. Rules of a mailbox not approved today stay waiting for approval, as before.

Revision ID: zzzzzzzzzintkrule01
Revises: zzzzzzzzzexblog01
"""
import hashlib
import json
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzintkrule01"
down_revision = "zzzzzzzzzexblog01"
branch_labels = None
depends_on = None

LISTS = ("must_contain", "any_of", "never_if", "senders_allowed", "senders_blocked", "to_contains",
         "body_contains", "attachment_name_contains", "attachment_types")
HASH_KEYS = ("destination_mailbox_id", "must_contain", "any_of", "never_if", "senders_allowed", "senders_blocked",
             "to_contains", "body_contains", "has_attachment", "attachment_name_contains", "attachment_types", "priority")


def _aware(t):
    return t.replace(tzinfo=t.tzinfo or timezone.utc) if t else None


def _old_hash(rows) -> str:
    """app/core/mail_intake.rules_hash as it was before this change."""
    data = []
    for r in rows:
        d = {k: r[k] for k in HASH_KEYS}
        if r["each_mail_new_from"] is not None:
            d["each_mail_new_from"] = r["each_mail_new_from"]
        data.append(d)
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


def _snapshot(r) -> dict:
    """app/core/mail_intake.rule_snapshot."""
    d = {k: [str(x) for x in (r[k] or [])] for k in LISTS}
    d["destination_mailbox_id"] = r["destination_mailbox_id"]
    d["has_attachment"] = bool(r["has_attachment"])
    d["priority"] = int(r["priority"] if r["priority"] is not None else 100)
    t = _aware(r["each_mail_new_from"])
    d["each_mail_new_from"] = t.isoformat() if t else None
    return d


def upgrade() -> None:
    op.add_column("mail_intake_rules", sa.Column("approved_version", sa.JSON(), nullable=True))
    op.add_column("mail_intake_rules", sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("mail_intake_rules", sa.Column("approved_by", sa.String(255), nullable=False, server_default=""))

    rules = sa.table("mail_intake_rules", sa.column("id", sa.String), sa.column("source_id", sa.String),
                     sa.column("active", sa.Boolean), sa.column("created_at", sa.DateTime(timezone=True)),
                     sa.column("destination_mailbox_id", sa.String), sa.column("has_attachment", sa.Boolean),
                     sa.column("priority", sa.Integer), sa.column("each_mail_new_from", sa.DateTime(timezone=True)),
                     sa.column("approved_version", sa.JSON), sa.column("approved_at", sa.DateTime(timezone=True)),
                     sa.column("approved_by", sa.String), *[sa.column(k, sa.JSON) for k in LISTS])
    sources = sa.table("mail_intake_sources", sa.column("id", sa.String), sa.column("mode", sa.String),
                       sa.column("approved_hash", sa.String), sa.column("approved_at", sa.DateTime(timezone=True)),
                       sa.column("approved_by", sa.String))
    bind = op.get_bind()
    now = datetime.now(timezone.utc)
    for s in bind.execute(sa.select(sources)).mappings().all():
        rows = bind.execute(sa.select(rules).where(rules.c.source_id == s["id"], rules.c.active.is_(True))
                            .order_by(rules.c.priority, rules.c.created_at)).mappings().all()
        if not rows:
            continue
        legacy = s["mode"] == "on" and s["approved_hash"] is None and s["approved_at"] is None
        if not (legacy or (s["approved_hash"] and s["approved_hash"] == _old_hash(rows))):
            continue
        by = s["approved_by"] or ("On before approvals existed" if legacy else "")
        for r in rows:
            bind.execute(rules.update().where(rules.c.id == r["id"]).values(
                approved_version=_snapshot(r), approved_at=s["approved_at"] or now, approved_by=by[:255]))


def downgrade() -> None:
    op.drop_column("mail_intake_rules", "approved_by")
    op.drop_column("mail_intake_rules", "approved_at")
    op.drop_column("mail_intake_rules", "approved_version")
