"""Product Master - Super Admin endpoints (phase 1: foundation). See app/models/product_master.py.

Cargora (Super Admin) keeps the global lists here: Duty Types and Notifications (phase 2), and sets
each company's Shipment Type switch (Off or Shadow - On is not allowed until the switch phase).
No job reads anything from here yet.
"""
from __future__ import annotations

import re
from datetime import date

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core import product_import as pi
from app.core import product_lookup as pl
from app.core import product_master as pm
from app.core import product_output as po
from app.core import product_shadow as ps
from app.core.deps import get_db, require_role
from app.models.product_master import (
    DutyNotification, DutyType, Product, ProductImport, ProductLookupCheck, ProductMasterChange, ProductMasterSwitch,
    ProductShadowLine)
from app.models.template_group import TemplateGroup
from app.models.user import SUPER_ADMIN, User

router = APIRouter(prefix="/product-master", tags=["product-master"])


_SA = Depends(require_role(SUPER_ADMIN))


def _who(user: User) -> dict:
    return {"by_name": user.full_name or user.email, "by_role": user.role}


def _duty_out(d: DutyType, used: int = 0) -> dict:
    return {"code": d.code, "name": d.name, "description": d.description, "parts": d.parts,
            "sort_order": d.sort_order, "is_active": d.is_active, "notifications": used}


def _duty_dict(d: DutyType) -> dict:
    return {"name": d.name, "description": d.description, "parts": d.parts, "sort_order": d.sort_order,
            "is_active": d.is_active}


@router.get("/duty-types")
def duty_types(db: Session = Depends(get_db), user: User = _SA):
    """The global duty type list (the first six are added on first read), with how many
    notifications each is used by."""
    rows = pm.ensure_duty_types(db)
    db.commit()
    used: dict[str, int] = {}
    for n in db.query(DutyNotification.duty_types).all():
        for c in n.duty_types or []:
            used[c] = used.get(c, 0) + 1
    return [_duty_out(d, used.get(d.code, 0)) for d in rows]


class DutyTypeIn(BaseModel):
    code: str | None = None
    name: str
    description: str = ""
    parts: list[str]
    sort_order: int = 0
    is_active: bool = True


def _check_duty(body: DutyTypeIn) -> list[str]:
    if not body.name.strip():
        raise HTTPException(status_code=400, detail="Give the duty type a name.")
    parts = pm.valid_parts(body.parts)
    if "notification" not in parts:
        raise HTTPException(status_code=400, detail="A duty type always has a notification.")
    return parts


@router.post("/duty-types")
def add_duty_type(body: DutyTypeIn, db: Session = Depends(get_db), user: User = _SA):
    code = re.sub(r"[^A-Z0-9]+", "_", (body.code or "").strip().upper()).strip("_")
    if not code:
        raise HTTPException(status_code=400, detail="Give the duty type a code, e.g. ADD or SAFEGUARD.")
    parts = _check_duty(body)
    pm.ensure_duty_types(db)
    if db.query(DutyType).filter(DutyType.code == code).first():
        raise HTTPException(status_code=409, detail=f"Duty type {code} already exists.")
    d = DutyType(code=code, name=body.name.strip(), description=body.description.strip(), parts=parts,
                 sort_order=body.sort_order, is_active=body.is_active)
    db.add(d)
    db.flush()
    pm.record_change(db, None, "duty_type", d.id, "created", None, {"code": code, **_duty_dict(d)}, **_who(user))
    db.commit()
    return _duty_out(d)


@router.put("/duty-types/{code}")
def edit_duty_type(code: str, body: DutyTypeIn, db: Session = Depends(get_db), user: User = _SA):
    """Name, description, parts, order, on/off. The code never changes (product values point to it)."""
    d = db.query(DutyType).filter(DutyType.code == code).first()
    if d is None:
        raise HTTPException(status_code=404, detail="Duty type not found.")
    parts = _check_duty(body)
    before = _duty_dict(d)
    d.name, d.description, d.parts = body.name.strip(), body.description.strip(), parts
    d.sort_order, d.is_active = body.sort_order, body.is_active
    if before != _duty_dict(d):
        pm.record_change(db, None, "duty_type", d.id, "edited", before, _duty_dict(d), **_who(user))
    db.commit()
    return _duty_out(d)


