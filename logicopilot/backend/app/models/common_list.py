"""Common lists (2026-12-25): port, customs house, unit, currency ... codes kept once for the whole
platform. No tenant_id on purpose, like the Indian Customs Tariff (customs_tariff.py).

Nothing on a job reads these tables yet: the templates keep their own copies until each list is
checked against them. See app/core/common_lists.py.
"""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class CommonListItem(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One code of one list. What `extra` and `note` hold is per list (common_lists.LISTS):
    a port's country, a customs house's Air / Sea, a loading port's other names."""

    __tablename__ = "common_list_items"
    __table_args__ = (
        UniqueConstraint("list_key", "code", "name", "extra", "note", name="uq_common_list_items_row"),
    )

    list_key: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    extra: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    note: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    # where the row came from: "Built in", a template's name, or the uploaded file's name
    source: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    deactivated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CommonListChange(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One fill or upload of one list - its history."""

    __tablename__ = "common_list_changes"

    list_key: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(255), nullable=False)
    changed_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    added: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    changed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    deactivated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reactivated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
