"""Cargora as the host of the Container Tracking module (logicopilot/tracking/backend/tracking).

The module never imports Cargora; Cargora registers this adapter (who is calling, customer names) and
mounts the module's API under /api/v1. The module's database is its own (TRACKING_DATABASE_URL, the
`tracking` database) - empty = "not set up", nothing else in Cargora changes.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

from fastapi import Depends, FastAPI

logger = logging.getLogger(__name__)
_PKG_DIR = Path(__file__).resolve().parents[3] / "tracking" / "backend"     # logicopilot/tracking/backend


def _import_tracking():
    if str(_PKG_DIR) not in sys.path:
        sys.path.insert(0, str(_PKG_DIR))
    import tracking  # noqa: F401

    return tracking


def _principal(user=None):
    from app.models.user import MANAGER, SUPER_ADMIN, TENANT_ADMIN
    from tracking.host import Principal

    return Principal(user_id=user.id, name=user.full_name or user.email, tenant_id=user.tenant_id,
                     is_platform_admin=user.role == SUPER_ADMIN, can_manage=user.role == TENANT_ADMIN,
                     is_lead=user.role in (SUPER_ADMIN, TENANT_ADMIN, MANAGER))


def mount(app: FastAPI, prefix: str = "/api/v1") -> bool:
    try:
        _import_tracking()
    except Exception:  # noqa: BLE001 - the module missing must never stop Cargora starting
        logger.exception("Container tracking module not found - not mounted")
        return False
    from app.core.config import get_settings
    from app.core.deps import get_current_user
    from tracking import config as tconfig, host as thost
    from tracking.api import build_router

    tconfig.configure(get_settings().tracking_database_url)

    def principal(user=Depends(get_current_user)):
        return _principal(user)

    def tenant_name(tid: str) -> str:
        from app.db.session import SessionLocal
        from app.models.tenant import Tenant

        with SessionLocal() as db:
            t = db.get(Tenant, tid)
            return t.name if t else tid

    thost.register(thost.Host(principal_dependency=principal, tenant_name=tenant_name))
    app.include_router(build_router(), prefix=prefix)
    return True


# ------------------------------------------------------------------ intake sync (T4)
# Every SYNC_EVERY_S, for each customer with tracking switched on: what changed in Cargora since the
# last read goes to the tracking module, which merges it (same ERP job / MBL + HBL = one shipment):
#   - ERP register rows: Sea Import, pending, with an MBL or HBL (jobs made by hand in the ERP)
#   - Cargora jobs of a Sea Import template: their keyed-out values (+ the ETA from the mail, if read)
#   - ERP extension saves on a Sea Import job
# The worker process runs it (one process, singleton) - see main.py.
TRACKED_TYPES = ("Sea Import",)
SYNC_EVERY_S = 600
FIRST_SYNC_DAYS = 15


def _erp_no(cap) -> str:
    from app.core.erp_job_register import job_key

    v = (cap or {}).get("ERP_Job_No") if isinstance(cap, dict) else None
    return job_key((v.get("value") if isinstance(v, dict) else v) or "")


def _sea_import_job_no(no: str) -> bool:
    parts = (no or "").split("/")
    return len(parts) >= 3 and parts[1].upper() == "SI"


def sync_tenant(db, ts, row, now) -> dict:
    """One customer: db = Cargora session, ts = tracking session, row = its TenantSettings."""
    from datetime import timedelta

    from app.models.erp_extension import ErpObservation
    from app.models.erp_job_register import ErpJobRegister
    from app.models.job import Job
    from app.models.template_group import TemplateGroup
    from tracking import intake
    from tracking.readers.base import parse_dt

    tid = row.tenant_id
    since = row.intake_since or (now - timedelta(days=FIRST_SYNC_DAYS))
    out = {"register": 0, "jobs": 0, "extension": 0}
    regs = db.query(ErpJobRegister).filter(
        ErpJobRegister.tenant_id == tid, ErpJobRegister.updated_at > since,
        (ErpJobRegister.mbl_no != "") | (ErpJobRegister.hbl_no != "") | (ErpJobRegister.be_sb_no != "")).all()
    reg_rows = [{k: getattr(r, k) for k in ("erp_job_no", "trans_mode", "job_type", "report", "party_name", "dest_port",
                                           "mbl_no", "hbl_no", "be_sb_no", "be_sb_date")} for r in regs]
    out["register"] = intake.from_register(ts, tid, reg_rows, commit=False)
    groups = [g for (g,) in db.query(TemplateGroup.id).filter(TemplateGroup.tenant_id == tid,
                                                                 TemplateGroup.mode.in_(TRACKED_TYPES))]
    jobs = (db.query(Job.id, Job.erp_captured, Job.extracted_keyouted_data, Job.eta_date)
            .filter(Job.tenant_id == tid, Job.group_id.in_(groups or [""]), Job.updated_at > since,
                    Job.extracted_keyouted_data.isnot(None)).all())
    for jid, cap, values, eta in jobs:
        sh = intake.from_values(ts, tid, values or {}, erp_job_no=_erp_no(cap), cargora_job_id=jid, commit=False)
        if sh is not None:
            out["jobs"] += 1
            if eta and not sh.eta:
                sh.eta, sh.eta_source = parse_dt(eta), "email"
    from tracking.services import set_be

    ids_for: dict = {}
    for o in db.query(ErpObservation).filter(ErpObservation.tenant_id == tid, ErpObservation.created_at > since,
                                             ErpObservation.mapped.isnot(None)).all():
        if _sea_import_job_no(o.erp_job_no) and intake.from_values(ts, tid, o.mapped or {}, erp_job_no=o.erp_job_no,
                                                                   cargora_job_id=o.job_id, source="extension",
                                                                   commit=False):
            out["extension"] += 1
        if not _sea_import_job_no(o.erp_job_no):
            continue
        if "_" not in ids_for:
            ids_for["_"] = writeback_ids(db, tid, ts)
        be = _box(o.fields, ids_for["_"], "be_no")
        if be and set_be(ts, tid, o.erp_job_no, be, _box(o.fields, ids_for["_"], "be_date"), commit=False):
            out["extension"] += 1
    # the register's BE again, now that this round's jobs may have made the shipment it belongs to
    for r in reg_rows:
        if r["be_sb_no"]:
            set_be(ts, tid, r["erp_job_no"], r["be_sb_no"], r["be_sb_date"], commit=False)
    return out


def _box(frames, ids_for: dict, field: str) -> str:
    """The value of a configured ERP box in a saved form (frame -> {element id: value})."""
    flat = {k: v for f in (frames or {}).values() if isinstance(f, dict) for k, v in f.items()}
    return next((str(flat[i]).strip() for i in ids_for.get(field, []) if str(flat.get(i, "")).strip()), "")


def sync_intake() -> dict:
    """Every customer with tracking on. Returns {tenant_id: counts}. Never raises for one customer."""
    from datetime import datetime, timezone

    from app.db.session import SessionLocal
    from tracking import db as tdb
    from tracking.models import TenantSettings

    ok, _ = tdb.ready()
    if not ok:
        return {}
    done = {}
    with tdb.session() as ts:
        for row in ts.query(TenantSettings).filter(TenantSettings.enabled.is_(True)).all():
            now = datetime.now(timezone.utc)
            try:
                with SessionLocal() as db:
                    done[row.tenant_id] = sync_tenant(db, ts, row, now)
                row.intake_since = now
                ts.commit()
            except Exception:  # noqa: BLE001 - one customer must not stop the others
                ts.rollback()
                logger.exception("tracking intake failed for %s", row.tenant_id)
    return done


def start_sync() -> None:
    import threading
    import time

    def _loop() -> None:
        time.sleep(45)
        while True:
            try:
                got = sync_intake()
                if any(sum(v.values()) for v in got.values()):
                    logger.info("tracking intake: %s", got)
            except Exception:  # noqa: BLE001 - the loop must survive anything
                logger.exception("tracking intake loop failed")
            time.sleep(SYNC_EVERY_S)

    threading.Thread(target=_loop, daemon=True, name="tracking-intake").start()


# ------------------------------------------------------------------ ERP write-back via the extension (T6)
# The extension (app/api/v1/erp_extension.py) asks what to fill when a job is open in the ERP, reports
# what it did, and every Save it sees confirms. The ERP boxes: the tracking setting's target labels
# turned into element ids by the ERP scripts' recorded steps (erp_extension.field_map), or "#id" given
# directly. Never presses Save; never overwrites a box that has a value.


def _on(tenant_id: str) -> bool:
    from tracking import db as tdb
    from tracking.models import TenantSettings

    if not tdb.ready()[0]:
        return False
    with tdb.session() as ts:
        row = ts.get(TenantSettings, tenant_id)
        return bool(row and row.enabled)


def writeback_ids(db, tenant_id: str, ts=None) -> dict[str, list[str]]:
    """ts: an open tracking session to read the settings with (the sync's own - never a second one inside it)."""
    from app.core.erp_extension import field_map
    from tracking import db as tdb, writeback

    if ts is not None:
        targets = writeback.settings(ts, tenant_id)["targets"]
    else:
        with tdb.session() as own:
            targets = writeback.settings(own, tenant_id)["targets"]
    by_label: dict[str, list[str]] = {}
    for eid, labels in field_map(db, tenant_id)["ids"].items():
        for lab in labels:
            by_label.setdefault(lab.strip().lower(), []).append(eid)
    out: dict[str, list[str]] = {}
    for field, items in targets.items():
        ids: list[str] = []
        for it in items:
            it = it.strip()
            got = [it[1:]] if it.startswith("#") else by_label.get(it.lower(), [])
            ids += [x for x in got if x and x not in ids]
        out[field] = ids
    return out


def fill_offer(db, tenant_id: str, erp_job_no: str) -> list[dict]:
    if not erp_job_no or not _on(tenant_id):
        return []
    from tracking import db as tdb, writeback

    ids = writeback_ids(db, tenant_id)
    with tdb.session() as ts:
        return writeback.offer(ts, tenant_id, erp_job_no, ids)


def fill_result(tenant_id: str, results: list[dict], by: str) -> dict:
    if not _on(tenant_id):
        return {}
    from tracking import db as tdb, writeback

    with tdb.session() as ts:
        return writeback.record(ts, tenant_id, results, by=by)


def confirm_saved(db, tenant_id: str, erp_job_no: str, frames: dict) -> int:
    """frames: the saved form, frame -> {element id: value}."""
    if not erp_job_no or not _on(tenant_id):
        return 0
    from tracking import db as tdb, writeback

    saved = {k: str(v) for f in (frames or {}).values() if isinstance(f, dict) for k, v in f.items()}
    ids = writeback_ids(db, tenant_id)
    with tdb.session() as ts:
        return writeback.confirm_saved(ts, tenant_id, erp_job_no, saved, ids)
