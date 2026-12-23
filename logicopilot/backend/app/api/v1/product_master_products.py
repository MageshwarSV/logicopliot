"""Product Master - the company's own products and their duty values (phase 4). Tenant Admin only:
Master Data > Product Master. See app/models/product_master.py.

A Tenant Admin's change is applied straight away (they are the company's reviewer) and kept in the
history. A person's edit marks the product "manual" in its sources, so a later dump re-sync never
overwrites it (it shows as a conflict instead). No job reads the Product Master yet.
"""
from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import exists, func, not_, or_
from sqlalchemy.orm import Session

from app.core import product_master as pm
from app.core.deps import get_db, require_role, require_write_access
from app.models.customs_tariff import CustomsTariff
from app.models.product_master import (
    DutyNotification, Product, ProductDutyTreatment, ProductMasterChange,
)
from app.models.template_group import TemplateGroup
from app.models.user import TENANT_ADMIN, User

router = APIRouter(prefix="/product-master/my", tags=["product-master"])
_READ = Depends(require_role(TENANT_ADMIN))
_WRITE = Depends(require_write_access(TENANT_ADMIN))
SHOWS = ("", "company", "importer", "with_duties", "no_duties", "not_in_tariff", "notification_problem", "inactive")


def _who(user: User) -> dict:
    return {"by_name": user.full_name or user.email, "by_role": user.role}


def _tenant(user: User) -> str:
    if not user.tenant_id:
        raise HTTPException(status_code=403, detail="Only a company's Tenant Admin works on its Product Master.")
    return user.tenant_id


def _tariff_codes(db: Session) -> set[str] | None:
    """Active tariff codes, or None when the tariff is not loaded (then nothing is flagged)."""
    codes = {c for (c,) in db.query(CustomsTariff.cth).filter(CustomsTariff.is_active.is_(True)).all()}
    return codes or None


def _active_duty(tenant_id: str):
    return exists().where(ProductDutyTreatment.product_id == Product.id,
                          ProductDutyTreatment.tenant_id == tenant_id,
                          ProductDutyTreatment.status == "active")


def _filtered(db: Session, tenant_id: str, q: str, show: str, duty_type: str):
    query = db.query(Product).filter(Product.tenant_id == tenant_id)
    query = query.filter(Product.status == ("inactive" if show == "inactive" else "active"))
    if show == "company":
        query = query.filter(Product.importer_key == "")
    elif show == "importer":
        query = query.filter(Product.importer_key != "")
    elif show == "with_duties":
        query = query.filter(_active_duty(tenant_id))
    elif show == "no_duties":
        query = query.filter(not_(_active_duty(tenant_id)))
    elif show == "not_in_tariff":
        if _tariff_codes(db) is None:
            return query.filter(False)
        active = db.query(CustomsTariff.cth).filter(CustomsTariff.is_active.is_(True))
        query = query.filter(Product.cth.notin_(active))
    elif show == "notification_problem":
        bad = pm.problem_notification_keys(db)
        if not bad:
            return query.filter(False)
        query = query.filter(exists().where(
            ProductDutyTreatment.product_id == Product.id, ProductDutyTreatment.status == "active",
            ProductDutyTreatment.notification_key.in_(bad)))
    if duty_type:
        query = query.filter(exists().where(
            ProductDutyTreatment.product_id == Product.id, ProductDutyTreatment.status == "active",
            ProductDutyTreatment.duty_type == duty_type))
    term = " ".join(q.split()).upper()
    if term:
        like = f"%{term}%"
        conds = [Product.part_key.like(like), Product.description_key.like(like), Product.importer_key.like(like)]
        digits = "".join(ch for ch in term if ch.isdigit())
        if digits and len(digits) >= 4 and digits == term.replace(" ", ""):
            conds.append(Product.cth.like(f"{digits}%"))
        query = query.filter(or_(*conds))
    return query


