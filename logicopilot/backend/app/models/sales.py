"""Sales portal (2026-12-05): Axiora's own sales pipeline - customs brokers to win as customers.
Not customer data: no tenant. Only the `sales` role and the Super Admin reach it (app/api/v1/sales.py).

SalesLead      one company (a customs broker / forwarder), its stage and what we learned on calls
SalesActivity  what happened: a call and its outcome, a note, a stage change, a meeting
SalesAppointment  a meeting Visha (or anyone) booked for the person who will go
SalesCollectRun   one run of the collecting agent (Google Maps listings + company websites)
SalesPushSubscription  a phone / browser that allowed sales notifications (app/core/sales_push.py)
SalesPushLog      "already sent" marks for scheduled notifications
SalesGoal         the old phone goal (2026-12-05) - no longer used since the CRM (2026-12-11); table kept
SalesFollowUp     one planned contact with a lead: who, when, call / WhatsApp / email / meeting, done or not
SalesProposal     one version of the commercial offer (plan, platform fee, price a page, pages a month)
SalesCustomer     a won lead: the agreed deal and the onboarding handover (one per lead)
SalesMember       a sales user's level in the CRM: admin / manager / executive
SalesTarget       a salesperson's daily New-leads batch size (and weekly targets), set by the Sales admin
SalesDailyPick    one New lead handed to one salesperson to call on one day (the phone's Today batch)

The CRM (2026-12-11): a SalesAppointment is a demo (online or in person, its outcome and feedback);
SalesLead.next_action_at is a copy of the lead's earliest open follow-up, kept for lists and phone
reminders."""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

# The pipeline (2026-12-11). Before: new / called / qualified / appointment / demo / pilot (migrated).
# The pipeline the founder set on 2026-12-11. On Hold and Implementation Pending are set by hand.
# Trying (30 Dec 2026): called, but could not reach them yet. New = never called.
STAGES = ("new", "trying", "discussion", "demo_scheduled", "decision_pending", "on_hold", "implementation_pending", "won", "lost")
OPEN_STAGES = STAGES[:7]
# "Active opportunities" on the dashboard: a demo is booked or a decision / go-live is pending.
ACTIVE_STAGES = ("demo_scheduled", "decision_pending", "implementation_pending")
SOURCES = ("reference", "website", "whatsapp", "linkedin", "cold_call", "event", "other", "agent", "import")
BUSINESS_TYPES = ("cha", "customs_broker", "freight_forwarder", "logistics")
LEVELS = ("admin", "manager", "executive")
FOLLOWUP_KINDS = ("call", "whatsapp", "email", "meeting")
# 2026-12-22 the after-call sheet: what happened on a call, and the next step (a lead always has one).
CALL_RESULTS = ("spoke", "no_answer", "busy", "wrong_number", "not_interested")
NEXT_STEPS = ("call", "demo", "meeting", "send_details", "wait", "proposal")       # proposal: 2026-12-22, after a demo
STEP_KIND = {"call": "call", "demo": "meeting", "meeting": "meeting", "send_details": "whatsapp", "wait": "call", "proposal": "email"}
# After a demo (2026-12-22): what the lead needs before deciding (the phone's "How did the demo go?")
DEMO_NEEDS = {"proposal": "Price / proposal", "trial": "Trial", "reference": "Talk to a customer", "md_approval": "MD approval"}
KIND_STEP = {"call": "call", "meeting": "meeting", "whatsapp": "send_details", "email": "send_details"}
DEMO_OUTCOMES = ("very_interested", "interested", "another_demo", "technical_discussion", "not_interested", "no_show")
LOST_REASONS = ("pricing", "existing_solution", "no_budget", "not_interested", "requirements_not_met", "no_response", "other")
ONBOARDING = ("not_started", "in_progress", "live")
# the implementation's steps and the date each was done (SalesCustomer.setup, 30 Dec 2026)
SETUP_STEPS = {"start": "Implementation started", "nda": "NDA signed", "erp_login": "ERP login received", "setup": "Set up",
               "test": "Test jobs done", "live": "Live"}
STREAMS = ("Air Import", "Air Export", "Sea Import", "Sea Export")


ERP_FITS = ("ready", "coming", "other")     # an ERP's fit; a lead's erp_fit also has "unknown" (no ERP given)


