"""Office printing (2026-11-29, P1): print agents, printers and the print queue.

Cargora runs in the cloud and cannot reach a printer inside a customer's office. A small
PRINT AGENT (logicopilot/print-agent/) runs on a PC or Raspberry Pi in that office, asks Cargora
for work over HTTPS (outgoing only - nothing is opened on the customer's network) and prints
locally. See app/core/printing.py for the queue rules and app/api/v1/printing.py for the API.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class PrintAgent(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One installed agent (an office PC or Raspberry Pi) of one customer.

    Paired once with a short one-time code; it then holds its own token (only its SHA-256 is
    kept here). Revoking it stops it at once."""

    __tablename__ = "print_agents"

    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    pairing_code_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pairing_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    paired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    platform: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    # What the agent reported at its last heartbeat: [{"name", "status"}] of the printers it sees.
    printers_seen: Mapped[list | None] = mapped_column(JSON, nullable=True)
    created_by_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class Printer(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A printer reachable from one agent.

    device = how the agent reaches it: the printer's name on that computer (Windows printer /
    CUPS queue), or socket://<ip>:9100 for a network printer that prints PDF directly."""

    __tablename__ = "printers"

    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    agent_id: Mapped[str] = mapped_column(String(36), ForeignKey("print_agents.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)            # "1st floor - Canon iR-ADV"
    location: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    device: Mapped[str] = mapped_column(String(255), nullable=False)
    copies: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    duplex: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    tray: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    staple: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class PrintJob(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One thing to print: a PDF waiting for (or printed by) an agent.

    status: queued -> printing -> printed | failed | expired | cancelled. A failed attempt the
    agent marks retryable goes back to queued (up to MAX_ATTEMPTS) after a growing wait."""

    __tablename__ = "print_jobs"

    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    printer_id: Mapped[str] = mapped_column(String(36), ForeignKey("printers.id", ondelete="CASCADE"), index=True)
    job_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True, index=True)
    # test | manual | ready_for_review | after_erp
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="manual")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued", index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    file_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    pages: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    copies: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    not_before: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    claimed_by_agent_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("print_agents.id", ondelete="SET NULL"), nullable=True)
    claimed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # When the holding agent downloaded the PDF. A job never downloaded cannot have printed, so
    # it goes back to the queue after a short hold and is not marked possibly_duplicate.
    downloaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    printed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Sent again after the agent lost contact mid-print: it may have printed twice. Shown, never hidden.
    possibly_duplicate: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_by_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class PrintProfile(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One user's printing settings, set by the Tenant Admin (P3). user_id NULL = the company's
    "Unassigned" row: used for a job that has no assigned operator.

    A job prints with its ASSIGNED OPERATOR's profile (or Unassigned's), once, at print_when."""

    __tablename__ = "print_profiles"

    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    auto_print: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # ready_for_review (extraction finished) | after_erp (ERP entry succeeded)
    print_when: Mapped[str] = mapped_column(String(20), nullable=False, default="ready_for_review")
    printer_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("printers.id", ondelete="SET NULL"), nullable=True)
    desk: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    copies: Mapped[int | None] = mapped_column(Integer, nullable=True)          # None = the printer's default
    hours_from: Mapped[str] = mapped_column(String(5), nullable=False, default="")   # "09:00", "" = any time
    hours_to: Mapped[str] = mapped_column(String(5), nullable=False, default="")