# ---------------------------------------------------------------- Notifications

def _json(v):
    return v.isoformat() if isinstance(v, date) else v


def _jsonable(d: dict) -> dict:
    return {k: _json(v) for k, v in d.items()}


def _notn_out(n: DutyNotification, names: dict[str, str]) -> dict:
    return {"id": n.id, "number": n.number, "issued_by": n.issued_by, "title": n.title,
            "duty_types": n.duty_types or [], "valid_from": n.valid_from, "valid_until": n.valid_until,
            "replaced_by_id": n.replaced_by_id, "replaced_by": names.get(n.replaced_by_id or "", ""),
            "is_active": n.is_active, "note": n.note, "status": pm.notification_status(n),
            "updated_at": n.updated_at}


def _label(n: DutyNotification) -> str:
    return f"{n.number}{' - ' + n.issued_by if n.issued_by else ''}"


@router.get("/notifications")
def notifications(db: Session = Depends(get_db), user: User = _SA):
    """The whole list (a few hundred at most) - the page filters it."""
    rows = db.query(DutyNotification).all()
    names = {n.id: _label(n) for n in rows}
    rows.sort(key=lambda n: (n.number_key.split("/")[-1], n.number_key), reverse=True)
    return [_notn_out(n, names) for n in rows]


class NotificationIn(BaseModel):
    number: str
    issued_by: str = ""
    title: str = ""
    duty_types: list[str]
    valid_from: str | None = None
    valid_until: str | None = None
    note: str = ""
    is_active: bool = True


