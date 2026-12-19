"""mail intake: AI check (a switch per customer mailbox, off by default; its answer on each log row), where a
rule came from, and suggested rules.

Revision ID: zzzzzzzzzmailai01
Revises: zzzzzzzzzshipchk01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzmailai01"
down_revision = "zzzzzzzzzshipchk01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mail_intake_sources", sa.Column("ai_check", sa.String(10), nullable=False, server_default="off"))
    op.add_column("mail_intake_log", sa.Column("ai_answer", sa.String(10), nullable=False, server_default=""))
    op.add_column("mail_intake_log", sa.Column("ai_note", sa.Text(), nullable=False, server_default=""))
    op.create_index("ix_mail_intake_log_ai_answer", "mail_intake_log", ["ai_answer"])
    op.add_column("mail_intake_rules", sa.Column("origin", sa.String(300), nullable=False, server_default=""))
    op.create_table(
        "mail_rule_suggestions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_id", sa.String(36), sa.ForeignKey("mail_intake_sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("key", sa.String(300), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("senders_allowed", sa.JSON(), nullable=False),
        sa.Column("must_contain", sa.JSON(), nullable=False),
        sa.Column("never_if", sa.JSON(), nullable=False),
        sa.Column("destination_mailbox_id", sa.String(36), sa.ForeignKey("connected_mailboxes.id", ondelete="SET NULL"),
                  nullable=True),
        sa.Column("examples", sa.JSON(), nullable=False),
        sa.Column("test", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="open"),
        sa.Column("rule_id", sa.String(36), sa.ForeignKey("mail_intake_rules.id", ondelete="SET NULL"), nullable=True),
        sa.Column("decided_by", sa.String(255), nullable=False, server_default=""),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("source_id", "key", name="uq_mail_rule_suggestion_key"),
    )
    op.create_index("ix_mail_rule_suggestions_tenant_id", "mail_rule_suggestions", ["tenant_id"])
    op.create_index("ix_mail_rule_suggestions_source_id", "mail_rule_suggestions", ["source_id"])
    op.create_index("ix_mail_rule_suggestions_status", "mail_rule_suggestions", ["status"])
    op.create_index("ix_mail_rule_suggestions_created_at", "mail_rule_suggestions", ["created_at"])


def downgrade() -> None:
    op.drop_table("mail_rule_suggestions")
    op.drop_column("mail_intake_rules", "origin")
    op.drop_index("ix_mail_intake_log_ai_answer", table_name="mail_intake_log")
    op.drop_column("mail_intake_log", "ai_note")
    op.drop_column("mail_intake_log", "ai_answer")
    op.drop_column("mail_intake_sources", "ai_check")
