"""What is read from an ERP job's own screen (erp_job_details), and which jobs need it. READ ONLY.

One robot (29 Dec 2026): the quotation read robot (ooc_quotation_read.py) is in the job anyway, so once the quotation
is read AND kept, the same visit reads the other tabs too - only for
  * jobs of a switched-on DSR profile (every tab), and
  * jobs of an importer with a bonded warehouse (what the Bond Documents pack needs).
Whatever goes wrong here never touches the quotation. A night turn of the same robot (dsr.run) looks at the
milestones and ICEGATE messages again, for the DSR jobs that are not cleared yet; a job never read in full is read in
full there, and so is a bonded job whose first copy still waits for its values.

The job list in the ERP carries no MBL, HBL or importer branch for many jobs (since 16 Dec 2026): both the DSR and
the bonded warehouse choice take them from here when the register is empty.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

FULL, BOND, LIGHT = "full", "bond", "light"


def _tabs(kind: str) -> tuple:
    from app.integrations import erp_job_details_read as read

    return {FULL: read.FULL, BOND: read.BOND, LIGHT: read.LIGHT}[kind]


def get(db: Session, tenant_id: str, job_no: str) -> dict:
    """The job's values, {} when it was never read."""
    from app.models.dsr import ErpJobDetail

    d = (db.query(ErpJobDetail).filter(ErpJobDetail.tenant_id == tenant_id, ErpJobDetail.erp_job_no == job_no).first()
         if job_no else None)
    return dict((d.data if d is not None else None) or {})


def save(db: Session, tenant_id: str, job_no: str, got: dict | None, error: str = "") -> bool:
    """One visit's result (read_tabs / {"data": ...}). Only what was read is changed: a tab that did not open keeps
    its old values, and a look at Tracking + Icegate never wipes the rest."""
    from app.integrations.erp_job_details_read import ICEGATE_KEYS, TRACKING_KEYS
    from app.models.dsr import ErpJobDetail

    got = got or {}
    new = dict(got.get("data") or {})
    error = error or got.get("error") or ""
    d = db.query(ErpJobDetail).filter(ErpJobDetail.tenant_id == tenant_id, ErpJobDetail.erp_job_no == job_no).first()
    if d is None:
        d = ErpJobDetail(tenant_id=tenant_id, erp_job_no=job_no, data={})
        db.add(d)
    if not new or error:
        d.error, d.tries = (error or "nothing could be read")[:500], (d.tries or 0) + 1
        db.commit()
        return False
    old = dict(d.data or {})
    tabs = got.get("tabs")
    if new.get("milestones"):
        for k in TRACKING_KEYS:
            old.pop(k, None)
    if new.get("icegate_read"):
        for k in ICEGATE_KEYS:
            old.pop(k, None)
    full = tabs is None or "General" in tabs
    if full and not got.get("missed"):          # the whole job was read: a value the ERP no longer has goes
        old = {k: v for k, v in old.items() if k in TRACKING_KEYS + ICEGATE_KEYS}
    now = datetime.now(timezone.utc)
    d.data, d.read_at, d.error, d.tries = {**old, **new}, now, "", 0
    if full:
        d.full_read_at = now
    db.commit()
    return True


def needs_full(d) -> bool:
    """Read in full (again): never read so, or read before its BE number / duty were in the ERP."""
    data = (d.data if d is not None else None) or {}
    return d is None or d.full_read_at is None or not data.get("be_no") or not data.get("duty_total")


# ------------------------------------------------------------------------------------- which jobs

def bond_importers(db: Session, tenant_id: str) -> set[str]:
    """Match keys of the importers that have a bonded warehouse (none when Bond documents are off)."""
    from app.core import bond_documents as bonds
    from app.core.boe_first_copy import _names_of
    from app.models.bond_profile import BondProfile

    if not bonds.is_enabled(db, tenant_id):
        return set()
    out: set[str] = set()
    for p in db.query(BondProfile).filter(BondProfile.tenant_id == tenant_id, BondProfile.is_active.is_(True)).all():
        out |= _names_of(p)
    return out