def _clean(db: Session, body: NotificationIn, exclude_id: str | None = None) -> dict:
    try:
        clean = pm.clean_notification(db, body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if pm.find_notification(db, clean["number"], clean["issued_by"], exclude_id=exclude_id):
        raise HTTPException(status_code=409, detail=f"{clean['number']} from this issuer is already in the list.")
    return clean


@router.post("/notifications")
def add_notification(body: NotificationIn, db: Session = Depends(get_db), user: User = _SA):
    clean = _clean(db, body)
    n = DutyNotification(**clean, number_key=pm.notification_key(clean["number"]), is_active=body.is_active)
    db.add(n)
    db.flush()
    pm.record_change(db, None, "notification", n.id, "created", None, _jsonable(clean), **_who(user))
    db.commit()
    return _notn_out(n, {})


def _notification(db: Session, nid: str) -> DutyNotification:
    n = db.get(DutyNotification, nid)
    if n is None:
        raise HTTPException(status_code=404, detail="Notification not found.")
    return n


@router.put("/notifications/{nid}")
def edit_notification(nid: str, body: NotificationIn, db: Session = Depends(get_db), user: User = _SA):
    n = _notification(db, nid)
    clean = _clean(db, body, exclude_id=n.id)
    before = {**pm.notification_dict(n), "is_active": n.is_active}
    for k, v in clean.items():
        setattr(n, k, v)
    n.number_key, n.is_active = pm.notification_key(clean["number"]), body.is_active
    after = {**pm.notification_dict(n), "is_active": n.is_active}
    if before != after:
        pm.record_change(db, None, "notification", n.id, "edited", _jsonable(before), _jsonable(after), **_who(user))
    db.commit()
    names = {r.id: _label(r) for r in db.query(DutyNotification).all()}
    return _notn_out(n, names)


class EndIn(BaseModel):
    valid_until: str
    replaced_by_id: str | None = None
    note: str = ""


@router.post("/notifications/{nid}/end")
def end_notification(nid: str, body: EndIn, db: Session = Depends(get_db), user: User = _SA):
    """End a notification on a date, optionally naming the one that replaced it. It stays in the
    list (a job that carries it still shows what it was)."""
    n = _notification(db, nid)
    try:
        until = pm.parse_date(body.valid_until)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if until is None:
        raise HTTPException(status_code=400, detail="Give the last day it applies.")
    if n.valid_from and until < n.valid_from:
        raise HTTPException(status_code=400, detail="The end date is before it started.")
    if body.replaced_by_id:
        if body.replaced_by_id == n.id:
            raise HTTPException(status_code=400, detail="A notification cannot replace itself.")
        _notification(db, body.replaced_by_id)
    before = _jsonable({"valid_until": n.valid_until, "replaced_by_id": n.replaced_by_id})
    n.valid_until, n.replaced_by_id = until, body.replaced_by_id or None
    if body.note.strip():
        n.note = (n.note + "\n" if n.note else "") + body.note.strip()
    pm.record_change(db, None, "notification", n.id, "edited", before,
                     _jsonable({"valid_until": until, "replaced_by_id": n.replaced_by_id}),
                     note=body.note.strip(), **_who(user))
    db.commit()
    names = {r.id: _label(r) for r in db.query(DutyNotification).all()}
    return _notn_out(n, names)


@router.get("/notifications/{nid}/history")
def notification_history(nid: str, db: Session = Depends(get_db), user: User = _SA):
    rows = (db.query(ProductMasterChange)
            .filter(ProductMasterChange.entity == "notification", ProductMasterChange.entity_id == nid)
            .order_by(ProductMasterChange.created_at.desc()).all())
    return [{"action": c.action, "before": c.before, "after": c.after, "by_name": c.by_name,
             "note": c.note, "at": c.created_at} for c in rows]


@router.get("/notifications/in-use")
def notifications_in_use(db: Session = Depends(get_db), user: User = _SA):
    """Notification numbers live Fixed value skills set on jobs today - to fill the list from."""
    return pm.in_use_numbers(db)


MAX_UPLOAD_BYTES = 5 * 1024 * 1024


@router.post("/notifications/upload")
def upload_notifications(file: UploadFile = File(...), apply: bool = Query(False),
                         db: Session = Depends(get_db), user: User = _SA):
    """Excel / CSV with Notification, Duty type (+ Issued by, Title, Valid from, Valid until, Note).
    apply=false: what it would do. apply=true: do it. Adds new ones and changes the columns that
    differ; never removes one."""
    content = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=422, detail="That file is too big for a notifications list (5 MB at most).")
    try:
        parsed = pm.read_notifications_file(db, content, file.filename or "")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    plan = pm.upload_plan(db, parsed["rows"])
    summary = {"add": len(plan["add"]), "change": len(plan["change"]), "same": plan["same"],
               "skipped": parsed["skipped"][:50], "skipped_count": len(parsed["skipped"]),
               "examples_add": [r["number"] for r in plan["add"][:10]],
               "examples_change": [n.number for n, _ in plan["change"][:10]], "applied": False}
    if not apply:
        return summary
    who = _who(user)
    for r in plan["add"]:
        n = DutyNotification(**r, number_key=pm.notification_key(r["number"]), is_active=True)
        db.add(n)
        db.flush()
        pm.record_change(db, None, "notification", n.id, "created", None, _jsonable(r), note="upload", **who)
    for n, diffs in plan["change"]:
        before = {k: getattr(n, k) for k in diffs}
        for k, v in diffs.items():
            setattr(n, k, v)
        pm.record_change(db, None, "notification", n.id, "edited", _jsonable(before), _jsonable(diffs),
                         note="upload", **who)
    db.commit()
    return {**summary, "applied": True}


