"""Office printing (P1): print agents, printers and the print queue.

  print_agents   an office PC / Raspberry Pi running the Cargora print agent (token hash only)
  printers       printers each agent can reach (device = OS printer name or socket://ip:9100)
  print_jobs     the queue: queued -> printing -> printed | failed | expired | cancelled

Additive only - nothing existing changes. See app/models/print_agent.py.

Revision ID: k1printagent01
Revises: j1supportapp01
Create Date: 2026-11-29
"""

from alembic import op
import sqlalchemy as sa

revision = "k1printagent01"
down_revision = "j1supportapp01"
branch_labels = None
depends_on = None


def _ts():
    return [sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False)]


def upgrade() -> None:
    op.create_table(
        "print_agents",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=True, unique=True),
        sa.Column("pairing_code_hash", sa.String(64), nullable=True),
        sa.Column("pairing_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("paired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.String(20), nullable=False, server_default=""),
        sa.Column("platform", sa.String(40), nullable=False, server_default=""),
        sa.Column("printers_seen", sa.JSON(), nullable=True),
        sa.Column("created_by_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        *_ts(),
    )
    op.create_index("ix_print_agents_tenant_id", "print_agents", ["tenant_id"])
    op.create_table(
        "printers",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("agent_id", sa.String(36), sa.ForeignKey("print_agents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("location", sa.String(120), nullable=False, server_default=""),
        sa.Column("device", sa.String(255), nullable=False),
        sa.Column("copies", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("duplex", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("tray", sa.String(60), nullable=False, server_default=""),
        sa.Column("staple", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        *_ts(),
    )
    op.create_index("ix_printers_tenant_id", "printers", ["tenant_id"])
    op.create_index("ix_printers_agent_id", "printers", ["agent_id"])
    op.create_table(
        "print_jobs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("printer_id", sa.String(36), sa.ForeignKey("printers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("job_id", sa.String(36), sa.ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("kind", sa.String(20), nullable=False, server_default="manual"),
        sa.Column("status", sa.String(20), nullable=False, server_default="queued"),
        sa.Column("title", sa.String(200), nullable=False, server_default=""),
        sa.Column("file_path", sa.String(500), nullable=True),
        sa.Column("pages", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("copies", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("not_before", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("claimed_by_agent_id", sa.String(36), sa.ForeignKey("print_agents.id", ondelete="SET NULL"), nullable=True),
        sa.Column("claimed_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("downloaded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("printed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("possibly_duplicate", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("requested_by_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        *_ts(),
    )
    op.create_index("ix_print_jobs_tenant_id", "print_jobs", ["tenant_id"])
    op.create_index("ix_print_jobs_printer_id", "print_jobs", ["printer_id"])
    op.create_index("ix_print_jobs_job_id", "print_jobs", ["job_id"])
    op.create_index("ix_print_jobs_status", "print_jobs", ["status"])


def downgrade() -> None:
    for ix in ("ix_print_jobs_status", "ix_print_jobs_job_id", "ix_print_jobs_printer_id", "ix_print_jobs_tenant_id"):
        op.drop_index(ix, table_name="print_jobs")
    op.drop_table("print_jobs")
    op.drop_index("ix_printers_agent_id", table_name="printers")
    op.drop_index("ix_printers_tenant_id", table_name="printers")
    op.drop_table("printers")
    op.drop_index("ix_print_agents_tenant_id", table_name="print_agents")
    op.drop_table("print_agents")
