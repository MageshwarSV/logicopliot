"""OOC Copy Automation, own mailboxes: the ICEGATE mailbox is connected under OOC only (not Mail intake);
customer emails per ERP quotation name + BRANCH; the ERP job register keeps the quotation branch.

Data kept: each ooc_settings row becomes an ooc_mailboxes row with the SAME id, its login copied from the
Mail intake source it pointed at (so ooc_copies rows stay linked; source_id is renamed mailbox_id).

Revision ID: zzzzzzzzzooccopy02
Revises: zzzzzzzzzooccopy01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzooccopy02"
down_revision = "zzzzzzzzzooccopy01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("erp_job_register", sa.Column("quotation_branch", sa.String(255), nullable=False, server_default=""))

    op.create_table(
        "ooc_mailboxes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("email", sa.String(320), nullable=False, unique=True),
        sa.Column("name", sa.String(255), nullable=False, server_default=""),
        sa.Column("provider", sa.String(40), nullable=False, server_default=""),
        sa.Column("host", sa.String(255), nullable=False),
        sa.Column("folder", sa.String(255), nullable=False, server_default="INBOX"),
        sa.Column("app_password_encrypted", sa.Text(), nullable=False),
        sa.Column("mode", sa.String(10), nullable=False, server_default="watch"),
        sa.Column("start_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("check_every_minutes", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("last_uid", sa.Integer(), nullable=True),
        sa.Column("uid_validity", sa.String(40), nullable=True),
        sa.Column("last_check_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=False, server_default=""),
        sa.Column("changed_by", sa.String(255), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ooc_mailboxes_tenant_id", "ooc_mailboxes", ["tenant_id"])
    op.execute("""
        INSERT INTO ooc_mailboxes (id, tenant_id, email, name, provider, host, folder, app_password_encrypted, mode,
                                   start_from, check_every_minutes, last_uid, uid_validity, last_check_at, last_error,
                                   changed_by, created_at, updated_at)
        SELECT s.source_id, s.tenant_id, lower(m.email), coalesce(m.name, ''), coalesce(m.provider, ''), m.host,
               coalesce(nullif(m.folder, ''), 'INBOX'), m.app_password_encrypted,
               CASE s.mode WHEN 'off' THEN 'paused' ELSE s.mode END,
               s.start_from, s.check_every_minutes, s.last_uid, s.uid_validity, s.last_check_at, s.last_error,
               s.changed_by, s.created_at, s.updated_at
        FROM ooc_settings s JOIN mail_intake_sources m ON m.id = s.source_id
    """)
    op.drop_table("ooc_settings")

    op.add_column("ooc_quotation_emails", sa.Column("branch", sa.String(255), nullable=False, server_default=""))
    op.add_column("ooc_quotation_emails", sa.Column("branch_key", sa.String(255), nullable=False, server_default=""))
    op.drop_constraint("uq_ooc_quotation_email", "ooc_quotation_emails", type_="unique")
    op.create_unique_constraint("uq_ooc_quotation_email", "ooc_quotation_emails", ["tenant_id", "quotation_key", "branch_key"])

    op.drop_constraint("uq_ooc_copy_source_msg", "ooc_copies", type_="unique")
    op.drop_index("ix_ooc_copies_source_id", table_name="ooc_copies")
    op.alter_column("ooc_copies", "source_id", new_column_name="mailbox_id")
    op.create_index("ix_ooc_copies_mailbox_id", "ooc_copies", ["mailbox_id"])
    op.create_unique_constraint("uq_ooc_copy_mailbox_msg", "ooc_copies", ["mailbox_id", "message_id"])
    op.add_column("ooc_copies", sa.Column("quotation_branch", sa.String(255), nullable=False, server_default=""))
    op.add_column("ooc_copies", sa.Column("quotation_from", sa.String(20), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("ooc_copies", "quotation_from")
    op.drop_column("ooc_copies", "quotation_branch")
    op.drop_constraint("uq_ooc_copy_mailbox_msg", "ooc_copies", type_="unique")
    op.drop_index("ix_ooc_copies_mailbox_id", table_name="ooc_copies")
    op.alter_column("ooc_copies", "mailbox_id", new_column_name="source_id")
    op.create_index("ix_ooc_copies_source_id", "ooc_copies", ["source_id"])
    op.create_unique_constraint("uq_ooc_copy_source_msg", "ooc_copies", ["source_id", "message_id"])
    op.drop_constraint("uq_ooc_quotation_email", "ooc_quotation_emails", type_="unique")
    op.create_unique_constraint("uq_ooc_quotation_email", "ooc_quotation_emails", ["tenant_id", "quotation_key"])
    op.drop_column("ooc_quotation_emails", "branch_key")
    op.drop_column("ooc_quotation_emails", "branch")
    op.create_table(
        "ooc_settings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("source_id", sa.String(36), nullable=False, unique=True),
        sa.Column("mode", sa.String(10), nullable=False, server_default="off"),
        sa.Column("start_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("check_every_minutes", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("last_uid", sa.Integer(), nullable=True),
        sa.Column("uid_validity", sa.String(40), nullable=True),
        sa.Column("last_check_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=False, server_default=""),
        sa.Column("changed_by", sa.String(255), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.drop_table("ooc_mailboxes")
    op.drop_column("erp_job_register", "quotation_branch")