@router.get("/switches")
def switches(tenant_id: str, db: Session = Depends(get_db), user: User = Depends(require_role(SUPER_ADMIN))):
    """Every Shipment Type of a company with its switch (no row = off)."""
    groups = db.query(TemplateGroup).filter(TemplateGroup.tenant_id == tenant_id).all()
    modes = {s.group_id: s for s in db.query(ProductMasterSwitch)
             .filter(ProductMasterSwitch.tenant_id == tenant_id).all()}
    out = []
    for g in sorted(groups, key=lambda g: (g.name or "").lower()):
        s = modes.get(g.id)
        out.append({"group_id": g.id, "name": g.name, "mode": s.mode if s else pm.MODE_OFF,
                    "changed_by_name": s.changed_by_name if s else "",
                    "changed_at": s.updated_at if s else None})
    return {"switches": out, "settable_modes": list(pm.SETTABLE_MODES)}


class SwitchIn(BaseModel):
    tenant_id: str
    group_id: str
    mode: str


@router.put("/switches")
def set_switch(body: SwitchIn, db: Session = Depends(get_db), user: User = Depends(require_role(SUPER_ADMIN))):
    g = db.get(TemplateGroup, body.group_id)
    if g is None or g.tenant_id != body.tenant_id:
        raise HTTPException(status_code=404, detail="Shipment Type not found for this company.")
    try:
        row = pm.set_mode(db, body.tenant_id, body.group_id, body.mode,
                          by_name=user.full_name or user.email, by_role=user.role)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    db.commit()
    return {"group_id": row.group_id, "mode": row.mode}


@router.get("/shadow")
def shadow_results(tenant_id: str, days: int = Query(7, ge=1, le=90), group_id: str | None = None,
                   db: Session = Depends(get_db), user: User = Depends(require_role(SUPER_ADMIN))):
    """Live Shadow / On evidence (product_shadow_lines) of the last `days` days: per Shipment Type the jobs,
    lines and outcomes; with group_id also the newest lines where the two lists disagree (up to 50)."""
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import func

    since = datetime.now(timezone.utc) - timedelta(days=days)
    q = (db.query(ProductShadowLine.group_id, ProductShadowLine.outcome, func.count(ProductShadowLine.id),
                  func.count(func.distinct(ProductShadowLine.job_id)), func.max(ProductShadowLine.updated_at))
         .filter(ProductShadowLine.tenant_id == tenant_id, ProductShadowLine.updated_at >= since))
    if group_id:
        q = q.filter(ProductShadowLine.group_id == group_id)
    groups: dict[str, dict] = {}
    for gid, outcome, cnt, _jobs, last in q.group_by(ProductShadowLine.group_id, ProductShadowLine.outcome).all():
        g = groups.setdefault(gid, {"group_id": gid, "jobs": 0, "lines": 0, "outcomes": {}, "last_at": None})
        g["lines"] += cnt
        g["outcomes"][outcome] = cnt
        if last and (g["last_at"] is None or str(last) > g["last_at"]):
            g["last_at"] = last.isoformat() if hasattr(last, "isoformat") else str(last)
    jobs = (db.query(ProductShadowLine.group_id, func.count(func.distinct(ProductShadowLine.job_id)))
            .filter(ProductShadowLine.tenant_id == tenant_id, ProductShadowLine.updated_at >= since)
            .group_by(ProductShadowLine.group_id).all())
    for gid, cnt in jobs:
        if gid in groups:
            groups[gid]["jobs"] = cnt
    out: dict = {"days": days, "groups": list(groups.values())}
    if group_id:
        rows = (db.query(ProductShadowLine)
                .filter(ProductShadowLine.tenant_id == tenant_id, ProductShadowLine.group_id == group_id,
                        ProductShadowLine.updated_at >= since,
                        ProductShadowLine.outcome.notin_(("same", "neither")))
                .order_by(ProductShadowLine.updated_at.desc()).limit(50).all())
        out["lines"] = [{"job_id": r.job_id, "job": r.job_reference, "field": r.field_label, "line": r.line_key,
                         "part": r.part, "description": r.description, "dump_cth": r.dump_cth,
                         "master_cth": r.master_cth, "outcome": r.outcome,
                         "at": r.updated_at.isoformat() if r.updated_at else None} for r in rows]
    return out


