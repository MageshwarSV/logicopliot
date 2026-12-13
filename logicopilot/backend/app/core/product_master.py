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


# ---------------------------------------------------------------- phase 2: the Notifications list

STATUS_IN_FORCE, STATUS_NOT_YET, STATUS_ENDED = "in_force", "not_yet", "ended"
NOTIFICATION_FIELDS = ("number", "issued_by", "title", "duty_types", "valid_from", "valid_until", "note")
# A value that looks like a notification number: "50/2017", "050/2017-Customs", "09/2025".
_NOTN_RE = re.compile(r"^\s*0*(\d{1,4})\s*/\s*(\d{4})\b")


def notification_status(n, today=None) -> str:
    """in_force | not_yet | ended - from its dates (and is_active: a switched-off one is ended)."""
    from datetime import date as _date

    today = today or _date.today()
    if not n.is_active or (n.valid_until and n.valid_until < today):
        return STATUS_ENDED
    if n.valid_from and n.valid_from > today:
        return STATUS_NOT_YET
    return STATUS_IN_FORCE


def issuer_key(issued_by: str) -> str:
    return " ".join(str(issued_by or "").split()).upper()


def find_notification(db: Session, number: str, issued_by: str, exclude_id: str | None = None):
    """The notification with this number from this issuer (one spelling), if any."""
    from app.models.product_master import DutyNotification

    key, issuer = notification_key(number), issuer_key(issued_by)
    for n in db.query(DutyNotification).filter(DutyNotification.number_key == key).all():
        if n.id != exclude_id and issuer_key(n.issued_by) == issuer:
            return n
    return None


def notification_dict(n) -> dict:
    return {k: getattr(n, k) for k in NOTIFICATION_FIELDS}


def parse_date(raw):
    """A date from a form or a spreadsheet cell: a date, "2025-09-22", "22-09-2025", "22/09/2025".
    "" / None -> None. Raises ValueError for anything else."""
    from datetime import date as _date, datetime as _dt

    if raw is None or raw == "":
        return None
    if isinstance(raw, _dt):
        return raw.date()
    if isinstance(raw, _date):
        return raw
    text = str(raw).strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%Y-%m-%d %H:%M:%S"):
        try:
            return _dt.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f'"{text}" is not a date (use 22-09-2025)')


def clean_notification(db: Session, data: dict) -> dict:
    """Check and tidy a notification's fields. Raises ValueError with a message for the person."""
    known = {d.code for d in ensure_duty_types(db)}
    number = " ".join(str(data.get("number") or "").split())
    if not _NOTN_RE.match(number):
        raise ValueError("Notification number must look like 50/2017 (number / year).")
    codes = []
    for c in data.get("duty_types") or []:
        c = str(c).strip().upper()
        if c not in known:
            raise ValueError(f"Unknown duty type: {c}.")
        if c not in codes:
            codes.append(c)
    if not codes:
        raise ValueError("Pick at least one duty type.")
    valid_from, valid_until = parse_date(data.get("valid_from")), parse_date(data.get("valid_until"))
    if valid_from and valid_until and valid_until < valid_from:
        raise ValueError("Valid until is before Valid from.")
    return {
        "number": number, "issued_by": " ".join(str(data.get("issued_by") or "").split()),
        "title": str(data.get("title") or "").strip(), "duty_types": codes,
        "valid_from": valid_from, "valid_until": valid_until, "note": str(data.get("note") or "").strip(),
    }


_UPLOAD_HEADERS = {
    "number": ("notification", "notification no", "notification number", "number", "notn"),
    "issued_by": ("issued by", "issuer", "ministry"),
    "title": ("title", "description", "subject"),
    "duty_types": ("duty type", "duty types", "duty"),
    "valid_from": ("valid from", "from", "effective from", "start"),
    "valid_until": ("valid until", "valid till", "until", "till", "end", "valid to"),
    "note": ("note", "remarks", "remark"),
}


def _upload_kind(cell) -> str | None:
    low = " ".join(str(cell or "").replace("_", " ").split()).lower()
    for kind, names in _UPLOAD_HEADERS.items():
        if low in names:
            return kind
    return None


