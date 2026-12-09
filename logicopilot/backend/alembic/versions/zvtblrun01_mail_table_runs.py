"""mail table runs: an Ex-Bond mail's table entered into the ERP group by group

connected_mailboxes.table_run_config, plus mail_table_runs / mail_table_run_items.
See app/core/mail_table_runs.py.

Revision ID: zvtblrun01
Revises: zvmint01 (production: mail intake)
"""
import sqlalchemy as sa
from alembic import op

revision = "zvtblrun01"
down_revision = "zvmint01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("connected_mailboxes", sa.Column("table_run_config", sa.JSON(), nullable=True))
    op.create_table(
        "mail_table_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True),
        sa.Column("mailbox_id", sa.String(36), sa.ForeignKey("connected_mailboxes.id", ondelete="SET NULL"), nullable=True),
        sa.Column("name", sa.String(100), nullable=False, server_default="Ex-Bond"),
        sa.Column("message_id", sa.String(998), nullable=False),
        sa.Column("sender", sa.String(320), nullable=True),
        sa.Column("subject", sa.String(500), nullable=True),
        sa.Column("eml_path", sa.String(500), nullable=True),
        sa.Column("config", sa.JSON(), nullable=True),
        sa.Column("table", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="waiting"),
        sa.Column("groups_total", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("replied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reply_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_mail_table_runs_tenant_id", "mail_table_runs", ["tenant_id"])
    op.create_index("ix_mail_table_runs_mailbox_id", "mail_table_runs", ["mailbox_id"])
    op.create_index("ix_mail_table_runs_message_id", "mail_table_runs", ["message_id"])
    op.create_index("ix_mail_table_runs_status", "mail_table_runs", ["status"])
    op.create_table(
        "mail_table_run_items",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("mail_table_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("group_key", sa.String(200), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="waiting"),
        sa.Column("result", sa.String(200), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("screenshot_path", sa.String(500), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_mail_table_run_items_run_id", "mail_table_run_items", ["run_id"])
    op.create_index("ix_mail_table_run_items_status", "mail_table_run_items", ["status"])


def downgrade() -> None:
    op.drop_table("mail_table_run_items")
    op.drop_table("mail_table_runs")
    op.drop_column("connected_mailboxes", "table_run_config")