# ---------------------------------------------------------------- phase 3: loading products in

def _import_out(i: ProductImport, full: bool = False, db: Session | None = None) -> dict:
    out = {"id": i.id, "kind": i.kind, "group_id": i.group_id, "file_name": i.file_name, "status": i.status,
           "counts": i.counts or {}, "error": i.error, "by_name": i.by_name, "applied_by_name": i.applied_by_name,
           "created_at": i.created_at, "updated_at": i.updated_at, "options": i.options or {}}
    if full:
        out.update({"headers": i.headers or [], "mapping": i.mapping or {}, "samples": i.samples or {},
                    "fields": pi.fields(db) if db is not None else [{"key": k, "label": label, "group": "product"}
                                                                     for k, label in pi.FIELDS]})
    return out


def _tenant_groups(db: Session, tenant_id: str) -> list[TemplateGroup]:
    return sorted(db.query(TemplateGroup).filter(TemplateGroup.tenant_id == tenant_id).all(),
                  key=lambda g: (g.name or "").lower())


@router.get("/imports/overview")
def imports_overview(tenant_id: str, db: Session = Depends(get_db), user: User = _SA):
    """A company's Product Master in numbers, its Shipment Types' dumps (with whether each changed
    since it was last copied) and its recent imports."""
    from sqlalchemy import func

    by = dict(db.query(Product.status, func.count()).filter(Product.tenant_id == tenant_id)
              .group_by(Product.status).all())
    importer_specific = (db.query(func.count()).filter(Product.tenant_id == tenant_id, Product.importer_key != "",
                                                        Product.status == "active").scalar() or 0)
    imports = (db.query(ProductImport).filter(ProductImport.tenant_id == tenant_id)
               .order_by(ProductImport.created_at.desc()).limit(30).all())
    last_done = {}
    for i in imports:
        if i.kind == "dump" and i.status == "done" and i.group_id not in last_done:
            last_done[i.group_id] = i
    dumps = []
    for g in _tenant_groups(db, tenant_id):
        stamp = pi.dump_stamp(g.id)
        if not stamp:
            continue
        last = last_done.get(g.id)
        dumps.append({"group_id": g.id, "name": g.name, "mode": g.mode, "file_name": pi.dump_name(g.id),
                      "copied_at": last.updated_at if last else None,
                      "changed_since_copy": bool(last and last.dump_stamp != stamp),
                      "last_counts": last.counts if last else None})
    return {"counts": {"active": by.get("active", 0), "inactive": by.get("inactive", 0),
                       "importer_specific": importer_specific},
            "groups": [{"id": g.id, "name": g.name, "mode": g.mode or ""} for g in _tenant_groups(db, tenant_id)],
            "dumps": dumps, "imports": [_import_out(i) for i in imports]}


class DumpCopyIn(BaseModel):
    tenant_id: str
    group_id: str


@router.post("/imports/dump")
def copy_dump(body: DumpCopyIn, db: Session = Depends(get_db), user: User = _SA):
    """Copy / re-sync a Shipment Type's CTH dump: counts first (preview); the dump is only read."""
    g = db.get(TemplateGroup, body.group_id)
    if g is None or g.tenant_id != body.tenant_id:
        raise HTTPException(status_code=404, detail="Shipment Type not found for this company.")
    if not pi.dump_stamp(g.id):
        raise HTTPException(status_code=404, detail="This Shipment Type has no CTH dump.")
    imp = ProductImport(tenant_id=body.tenant_id, kind="dump", group_id=g.id, file_name=pi.dump_name(g.id),
                        dump_stamp=pi.dump_stamp(g.id), status="reading", by_name=_who(user)["by_name"])
    db.add(imp)
    db.commit()
    pi.start(db, imp.id, apply=False)
    db.refresh(imp)
    return _import_out(imp, full=True, db=db)