def _duty_out(t: ProductDutyTreatment, index: dict, groups: dict, today: date) -> dict:
    ended = bool(t.valid_until and t.valid_until < today)
    return {"id": t.id, **pm.treatment_dict(t), "notification_check": pm.notification_check(index, t.notification, t.duty_type, today),
            "in_force": t.status == "active" and not ended and not (t.valid_from and t.valid_from > today),
            "shipment_type": groups.get(t.group_id or "", ""), "source": t.source,
            "updated_by_name": t.updated_by_name or t.created_by_name, "updated_at": t.updated_at}


def _product_out(p: Product, duties: list, tariff: set | None, tariff_text: dict | None = None) -> dict:
    from app.core import material_master as mm

    return {"id": p.id, "part_code": p.part_code, "description": p.description, "cth": p.cth,
            "cth_in_tariff": None if tariff is None else p.cth in tariff,
            "tariff_description": (tariff_text or {}).get(p.cth, ""),
            # No part code: the part number an invoice line would carry, read off the start of the
            # description the way the job lookup reads a line (material_from). Shown only - the dump
            # lookup itself finds such a product by its description.
            "part_from_description": "" if p.part_code else mm.material_from("", p.description),
            "general_description": p.general_description, "end_use": p.end_use, "importer": p.importer,
            "extra": p.extra or {}, "status": p.status, "verified": p.verified, "source": p.source,
            "source_ref": p.source_ref, "sources": p.sources or [], "duties": duties,
            "updated_by_name": p.updated_by_name or p.created_by_name, "updated_at": p.updated_at}


def _groups(db: Session, tenant_id: str) -> dict[str, str]:
    return {g.id: (g.mode or g.name) for g in db.query(TemplateGroup).filter(TemplateGroup.tenant_id == tenant_id).all()}


def _with_duties(db: Session, tenant_id: str, products: list[Product]) -> list[dict]:
    ids = [p.id for p in products]
    rows = (db.query(ProductDutyTreatment).filter(ProductDutyTreatment.product_id.in_(ids)).all() if ids else [])
    by: dict[str, list] = {}
    index, groups, today, tariff = pm.notification_index(db), _groups(db, tenant_id), date.today(), _tariff_codes(db)
    for t in sorted(rows, key=lambda t: (t.duty_type, t.valid_from or date.min)):
        by.setdefault(t.product_id, []).append(_duty_out(t, index, groups, today))
    cths = {p.cth for p in products if p.cth}
    tariff_text = {c: " ".join((d or "").split())[:200] for c, d in
                   db.query(CustomsTariff.cth, CustomsTariff.description).filter(CustomsTariff.cth.in_(cths)).all()} if cths else {}
    return [_product_out(p, by.get(p.id, []), tariff, tariff_text) for p in products]


def _finding(db: Session, p: Product) -> list[dict]:
    """How a job line finds this product - the dump lookup's own rules (product_lookup builds the same
    index), in words: [{"tone": ok | warn | info, "text"}]."""
    from app.core import material_master as mm

    same_scope = (Product.tenant_id == p.tenant_id, Product.importer_key == p.importer_key,
                  Product.status == "active", Product.id != p.id)
    out = []
    who = f"lines of {p.importer}" if p.importer_key else "every importer's lines"
    out.append({"tone": "info", "text": f"Used for {who}." + (
        " Tried before the company-wide products." if p.importer_key else " An importer's own product is tried first.")})
    if p.part_key:
        others = sorted({c for (c,) in db.query(Product.cth).filter(*same_scope, Product.part_key == p.part_key).all()} - {p.cth})
        if others:
            out.append({"tone": "warn", "text": f"Part code {p.part_code} is also listed under {', '.join(others)}: the line's "
                                                 "description decides; if it matches none of them exactly, the operator is asked."})
        else:
            out.append({"tone": "ok", "text": f"A line with part code {p.part_code} gets {p.cth} (spaces ignored)."})
        stem = mm._stem(p.part_key)
        if stem:
            out.append({"tone": "info", "text": f"A line with just {stem} gets it too, when all of {stem}'s variants have this CTH."})
    else:
        hint = mm.material_from("", p.description)
        out.append({"tone": "info", "text": "No part code: found by its description only"
                    + (f" ({hint} at its start is not used as a part code)." if hint else ".")})
    if p.description_key:
        others = sorted({c for (c,) in db.query(Product.cth).filter(*same_scope, Product.description_key == p.description_key).all()} - {p.cth})
        if others:
            out.append({"tone": "warn", "text": f"The same description is listed under {', '.join(others)} too: a line matched "
                                                 "on this description gets no CTH - the operator is asked."})
        else:
            out.append({"tone": "ok", "text": f"A line with this description gets {p.cth} - or a very similar one, when all the similar ones agree."})
    return out