def read_notifications_file(db: Session, content: bytes, file_name: str) -> dict:
    """Read an uploaded Notifications list (first sheet; header row with at least "Notification"
    and "Duty type"). Returns {"rows": [clean dicts], "skipped": [{"row", "reason"}]}.
    Duty types are separated by comma: "IGST_LEVY, COMP_CESS"."""
    from app.core.customs_tariff import TariffError, _rows_of

    try:
        raw_rows = _rows_of(content, file_name)
    except TariffError as exc:
        raise ValueError(str(exc).replace("the tariff", "the list")) from exc
    header_at, cols = None, {}
    for i, row in enumerate(raw_rows[:15]):
        found = {}
        for j, cell in enumerate(row):
            kind = _upload_kind(cell)
            if kind and kind not in found:
                found[kind] = j
        if "number" in found and "duty_types" in found:
            header_at, cols = i, found
            break
    if header_at is None:
        raise ValueError('No header row found. The first sheet needs columns "Notification" and "Duty type" '
                         '(and optionally Issued by, Title, Valid from, Valid until, Note).')
    rows, skipped, seen = [], [], set()
    for n, row in enumerate(raw_rows[header_at + 1:], start=header_at + 2):
        cell = lambda k: row[cols[k]] if k in cols and cols[k] < len(row) else None  # noqa: E731
        if not str(cell("number") or "").strip():
            continue
        data = {k: cell(k) for k in cols}
        data["duty_types"] = [p for p in re.split(r"[,;/\s]+", str(data.get("duty_types") or "")) if p]
        try:
            clean = clean_notification(db, data)
        except ValueError as exc:
            skipped.append({"row": n, "reason": str(exc)})
            continue
        key = (notification_key(clean["number"]), issuer_key(clean["issued_by"]))
        if key in seen:
            skipped.append({"row": n, "reason": "repeated - the first row is kept"})
            continue
        seen.add(key)
        rows.append(clean)
    return {"rows": rows, "skipped": skipped}


def upload_plan(db: Session, rows: list[dict]) -> dict:
    """What an upload would do: add new ones, change existing ones (only the columns that differ).
    Nothing is removed by an upload."""
    add, change, same = [], [], 0
    for r in rows:
        cur = find_notification(db, r["number"], r["issued_by"])
        if cur is None:
            add.append(r)
            continue
        diffs = {k: v for k, v in r.items() if k not in ("number", "issued_by") and v not in (None, "", [])
                 and getattr(cur, k) != v}
        if diffs:
            change.append((cur, diffs))
        else:
            same += 1
    return {"add": add, "change": change, "same": same}


def in_use_numbers(db: Session) -> list[dict]:
    """Notification numbers that live Fixed value skills put on jobs today (read only), with whether
    the Notifications list already has them - the starting point for filling the list."""
    from app.models.fixed_value_skill import FixedValueSkill
    from app.models.product_master import DutyNotification

    listed = {n.number_key for n in db.query(DutyNotification.number_key).all()}
    found: dict[str, dict] = {}
    for s in db.query(FixedValueSkill).filter(FixedValueSkill.status == "live").all():
        m = _NOTN_RE.match(str(s.value or ""))
        if not m:
            continue
        key = notification_key(s.value)
        item = found.setdefault(key, {"number": key, "examples": [], "columns": [], "skills": 0,
                                      "companies": set(), "listed": key in listed})
        item["skills"] += 1
        item["companies"].add(s.tenant_id or "")
        col = s.excel_column or s.field_display or s.field
        if col and col not in item["columns"]:
            item["columns"].append(col)
        if s.value.strip() not in item["examples"]:
            item["examples"].append(s.value.strip())
    out = []
    for item in found.values():
        item["companies"] = len(item["companies"])
        out.append(item)
    return sorted(out, key=lambda x: (x["listed"], -x["skills"], x["number"]))


# ---------------------------------------------------------------- phase 4: duty values per product

TREATMENT_FIELDS = ("duty_type", "notification", "notification_key", "serial", "flag", "treatment_type", "importer_key",
                    "origin_country", "group_id", "valid_from", "valid_until", "status", "verified")
# What a duty value's notification looks like against Cargora's Notifications list.
NOTN_OK, NOTN_NOT_LISTED, NOTN_ENDED, NOTN_NOT_YET, NOTN_OTHER_DUTY = "ok", "not_listed", "ended", "not_yet", "other_duty"