@router.post("/imports/upload")
def upload_products(tenant_id: str = Form(...), file: UploadFile = File(...), db: Session = Depends(get_db),
                    user: User = _SA):
    """Step 1 of an upload: keep the file, read its headings and first rows, suggest the mapping
    (the saved one when this layout was mapped before)."""
    from app.models.tenant import Tenant

    if db.get(Tenant, tenant_id) is None:
        raise HTTPException(status_code=404, detail="Company not found.")
    return _import_out(new_upload(db, tenant_id, file, _who(user)["by_name"]), full=True, db=db)


def new_upload(db: Session, tenant_id: str, file: UploadFile, by_name: str) -> ProductImport:
    """Keep an uploaded product file, read its headings and first rows, suggest the mapping (the saved
    one when this layout was mapped before). Shared by the Super Admin and the Tenant Admin."""
    name = (file.filename or "").strip() or "products.xlsx"
    ext = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in (".xlsx", ".xlsm", ".csv"):
        raise HTTPException(status_code=422, detail="Upload an Excel (.xlsx) or CSV file.")
    content = file.file.read(pi.MAX_UPLOAD_BYTES + 1)
    if len(content) > pi.MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=422, detail="That file is too big (50 MB at most).")
    imp = ProductImport(tenant_id=tenant_id, kind="upload", file_name=name[:255], status="mapping",
                        by_name=by_name)
    db.add(imp)
    db.flush()
    path = pi.imports_dir() / f"{imp.id}{ext}"
    path.write_bytes(content)
    try:
        headers, head = pi.read_head(path)
    except pi.ImportError_ as exc:
        path.unlink(missing_ok=True)
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))
    saved = pi.saved_mapping(db, tenant_id, headers)
    imp.stored_path, imp.headers = str(path), headers
    if saved:
        imp.mapping = saved
    else:
        base = pi.suggest_mapping(headers)
        imp.mapping = {**base, **pi.suggest_duty_mapping(headers, db, set(base.values()))}
    imp.samples = {"head": head}
    imp.options = {"mapping_saved": bool(saved), "on_conflict": "keep", "importer": "", "duty_verified": False}
    db.commit()
    return imp


def _import(db: Session, iid: str) -> ProductImport:
    imp = db.get(ProductImport, iid)
    if imp is None:
        raise HTTPException(status_code=404, detail="Import not found.")
    return imp


@router.get("/imports/{iid}")
def get_import(iid: str, db: Session = Depends(get_db), user: User = _SA):
    return _import_out(_import(db, iid), full=True, db=db)


class PreviewIn(BaseModel):
    mapping: dict[str, str]
    importer: str = ""
    on_conflict: str = "keep"
    duty_verified: bool = False


@router.post("/imports/{iid}/preview")
def preview_import(iid: str, body: PreviewIn, db: Session = Depends(get_db), user: User = _SA):
    """Step 2 of an upload: count what loading it with this mapping would do."""
    imp = _import(db, iid)
    run_preview(db, imp, body)
    return _import_out(imp, full=True, db=db)


def run_preview(db: Session, imp: ProductImport, body: PreviewIn) -> None:
    if imp.kind != "upload" or imp.status not in ("mapping", "ready", "failed"):
        raise HTTPException(status_code=409, detail="This import cannot be changed any more.")
    try:
        imp.mapping = pi.check_mapping(imp.headers or [], body.mapping,
                                       pi.FIELD_KEYS + tuple(k for k, *_ in pi.duty_fields(db)))
    except pi.ImportError_ as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if body.on_conflict not in ("keep", "replace"):
        raise HTTPException(status_code=400, detail="on_conflict is keep or replace.")
    imp.options = {**(imp.options or {}), "importer": body.importer.strip(), "on_conflict": body.on_conflict,
                   "duty_verified": body.duty_verified}
    imp.status = "reading"
    db.commit()
    pi.start(db, imp.id, apply=False)
    db.refresh(imp)


@router.post("/imports/{iid}/apply")
def apply_import(iid: str, db: Session = Depends(get_db), user: User = _SA):
    """Load the previewed import into the Product Master (counted again at load time)."""
    imp = _import(db, iid)
    run_apply(db, imp, _who(user)["by_name"])
    return _import_out(imp, full=True, db=db)


