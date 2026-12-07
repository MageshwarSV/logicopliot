"""ERP write-back (T6): the IGM no. / date / line and inward date tracking found go into the customer's ERP.

Done by a person's ERP helper (the Chrome extension) while the job is open - never by pressing Save:
  1. offer()   the operator opens the job in the ERP: the values still to fill for that job, with the
               ERP boxes they go into (the host turns the target labels into element ids);
  2. record()  the operator clicked "Fill": filled (empty box, value typed in, waits for Save),
               same (the ERP already had it -> done), different (the ERP has another value -> mismatch,
               shown on the tracking screen; never overwritten), missing (box not on this screen);
  3. confirm_saved()  the extension saw the job saved with the value in its box -> done.
Values are kept as found (dates ISO, India date); the ERP's date format is a setting.
Module-neutral: no ERP names here - targets are labels / element ids from the settings.
"""
from __future__ import annotations

import re
from datetime import date, datetime

from sqlalchemy.orm import Session

from tracking.models import ErpWriteback, TenantSettings

DEFAULTS = {
    "targets": {
        "igm_no": ["IGM No", "IGM Number", "IGM No."],
        "igm_date": ["IGM Date"],
        "line_no": ["Line No", "IGM Line No", "Line No.", "Item No"],
        "inward_date": ["Inward Date", "Inward Entry Date"],
        # read only (never filled): where the ERP keeps the Bill of Entry, read from the extension's saves
        "be_no": ["BE No", "BE Number", "Bill of Entry No"],
        "be_date": ["BE Date", "Bill of Entry Date"],
    },
    "date_format": "%d-%b-%Y",          # 26-Nov-2026, as Live IMPEX prints dates
}
DATE_FIELDS = ("igm_date", "inward_date", "be_date")
READ_ONLY = ("be_no", "be_date")
OPEN = ("pending", "filled")


def settings(s: Session, tenant_id: str) -> dict:
    row = s.get(TenantSettings, tenant_id)
    custom = (row.writeback if row else None) or {}
    targets = {k: [x for x in ((custom.get("targets") or {}).get(k) or v) if str(x).strip()]
               for k, v in DEFAULTS["targets"].items()}
    return {"targets": targets, "date_format": custom.get("date_format") or DEFAULTS["date_format"]}


def shown(field: str, value: str, date_format: str) -> str:
    """The value as the ERP box should get it."""
    if field in DATE_FIELDS:
        try:
            return date.fromisoformat(value).strftime(date_format)
        except ValueError:
            return value
    return value


def _norm(field: str, v: str) -> str:
    v = str(v or "").strip()
    if field in DATE_FIELDS:
        for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d %b %Y", "%d/%b/%Y", "%d-%B-%Y"):
            try:
                return datetime.strptime(v[:11].strip(), fmt).date().isoformat()
            except ValueError:
                continue
    return re.sub(r"\s+", "", v).upper().lstrip("0") or "0"


def same(field: str, a: str, b: str) -> bool:
    return bool(str(a or "").strip()) and _norm(field, a) == _norm(field, b)


def offer(s: Session, tenant_id: str, erp_job_no: str, ids_for: dict[str, list[str]]) -> list[dict]:
    """The values still open for that ERP job, each with the element ids of its box (ids_for: field -> ids,
    resolved by the host from the targets). A value whose box is unknown is still listed (ids [])."""
    if not erp_job_no:
        return []
    fmt = settings(s, tenant_id)["date_format"]
    rows = (s.query(ErpWriteback).filter(ErpWriteback.tenant_id == tenant_id, ErpWriteback.erp_job_no == erp_job_no,
                                         ErpWriteback.status.in_(OPEN)).order_by(ErpWriteback.created_at).all())
    newest: dict[str, ErpWriteback] = {}
    for w in rows:                                  # a field found twice (e.g. IGM amended): the newest one
        newest[w.field] = w
    return [{"id": w.id, "field": w.field, "value": shown(w.field, w.value, fmt), "ids": ids_for.get(w.field, [])}
            for w in newest.values()]


def record(s: Session, tenant_id: str, results: list[dict], *, by: str = "") -> dict:
    """results: [{"id", "outcome": filled|same|different|missing, "existing": "..."}]."""
    counts = {"filled": 0, "done": 0, "mismatch": 0, "missing": 0}
    for r in results:
        w = s.get(ErpWriteback, str(r.get("id") or ""))
        if w is None or w.tenant_id != tenant_id or w.status not in OPEN:
            continue
        w.attempts += 1
        out = r.get("outcome")
        if out == "filled":
            w.status, w.note = "filled", f"Filled by {by}; waits for Save"[:500]
            counts["filled"] += 1
        elif out == "same":
            w.status, w.note = "done", "The ERP already had it"
            counts["done"] += 1
        elif out == "different" and same(w.field, str(r.get("existing") or ""), w.value):
            w.status, w.note = "done", "The ERP already had it"       # e.g. the same date written another way
            counts["done"] += 1
        elif out == "different":
            w.status, w.note = "mismatch", f"The ERP has {str(r.get('existing') or '')[:80]!r} - not changed"
            counts["mismatch"] += 1
        else:
            w.note = "The box was not on the screen that was open"
            counts["missing"] += 1
    s.commit()
    return counts


def confirm_saved(s: Session, tenant_id: str, erp_job_no: str, saved: dict[str, str], ids_for: dict[str, list[str]]) -> int:
    """A Save of that job was seen (saved: element id -> value). Open values now in their box -> done;
    a filled value whose box was saved with something else -> back to pending. Returns how many are done."""
    if not erp_job_no:
        return 0
    n = 0
    for w in s.query(ErpWriteback).filter(ErpWriteback.tenant_id == tenant_id, ErpWriteback.erp_job_no == erp_job_no,
                                          ErpWriteback.status.in_(OPEN)).all():
        vals = [saved[i] for i in ids_for.get(w.field, []) if i in saved]
        if any(same(w.field, v, w.value) for v in vals):
            w.status, w.note = "done", "Saved in the ERP"
            n += 1
        elif w.status == "filled" and vals:
            w.status, w.note = "pending", "Saved without the value - to fill again"
    s.commit()
    return n
