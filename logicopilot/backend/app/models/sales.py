"""Sales portal (2026-12-05): Axiora's own sales pipeline - customs brokers to win as customers.
Not customer data: no tenant. Only the `sales` role and the Super Admin reach it (app/api/v1/sales.py).

SalesLead      one company (a customs broker / forwarder), its stage and what we learned on calls
SalesActivity  what happened: a call and its outcome, a note, a stage change, a meeting
SalesAppointment  a meeting Visha (or anyone) booked for the person who will go
SalesCollectRun   one run of the collecting agent (Google Maps listings + company websites)
SalesPushSubscription  a phone / browser that allowed sales notifications (app/core/sales_push.py)
SalesPushLog      "already sent" marks for scheduled notifications
SalesGoal         the team's target (e.g. 10 customers between two dates) and who may mark a lead Won"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

STAGES = ("new", "called", "qualified", "appointment", "demo", "pilot", "won", "lost")
STREAMS = ("Air Import", "Air Export", "Sea Import", "Sea Export")


class SalesLead(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """streams: {"Air Import": 200, "Sea Import": 150} - jobs per month per stream, asked on the call.
    source: manual | agent | import (+ source_ref: where the agent found it). score: worked out on save
    (volume, Live IMPEX, Air Import, interest) - the call list is sorted by it."""

    __tablename__ = "sales_leads"

    company: Mapped[str] = mapped_column(String(255), nullable=False)
    company_key: Mapped[str] = mapped_column(String(255), nullable=False, default="", index=True)
    cb_license: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    city: Mapped[str] = mapped_column(String(100), nullable=False, default="Chennai")
    area: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    address: Mapped[str] = mapped_column(Text, nullable=False, default="")
    phone: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    phone_key: Mapped[str] = mapped_column(String(20), nullable=False, default="", index=True)
    alt_phone: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    email: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    website: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    contact_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    contact_role: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="manual")
    source_ref: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    stage: Mapped[str] = mapped_column(String(20), nullable=False, default="new", index=True)
    owner_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    owner_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    streams: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)   # {"Air Import": true, ...} = does this work
    jobs_month: Mapped[int | None] = mapped_column(Integer, nullable=True)        # total jobs a month, all streams together
    erp: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    data_entry_staff: Mapped[int | None] = mapped_column(Integer, nullable=True)
    decision_maker: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    interest: Mapped[str] = mapped_column(String(10), nullable=False, default="")       # hot | warm | cold
    next_action_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    next_action_note: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    lost_reason: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    do_not_call: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    # 2026-12-05 phone "Focus": the few leads being closed now (on by itself for hot / referral; anyone
    # can switch it), who referred the lead, and when it was won (counts toward the goal)
    focus: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    referred_by: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    won_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SalesActivity(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """kind: call (outcome: no_answer | busy | call_back | interested | not_interested | wrong_number),
    note, stage (detail = "old -> new"), meeting, added."""

    __tablename__ = "sales_activities"

    lead_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    outcome: Mapped[str] = mapped_column(String(30), nullable=False, default="")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    by_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")


class SalesAppointment(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """status: planned | done | cancelled | no_show. with_id / with_name: who goes to the meeting."""

    __tablename__ = "sales_appointments"

    lead_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    place: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    with_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    with_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    booked_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="planned")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    outcome_note: Mapped[str] = mapped_column(Text, nullable=False, default="")


class SalesCollectRun(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One run of the collecting agent (app/core/sales_collector.py). status: running | done | failed.
    sources: which of "google" (Google Maps listings, free monthly cap) / "osm" (OpenStreetMap) it used.
    searches = Google searches made (the cost); found = businesses kept; added / updated / skipped =
    what the import did with them. log: a few lines for the screen."""

    __tablename__ = "sales_collect_runs"

    status: Mapped[str] = mapped_column(String(20), nullable=False, default="running", index=True)
    started_by_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    started_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    areas: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    terms: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    sources: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    max_searches: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    searches: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    found: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    websites_checked: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    added: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    log: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SalesPushSubscription(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One phone or browser of a sales-team member that said Allow. endpoint / p256dh / auth come from
    the browser's PushManager; endpoint_hash = sha256(endpoint), unique. Removed when the push service
    says it is gone (404 / 410)."""

    __tablename__ = "sales_push_subscriptions"

    user_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    user_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    endpoint: Mapped[str] = mapped_column(Text, nullable=False)
    endpoint_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    p256dh: Mapped[str] = mapped_column(String(255), nullable=False)
    auth: Mapped[str] = mapped_column(String(64), nullable=False)
    user_agent: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    fail_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_ok_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SalesPushLog(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A scheduled notification already sent (ref_key e.g. "digest:<user>:2026-12-05") - claimed by
    inserting it first, so two processes never send the same one."""

    __tablename__ = "sales_push_log"
    __table_args__ = (UniqueConstraint("ref_key", name="uq_sales_push_log_ref"),)

    ref_key: Mapped[str] = mapped_column(String(200), nullable=False)


class SalesGoal(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One row: the team's target. Changed by the Super Admin on the web Goal page.
    won_by = the user ids allowed to mark a lead Won (empty = the Super Admin only)."""

    __tablename__ = "sales_goals"

    target: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    won_by: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