def run_apply(db: Session, imp: ProductImport, by_name: str) -> None:
    if imp.status != "ready":
        raise HTTPException(status_code=409, detail="Preview the import first.")
    from datetime import datetime, timedelta, timezone

    # An "applying" import older than 30 minutes was cut off by a restart - it does not block.
    recent = datetime.now(timezone.utc) - timedelta(minutes=30)
    busy = (db.query(ProductImport).filter(ProductImport.tenant_id == imp.tenant_id, ProductImport.id != imp.id,
                                            ProductImport.status == "applying", ProductImport.updated_at > recent).first())
    if busy:
        raise HTTPException(status_code=409, detail="Another import of this company is loading. Try again when it is done.")
    imp.status, imp.applied_by_name = "applying", by_name
    if imp.kind == "upload":
        pi.remember_mapping(db, imp.tenant_id, imp.headers or [], imp.mapping or {}, imp.applied_by_name)
    db.commit()
    pi.start(db, imp.id, apply=True)
    db.refresh(imp)


# ---------------------------------------------------------------- phase 5: the lookup engine

class TryIn(BaseModel):
    tenant_id: str
    part_code: str = ""
    description: str = ""
    importer: str = ""
    origin: str = ""
    group_id: str | None = None
    on: str | None = None


@router.post("/lookup/try")
def try_line(body: TryIn, db: Session = Depends(get_db), user: User = _SA):
    """One line through the Product Master engine - and, when a Shipment Type with a dump is given,
    through today's dump lookup too (only if that dump is already read into memory; otherwise its
    background read is started, exactly as the CTH Master page does)."""
    from app.core import material_master as mm

    if not body.part_code.strip() and not body.description.strip():
        raise HTTPException(status_code=400, detail="Give a part code or a description.")
    try:
        on = pm.parse_date(body.on) if body.on else None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if body.group_id:
        g = db.get(TemplateGroup, body.group_id)
        if g is None or g.tenant_id != body.tenant_id:
            raise HTTPException(status_code=404, detail="Shipment Type not found for this company.")
    new = pl.lookup_line(db, body.tenant_id, body.part_code, body.description, body.importer, body.origin,
                         body.group_id, on)
    old = None
    if body.group_id and pi.dump_stamp(body.group_id):
        master = mm.cached_mapping(body.group_id)
        if master is None:
            mm.start_background_parse(body.group_id)
            old = {"ready": False}
        else:
            cth, on_ = mm.lookup_cth_with_source(mm.material_from(body.part_code, body.description), master,
                                                 body.description)
            old = {"ready": True, "cth": cth, "matched_on": on_}
    product = db.get(Product, new.product_id) if new.product_id else None
    return {"new": new.as_dict(), "old": old,
            "outputs": po.outputs(db, body.group_id, new) if body.group_id else [],
            "product": {"part_code": product.part_code, "description": product.description,
                        "importer": product.importer, "verified": product.verified} if product else None}


def _check_out(c: ProductLookupCheck, full: bool = False) -> dict:
    out = {"id": c.id, "group_id": c.group_id, "status": c.status, "counts": c.counts or {}, "error": c.error,
           "by_name": c.by_name, "created_at": c.created_at, "updated_at": c.updated_at,
           "kind": c.kind or "dump", "options": c.options or {}}
    if full:
        out["samples"] = c.samples or {}
    return out


class CheckIn(BaseModel):
    tenant_id: str
    group_id: str


@router.post("/lookup/checks")
def start_check(body: CheckIn, db: Session = Depends(get_db), user: User = _SA):
    """Compare today's dump lookup with the Product Master engine on every row of the dump."""
    g = db.get(TemplateGroup, body.group_id)
    if g is None or g.tenant_id != body.tenant_id:
        raise HTTPException(status_code=404, detail="Shipment Type not found for this company.")
    if not pi.dump_stamp(g.id):
        raise HTTPException(status_code=404, detail="This Shipment Type has no CTH dump.")
    c = ProductLookupCheck(tenant_id=body.tenant_id, group_id=g.id, status="running", by_name=_who(user)["by_name"])
    db.add(c)
    db.commit()
    pl.start_check(db, c.id)
    db.refresh(c)
    return _check_out(c, full=True)