class SalesErp(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """The ERP list the Sales admin keeps (website Sales > ERP list, 2026-12-21): which ERP a customs broker
    uses decides how fast Cargora goes live there. fit: ready (we file into it today) | coming | other.
    aliases: other names people type ("Logi-Sys Pro", "Softlink" -> Live IMPEX). pitch / reference_customer /
    golive_days: what the salesperson says (the app's Pitch tab)."""

    __tablename__ = "sales_erps"

    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    aliases: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    fit: Mapped[str] = mapped_column(String(10), nullable=False, default="other")
    pitch: Mapped[str] = mapped_column(Text, nullable=False, default="")
    reference_customer: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    golive_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 2026-12-22 links the salesperson shares on WhatsApp from the app's Pitch tab
    demo_url: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    brochure_url: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")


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
    stage: Mapped[str] = mapped_column(String(30), nullable=False, default="new", index=True)   # "implementation_pending" is 22
    owner_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    owner_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    streams: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)   # {"Air Import": true, ...} = does this work
    jobs_month: Mapped[int | None] = mapped_column(Integer, nullable=True)        # total jobs a month, all streams together
    erp: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    # 2026-12-21 the ERP list (SalesErp): set on every save from `erp` by name or alias (app/core/sales_erp.py).
    # erp_fit: ready | coming | other (typed, not in the list) | unknown (blank) - the "ERP fit" filter.
    erp_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    erp_fit: Mapped[str] = mapped_column(String(10), nullable=False, default="unknown", index=True)
    data_entry_staff: Mapped[int | None] = mapped_column(Integer, nullable=True)
    branches: Mapped[int | None] = mapped_column(Integer, nullable=True)                 # 2026-12-22 offices they run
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
    business_type: Mapped[str] = mapped_column(String(30), nullable=False, default="")
    pain_points: Mapped[str] = mapped_column(Text, nullable=False, default="")
    lost_competitor: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    lost_remarks: Mapped[str] = mapped_column(Text, nullable=False, default="")
    no_followup_reason: Mapped[str] = mapped_column(String(500), nullable=False, default="")   # an open lead with nothing planned: why
    # 2026-12-22 next step (next_action_at is its time - the earliest open follow-up), last real contact,
    # and calls in a row with no answer (3+ = try WhatsApp). Set by the after-call sheet and follow-ups.
    next_step_type: Mapped[str] = mapped_column(String(20), nullable=False, default="")       # NEXT_STEPS
    last_contact_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    no_answer_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    stage_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)   # 2026-12-22 entered this stage (Pipeline: days in stage)
    created_by_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    updated_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    # 2026-12-26 the exact place a salesperson pinned on the map; blank = worked out from the address (core/sales_geo.py)
    pin_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    pin_lng: Mapped[float | None] = mapped_column(Float, nullable=True)


class SalesContact(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """The people at a lead (2026-12-22) - RCI has five. One may be the decision maker (copied to the lead's
    decision_maker). The lead's own contact_name / phone stay the main contact the website shows."""

    __tablename__ = "sales_contacts"

    lead_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    phone: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    email: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    is_decision_maker: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    added_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")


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
    booked_by_id: Mapped[str | None] = mapped_column(String(36), nullable=True)      # gets the reminders too
    # the customer's WhatsApp reminder an hour before: {"name", "phone"}; None = off (core/sales_customer_remind.py)
    remind: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="planned")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    outcome_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # demo details (CRM 2026-12-11)
    demo_type: Mapped[str] = mapped_column(String(20), nullable=False, default="online")     # online | in_person
    attendees: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    streams: Mapped[list] = mapped_column(JSON, nullable=False, default=list)               # shipment types shown
    erp: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    manual_process: Mapped[str] = mapped_column(Text, nullable=False, default="")
    jobs_month: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pain_points: Mapped[str] = mapped_column(Text, nullable=False, default="")
    outcome: Mapped[str] = mapped_column(String(30), nullable=False, default="")            # DEMO_OUTCOMES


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


