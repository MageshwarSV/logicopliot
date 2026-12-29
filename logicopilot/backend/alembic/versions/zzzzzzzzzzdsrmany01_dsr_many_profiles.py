"""DSR: many per company, each customer's own columns, typed values, and its mail.

dsr_profiles gets its columns / match / mail settings (mail off by default; the DSR there already keeps JUSDA's
layout), erp_job_details when the whole job was read, and two tables: dsr_cells (typed by the staff), dsr_sends (log).

Revision ID: zzzzzzzzzzdsrmany01
Revises: zzzzzzzzzzbonderpbr01
"""
import sqlalchemy as sa
from alembic import op

revision = "zzzzzzzzzzdsrmany01"
down_revision = "zzzzzzzzzzbonderpbr01"
branch_labels = None
depends_on = None


def _text(name: str, type_, default: str = "") -> sa.Column:
    return sa.Column(name, type_, nullable=False, server_default=default)


NEW = [
    lambda: _text("match_by", sa.String(20), "customer"), lambda: _text("format", sa.String(40), "jusda"),
    lambda: sa.Column("columns", sa.JSON(), nullable=True), lambda: sa.Column("cleared_columns", sa.JSON(), nullable=True),
    lambda: _text("mail_mode", sa.String(10), "off"), lambda: _text("mailbox_id", sa.String(36)),
    lambda: _text("mail_to", sa.Text()), lambda: _text("mail_cc", sa.Text()),
    lambda: _text("send_time", sa.String(5), "09:00"), lambda: sa.Column("send_days", sa.JSON(), nullable=True),
    lambda: _text("mail_subject", sa.String(300)), lambda: _text("mail_body", sa.Text()),
    lambda: _text("hold_after_hours", sa.Integer(), "24"),
]


def _stamps() -> list[sa.Column]:
    return [sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)]


def upgrade() -> None:
    for make in NEW:
        op.add_column("dsr_profiles", make())
    op.add_column("erp_job_details", sa.Column("full_read_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "dsr_cells", sa.Column("id", sa.String(36), primary_key=True), _text("tenant_id", sa.String(36)),
        _text("profile_id", sa.String(36)), _text("erp_job_no", sa.String(60)), _text("column_key", sa.String(60)),
        _text("value", sa.Text()), _text("changed_by", sa.String(255)), *_stamps(),
        sa.UniqueConstraint("profile_id", "erp_job_no", "column_key", name="uq_dsr_cell"))
    op.create_table(
        "dsr_sends", sa.Column("id", sa.String(36), primary_key=True), _text("tenant_id", sa.String(36)),
        _text("profile_id", sa.String(36)), sa.Column("slot", sa.String(10), nullable=True),
        _text("status", sa.String(10), "sending"), _text("reason", sa.Text()), _text("mail_from", sa.String(320)),
        _text("mail_to", sa.Text()), _text("mail_cc", sa.Text()), _text("subject", sa.String(500)),
        _text("file_name", sa.String(255)), _text("message_id", sa.String(998)), _text("jobs", sa.Integer(), "0"),
        _text("sent_by", sa.String(255)), sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True), *_stamps(),
        sa.UniqueConstraint("profile_id", "slot", name="uq_dsr_send_slot"))
    for t in ("dsr_cells", "dsr_sends"):
        for c in ("tenant_id", "profile_id"):
            op.create_index(f"ix_{t}_{c}", t, [c])


def downgrade() -> None:
    op.drop_table("dsr_sends")
    op.drop_table("dsr_cells")
    op.drop_column("erp_job_details", "full_read_at")
    for make in reversed(NEW):
        op.drop_column("dsr_profiles", make().name)
