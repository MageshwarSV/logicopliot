"""The ERP job register: every job the customer's ERP (Live IMPEX) has, one row each, read from the
ERP's own Pending Jobs / Completed Jobs reports - and whether Cargora created it.

Filled from the report's Excel export today (Skill Studio > ERP job register > Upload); the learning
robot will fill it the same way later. Read by the "Live IMPEX jobs vs Cargora" page: jobs in the
ERP, created by Cargora, the gap (made by hand), by shipment type and branch.
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class ErpJobRegister(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One ERP job. erp_job_no as the ERP prints it (MAA/SI/04157/26-27); branch = its first part.
    stream = "Air Import" etc. from the report's Type and Mode. report: pending | completed (the
    report it was last seen in). cargora_job_id: the Cargora job that created it, if any
    (matched_by: job_no). source: excel | robot."""

    __tablename__ = "erp_job_register"
    __table_args__ = (UniqueConstraint("tenant_id", "erp_job_no", name="uq_erp_job_register_job"),)

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    erp_job_no: Mapped[str] = mapped_column(String(100), nullable=False)
    job_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    branch: Mapped[str] = mapped_column(String(20), nullable=False, default="", index=True)
    job_type: Mapped[str] = mapped_column(String(20), nullable=False, default="")       # Import | Export
    trans_mode: Mapped[str] = mapped_column(String(20), nullable=False, default="")     # Air | Sea
    stream: Mapped[str] = mapped_column(String(40), nullable=False, default="", index=True)
    party_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    be_sb_no: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    be_sb_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    invoice_no: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    load_port: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    dest_port: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    # MBL / HBL ("MBL / MAWB Number", "HBL / HAWB Number" in the Pending Jobs report) - Container
    # Tracking follows a Sea Import job made by hand in the ERP by these.
    mbl_no: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    hbl_no: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    # The job's ERP quotation name and branch (OOC Copy Automation sends the OOC copy to the emails set
    # for this pair). Filled ONLY by the quotation read robot (app/core/ooc_quotation_read.py: the job's
    # Entity tab > Customer > Name and Address drop-down) - the report reads never fill or clear them.
    # "ORAGADAM (8)" is kept as branch "ORAGADAM" + quotation_branch_sno "8"; quotation_no is the
    # General tab's quotation number (RFQ/0003/24-25), kept for a later Quotation Master mapping.
    quotation: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    quotation_branch: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    quotation_branch_sno: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    quotation_no: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    # The robot's queue state: last read, tries so far, last error, and not before this time again.
    quotation_read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    quotation_tries: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    quotation_error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    quotation_next_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The rest of the Pending / Completed Jobs report's columns, kept as the ERP prints them ("" when the
    # report has no such column - e.g. Customer Branch is not in Live IMPEX's export today).
    invoice_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    invoice_header: Mapped[str] = mapped_column(Text, nullable=False, default="")
    no_of_packages: Mapped[str] = mapped_column(String(100), nullable=False, default="")   # "2 PKG"
    gross_wt: Mapped[str] = mapped_column(String(100), nullable=False, default="")          # "147.570 KGS"
    net_wt: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    pending_for: Mapped[str] = mapped_column(String(255), nullable=False, default="")       # "Duty Paid"
    # The word before the ERP emptied "Pending for" (31 Dec 2026): a job past Delivery stays past it for OOC and DSR
    pending_before: Mapped[str] = mapped_column(String(255), nullable=False, default="", server_default="")
    doc_type: Mapped[str] = mapped_column(String(100), nullable=False, default="")          # Green | White | Home
    customer: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    customer_branch: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    importer_ref_no: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    party_branch: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    report: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="excel")
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cargora_job_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    matched_by: Mapped[str] = mapped_column(String(20), nullable=False, default="")
