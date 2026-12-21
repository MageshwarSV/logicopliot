"""The Sales ERP list (2026-12-21): which ERP a lead uses, matched by name or alias, and its ERP fit.

    key(text)                 "Logi-Sys Pro" -> "logisyspro" (case, spaces and punctuation ignored)
    match(erps, text)         the SalesErp whose name or any alias has that key (also tries the text without
                              a bracket part and the bracket part alone: "Live IMPEX (Softlink)")
    apply(lead, erps)         lead.erp_id / erp_fit from lead.erp; a match also tidies the text to the ERP's name
                              ("logi-sys pro" -> "Live IMPEX"); no match keeps the text as typed, fit "other";
                              blank = "unknown"
    resolve_all(db)           every lead again - after the admin changes the list

A save hook (before_flush) runs apply() on every new lead and every lead whose `erp` changed, so each
path that writes it - add, edit, import / Paste-a-list, the collecting agent, a demo - is covered
without each one remembering to. The `erp` column stays plain text, so the website and old clients
keep working.
"""
from __future__ import annotations

import re

from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

from app.models.sales import SalesErp, SalesLead

FIT_ORDER = {"ready": 0, "coming": 1, "other": 2, "unknown": 3}


def key(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def _keys(text: str) -> list[str]:
    out = [key(text)]
    m = re.match(r"^(.*?)\((.*)\)\s*$", text or "")
    if m:
        out += [key(m.group(1)), key(m.group(2))]
    return [k for k in out if k]


def match(erps: list[SalesErp], text: str | None) -> SalesErp | None:
    wanted = _keys((text or "").strip())
    if not wanted:
        return None
    for e in erps:
        names = {key(e.name), *(key(a) for a in (e.aliases or []))}
        if any(w in names for w in wanted):
            return e
    return None


def apply(lead: SalesLead, erps: list[SalesErp]) -> None:
    text = (lead.erp or "").strip()
    if not text:
        lead.erp_id, lead.erp_fit = None, "unknown"
        return
    e = match(erps, text)
    if e is None:
        lead.erp_id, lead.erp_fit = None, "other"
        return
    lead.erp, lead.erp_id, lead.erp_fit = e.name, e.id, e.fit


def all_erps(db: Session) -> list[SalesErp]:
    return db.query(SalesErp).order_by(SalesErp.sort_order, SalesErp.name).all()


def resolve_all(db: Session) -> int:
    """Re-file every lead (the list changed). Returns how many leads changed."""
    erps = all_erps(db)
    changed = 0
    with db.no_autoflush:
        for lead in db.query(SalesLead).all():
            before = (lead.erp, lead.erp_id, lead.erp_fit)
            apply(lead, erps)
            changed += (lead.erp, lead.erp_id, lead.erp_fit) != before
    return changed


def erp_out(e: SalesErp, leads: int = 0) -> dict:
    return {"id": e.id, "name": e.name, "aliases": list(e.aliases or []), "fit": e.fit, "pitch": e.pitch,
            "reference_customer": e.reference_customer, "golive_days": e.golive_days, "sort_order": e.sort_order,
            "demo_url": e.demo_url or "", "brochure_url": e.brochure_url or "",
            "updated_by_name": e.updated_by_name, "leads": leads}


@event.listens_for(Session, "before_flush")
def _file_leads(session: Session, _ctx, _instances) -> None:
    todo = [o for o in session.new if isinstance(o, SalesLead)]
    todo += [o for o in session.dirty if isinstance(o, SalesLead) and inspect(o).attrs.erp.history.has_changes()]
    if not todo:
        return
    with session.no_autoflush:
        erps = all_erps(session)
    for lead in todo:
        apply(lead, erps)
