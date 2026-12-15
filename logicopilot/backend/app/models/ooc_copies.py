"""OOC Copy Automation (app/core/ooc_copies.py): ICEGATE's final OOC copy of a Bill of Entry, read from
the customer's ICEGATE mailbox, matched to the ERP job and forwarded to the customer.

OocSetting         one per ICEGATE mailbox (a Mail intake source): off / watch / on, where reading
                   has got to (last_uid), from when to read, how often.
OocQuotationEmail  the customer's email address(es) for one ERP quotation - the OOC copy of a job
                   with that quotation goes there.
OocCopy            one OOC mail: what was read from it (BE, MAWB, HAWB, port), the ERP job it
                   matched, the quotation and addresses, and what happened (status). One row per
                   mail (source + Message-ID), so a mail is never handled twice.
"""
from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

MODES = ("off", "watch", "on")
# would_send (watch) / sent / no_pdf / no_job / hbl_differs / no_quotation / no_email / error
STATUSES = ("would_send", "sent", "no_pdf", "no_job", "hbl_differs", "no_quotation", "no_email", "error")


class OocSetting(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "ooc_settings"

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    source_id: Mapped[str] = mapped_column(String(36), nullable=False, unique=True)
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="off")
    start_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    check_every_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    last_uid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    uid_validity: Mapped[str | None] = mapped_column(String(40), nullable=True)
    last_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    changed_by: Mapped[str] = mapped_column(String(255), nullable=False, default="")


class OocQuotationEmail(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "ooc_quotation_emails"
    __table_args__ = (UniqueConstraint("tenant_id", "quotation_key", name="uq_ooc_quotation_email"),)

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    quotation: Mapped[str] = mapped_column(String(255), nullable=False)
    quotation_key: Mapped[str] = mapped_column(String(255), nullable=False)     # upper, single spaces
    emails: Mapped[str] = mapped_column(Text, nullable=False, default="")      # comma-separated
    note: Mapped[str] = mapped_column(String(255), nullable=False, default="")


class OocCopy(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "ooc_copies"
    __table_args__ = (UniqueConstraint("source_id", "message_id", name="uq_ooc_copy_source_msg"),)

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    source_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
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
    emails: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
