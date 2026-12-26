"""Portal intake (Dec 2026, 4S): a customer that puts its pre-alerts on its own web portal instead of mailing them.

  PortalSource    one portal login: address, user, password (encrypted, mail_crypto) and how the login stands.
                  Saved on Super Admin > Mail intake > Portals.
  PortalRoute     what that login takes, one row per shipment type and custom house: the mailbox it goes to, its own
                  mode and its own start time. Adding Air Export never changes what Sea Import does.
  PortalShipment  one row per portal request looked at: sent, would send (watch), skipped or error - and why.

The work: app/core/portal_intake.py. It only reads the portal and downloads its files; it never uploads, saves or
confirms anything there.
"""
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

PORTAL_KINDS = {"foxconn": "Foxconn customs platform"}
PORTAL_MODES = ("watch", "on", "paused")
# Cargora's shipment type -> where the portal keeps it: "be" = Bill Of Entry list, "sb" = Shipping Bill list, and the
# portal's own letter for how the goods travel.
SHIPMENT_TYPES = {"Sea Import": ("be", "S"), "Air Import": ("be", "A"), "Sea Export": ("sb", "S"), "Air Export": ("sb", "A")}


class PortalSource(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "portal_sources"

    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="foxconn", server_default="foxconn")
    url: Mapped[str] = mapped_column(String(500), nullable=False)
    username: Mapped[str] = mapped_column(String(255), nullable=False)
    password_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    # Optional: the mailbox the portal mails its login code to (app password, encrypted). Empty = a person types the code.
    code_email: Mapped[str] = mapped_column(String(255), nullable=False, default="", server_default="")
    code_host: Mapped[str] = mapped_column(String(255), nullable=False, default="", server_default="")
    code_password_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    check_every_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=5, server_default="5")

    # How the login stands: login_needed / logging_in / live
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="login_needed", server_default="login_needed")
    status_note: Mapped[str] = mapped_column(String(500), nullable=False, default="", server_default="")
    live_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # A login in progress: "" / start / captcha / code. The picture is shown to a person, who types the answer; the
    # answer is encrypted, used once and cleared.
    login_step: Mapped[str] = mapped_column(String(10), nullable=False, default="", server_default="")
    login_step_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    captcha_png: Mapped[str | None] = mapped_column(Text, nullable=True)
    answer_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The logged-in browser state, so a server restart does not ask for the login again.
    session_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)

    last_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class PortalRoute(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "portal_routes"

    source_id: Mapped[str] = mapped_column(String(36), ForeignKey("portal_sources.id", ondelete="CASCADE"), nullable=False, index=True)
    # Only entries of this type (SHIPMENT_TYPES) and this custom house (INMAA1) are taken. One row per pair (the API checks).
    shipment_type: Mapped[str] = mapped_column(String(20), nullable=False)
    custom_house: Mapped[str] = mapped_column(String(20), nullable=False)
    # The Cargora mailbox the pre-alert is put into; the email puller makes the job from there.
    destination_mailbox_id: Mapped[str] = mapped_column(String(36), ForeignKey("connected_mailboxes.id", ondelete="CASCADE"), nullable=False)
    # watch: log what would be sent, download nothing / on: send / paused: not looked at
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="watch", server_default="watch")
    # A request applied before this moment is never taken. Never empty: the portal holds years of old entries.
    start_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PortalShipment(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "portal_shipments"
    __table_args__ = (UniqueConstraint("source_id", "request_no", name="uq_portal_shipments_source_request"),)

    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    source_id: Mapped[str] = mapped_column(String(36), ForeignKey("portal_sources.id", ondelete="CASCADE"), nullable=False, index=True)
    request_no: Mapped[str] = mapped_column(String(100), nullable=False)
    shipment_type: Mapped[str] = mapped_column(String(20), nullable=False, default="", server_default="")
    custom_house: Mapped[str] = mapped_column(String(20), nullable=False, default="", server_default="")
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    house_bill: Mapped[str] = mapped_column(String(100), nullable=False, default="", server_default="")
    supplier: Mapped[str] = mapped_column(String(300), nullable=False, default="", server_default="")
    subject: Mapped[str] = mapped_column(String(500), nullable=False, default="", server_default="")
    files: Mapped[list] = mapped_column(JSON, nullable=False, default=list, server_default="[]")
    # sent / watch (would send) / queued (a person pressed Send) / no_files (none on the portal yet, looked at again) /
    # by_hand (its checklist or BE is already there) / old (before start_from) / error
    decision: Mapped[str] = mapped_column(String(12), nullable=False, index=True)
    note: Mapped[str] = mapped_column(String(1000), nullable=False, default="", server_default="")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