@router.get("/lookup/checks")
def list_checks(tenant_id: str, kind: str = "dump", db: Session = Depends(get_db), user: User = _SA):
    rows = (db.query(ProductLookupCheck).filter(ProductLookupCheck.tenant_id == tenant_id,
                                                ProductLookupCheck.kind == kind)
            .order_by(ProductLookupCheck.created_at.desc()).limit(20).all())
    return [_check_out(c) for c in rows]


@router.get("/lookup/checks/{cid}")
def get_check(cid: str, db: Session = Depends(get_db), user: User = _SA):
    c = db.get(ProductLookupCheck, cid)
    if c is None:
        raise HTTPException(status_code=404, detail="Check not found.")
    return _check_out(c, full=True)


# ---------------------------------------------------------------- phase 6: where the answers go

def _group_of(db: Session, tenant_id: str, group_id: str) -> TemplateGroup:
    g = db.get(TemplateGroup, group_id)
    if g is None or g.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Shipment Type not found for this company.")
    return g


@router.get("/outputs")
def get_outputs(tenant_id: str, group_id: str, db: Session = Depends(get_db), user: User = _SA):
    """A Shipment Type's output mapping: the slots (CTH + each duty part), its ERP Excel columns (with
    the live Fixed Value Skills on each), what is mapped, and a guess from the column headings."""
    _group_of(db, tenant_id, group_id)
    cols = po.columns(db, group_id)
    return {"slots": po.slots(db), "columns": cols, "mapping": po.mapping_dict(po.mapping(db, group_id)),
            "suggested": po.suggest(db, cols), "mode": pm.mode_for(db, tenant_id, group_id)}


class OutputsIn(BaseModel):
    tenant_id: str
    group_id: str
    mapping: dict[str, dict]


@router.put("/outputs")
def put_outputs(body: OutputsIn, db: Session = Depends(get_db), user: User = _SA):
    """Save a Shipment Type's output mapping (replaces it). Nothing writes the Excel from it yet."""
    _group_of(db, body.tenant_id, body.group_id)
    try:
        clean = po.save(db, body.tenant_id, body.group_id, body.mapping, by_name=_who(user)["by_name"])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    db.commit()
    return {"mapping": clean}


# ---------------------------------------------------------------- phase 7: against past jobs

class JobCheckIn(BaseModel):
    tenant_id: str
    group_id: str
    limit: int = ps.DEFAULT_LIMIT
    date_from: str | None = None
    date_to: str | None = None


@router.post("/lookup/job-checks")
def start_job_check(body: JobCheckIn, db: Session = Depends(get_db), user: User = _SA):
    """Compare past jobs of a Shipment Type (their sent ERP Excel + the team's later checklist changes) with
    what the Product Master would have put in each mapped column. Read only; runs in the background."""
    _group_of(db, body.tenant_id, body.group_id)
    if not po.mapping(db, body.group_id):
        raise HTTPException(status_code=400, detail='Choose the columns first ("Where the answers go").')
    try:
        opts = {"limit": max(1, min(int(body.limit), ps.MAX_LIMIT)),
                "date_from": pm.parse_date(body.date_from).isoformat() if body.date_from else None,
                "date_to": pm.parse_date(body.date_to).isoformat() if body.date_to else None}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    c = ProductLookupCheck(tenant_id=body.tenant_id, group_id=body.group_id, status="running", kind="jobs",
                           options=opts, by_name=_who(user)["by_name"])
    db.add(c)
    db.commit()
    ps.start(db, c.id)
    db.refresh(c)
    return _check_out(c, full=True)
