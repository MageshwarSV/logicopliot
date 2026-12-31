"""Auto number (31 Dec 2026): a field nobody prints gets the customer's own next number.

KSS's Athipattu, Yerraguntla and Pottaneri loads carry no consignment number on the paper; the branch gives the
next one of its own series. A series belongs to one template and one field, and optionally to one value of another
field (Branch = ATHIPATTU). Off until switched on. Rules: app/core/auto_number.py."""
from __future__ import annotations

from sqlalchemy import Boolean, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class AutoNumberSeries(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One running number: which field it fills, for which jobs, and the next number to give."""

    __tablename__ = "auto_number_series"

    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    group_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("template_groups.id", ondelete="CASCADE"), nullable=False, index=True)
    field_label: Mapped[str] = mapped_column(String(100), nullable=False)      # the field it fills (label_name)
    # Only for jobs whose `by_label` field holds `by_value`. Both empty = every job of the template.
    by_label: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    by_value: Mapped[str] = mapped_column(String(150), nullable=False, default="")
    prefix: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    pad_width: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # 5 -> 00139; 0 = as it is
    next_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # True: a number read from the document stays. False: the series replaces it (a typed one always stays).
    only_when_empty: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class AutoNumberIssue(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A number given to a job: the job keeps it when it is read again, and no other job ever gets it."""

    __tablename__ = "auto_number_issues"
    __table_args__ = (UniqueConstraint("series_id", "job_id", name="uq_auto_number_job"),
                      UniqueConstraint("series_id", "number", name="uq_auto_number_no"))

    series_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("auto_number_series.id", ondelete="CASCADE"), nullable=False, index=True)
    # No foreign key on purpose: a deleted job's number must not be given again.
    job_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(String(60), nullable=False, default="")   # as written into the field
