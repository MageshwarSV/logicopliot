"""Cargora ERP extension, X0 + X1 (2026-12-07): the Chrome extension on the customer's ERP site
(logicopilot/erp-extension/). Learns while people work; never presses Save. Fills only Container Tracking
values (IGM / inward) into EMPTY boxes, when the operator clicks "Fill empty boxes".

X1 - capture on Save: when an operator presses Save in the ERP, the extension sends the job number and
the job form's fields as saved (every frame: element id -> value). Here they are:
  - kept as an ErpObservation (raw + mapped), the evidence;
  - mapped to Cargora labels: the ERP scripts' own recorded steps say which element is which box
    (selector -> field label), plus the ERP's known ids (DEFAULT_IDS: job number, quotation, branch);
  - for a Cargora job (found by its ERP job number) written as ONE snapshot of kind "seen" (not
    "final": the learning robot treats "final" as "downloaded, with line items" and must not skip
    jobs because of this) - fields {"job": {label: value}, "header": {"quotation_name",
    "quotation_branch"}}. Quotation + importer learning (app/core/party_learning.py) reads it.

Off by default per customer (ExtSettings, SaaS Admin). Work data only: the ERP site's form fields at
Save - no keystrokes, no screenshots, no other sites.
"""
from __future__ import annotations

import logging

import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.models.erp_extension import ErpObservation, ExtDevice, ExtSettings

VERSION_MIN = "1.0.0"
ERP_HOSTS = ["liveimpex.pro"]
JOB_NO = re.compile(r"\b[A-Z]{2,5}/[A-Z]{1,4}/\d{2,6}/\d{2}-\d{2}\b")
# Live IMPEX ids recorded by the ERP scripts (2026-12-07): job number, Save buttons, quotation, branch;
# and seen on the first real Save (Import Document, ImpDoc.aspx): the Importer box.
DEFAULT_IDS = {"txtJobNo": "ERP_Job_No", "puOrgName_txtName": "ERP Consignee Name",
               "puOrgAddress_ddlCodeTop": "ERP Importer Address / Branch Code"}
# The Quotation box shows the quotation NUMBER ("1"; internal id in puQuotationPopup_hdnId), not its
# name - seen on the second real Save, 7 Dec 2026. So it is kept as quotation_no / quotation_id and
# never as quotation_name (the name the learning uses is not on this screen).
HEADER_IDS = {"puQuotationPopup_txtName": "quotation_no", "puQuotationPopup_hdnId": "quotation_id"}
NO_VALUE = {"0", "0 (0)", "select", "-- select --", "--select--"}
DEFAULT_SAVE_IDS = ["TaskButtons1_dvSave", "TaskButtons1_dvSaveClose"]
MAX_FIELDS = 2000
MAX_VALUE = 500


def now() -> datetime:
    return datetime.now(timezone.utc)


def enabled(db: Session, tenant_id: str | None) -> bool:
    s = db.get(ExtSettings, tenant_id or "")
    return bool(s and s.enabled)


def set_enabled(db: Session, tenant_id: str, on: bool) -> ExtSettings:
    s = db.get(ExtSettings, tenant_id)
    if s is None:
        s = ExtSettings(tenant_id=tenant_id, enabled=on)
        db.add(s)
    s.enabled = on
    if not on:            # off = every device of the customer stops at once
        for d in db.query(ExtDevice).filter(ExtDevice.tenant_id == tenant_id, ExtDevice.revoked.is_(False)):
            d.revoked = True
    db.commit()
    return s


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_device(db: Session, user, label: str, version: str) -> tuple[ExtDevice, str]:
    token = secrets.token_urlsafe(32)
    d = ExtDevice(tenant_id=user.tenant_id, user_id=user.id, user_name=user.full_name or user.email,
                  token_hash=_hash(token), label=label[:120], version=version[:20], last_seen_at=now())
    db.add(d)
    db.commit()
    return d, token