@router.get("/overview")
def overview(db: Session = Depends(get_db), user: User = _READ):
    """Counts for the number boxes and the lists the page's pickers need."""
    tid = _tenant(user)
    counts = {s or "active": _filtered(db, tid, "", s, "").count() for s in SHOWS if s not in ("company",)}
    duties = [{"code": d.code, "name": d.name, "parts": d.parts} for d in pm.ensure_duty_types(db) if d.is_active]
    db.commit()
    notes = [{"number": n.number, "issued_by": n.issued_by, "duty_types": n.duty_types or [],
              "status": pm.notification_status(n)} for n in db.query(DutyNotification).all()]
    # mode: which list the Shipment Type's jobs take the CTH from (off / shadow = CTH Master, on = this list first)
    groups = [{"id": k, "name": v, "mode": pm.mode_for(db, tid, k)}
              for k, v in sorted(_groups(db, tid).items(), key=lambda x: x[1])]
    return {"counts": counts, "duty_types": duties, "notifications": notes, "shipment_types": groups,
            "tariff_loaded": _tariff_codes(db) is not None}


@router.get("/products")
def products(q: str = Query("", max_length=200), show: str = "", duty_type: str = "", page: int = 1,
             page_size: int = 25, db: Session = Depends(get_db), user: User = _READ):
    tid = _tenant(user)
    if show not in SHOWS:
        raise HTTPException(status_code=400, detail="Unknown filter.")
    page_size = max(1, min(page_size, 100))
    query = _filtered(db, tid, q, show, duty_type.strip().upper())
    total = query.count()
    rows = query.order_by(Product.part_key, Product.description_key).offset((max(page, 1) - 1) * page_size).limit(page_size).all()
    return {"total": total, "rows": _with_duties(db, tid, rows)}


def _product(db: Session, user: User, pid: str) -> Product:
    p = db.get(Product, pid)
    if p is None or p.tenant_id != _tenant(user):
        raise HTTPException(status_code=404, detail="Product not found.")
    return p


@router.get("/products/{pid}")
def product(pid: str, db: Session = Depends(get_db), user: User = _READ):
    p = _product(db, user, pid)
    out = _with_duties(db, p.tenant_id, [p])[0]
    out["finding"] = _finding(db, p)
    hist = (db.query(ProductMasterChange)
            .filter(ProductMasterChange.tenant_id == p.tenant_id, ProductMasterChange.entity_id == p.id)
            .order_by(ProductMasterChange.created_at.desc()).limit(100).all())
    out["history"] = [{"entity": c.entity, "action": c.action, "before": c.before, "after": c.after,
                       "by_name": c.by_name, "note": c.note, "at": c.created_at} for c in hist]
    return out


class ProductIn(BaseModel):
    part_code: str = ""
    description: str = ""
    cth: str
    general_description: str = ""
    end_use: str = ""
    importer: str = ""
    status: str = "active"
    verified: bool = True


_CORE = ("part_code", "description", "cth", "general_description", "end_use", "importer", "status", "verified")


def _core(p: Product) -> dict:
    return {k: getattr(p, k) for k in _CORE}


