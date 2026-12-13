"""Product Master - shared helpers (phase 1: foundation). See app/models/product_master.py.

Nothing in the job path imports this module yet. Until the switch phase is built, a Shipment Type can
only be Off or Shadow: `set_mode` refuses On, so no job can be routed to the Product Master by mistake.
"""
from __future__ import annotations

import re

from sqlalchemy.orm import Session

# The dump's own spelling rules - the same functions, so a part matched by today's dump lookup is
# matched by the Product Master on the same key (read only; material_master is not changed).
from app.core.material_master import _norm, clean_code
from app.models.product_master import (
    DUTY_PARTS, MODE_OFF, MODE_SHADOW, DutyType, ProductMasterChange, ProductMasterSwitch,
)

# Modes that may be set today. "on" joins this list in the switch phase (phase 8), with Mageshwar.
SETTABLE_MODES = (MODE_OFF, MODE_SHADOW)

# The first duty types (decided 2026-12-13). More are added as rows - never as code.
# Parts follow what a Bill of Entry item carries for that duty (Live IMPEX columns as the example).
DEFAULT_DUTY_TYPES = (
    ("BCD", "Basic Customs Duty", ("notification", "serial"), 10),
    ("SWS", "Social Welfare Surcharge", ("notification", "serial"), 20),
    ("IGST_LEVY", "IGST levy", ("notification", "serial", "flag"), 30),
    ("IGST_EXEMPTION", "IGST exemption", ("notification", "serial", "flag", "type"), 40),
    ("COMP_CESS", "Compensation Cess", ("notification", "serial", "flag"), 50),
    ("AIDC", "Agriculture Infrastructure and Development Cess", ("notification", "serial"), 60),
)


def part_key(part_code: str) -> str:
    """A part code as the dump lookup compares it."""
    return _norm(part_code)


def description_key(description: str) -> str:
    """A description as the dump lookup compares it."""
    return _norm(description)


def importer_key(name: str) -> str:
    """An importer / exporter name for matching: upper case, single spaces. "" = company-wide."""
    return " ".join(str(name or "").split()).upper()


def cth_code(raw: str) -> str:
    """Digits only, first 8 - the same cleaning as the dump."""
    return clean_code(raw)


def notification_key(number: str) -> str:
    """One spelling of a notification number: "050/2017-Customs", "50 / 2017" -> "50/2017".
    Leading zeros dropped from each number, anything after the year (the "-Customs" suffix) ignored."""
    text = str(number or "").upper().replace(" ", "")
    nums = re.findall(r"\d+", text.split("-")[0])
    if not nums:
        return text
    return "/".join(str(int(n)) for n in nums[:2])


def ensure_duty_types(db: Session) -> list[DutyType]:
    """The global duty type list, with the first ones added if missing. Never changes a row that
    exists (a Super Admin may have renamed or switched one off)."""
    have = {d.code for d in db.query(DutyType.code).all()}
    added = False
    for code, name, parts, order in DEFAULT_DUTY_TYPES:
        if code not in have:
            db.add(DutyType(code=code, name=name, parts=list(parts), sort_order=order, is_active=True))
            added = True
    if added:
        db.flush()
    return db.query(DutyType).order_by(DutyType.sort_order, DutyType.code).all()


def valid_parts(parts) -> list[str]:
    """Only known parts, in the standard order."""
    wanted = set(parts or [])
    return [p for p in DUTY_PARTS if p in wanted]


def mode_for(db: Session, tenant_id: str, group_id: str) -> str:
    """off | shadow | on for a company's Shipment Type. No row = off."""
    row = (db.query(ProductMasterSwitch)
           .filter(ProductMasterSwitch.tenant_id == tenant_id, ProductMasterSwitch.group_id == group_id)
           .first())
    return row.mode if row else MODE_OFF


def set_mode(db: Session, tenant_id: str, group_id: str, mode: str, by_name: str = "",
             by_role: str = "") -> ProductMasterSwitch:
    """Set the switch. Raises ValueError for a mode that may not be set yet."""
    if mode not in SETTABLE_MODES:
        raise ValueError(f"mode must be one of {', '.join(SETTABLE_MODES)}")
    row = (db.query(ProductMasterSwitch)
           .filter(ProductMasterSwitch.tenant_id == tenant_id, ProductMasterSwitch.group_id == group_id)
           .first())
    before = row.mode if row else MODE_OFF
    if row is None:
        row = ProductMasterSwitch(tenant_id=tenant_id, group_id=group_id)
        db.add(row)
    row.mode = mode
    row.changed_by_name = by_name
    db.flush()
    if before != mode:
        record_change(db, tenant_id, "switch", row.id, "edited", {"mode": before, "group_id": group_id},
                      {"mode": mode, "group_id": group_id}, by_name=by_name, by_role=by_role)
    return row


def record_change(db: Session, tenant_id: str | None, entity: str, entity_id: str | None, action: str,
                  before: dict | None, after: dict | None, *, by_name: str = "", by_role: str = "",
                  review: str = "", job_id: str | None = None, note: str = "") -> ProductMasterChange:
    """Write one history row."""
    change = ProductMasterChange(
        tenant_id=tenant_id, entity=entity, entity_id=entity_id, action=action, before=before,
        after=after, review=review, job_id=job_id, by_name=by_name, by_role=by_role, note=note,
    )
    db.add(change)
    db.flush()
    return change