def _is_bond(row, importers: set[str]) -> bool:
    from app.core.boe_first_copy import _key

    return bool(importers) and (row.doc_type or "In-Bond") == "In-Bond" and _key(row.party_name or "") in importers


def wanted(db: Session, tenant_id: str, rows: list) -> dict[str, str]:
    """{job number: FULL / BOND} for the register rows whose other tabs are read in this visit. Not one that was
    read in full already."""
    from app.core import dsr

    nos = {r.erp_job_no for r in rows}
    if not nos:
        return {}
    seen = dsr.details(db, tenant_id, nos)
    mine = {r.erp_job_no for p in dsr.profiles(db, tenant_id) if p.enabled for r in dsr.scope_rows(db, p, nos=nos)}
    importers = bond_importers(db, tenant_id)
    out = {}
    for r in rows:
        if not needs_full(seen.get(r.erp_job_no)):
            continue
        if r.erp_job_no in mine:
            out[r.erp_job_no] = FULL
        elif _is_bond(r, importers):
            out[r.erp_job_no] = BOND
    return out


def waiting_bond_jobs(db: Session, tenant_id: str) -> list:
    """Register rows of the BoE first copies that wait for values the ERP job was not read for yet."""
    from app.core.boe_first_copy import ERP_CAN_TELL, REMATCH_DAYS
    from app.models.boe_first_copy import BoeFirstCopy
    from app.models.erp_job_register import ErpJobRegister as R

    since = datetime.now(timezone.utc) - timedelta(days=REMATCH_DAYS)
    nos = {n for (n,) in db.query(BoeFirstCopy.erp_job_no).filter(
        BoeFirstCopy.tenant_id == tenant_id, BoeFirstCopy.status.in_(ERP_CAN_TELL), BoeFirstCopy.erp_job_no != "",
        BoeFirstCopy.created_at >= since)}
    return db.query(R).filter(R.tenant_id == tenant_id, R.erp_job_no.in_(nos)).all() if nos else []


# ------------------------------------------------------------------------------------- the visit

def visit(quotation, kinds: dict[str, str], keep=None):
    """The quotation step, then - its result handed to keep(job number, result) first - the other tabs of a job in
    `kinds`. The answer is the quotation's own, plus "details"."""
    from app.integrations import erp_job_details_read as read

    def step(job, ctx, folder, jstamp: str, report: dict) -> dict:
        out = quotation(job, ctx, folder, jstamp, report)
        jno = report.get("_open_job_no") or ""
        kind = kinds.get(jno)
        # the Entity panel must be out of its edit mode again before another tab is clicked
        cancelled = any(s.get("step") == "cancel" and s.get("ok") for s in (out or {}).get("steps") or [])
        if not kind or not cancelled or (out or {}).get("error"):
            return out
        try:
            if keep is not None:
                keep(jno, out)
            got = read.read_tabs(job, _tabs(kind), jno)
            got.pop("raw", None)
            out["details"] = got
        except Exception as exc:  # noqa: BLE001 - the quotation is already read; it never fails for this
            logger.warning("job details of %s not read", jno, exc_info=True)
            out["details"] = {"error": f"{type(exc).__name__}: {str(exc)[:300]}"}
        return out

    step.task = "erp_quotation_read"
    step.fast = getattr(quotation, "fast", False)
    return step


def look(kinds: dict[str, str]):
    """The night turn's step: every tab of a job read in full now, else Tracking + Icegate only."""
    from app.integrations import erp_job_details_read as read

    def step(job, ctx, folder, jstamp: str, report: dict) -> dict:
        jno = report.get("_open_job_no") or ""
        got = read.read_tabs(job, _tabs(kinds.get(jno, LIGHT)), jno)
        got.pop("raw", None)
        return got

    step.task = "erp_job_details_read"
    step.fast = True
    return step