class SalesFollowUp(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One planned contact with a lead. Open until done (with an outcome) or cancelled; doing one can
    plan the next. Every open lead should have one open, or a reason on the lead why not."""

    __tablename__ = "sales_followups"

    lead_id: Mapped[str] = mapped_column(String(36), ForeignKey("sales_leads.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="call")         # FOLLOWUP_KINDS
    step: Mapped[str] = mapped_column(String(20), nullable=False, default="")             # NEXT_STEPS ("" = from kind)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    owner_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    owner_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open", index=True)   # open | done | cancelled
    outcome: Mapped[str] = mapped_column(Text, nullable=False, default="")
    next_action: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    done_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    created_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")


class SalesProposal(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One version of the commercial offer to a lead. Prices start from the reference defaults
    (app/api/v1/sales.py PRICING) and are edited per lead; a new version never changes an old one."""

    __tablename__ = "sales_proposals"
    __table_args__ = (UniqueConstraint("lead_id", "version", name="uq_sales_proposal_version"),)

    lead_id: Mapped[str] = mapped_column(String(36), ForeignKey("sales_leads.id", ondelete="CASCADE"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    plan: Mapped[str] = mapped_column(String(20), nullable=False, default="annual")          # annual | half_yearly | monthly
    platform_fee: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False, default=0)   # rupees a month
    price_page: Mapped[float] = mapped_column(Numeric(8, 2), nullable=False, default=0)
    price_page_above: Mapped[float] = mapped_column(Numeric(8, 2), nullable=False, default=0)
    tier_pages: Mapped[int] = mapped_column(Integer, nullable=False, default=50000)
    est_pages: Mapped[int] = mapped_column(Integer, nullable=False, default=0)                # a month
    est_revenue: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False, default=0)    # a month, before GST
    shared_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    expected_close: Mapped[date | None] = mapped_column(Date, nullable=True)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")


class SalesCustomer(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A customer and its deal - the hand-over to Support for the setup. One per lead; the lead keeps its whole
    history. Made when the lead is handed over to Support at Implementation Pending (2026-12-22: sales' finish
    line), or at Won when there was no hand-over; Won then updates the same record. won_at = when it became a
    customer (the hand-over, else Won). tenant_id links the Cargora customer account once the Super Admin has
    set it up - nothing is created in the product automatically."""

    __tablename__ = "sales_customers"

    lead_id: Mapped[str] = mapped_column(String(36), ForeignKey("sales_leads.id", ondelete="CASCADE"), nullable=False, unique=True)
    company: Mapped[str] = mapped_column(String(255), nullable=False)
    contact_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    city: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    streams: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    plan: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    platform_fee: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    price_page: Mapped[float] = mapped_column(Numeric(8, 2), nullable=False, default=0)
    est_revenue: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    salesperson_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    salesperson_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    won_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    handover_notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    onboarding: Mapped[str] = mapped_column(String(20), nullable=False, default="not_started")   # ONBOARDING
    tenant_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    # the hand-over to Support (2026-12-22): when, the ERP and volume, who at the client helps with the setup,
    # and the Support ticket (Requirements & Defects) raised for it
    handed_over_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    erp: Mapped[str] = mapped_column(String(100), nullable=False, default="", server_default="")
    jobs_month: Mapped[int | None] = mapped_column(Integer, nullable=True)
    setup_contact: Mapped[str] = mapped_column(String(255), nullable=False, default="", server_default="")
    setup_phone: Mapped[str] = mapped_column(String(50), nullable=False, default="", server_default="")
    support_item_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # {SETUP_STEPS key: "YYYY-MM-DD", "waiting_for": text}
    setup: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict, server_default="{}")


class SalesMember(Base, TimestampMixin):
    """A sales user's level. No row = executive; a Super Admin is always admin."""

    __tablename__ = "sales_members"

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    level: Mapped[str] = mapped_column(String(20), nullable=False, default="executive")



DAILY_NEW = 20                            # calls a day, when nobody has set another number (10 before 28 Dec 2026)
# Weekly targets (2026-12-22), Monday to Sunday India time, counted from what happened in the week (stage changes,
# demos booked), not from where leads are now. Defaults when the Sales admin has set nothing.
WEEKLY_TARGETS = {"calls": 50, "discussions": 10, "demos": 4, "decisions": 2, "handovers": 1}
PICK_LIVE = ("open", "called")            # a pick in these holds its lead for that day; skipped / gone free it


class SalesTarget(Base, TimestampMixin):
    """A salesperson's numbers, set by the Sales admin on the website (Sales > Team). No row = the defaults.
    daily_new: how many never-called New leads the phone's Today hands them each day (2026-12-22),
    and the calls-a-day goal of the phone's Outreach - each person can set their own there (28 Dec 2026).
    calls / discussions / demos / decisions / handovers: weekly targets - calls made, leads moved to Discussion,
    demos booked, leads moved to Decision Pending, leads handed over to Support (WEEKLY_TARGETS)."""

    __tablename__ = "sales_targets"

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    daily_new: Mapped[int] = mapped_column(Integer, nullable=False, default=DAILY_NEW, server_default="10")
    calls: Mapped[int] = mapped_column(Integer, nullable=False, default=50, server_default="50")
    discussions: Mapped[int] = mapped_column(Integer, nullable=False, default=10, server_default="10")
    demos: Mapped[int] = mapped_column(Integer, nullable=False, default=4, server_default="4")
    decisions: Mapped[int] = mapped_column(Integer, nullable=False, default=2, server_default="2")
    handovers: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")


class SalesDailyPick(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One never-called New lead handed to one person to call on one day (India date) - the phone's
    "New leads to call today" (2026-12-22). status: open (to call) | called (done) | skipped (back to the pool;
    not handed to the same person again that day) | gone (taken by someone else, or no longer New).
    A lead is held by one person a day: the partial unique index allows one open / called pick per lead and day."""

    __tablename__ = "sales_daily_picks"
    __table_args__ = (
        Index("uq_sales_daily_pick_live", "day", "lead_id", unique=True,
              postgresql_where=text("status IN ('open', 'called')"), sqlite_where=text("status IN ('open', 'called')")),
    )

    day: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    lead_id: Mapped[str] = mapped_column(String(36), ForeignKey("sales_leads.id", ondelete="CASCADE"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="open")
