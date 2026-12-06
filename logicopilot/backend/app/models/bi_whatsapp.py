"""WhatsApp BI Snapshots, Batch 1 (2026-12-06): connect a customer's WhatsApp, tick groups, send.

A separate pipeline (app/core/bi_queue.py, logicopilot/whatsapp-worker/): nothing here is shared
with mail, extraction or the ERP.

BiSettings     the SaaS Admin's switch per customer (off by default) + the daily message cap.
BiChannel      the customer's linked WhatsApp (their existing business number, as a linked device):
               status, number, and the login keys - encrypted, never shown.
BiDestination  the WhatsApp groups that number is in; only `ticked` ones may ever receive anything.
BiRender       a picture made to send (Batch 1: the test picture; Batch 2: snapshots).
BiSend         one picture to one group: queued -> sent -> delivered, or failed. `dedupe_key` is
               unique, so the same send can never be queued twice.
"""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class BiSettings(Base, TimestampMixin):
    __tablename__ = "bi_settings"

    tenant_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    whatsapp_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    daily_cap: Mapped[int] = mapped_column(Integer, nullable=False, default=50)


class BiChannel(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "bi_channels"
    __table_args__ = (UniqueConstraint("tenant_id", "kind", name="uq_bi_channel_tenant_kind"),)

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="whatsapp_web")
    # off | starting | waiting_qr | connected | reconnecting | disconnecting | logged_out
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="off")
    phone: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    display_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    session_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    linked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str] = mapped_column(Text, nullable=False, default="")


class BiDestination(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "bi_destinations"
    __table_args__ = (UniqueConstraint("channel_id", "external_id", name="uq_bi_destination_channel_ext"),)

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    channel_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    external_id: Mapped[str] = mapped_column(String(128), nullable=False)    # WhatsApp group id (…@g.us)
    name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    participants: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ticked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    present: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)  # still in the number's groups
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BiRender(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "bi_renders"

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(30), nullable=False, default="test")
    period: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    file_path: Mapped[str] = mapped_column(String(500), nullable=False)
    meta: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class BiSend(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "bi_sends"

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    destination_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    render_id: Mapped[str] = mapped_column(String(36), nullable=False)
    dedupe_key: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    caption: Mapped[str] = mapped_column(Text, nullable=False, default="")
    kind: Mapped[str] = mapped_column(String(30), nullable=False, default="test")
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="queued")  # queued|sent|delivered|failed
    message_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    requested_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