def notification_index(db: Session) -> dict[str, list]:
    """number_key -> the notifications with that number (any issuer)."""
    from app.models.product_master import DutyNotification

    out: dict[str, list] = {}
    for n in db.query(DutyNotification).all():
        out.setdefault(n.number_key, []).append(n)
    return out


def notification_check(index: dict[str, list], number: str, duty_type: str, today=None) -> str:
    """ok | not_listed | ended | not_yet | other_duty - the best of the notifications with this number."""
    key = notification_key(number)
    found = index.get(key) or []
    if not key or not found:
        return NOTN_NOT_LISTED
    for_duty = [n for n in found if duty_type in (n.duty_types or [])]
    if not for_duty:
        return NOTN_OTHER_DUTY
    states = {notification_status(n, today) for n in for_duty}
    if STATUS_IN_FORCE in states:
        return NOTN_OK
    return NOTN_NOT_YET if STATUS_NOT_YET in states else NOTN_ENDED


def problem_notification_keys(db: Session, today=None) -> set[str]:
    """Notification keys used on duty values that are not in force for any duty (not listed / ended)."""
    from app.models.product_master import ProductDutyTreatment

    index = notification_index(db)
    keys = {k for (k,) in db.query(ProductDutyTreatment.notification_key).distinct().all() if k}
    bad = set()
    for k in keys:
        found = index.get(k) or []
        if not found or not any(notification_status(n, today) == STATUS_IN_FORCE for n in found):
            bad.add(k)
    return bad


def clean_treatment(db: Session, tenant_id: str, data: dict) -> dict:
    """Check and tidy one duty value. Raises ValueError with a message for the person.
    The notification is checked against the list by the caller (a warning, not a block)."""
    from app.models.template_group import TemplateGroup

    duties = {d.code: d for d in ensure_duty_types(db)}
    code = str(data.get("duty_type") or "").strip().upper()
    duty = duties.get(code)
    if duty is None:
        raise ValueError("Pick a duty type.")
    if not duty.is_active and data.get("status", "active") == "active":
        raise ValueError(f"{duty.name} is switched off in Cargora's duty type list.")
    out = {"duty_type": code}
    for part, field in (("notification", "notification"), ("serial", "serial"), ("flag", "flag"),
                        ("type", "treatment_type")):
        value = " ".join(str(data.get(field) or "").split())
        if value and part not in (duty.parts or []):
            raise ValueError(f"{duty.name} has no {part.replace('type', 'exemption type')}.")
        out[field] = value
    if not out["notification"]:
        raise ValueError("Give the notification number.")
    if not _NOTN_RE.match(out["notification"]):
        raise ValueError("Notification number must look like 50/2017 (number / year).")
    out["notification_key"] = notification_key(out["notification"])
    out["importer_key"] = importer_key(data.get("importer") or data.get("importer_key") or "")
    out["origin_country"] = " ".join(str(data.get("origin_country") or "").split()).upper()
    gid = data.get("group_id") or None
    if gid:
        g = db.get(TemplateGroup, gid)
        if g is None or g.tenant_id != tenant_id:
            raise ValueError("Shipment Type not found.")
    out["group_id"] = gid
    out["valid_from"], out["valid_until"] = parse_date(data.get("valid_from")), parse_date(data.get("valid_until"))
    if out["valid_from"] and out["valid_until"] and out["valid_until"] < out["valid_from"]:
        raise ValueError("Valid until is before Valid from.")
    status = data.get("status") or "active"
    if status not in ("active", "inactive"):
        raise ValueError("status is active or inactive.")
    out["status"] = status
    out["verified"] = bool(data.get("verified", True))
    return out


def same_conditions(a, b: dict) -> bool:
    """Two duty values for the same duty with the same conditions and overlapping dates."""
    if a.duty_type != b["duty_type"] or a.importer_key != b["importer_key"] or \
            a.origin_country != b["origin_country"] or (a.group_id or None) != (b["group_id"] or None):
        return False
    a_from, a_until = a.valid_from, a.valid_until
    b_from, b_until = b["valid_from"], b["valid_until"]
    if a_until and b_from and a_until < b_from:
        return False
    if b_until and a_from and b_until < a_from:
        return False
    return True


def treatment_dict(t) -> dict:
    out = {k: getattr(t, k) for k in TREATMENT_FIELDS}
    for k in ("valid_from", "valid_until"):
        out[k] = out[k].isoformat() if out[k] else None
    return out
