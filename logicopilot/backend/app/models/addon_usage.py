"""Add-on usage billing (23 Dec 2026): the permanent record of each billable use of an add-on that
is not a page - one row per use, never deleted, like OocCharge for OOC copies.

kind        ref (unique per kind)        quantity
exbond      the Ex-Bond BOE item's id    1 ERP entry - written when the entry finishes with a job number
bond_pack   the job's id                 3 pages - written the first time the job's bond pack is saved
scan_read   the job document's id        1 scan the costly model had to read (app/core/scan_second_read.py). Only the
                                         record that it was billed: its pages are in billable_page_events

Rows are written whatever the customer's billing choice; app/core/billing.addon_usage counts only
the rows from the customer's add-on start date, and only when "Usage based" is chosen
(TenantBillingConfig.addon_billing). The rate is applied when the month is billed.
"""
from datetime import datetime

from sqlalchemy import DateTime, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

EXBOND = "exbond"
BOND_PACK = "bond_pack"
SCAN_READ = "scan_read"
BOND_PACK_PAGES = 3   # Note for Order + FORM + Space Certificate


class AddonUsage(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One billable add-on use (Ex-Bond ERP entry, Bond Documents pack). Unique per kind + ref, so
    a re-run, a typed job number or a re-save never counts twice."""

    __tablename__ = "addon_usage"
    __table_args__ = (UniqueConstraint("kind", "ref", name="uq_addon_usage_kind_ref"),)

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    ref: Mapped[str] = mapped_column(String(64), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
