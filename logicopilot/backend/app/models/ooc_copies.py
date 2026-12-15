"""OOC Copy Automation (app/core/ooc_copies.py): ICEGATE's final OOC copy of a Bill of Entry, read from
the customer's ICEGATE mailbox, matched to the ERP job and forwarded to the customer.

OocMailbox         the customer's ICEGATE mailbox, connected here only (not in Mail intake): login,
                   watch / test (sends only to its test email) / on / paused, where reading has got to (last_uid), from when, how often.
OocQuotationEmail  the customer's email address(es) for one ERP quotation name + branch (picked from
                   the tenant's Quotation Master) - the OOC copy of a job with that quotation goes there.
OocCopy            one OOC mail: what was read from it (BE, MAWB, HAWB, port), the ERP job it
                   matched, the quotation and addresses, and what happened (status). One row per
                   mail (mailbox + Message-ID), so a mail is never handled twice.
"""
from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

MODES = ("watch", "test", "on", "paused")
# would_send (watch) / test_sent (test email only) / sent / no_pdf / no_job / hbl_differs / no_quotation / no_email / error
STATUSES = ("would_send", "test_sent", "sent", "no_pdf", "no_job", "hbl_differs", "no_quotation", "no_email", "error")


class OocMailbox(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "ooc_mailboxes"

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    provider: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    host: Mapped[str] = mapped_column(String(255), nullable=False)
    folder: Mapped[str] = mapped_column(String(255), nullable=False, default="INBOX")
    app_password_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="watch")
    start_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    check_every_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    last_uid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    uid_validity: Mapped[str | None] = mapped_column(String(40), nullable=True)
    last_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    changed_by: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    # Test mode and "Send test" forward ONLY here (subject "[TEST]"), never to the customer
    test_email: Mapped[str] = mapped_column(String(320), nullable=False, default="", server_default="")


class OocQuotationEmail(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "ooc_quotation_emails"
    __table_args__ = (UniqueConstraint("tenant_id", "quotation_key", "branch_key", name="uq_ooc_quotation_email"),)

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    quotation: Mapped[str] = mapped_column(String(255), nullable=False)
    quotation_key: Mapped[str] = mapped_column(String(255), nullable=False)     # upper, single spaces
    branch: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    branch_key: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    emails: Mapped[str] = mapped_column(Text, nullable=False, default="")      # comma-separated
    note: Mapped[str] = mapped_column(String(255), nullable=False, default="")


class OocCopy(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "ooc_copies"
    __table_args__ = (UniqueConstraint("mailbox_id", "message_id", name="uq_ooc_copy_mailbox_msg"),)

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    mailbox_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    message_id: Mapped[str] = mapped_column(String(998), nullable=False)
    uid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    subject: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    be_no: Mapped[str] = mapped_column(String(20), nullable=False, default="", index=True)
    be_date: Mapped[str] = mapped_column(String(10), nullable=False, default="")    # dd-mm-yyyy
    port_code: Mapped[str] = mapped_column(String(10), nullable=False, default="")
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="")       # Air / Sea
    mawb: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    hawb: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    pdf_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    erp_job_no: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    party_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    quotation: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    quotation_branch: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    quotation_from: Mapped[str] = mapped_column(String(20), nullable=False, default="")   # register / cargora_job
    emails: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    test_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