def _clean_product(db: Session, tid: str, body: ProductIn, exclude_id: str | None = None) -> dict:
    data = {k: " ".join(str(getattr(body, k) or "").split()) if isinstance(getattr(body, k), str) else getattr(body, k)
            for k in _CORE}
    cth = pm.cth_code(data["cth"])
    if len(cth) != 8 or len("".join(ch for ch in data["cth"] if ch.isdigit())) != 8:
        raise HTTPException(status_code=400, detail="CTH must be 8 digits.")
    data["cth"] = cth
    if not data["part_code"] and not data["description"]:
        raise HTTPException(status_code=400, detail="Give the part code, the description, or both.")
    if data["status"] not in ("active", "inactive"):
        raise HTTPException(status_code=400, detail="status is active or inactive.")
    keys = {"tenant_id": tid, "importer_key": pm.importer_key(data["importer"]),
            "part_key": pm.part_key(data["part_code"]), "description_key": pm.description_key(data["description"])}
    clash = db.query(Product).filter_by(**keys, cth=cth).first()
    if clash and clash.id != exclude_id:
        raise HTTPException(status_code=409, detail="This product (same importer, part code, description and CTH) is already in the Product Master.")
    return {**data, **{k: v for k, v in keys.items() if k != "tenant_id"}}


@router.post("/products")
def add_product(body: ProductIn, db: Session = Depends(get_db), user: User = _WRITE):
    tid = _tenant(user)
    data = _clean_product(db, tid, body)
    who = _who(user)
    p = Product(tenant_id=tid, **data, source="manual", sources=["manual"], extra={},
                created_by_name=who["by_name"], updated_by_name=who["by_name"])
    db.add(p)
    db.flush()
    pm.record_change(db, tid, "product", p.id, "created", None, _core(p), **who)
    db.commit()
    return _with_duties(db, tid, [p])[0]


@router.put("/products/{pid}")
def edit_product(pid: str, body: ProductIn, db: Session = Depends(get_db), user: User = _WRITE):
    p = _product(db, user, pid)
    data = _clean_product(db, p.tenant_id, body, exclude_id=p.id)
    before = _core(p)
    for k, v in data.items():
        setattr(p, k, v)
    if before != _core(p):
        if "manual" not in (p.sources or []):
            p.sources = list(p.sources or []) + ["manual"]   # a dump re-sync no longer overwrites it
        p.updated_by_name = _who(user)["by_name"]
        pm.record_change(db, p.tenant_id, "product", p.id, "edited", before, _core(p), **_who(user))
    db.commit()
    return _with_duties(db, p.tenant_id, [p])[0]


class DutyIn(BaseModel):
    duty_type: str
    notification: str
    serial: str = ""
    flag: str = ""
    treatment_type: str = ""
    importer: str = ""
    origin_country: str = ""
    group_id: str | None = None
    valid_from: str | None = None
    valid_until: str | None = None
    status: str = "active"
    verified: bool = True


