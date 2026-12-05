"""A TV screen link for the live dashboard (Tenant Admin > Live > TV screens). The link carries a
random token; only its SHA-256 is kept, so a lost link is renewed, never shown again. Opened with no
login and showing counts only (no client names); switched off or renewed by the Tenant Admin."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class DashboardScreen(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "dashboard_screens"

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
