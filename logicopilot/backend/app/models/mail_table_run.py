from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class MailTableRun(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One mail whose TABLE is entered into the ERP, group by group - never a Cargora job.

    Set up per mailbox (ConnectedMailbox.table_run_config). Built for Ex-Bond checklist mails:
    the table's rows are grouped by WH.BOE NO, each group runs the chosen ERP script in its own
    tab, and when every group is finished the sender gets the table back with the job numbers
    in a new column (body + Excel). See app/core/mail_table_runs.py.

    status: waiting -> running -> done (every group has a job number) | failed (some did not)
    -> replied once the answer mail is sent.
    """

    __tablename__ = "mail_table_runs"

    tenant_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"),
                                                  nullable=True, index=True)
    mailbox_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("connected_mailboxes.id", ondelete="SET NULL"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, default="Ex-Bond")
    message_id: Mapped[str] = mapped_column(String(998), nullable=False, index=True)
    sender: Mapped[str | None] = mapped_column(String(320), nullable=True)
    subject: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # the raw mail, kept on disk so the reply can thread to it and a retry can re-read it
    eml_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # the config as it was when the mail came in (script, columns, dry run ...)
    config: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # the table as read: {"headers": [...], "rows": [[...], ...]} - rows already filled down
    table: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="waiting", index=True)
    groups_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    replied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reply_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class MailTableRunItem(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One group of a MailTableRun - one BOE - entered by one ERP run in its own tab.

    status: waiting | running | done | failed | skipped (the mail already carried a job number
    for it - never entered twice)."""

    __tablename__ = "mail_table_run_items"

    run_id: Mapped[str] = mapped_column(String(36), ForeignKey("mail_table_runs.id", ondelete="CASCADE"),
                                        nullable=False, index=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    group_key: Mapped[str] = mapped_column(String(200), nullable=False)
    # {"values": {field: value}, "rows": {field: [line values]}, "lines": [row indexes]}
    payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="waiting", index=True)
    result: Mapped[str | None] = mapped_column(String(200), nullable=True)   # the job number
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    screenshot_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # the robot's step-by-step log of the last ERP run (last 20,000 chars) - which step ran,
    # was skipped or waited, so a "check the ERP" BOE can be explained afterwards
    run_log: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
