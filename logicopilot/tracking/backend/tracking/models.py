"""Tracking tables (the `tracking` database). Phase 1 = India side.

tracked_containers   ONE row per real container + BL, shared by every customer tracking it - checked
                     once, events fanned out (stage, next check, failures, ETA + where it came from)
shipments            per customer (tenant_id): ERP job no., Cargora job id, BL / MBL, port, vessel,
                     where it came from (cargora / erp_extension / register / manual / excel)
shipment_containers  shipment <-> tracked container (size / type)
events               IGM (no., date, line), INWARD, PORT_IN, PORT_OUT, CFS_IN, CFS_OUT (+ CFS code,
                     terminal), source site, raw details; dedupe_key unique = never twice
cfs_codes            CFS name <-> code
site_checks          every site check: site, result, time taken, error (health + alerts)
erp_writebacks       what to write into the ERP (IGM no./date, inward ...): only into an EMPTY box;
                     pending | done | skipped | mismatch | failed
tenant_settings      Container tracking on / off per customer (off by default)
be_events            Bill of Entry progress (T12) read from the ERP's ICEGATE message log: filed, BE no., rejected,
                     query, assessed, examination order, out of charge, gate pass; dedupe_key unique
alerts               phone alerts (T11): one row per (customer, key) = never sent twice; who it went to
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from tracking.db import Base

EVENT_TYPES = ("IGM", "INWARD", "PORT_IN", "PORT_OUT", "CFS_IN", "CFS_OUT")
STAGES = ("NEW", "WAIT_IGM", "WAIT_INWARD", "WAIT_PORT_IN", "WAIT_PORT_OUT", "WAIT_CFS_IN", "WAIT_CFS_OUT",
          "DONE", "STOPPED")


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class _Stamps:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class TrackedContainer(Base, _Stamps):
    __tablename__ = "tracked_containers"
    __table_args__ = (UniqueConstraint("container_no", "bl_key", name="uq_tracked_container_bl"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    container_no: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    bl_key: Mapped[str] = mapped_column(String(80), nullable=False, default="")       # normalised MBL or BL
    bl_no: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    mbl_no: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    pod_code: Mapped[str] = mapped_column(String(10), nullable=False, default="")    # e.g. INMAA1
    vessel: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    voyage: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    eta: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    eta_source: Mapped[str] = mapped_column(String(20), nullable=False, default="")   # document|user|vessel|estimate|carrier|igm
    stage: Mapped[str] = mapped_column(String(20), nullable=False, default="NEW", index=True)
    next_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fail_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    terminal_site: Mapped[str] = mapped_column(String(30), nullable=False, default="")   # the terminal seen for it
    stage_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Shipment(Base, _Stamps):
    __tablename__ = "shipments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    erp_job_no: Mapped[str] = mapped_column(String(60), nullable=False, default="", index=True)
    cargora_job_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    bl_no: Mapped[str] = mapped_column(String(80), nullable=False, default="", index=True)
    mbl_no: Mapped[str] = mapped_column(String(80), nullable=False, default="", index=True)
    pod_code: Mapped[str] = mapped_column(String(10), nullable=False, default="")
    vessel: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    voyage: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    eta: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    eta_source: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    party_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="manual")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")  # active | done | stopped
    created_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    # The Bill of Entry, read from the ERP (job register / the extension) - the ERP gets it from ICEGATE mail.
    be_no: Mapped[str] = mapped_column(String(30), nullable=False, default="")
    be_date: Mapped[str] = mapped_column(String(10), nullable=False, default="")       # ISO date
    # T12: how far the Bill of Entry is (be_status.STAGES: filed | ack | assessed | exam | ooc | gate_pass), from the
    # ERP's ICEGATE messages, and the ERP job list's own Status column (its latest milestone, e.g. "Out of charge")
    be_status: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    be_status_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    erp_status: Mapped[str] = mapped_column(String(40), nullable=False, default="")


class ShipmentContainer(Base, _Stamps):
    __tablename__ = "shipment_containers"
    __table_args__ = (UniqueConstraint("shipment_id", "tracked_container_id", name="uq_shipment_container"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    shipment_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    tracked_container_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    size_type: Mapped[str] = mapped_column(String(20), nullable=False, default="")


class Event(Base, _Stamps):
    __tablename__ = "events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tracked_container_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(12), nullable=False)
    event_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    igm_no: Mapped[str] = mapped_column(String(30), nullable=False, default="")
    igm_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    line_no: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    cfs_code: Mapped[str] = mapped_column(String(30), nullable=False, default="")
    terminal: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    source_site: Mapped[str] = mapped_column(String(30), nullable=False, default="")
    raw: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    dedupe_key: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)


class CfsCode(Base, _Stamps):
    __tablename__ = "cfs_codes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    code: Mapped[str] = mapped_column(String(30), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    port_code: Mapped[str] = mapped_column(String(10), nullable=False, default="")
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class SiteCheck(Base):
    __tablename__ = "site_checks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False, index=True)
    site: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    tracked_container_id: Mapped[str] = mapped_column(String(36), nullable=False, default="")
    result: Mapped[str] = mapped_column(String(12), nullable=False)          # found | not_yet | error
    seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")


class ErpWriteback(Base, _Stamps):
    __tablename__ = "erp_writebacks"
    __table_args__ = (UniqueConstraint("shipment_id", "field", "value", name="uq_erp_writeback"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    shipment_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    erp_job_no: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    field: Mapped[str] = mapped_column(String(30), nullable=False)          # igm_no | igm_date | line_no | inward_date
    value: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="pending", index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")


class TenantSettings(Base, _Stamps):
    __tablename__ = "tenant_settings"

    tenant_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Intake (T4): the labels the customer's templates use for the tracking fields (None = intake.DEFAULT_JOB_FIELDS),
    # and how far the host's sync has read (jobs / register / extension saves changed after this).
    job_fields: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    intake_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # ERP write-back (T6): {"targets": {field: [Cargora label | "#element-id", ...]}, "date_format": "%d-%b-%Y"}
    # None = writeback.DEFAULTS. Which ERP box each found value goes into, and how the ERP writes dates.
    writeback: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # BE status from the ERP (T12): {"on": bool, "branch": "Chennai", "last_run": iso, "last_result": {...}}.
    # None = off. The host also needs its own per-server switch (only one server may log in with the spare user).
    be_reader: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class Alert(Base, _Stamps):
    """A phone alert (T11) - tracking decides WHAT to say (alerts.py), the host decides WHO gets it and
    sends it. key unique per customer = each alert once (e.g. "igm:<shipment>:<igm no>", "summary:<day>").
    status: pending | sent | no_owner | no_phone | failed. owner_id = the host's user id it was meant for."""

    __tablename__ = "alerts"
    __table_args__ = (UniqueConstraint("tenant_id", "key", name="uq_alert_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    key: Mapped[str] = mapped_column(String(160), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)        # igm | no_be | late_igm | attention | mismatch | be_* | summary
    shipment_id: Mapped[str] = mapped_column(String(36), nullable=False, default="")
    erp_job_no: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    cargora_job_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    title: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="pending", index=True)
    owner_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    sent_to: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BeEvent(Base, _Stamps):
    """One Bill of Entry message for a shipment (T12), from the ERP's ICEGATE log. kind: be_status.KINDS.
    text = ICEGATE's remarks (BE no., query text, rejection reason, duty amount ...)."""

    __tablename__ = "be_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    shipment_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    erp_job_no: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    event_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    transaction: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    error_code: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    dedupe_key: Mapped[str] = mapped_column(String(250), nullable=False, unique=True)