def device_for(db: Session, token: str) -> ExtDevice | None:
    if not token:
        return None
    d = db.query(ExtDevice).filter(ExtDevice.token_hash == _hash(token)).first()
    if d is None or d.revoked or not enabled(db, d.tenant_id):
        return None
    return d


# ------------------------------------------------------------------ the field map

def _id_of(selector: str | None) -> str:
    s = (selector or "").strip()
    return s[1:] if re.fullmatch(r"#[\w$:-]+", s) else ""


def field_map(db: Session, tenant_id: str) -> dict:
    """{"ids": {element id: [Cargora labels]}, "save_ids": [...], "job_no_ids": [...]} from the
    customer's ready ERP scripts (enabled steps first) plus the known Live IMPEX ids."""
    from app.models.erp_script import ErpScript

    ids: dict[str, list[str]] = {k: [v] for k, v in DEFAULT_IDS.items()}
    save_ids = list(DEFAULT_SAVE_IDS)
    job_no_ids = [k for k, v in DEFAULT_IDS.items() if v == "ERP_Job_No"]
    for sc in db.query(ErpScript).filter(ErpScript.tenant_id == tenant_id, ErpScript.status == "ready").all():
        steps = sorted(sc.steps or [], key=lambda st: bool((st or {}).get("disabled")))
        for st in steps:
            st = st or {}
            eid = _id_of(st.get("selector"))
            if not eid:
                continue
            act = st.get("action")
            if act in ("fill", "select") and st.get("field_label"):
                labels = ids.setdefault(eid, [])
                if st["field_label"] not in labels:
                    labels.append(st["field_label"])
            elif act == "get_text" and st.get("capture_as") == "ERP_Job_No" and eid not in job_no_ids:
                job_no_ids.append(eid)
                ids.setdefault(eid, ["ERP_Job_No"])
            elif act in ("click", "submit") and "save" in (st.get("description") or "").lower() and eid not in save_ids:
                save_ids.append(eid)
    return {"ids": ids, "save_ids": save_ids, "job_no_ids": job_no_ids}


def config(db: Session, device: ExtDevice) -> dict:
    m = field_map(db, device.tenant_id)
    return {"enabled": True, "erp_hosts": ERP_HOSTS, "save_ids": m["save_ids"], "job_no_ids": m["job_no_ids"],
            "max_fields": MAX_FIELDS, "max_value": MAX_VALUE, "user": device.user_name}


# ------------------------------------------------------------------ X1: capture on Save

def _clean(fields: dict) -> dict:
    """frame -> {id: value}, bounded (number of fields, value length); never ASP.NET state blobs."""
    out: dict[str, dict] = {}
    n = 0
    for frame, vals in (fields or {}).items():
        if not isinstance(vals, dict):
            continue
        part = {}
        for k, v in vals.items():
            k = str(k)[:120]
            # "__" = ASP.NET state; "h_" = Live IMPEX's window layout (position, size, visible) - noise
            if not k or k.startswith(("__", "h_")) or n >= MAX_FIELDS:
                continue
            part[k] = str(v if v is not None else "")[:MAX_VALUE]
            n += 1
        out[str(frame)[:200]] = part
    return out


def find_job_no(given: str | None, fields: dict, job_no_ids: list[str]) -> str:
    for cand in [given or ""] + [vals.get(i, "") for vals in fields.values() for i in job_no_ids]:
        m = JOB_NO.search(str(cand).upper())
        if m:
            return m.group(0)
    return ""


def map_fields(fields: dict, ids: dict) -> tuple[dict, dict]:
    """(job: {Cargora label: value}, header: {"quotation_name", "quotation_branch"})."""
    job: dict[str, str] = {}
    header: dict[str, str] = {}
    for vals in fields.values():
        for eid, v in vals.items():
            v = (v or "").strip()
            if not v or v.lower() in NO_VALUE:
                continue                     # "0 (0)" = Live IMPEX's "no branch"
            for label in ids.get(eid, []):
                job.setdefault(label, v)
            if eid in HEADER_IDS:
                header.setdefault(HEADER_IDS[eid], v)
    if not header.get("quotation_no"):
        header = {}
    return job, header


