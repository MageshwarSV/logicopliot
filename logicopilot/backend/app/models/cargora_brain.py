"""Cargora Brain (25 Dec 2026): how much a person still changes after Cargora.

BrainJobCheck  one job whose final ERP workbook was compared with the workbook Cargora uploaded.
               fields = {"SHEET|Column": {"n": values, "c": values that differ, "field": template field,
               "changes": [[line, before, after], ...]}}.
BrainSetting   per customer: columns excluded from the percentage (the ERP changes them by itself) and
               whether the customer page may show the "after the ERP entry" numbers.
Nothing in the job pipeline or the ERP robot reads these tables."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class BrainJobCheck(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "brain_job_checks"

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    job_id: Mapped[str] = mapped_column(String(36), nullable=False, unique=True)
    erp_job_no: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    stream: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    branch: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    importer: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    final_file: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    lines_added: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    lines_removed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    fields: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class BrainSetting(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "brain_settings"

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, unique=True)
    erp_own: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)          # {"SHEET|Column" or "SHEET|*": excluded?}
    show_erp: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)     # not used since 26 Dec 2026
    nightly: Mapped[dict | None] = mapped_column(JSON, nullable=True, default=dict)    # {"on", "from", "to"}: cargora_brain_pull.py
    changed_by: Mapped[str] = mapped_column(String(255), nullable=False, default="")
