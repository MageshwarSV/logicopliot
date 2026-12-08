"""Checklist for approval (8 Dec 2026, 4S): the checklist mail sent to the client from the company's own
email id - app/core/checklist_approval.py.

  ChecklistMailSettings  one per company: the email id it is sent from (and replies read from), the CC
                         lists, the one common mail (subject / text). Set by the Tenant Admin.
  ApprovalContact        who gets it: To / CC for a client x branch x shipment type ("" = any); the most
                         specific row wins. Typed in, uploaded from Excel, or saved from the extension.
  ChecklistSend          each checklist mail sent: to whom, the PDF, and (later) the client's reply.
"""
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class ChecklistMailSettings(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "checklist_mail_settings"

    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"),
                                           nullable=False, unique=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    from_email: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    from_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    smtp_host: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    smtp_port: Mapped[int] = mapped_column(Integer, nullable=False, default=465)
    imap_host: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    imap_port: Mapped[int] = mapped_column(Integer, nullable=False, default=993)
    username: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    password_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    cc_default: Mapped[list | None] = mapped_column(JSON, nullable=True)          # ["ops@..."]
    cc_by_branch: Mapped[dict | None] = mapped_column(JSON, nullable=True)        # {"MAA": ["maa@..."]}
    subject_template: Mapped[str] = mapped_column(Text, nullable=False, default="")
    body_template: Mapped[str] = mapped_column(Text, nullable=False, default="")
    last_test_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_test_result: Mapped[str] = mapped_column(Text, nullable=False, default="")


class ApprovalContact(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "approval_contacts"

    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"),
                                           nullable=False, index=True)
    client: Mapped[str] = mapped_column(String(255), nullable=False, default="")   # "" = any client
    branch: Mapped[str] = mapped_column(String(100), nullable=False, default="")   # "" = any branch
    stream: Mapped[str] = mapped_column(String(100), nullable=False, default="")   # "" = any shipment type
    to_emails: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    cc_emails: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="admin")   # admin | excel | extension
    created_by_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"),
                                                      nullable=True)


class ChecklistSend(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "checklist_sends"

    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"),
                                           nullable=False, index=True)
    job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("jobs.id", ondelete="SET NULL"),
                                               nullable=True, index=True)
    erp_job_no: Mapped[str] = mapped_column(String(100), nullable=False, default="", index=True)
    client: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    branch: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    stream: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    to_emails: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    cc_emails: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    subject: Mapped[str] = mapped_column(Text, nullable=False, default="")
    message_id: Mapped[str] = mapped_column(String(255), nullable=False, default="", index=True)
    pdf_path: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="sent")    # sent | failed | test
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sent_by_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"),
                                                   nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    # The client's answer (part E, read from the company mailbox): approved | correction | replied
    reply_status: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    reply_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    reply_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