def _clean_duty(db: Session, p: Product, body: DutyIn, exclude_id: str | None = None) -> dict:
    try:
        data = pm.clean_treatment(db, p.tenant_id, body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if data["status"] == "active":
        others = db.query(ProductDutyTreatment).filter(
            ProductDutyTreatment.product_id == p.id, ProductDutyTreatment.status == "active",
            ProductDutyTreatment.id != (exclude_id or "")).all()
        if any(pm.same_conditions(o, data) for o in others):
            raise HTTPException(status_code=409, detail="This product already has a value for this duty with the same "
                                "conditions and dates. Edit that one, or end it first.")
    return data


@router.post("/products/{pid}/duties")
def add_duty(pid: str, body: DutyIn, db: Session = Depends(get_db), user: User = _WRITE):
    p = _product(db, user, pid)
    data = _clean_duty(db, p, body)
    who = _who(user)
    t = ProductDutyTreatment(tenant_id=p.tenant_id, product_id=p.id, **data, source="manual",
                             created_by_name=who["by_name"], updated_by_name=who["by_name"])
    db.add(t)
    db.flush()
    pm.record_change(db, p.tenant_id, "treatment", p.id, "created", None, {"id": t.id, **pm.treatment_dict(t)}, **who)
    db.commit()
    return _with_duties(db, p.tenant_id, [p])[0]


@router.put("/duties/{tid_}")
def edit_duty(tid_: str, body: DutyIn, db: Session = Depends(get_db), user: User = _WRITE):
    t = db.get(ProductDutyTreatment, tid_)
    if t is None or t.tenant_id != _tenant(user):
        raise HTTPException(status_code=404, detail="Duty value not found.")
    p = _product(db, user, t.product_id)
    data = _clean_duty(db, p, body, exclude_id=t.id)
    before = pm.treatment_dict(t)
    for k, v in data.items():
        setattr(t, k, v)
    if before != pm.treatment_dict(t):
        t.updated_by_name = _who(user)["by_name"]
        pm.record_change(db, p.tenant_id, "treatment", p.id, "edited", {"id": t.id, **before},
                         {"id": t.id, **pm.treatment_dict(t)}, **_who(user))
    db.commit()
    return _with_duties(db, p.tenant_id, [p])[0]


# ---------------------------------------------------------------- replace a notification on many products

@router.get("/duties/notifications")
def notifications_in_use(db: Session = Depends(get_db), user: User = _READ):
    """Every notification the company's duty values use: on how many products, for which duties."""
    tid = _tenant(user)
    rows = (db.query(ProductDutyTreatment.notification_key, ProductDutyTreatment.duty_type, func.count())
            .filter(ProductDutyTreatment.tenant_id == tid, ProductDutyTreatment.status == "active")
            .group_by(ProductDutyTreatment.notification_key, ProductDutyTreatment.duty_type).all())
    index, out = pm.notification_index(db), {}
    for key, duty, n in rows:
        item = out.setdefault(key, {"number": key, "duty_types": {}, "total": 0})
        item["duty_types"][duty] = n
        item["total"] += n
        item["check"] = pm.notification_check(index, key, duty)
    return sorted(out.values(), key=lambda x: -x["total"])


class ReplaceIn(BaseModel):
    from_number: str
    to_number: str
    duty_type: str = ""
    new_serial: str = ""
    effective_from: str
    apply: bool = False


@router.post("/duties/replace")
def replace_notification(body: ReplaceIn, db: Session = Depends(get_db), user: User = _WRITE):
    """Notification X is replaced by Y from a date (a Budget / GST change). Each active duty value on X
    is ended the day before, and a new one on Y starts that day - the same conditions, the serial kept
    unless a new one is given. apply=false: how many and which, nothing changed."""
    tid = _tenant(user)
    src, dst = pm.notification_key(body.from_number), pm.notification_key(body.to_number)
    if not pm._NOTN_RE.match(body.to_number or "") or not src:
        raise HTTPException(status_code=400, detail="Give both notification numbers, like 50/2017.")
    if src == dst:
        raise HTTPException(status_code=400, detail="The new notification is the same as the old one.")
    try:
        start = pm.parse_date(body.effective_from)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if start is None:
        raise HTTPException(status_code=400, detail="Give the date the new notification applies from.")
    q = db.query(ProductDutyTreatment).filter(ProductDutyTreatment.tenant_id == tid,
                                              ProductDutyTreatment.status == "active",
                                              ProductDutyTreatment.notification_key == src)
    if body.duty_type:
        q = q.filter(ProductDutyTreatment.duty_type == body.duty_type.strip().upper())
    rows = [t for t in q.all() if not (t.valid_until and t.valid_until < start)]
    skipped = [t for t in rows if t.valid_from and t.valid_from >= start]   # starts on/after the date: edit by hand
    rows = [t for t in rows if t not in skipped]
    products = {p.id: p for p in db.query(Product).filter(Product.id.in_([t.product_id for t in rows] or [""])).all()}
    index = pm.notification_index(db)
    sample = [{"part_code": products[t.product_id].part_code if t.product_id in products else "",
               "description": (products[t.product_id].description[:80] if t.product_id in products else ""),
               "duty_type": t.duty_type, "serial": t.serial} for t in rows[:25]]
    out = {"count": len(rows), "products": len({t.product_id for t in rows}), "skipped": len(skipped),
           "sample": sample, "to_check": pm.notification_check(index, body.to_number, body.duty_type or (rows[0].duty_type if rows else "")),
           "applied": False}
    if not body.apply or not rows:
        return out
    who = _who(user)
    for t in rows:
        before = pm.treatment_dict(t)
        t.valid_until, t.updated_by_name = start - timedelta(days=1), who["by_name"]
        new = ProductDutyTreatment(
            tenant_id=tid, product_id=t.product_id, duty_type=t.duty_type, notification=body.to_number.strip(),
            notification_key=dst, serial=(body.new_serial.strip() or t.serial), flag=t.flag,
            treatment_type=t.treatment_type, importer_key=t.importer_key, origin_country=t.origin_country,
            group_id=t.group_id, valid_from=start, valid_until=None, status="active", verified=True,
            source="manual", source_ref=f"replaced {body.from_number.strip()}",
            created_by_name=who["by_name"], updated_by_name=who["by_name"])
        db.add(new)
        db.flush()
        pm.record_change(db, tid, "treatment", t.product_id, "edited", {"id": t.id, **before},
                         {"id": new.id, **pm.treatment_dict(new)}, note=f"{body.from_number.strip()} replaced by {body.to_number.strip()}", **who)
    db.commit()
    return {**out, "applied": True}


# ---------------------------------------------------------------- the Excel template, download, upload (21 Dec 2026)
# The same upload engine as the Super Admin's (api/v1/product_master.py): keep the file, map its columns
# (the template's map by themselves), count what it would do, load only on "Load". Only this company's.

from app.api.v1.product_master import PreviewIn  # noqa: E402 - the same request as the Super Admin's

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _xlsx(content: bytes, name: str) -> Response:
    return Response(content, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/template")
def download_template(user: User = _READ):
    """The empty Product Master template: every duty notification column, two example rows, how to fill."""
    from app.core.product_template import build_template

    return _xlsx(build_template(), "Cargora_Product_Master_Template.xlsx")


@router.get("/download")
def download_products(db: Session = Depends(get_db), user: User = _READ):
    """This company's active products in the template layout - change and upload again to update."""
    from app.core.product_template import build_products

    return _xlsx(build_products(db, _tenant(user)), f"Product_Master_{date.today():%Y-%m-%d}.xlsx")


def _my_import(db: Session, user: User, iid: str):
    from app.models.product_master import ProductImport

    imp = db.get(ProductImport, iid)
    if imp is None or imp.tenant_id != _tenant(user) or imp.kind != "upload":
        raise HTTPException(status_code=404, detail="Upload not found.")
    return imp


@router.get("/imports")
def my_uploads(db: Session = Depends(get_db), user: User = _READ):
    """This company's latest uploads (newest first)."""
    from app.api.v1.product_master import _import_out
    from app.models.product_master import ProductImport

    rows = (db.query(ProductImport).filter(ProductImport.tenant_id == _tenant(user), ProductImport.kind == "upload")
            .order_by(ProductImport.created_at.desc()).limit(10).all())
    return [_import_out(i) for i in rows]


@router.post("/imports/upload")
def my_upload(file: UploadFile = File(...), db: Session = Depends(get_db), user: User = _WRITE):
    from app.api.v1.product_master import _import_out, new_upload

    return _import_out(new_upload(db, _tenant(user), file, _who(user)["by_name"]), full=True, db=db)


@router.get("/imports/{iid}")
def my_import(iid: str, db: Session = Depends(get_db), user: User = _READ):
    from app.api.v1.product_master import _import_out

    return _import_out(_my_import(db, user, iid), full=True, db=db)


@router.post("/imports/{iid}/preview")
def my_preview(iid: str, body: PreviewIn, db: Session = Depends(get_db), user: User = _WRITE):
    from app.api.v1.product_master import _import_out, run_preview

    imp = _my_import(db, user, iid)
    run_preview(db, imp, body)
    return _import_out(imp, full=True, db=db)


@router.post("/imports/{iid}/apply")
def my_apply(iid: str, db: Session = Depends(get_db), user: User = _WRITE):
    from app.api.v1.product_master import _import_out, run_apply

    imp = _my_import(db, user, iid)
    run_apply(db, imp, _who(user)["by_name"])
    return _import_out(imp, full=True, db=db)
