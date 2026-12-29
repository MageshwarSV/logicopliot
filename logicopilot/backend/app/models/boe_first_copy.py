"""BoE first copy -> Bond Documents (app/core/boe_first_copy.py).

BoeFirstCopy   one "Electronic first copy of BoE for Bill of Entry No..Dt.." mail read from an OOC Copy Automation
               mailbox (or a PDF a Super Admin tried by hand): what was read off the BE, the Cargora job it
               matched, what was (or, in watch, would be) put on that job's Bond Documents pack, and why not
               when nothing was. One row per mail (mailbox + Message-ID), so a mail is never handled twice.
"""
from datetime import datetime

from sqlalchemy import JSON, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

# filled (on: put on the pack) / would_fill (watch: what on would have put) / nothing_new (the pack already
# says all of it) / no_pdf / unreadable (no BE value could be read off the PDF) / be_differs (the PDF's BE
# number is not the subject's) / not_warehouse (a home-consumption or ex-bond BE - the pack is for a
# warehouse BE) / no_job (no ERP job / Cargora job yet) / no_branch (the importer's ERP branch not known
# yet) / no_cargora_job (the ERP job and warehouse are known, but the job is not a Cargora job) - these three
# are matched again for REMATCH_DAYS / two_jobs (held, never guessed) / not_bond (the importer, or the importer
# at that ERP branch, has no bonded warehouse, or Bond documents are off) / warehouse_differs (the ERP branch
# and the BE's warehouse code name different warehouses) / importer_differs (the BE's importer is not the
# warehouse's importer) / error
STATUSES = ("filled", "would_fill", "nothing_new", "no_pdf", "unreadable", "be_differs", "not_warehouse", "no_branch",
            "no_job", "no_cargora_job", "two_jobs", "not_bond", "warehouse_differs", "importer_differs", "error")
FIRST_COPY_MODES = ("off", "watch", "on")


class BoeFirstCopy(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "boe_first_copies"
    __table_args__ = (UniqueConstraint("mailbox_id", "message_id", name="uq_boe_first_copy_mail"),)

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    # the OOC mailbox it came from; "upload" for a PDF tried by hand
    mailbox_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    message_id: Mapped[str] = mapped_column(String(998), nullable=False)
    uid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    subject: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    be_no: Mapped[str] = mapped_column(String(20), nullable=False, default="", index=True)
    be_date: Mapped[str] = mapped_column(String(10), nullable=False, default="")     # dd/mm/yyyy
    be_type: Mapped[str] = mapped_column(String(5), nullable=False, default="")      # H / W / X ...
    port_code: Mapped[str] = mapped_column(String(10), nullable=False, default="")
    pdf_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    importer_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    # everything read off the BE (app/core/boe_first_copy.FIELDS), kept so a no_job copy is matched again
    # later without reading the mail a second time
    read: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    job_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    job_reference: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    erp_job_no: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    matched_by: Mapped[str] = mapped_column(String(20), nullable=False, default="")   # register / house_bill
    warehouse_code: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # box -> value put on the pack (watch: would be put); a box a person had typed differently -> their value
    filled: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    kept: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="")         # watch / on when handled
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