def cargora_job_for(db: Session, tenant_id: str, erp_job_no: str):
    """The Cargora job that went into the ERP as this job number (reference, or the number read back)."""
    from app.models.job import Job

    if not erp_job_no:
        return None
    j = db.query(Job).filter(Job.tenant_id == tenant_id, Job.reference == erp_job_no).first()
    if j is not None:
        return j
    # The database picks the job: its number is inside erp_captured, a large column that must never be
    # read for every job (that is what used up production's bandwidth on 20 Dec 2026).
    no = Job.erp_captured["ERP_Job_No"]
    return (db.query(Job).filter(Job.tenant_id == tenant_id, Job.created_at >= now() - timedelta(days=365),
                                 or_(func.upper(func.trim(no["value"].as_string())) == erp_job_no,
                                     func.upper(func.trim(no.as_string())) == erp_job_no))
            .order_by(Job.created_at.desc()).first())


def observe(db: Session, device: ExtDevice, *, event: str, erp_job_no: str | None, page: str, fields: dict) -> dict:
    from app.models.erp_learning import ErpJobSnapshot

    m = field_map(db, device.tenant_id)
    clean = _clean(fields)
    no = find_job_no(erp_job_no, clean, m["job_no_ids"])
    job_vals, header = map_fields(clean, m["ids"])
    job = cargora_job_for(db, device.tenant_id, no)
    obs = ErpObservation(tenant_id=device.tenant_id, device_id=device.id, user_id=device.user_id, event=event[:20],
                         erp_job_no=no, job_id=job.id if job else None, page=(page or "")[:300], fields=clean,
                         mapped={"job": job_vals, "header": header})
    db.add(obs)
    device.last_seen_at = now()
    snapshot = None
    if event == "save" and job is not None and (job_vals or header):
        snapshot = (db.query(ErpJobSnapshot).filter(ErpJobSnapshot.job_id == job.id, ErpJobSnapshot.kind == "seen",
                                                    ErpJobSnapshot.source == "extension").first())
        if snapshot is None:
            snapshot = ErpJobSnapshot(tenant_id=device.tenant_id, job_id=job.id, kind="seen", source="extension",
                                      erp_name="Live IMPEX Pro", erp_job_ref=no, fields={})
            db.add(snapshot)
        snapshot.fields = {"job": job_vals, "header": header}
        snapshot.note = f"Seen on Save by {device.user_name} ({now():%d %b %Y %H:%M} UTC)"
    db.commit()
    if event == "save" and no:
        try:                                    # Container Tracking: values it filled are now saved
            from app.integrations.tracking_host import confirm_saved

            confirm_saved(db, device.tenant_id, no, clean)
        except Exception:  # noqa: BLE001 - tracking must never break the capture
            logging.getLogger(__name__).exception("tracking write-back confirm failed")
    return {"erp_job_no": no, "cargora_job": bool(job), "mapped": len(job_vals) + len(header),
            "snapshot": snapshot.id if snapshot is not None else None}


def overview(db: Session, tenant_id: str) -> dict:
    devices = db.query(ExtDevice).filter(ExtDevice.tenant_id == tenant_id).order_by(ExtDevice.created_at.desc()).all()
    start = now().replace(hour=0, minute=0, second=0, microsecond=0)
    q = db.query(ErpObservation).filter(ErpObservation.tenant_id == tenant_id)
    return {"enabled": enabled(db, tenant_id),
            "devices": [{"id": d.id, "user": d.user_name, "label": d.label, "version": d.version,
                         "last_seen_at": d.last_seen_at, "revoked": d.revoked} for d in devices],
            "saves_today": q.filter(ErpObservation.created_at >= start).count(),
            "saves_total": q.count(),
            "cargora_jobs_today": q.filter(ErpObservation.created_at >= start, ErpObservation.job_id.isnot(None)).count()}
