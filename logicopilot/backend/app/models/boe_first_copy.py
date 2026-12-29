"""BoE first copy -> Bond Documents (app/core/boe_first_copy.py).

BoeFirstCopy   one "Electronic first copy of BoE for Bill of Entry No..Dt.." mail read from an OOC Copy Automation
               mailbox (or one a Super Admin tried by hand): the BE, the ERP's values for it, the Cargora job it
               matched, what was (or, in watch, would be) put on that job's Bond Documents pack, and why not
               when nothing was. One row per mail (mailbox + Message-ID), so a mail is never handled twice.
"""
from datetime import datetime

from sqlalchemy import JSON, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

# filled (on: put on the pack) / would_fill (watch: what on would have put) / nothing_new (the pack already
# says all of it) / unreadable (no BE number in the subject) / be_differs (the ERP job has another BE
# number than the subject) / not_warehouse (a home-consumption or ex-bond BE - the pack is for a
# warehouse BE) / no_job (no ERP job yet) / no_branch (the importer's ERP branch not known yet) / no_cargora_job (the
# ERP job and warehouse are known, but the job is not a Cargora job) / no_values (its assessable value, duty or weight
# is not read from the ERP yet) - these four are matched again for REMATCH_DAYS / duty_differs (ICEGATE's challan is
# not the ERP's total duty: held) / two_jobs (held, never guessed) / not_bond (the importer, or the importer at that
# ERP branch, has no bonded warehouse, or Bond documents are off) / warehouse_differs (the ERP branch and the job's
# warehouse code name different warehouses) / importer_differs (the job's importer is not the warehouse's importer) /
# error. no_pdf: older rows only (until 29 Dec 2026 the PDF was read).
STATUSES = ("filled", "would_fill", "nothing_new", "no_pdf", "unreadable", "be_differs", "not_warehouse", "no_branch",
            "no_job", "no_cargora_job", "no_values", "duty_differs", "two_jobs", "not_bond", "warehouse_differs", "importer_differs", "error")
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
    # the BE and the ERP's values for it (app/core/boe_first_copy.FIELDS); a waiting copy is matched again from
    # its BE number without reading the mail a second time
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
