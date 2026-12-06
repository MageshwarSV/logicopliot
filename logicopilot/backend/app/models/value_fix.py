"""Self-healing level 3 (2026-12-06): value fixes learned from operators' own corrections.

ValueFix: on a template's box, a value the ERP refused -> the value that then went in. Suggested
when learned; the SaaS Admin approves (or retires) it on ERP Column Rules; an approved fix is applied
when the ERP Excel is built, and the job's history says so (app/core/value_fixes.py).

ValueFixWatch: a refused box waiting to see what it becomes - written when a refused job is retried,
read once the job has gone into the ERP.
"""
from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class ValueFix(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "value_fixes"

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    group_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    field_label: Mapped[str] = mapped_column(String(100), nullable=False)
    from_value: Mapped[str] = mapped_column(String(255), nullable=False)
    from_norm: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    to_value: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="suggested")   # suggested | approved | retired
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="manual_fix")
    seen_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    example_job_id: Mapped[str] = mapped_column(String(36), nullable=False, default="")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    decided_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ValueFixWatch(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "value_fix_watches"

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    group_id: Mapped[str] = mapped_column(String(36), nullable=False)
    job_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    field_value_id: Mapped[str] = mapped_column(String(36), nullable=False)
    field_label: Mapped[str] = mapped_column(String(100), nullable=False)
    rejected_value: Mapped[str] = mapped_column(String(255), nullable=False, default="")
