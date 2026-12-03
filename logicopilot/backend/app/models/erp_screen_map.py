"""ERP Screen Map (step 1, 2026-12-03) - what the ERP robot knows about WHERE things are in a
customer's ERP: its menus, screens, fields, buttons and how screens lead to each other.
See app/core/erp_screen_map.py and api/v1/erp_screen_map.py.

ErpScreenMap (one ERP site, e.g. Live IMPEX Pro for one customer, one stream at a time)
-> ErpMapScreen (a page, tab or pop-up) -> ErpMapElement (a field, dropdown, button, tab, grid ...)
ErpMapLink: screen A leads to screen B (menu, tab, button).  ErpMapRun: one explorer visit.

READ-ONLY by design: the map is filled by a read-only explorer (step 2, not built yet) that never
saves, submits, deletes, files, signs or sends in the ERP, and never creates or changes a job.
Nothing in the job pipeline or the ERP robot reads these tables."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class ErpScreenMap(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One ERP site being mapped. erp_name is the product ("Live IMPEX Pro"), site_label which
    installation ("4S Logistics"). tenant_id: the customer whose ERP it is (empty = not tied to one).
    streams: the streams in scope, added one by one (["Air Import"] first). modules: the ERP modules
    the explorer may visit (["Import"])."""

    __tablename__ = "erp_screen_maps"

    erp_name: Mapped[str] = mapped_column(String(100), nullable=False)
    site_label: Mapped[str] = mapped_column(String(150), nullable=False, default="")
    tenant_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    streams: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    modules: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")


class ErpMapScreen(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One screen (page, tab, pop-up or list) of the ERP.

    key: stable id inside the map (from the explorer: menu path + title), used to update the same
    screen on the next visit. menu_path: how a person reaches it (["Import", "Job", "IGM"]).
    parent_id: the screen a tab or pop-up belongs to. needs_job_data: only shows inside a real job.
    fingerprint: a hash of its fields and buttons - when it differs on a later visit the screen is
    marked status "changed" (the ERP vendor changed the screen).
    status: discovered -> reviewed (a person checked it) | changed | missing (not seen last visit).
    meaning: what the screen is for, in plain words (AI suggestion first, then a person's)."""

    __tablename__ = "erp_map_screens"
    __table_args__ = (UniqueConstraint("map_id", "key", name="uq_erp_map_screens_map_key"),)

    map_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    key: Mapped[str] = mapped_column(String(300), nullable=False)
    module: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    menu_path: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    screen_type: Mapped[str] = mapped_column(String(20), nullable=False, default="form")  # form | list | tab | popup | other
    url_pattern: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    parent_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    streams: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    needs_job_data: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    meaning: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="discovered")
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    screenshot_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    reviewed_by_name: Mapped[str | None] = mapped_column(String(255), nullable=True)


class ErpMapElement(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One thing on a screen: kind field | dropdown | checkbox | date | button | tab | link | grid |
    grid_column. label: as the ERP shows it. locator: how to find it again ({"id", "name", "css",
    "xpath", "text"} - any of them). options: a dropdown's values. section: the box / group it sits in.

    standard_field: Cargora's business name for it (skill_library.STANDARD_FIELDS, e.g.
    "importer.gstin") - ERP-neutral, so skills never store this ERP's codes.
    action_safety, for buttons and links: "safe" (opens / shows only), "blocked" (saves, submits,
    deletes, files, signs, sends ... - the explorer must never press it) or "unknown" (treated as
    blocked until a person marks it safe). See app/core/erp_screen_map.classify_action."""

    __tablename__ = "erp_map_elements"
    __table_args__ = (UniqueConstraint("screen_id", "key", name="uq_erp_map_elements_screen_key"),)

    screen_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    key: Mapped[str] = mapped_column(String(300), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="field")
    label: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    section: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    input_type: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    mandatory: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    read_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    options: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    locator: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    standard_field: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    meaning: Mapped[str] = mapped_column(Text, nullable=False, default="")
    action_safety: Mapped[str] = mapped_column(String(10), nullable=False, default="")  # safe | blocked | unknown | "" (not an action)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="discovered")  # discovered | reviewed | missing
    review_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    reviewed_by_name: Mapped[str | None] = mapped_column(String(255), nullable=True)


class ErpMapLink(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """from_screen leads to to_screen: action "menu" | "tab" | "button" | "link" | "row_open".
    via_element_id: the button / tab / link pressed (when known)."""

    __tablename__ = "erp_map_links"

    map_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    from_screen_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    to_screen_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    via_element_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    action: Mapped[str] = mapped_column(String(20), nullable=False, default="menu")
    label: Mapped[str] = mapped_column(String(255), nullable=False, default="")


class ErpMapRun(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One visit that added to the map (the explorer, or a loaded snapshot). counts: screens /
    elements / links added, updated, changed, missing. blocked_skipped: buttons it saw and refused
    to press. status: running | done | failed."""

    __tablename__ = "erp_map_runs"

    map_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="explorer")  # explorer | snapshot
    scope: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="running")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    counts: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    blocked_skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    started_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
