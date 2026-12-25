"""Sales > Onboarding (2026-12-25): one row per customer being set up in Cargora.

A table of its own because nothing else holds these three things: the NDA date, the ERP login the
customer gives us for the setup (its password encrypted, never returned by the API), and the last
check of what is ready. The lead, the sales customer and the Cargora account are only pointed to.
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import JSON, Date, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class SalesOnboarding(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "sales_onboardings"

    lead_id: Mapped[str] = mapped_column(String(36), ForeignKey("sales_leads.id", ondelete="CASCADE"), nullable=False, unique=True)
    company: Mapped[str] = mapped_column(String(255), nullable=False)
    erp: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    streams: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    tenant_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    nda_signed_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    erp_url: Mapped[str] = mapped_column(String(1000), nullable=False, default="")
    erp_username: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    erp_password_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    # the branches this ERP login may work in - read from the ERP's own branch list, or typed
    erp_branches: Mapped[list] = mapped_column(JSON, nullable=False, default=list, server_default="[]")
    # the last read of them (app/core/sales_onboarding_erp.py): {"status": requested | running | done | failed, "at", "note"}
    branch_read: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict, server_default="{}")
    # what only a person can say is done: {step key: {"at": iso, "by": name}}
    confirmed: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    # the last check (app/core/sales_onboarding.py): [{"key", "status", "detail"}]
    steps: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
