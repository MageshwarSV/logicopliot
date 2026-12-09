"""mail intake / auto-forward: customer source mailboxes, their rules, and the log of every mail looked at

Revises ztchkap01 (production's head) so production can take Mail intake on its own; main joins it in
zwmerge05. Tables are created only when missing (SIT ran an earlier copy of this migration).

Revision ID: zvmint01
Revises: ztchkap01
"""
import sqlalchemy as sa
from alembic import op

revision = "zvmint01"
down_revision = "ztchkap01"
branch_labels = None
depends_on = None


def _stamps():
    return [sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False)]


def _missing(name: str) -> bool:
    return name not in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if not _missing("mail_intake_sources"):
        return      # already created (SIT ran an earlier copy of this migration)
    op.create_table(
        "mail_intake_sources",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("email", sa.String(320), nullable=False, unique=True),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("host", sa.String(255), nullable=False),
        sa.Column("app_password_encrypted", sa.Text(), nullable=False),
        sa.Column("folder", sa.String(255), nullable=False, server_default="INBOX"),
        sa.Column("mode", sa.String(10), nullable=False, server_default="watch"),
        sa.Column("last_uid", sa.Integer(), nullable=True),
        sa.Column("uid_validity", sa.String(32), nullable=True),
        sa.Column("last_check_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_forward_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("last_test", sa.JSON(), nullable=True),
        *_stamps(),
    )
    op.create_index("ix_mail_intake_sources_tenant_id", "mail_intake_sources", ["tenant_id"])
    op.create_table(
        "mail_intake_rules",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_id", sa.String(36), sa.ForeignKey("mail_intake_sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("destination_mailbox_id", sa.String(36), sa.ForeignKey("connected_mailboxes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("must_contain", sa.JSON(), nullable=False),
        sa.Column("any_of", sa.JSON(), nullable=False),
        sa.Column("never_if", sa.JSON(), nullable=False),
        sa.Column("senders_allowed", sa.JSON(), nullable=False),
        sa.Column("senders_blocked", sa.JSON(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        *_stamps(),
    )
    op.create_index("ix_mail_intake_rules_tenant_id", "mail_intake_rules", ["tenant_id"])
    op.create_index("ix_mail_intake_rules_source_id", "mail_intake_rules", ["source_id"])
    op.create_table(
        "mail_intake_log",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_id", sa.String(36), sa.ForeignKey("mail_intake_sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("message_id", sa.String(998), nullable=False),
        sa.Column("uid", sa.Integer(), nullable=True),
        sa.Column("sender", sa.String(320), nullable=False, server_default=""),
        sa.Column("subject", sa.String(500), nullable=False, server_default=""),
        sa.Column("rule_id", sa.String(36), sa.ForeignKey("mail_intake_rules.id", ondelete="SET NULL"), nullable=True),
        sa.Column("rule_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("decision", sa.String(12), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("destination_email", sa.String(320), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("source_id", "message_id", name="uq_mail_intake_log_source_msg"),
    )
    op.create_index("ix_mail_intake_log_tenant_id", "mail_intake_log", ["tenant_id"])
    op.create_index("ix_mail_intake_log_source_id", "mail_intake_log", ["source_id"])
    op.create_index("ix_mail_intake_log_decision", "mail_intake_log", ["decision"])
    op.create_index("ix_mail_intake_log_created_at", "mail_intake_log", ["created_at"])


def downgrade() -> None:
    op.drop_table("mail_intake_log")
    op.drop_table("mail_intake_rules")
    op.drop_table("mail_intake_sources")
