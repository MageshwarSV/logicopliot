"""DSR - Daily Status Report (app/core/dsr.py): the daily Excel a CHA sends one paying customer, listing that
customer's open shipments and where each stands. Built 17 Dec 2026 for ONE customer first (JUSDA, Sea Import,
Chennai), copying the customer's own Excel layout; the rest comes after what is learned from it.

DsrProfile     one customer's DSR: which jobs (ERP job register customer + shipment type + branches), when the
               night read runs, how jobs split into sheets (rules, first match wins) and the fixed values per
               sheet (consignee name, department, delivery place). Tenant Admin > DSR.
ErpJobDetail   what the night read took from one ERP job's own screen in Live IMPEX (read only, spare login):
               General / Shipment / Invoice / Product / Bond values as {field: value}. One row per job,
               overwritten on each read, so it always holds the latest values.
"""
from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class DsrProfile(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "dsr_profiles"

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, default="")          # "JUSDA" - the file name
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    run_time: Mapped[str] = mapped_column(String(5), nullable=False, default="22:00")   # India time, HH:MM
    # Which jobs: the register's Customer starting with this text, this shipment type, these branch codes
    customer: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    stream: Mapped[str] = mapped_column(String(40), nullable=False, default="Sea Import")
    branches: Mapped[list] = mapped_column(JSON, nullable=False, default=list)         # ["MAA"]
    jobs_from: Mapped[date | None] = mapped_column(Date, nullable=True)                 # job date on or after
    # CLEARED keeps only jobs cleared on or after this day (the DSR's history starts when it goes live)
    cleared_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    # [{name, importer_contains: [..], also_contains: [..], consignee, department, delivery_place, extra: [..]}]
    sheets: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    cleared_sheet: Mapped[str] = mapped_column(String(60), nullable=False, default="CLEARED")
    changed_by: Mapped[str] = mapped_column(String(255), nullable=False, default="")


class ErpJobDetail(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "erp_job_details"
    __table_args__ = (UniqueConstraint("tenant_id", "erp_job_no", name="uq_erp_job_detail"),)

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    erp_job_no: Mapped[str] = mapped_column(String(60), nullable=False)
    data: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    tries: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
