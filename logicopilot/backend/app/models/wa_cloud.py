"""WhatsApp Cloud API (Meta's official WhatsApp Business Platform) - messages to individual people.

WaCloudMessage      one template message Cargora sent (or tried to): who it was for, which
                    tenant it is billed to, its latest status, and Meta's pricing for it.
                    `wamid` is Meta's message id; `dedupe_key` stops the same send twice.
WaCloudStatusEvent  every status webhook received (sent / delivered / read / failed), once:
                    `event_key` (wamid + status + timestamp) is unique, so Meta's retries of the
                    same webhook are recorded once and change nothing the second time.

Pricing (category, model, billable, type) is copied from the status webhooks onto the message,
so per-tenant, per-message billing is a query on wa_cloud_messages.
"""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class WaCloudMessage(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "wa_cloud_messages"

    tenant_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    to_phone: Mapped[str] = mapped_column(String(32), nullable=False)
    template_name: Mapped[str] = mapped_column(String(120), nullable=False)
    language: Mapped[str] = mapped_column(String(20), nullable=False, default="en")
    purpose: Mapped[str] = mapped_column(String(60), nullable=False, default="")   # e.g. test, bi_snapshot
    dedupe_key: Mapped[str | None] = mapped_column(String(200), nullable=True, unique=True)
    wamid: Mapped[str | None] = mapped_column(String(200), nullable=True, unique=True)
    # queued | accepted | sent | delivered | read | failed
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    status_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_code: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    error_title: Mapped[str] = mapped_column(Text, nullable=False, default="")
    pricing_category: Mapped[str] = mapped_column(String(40), nullable=False, default="")   # utility, marketing...
    pricing_model: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    pricing_type: Mapped[str] = mapped_column(String(40), nullable=False, default="")       # regular, free_...
    billable: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    conversation_id: Mapped[str] = mapped_column(String(200), nullable=False, default="")


class WaCloudStatusEvent(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "wa_cloud_status_events"

    event_key: Mapped[str] = mapped_column(String(300), nullable=False, unique=True)
    wamid: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    tenant_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    pricing: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    errors: Mapped[list | None] = mapped_column(JSON, nullable=True)
