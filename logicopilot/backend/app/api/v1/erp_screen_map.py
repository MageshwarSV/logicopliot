"""ERP Screen Map API (step 1, 2026-12-03) - Super Admin only. The store and viewer for what the
ERP robot learns about WHERE things are in a customer's ERP. See app/core/erp_screen_map.py.
Nothing here connects to any ERP: it reads and writes the map's own tables only.

  GET   /erp-screen-map/meta                   kinds, statuses, standard fields, customers
  GET   /erp-screen-map/maps                   every map with its counts
  POST  /erp-screen-map/maps                   start a map (ERP, site, customer, streams, modules)
  PATCH /erp-screen-map/maps/{id}              site label, streams, modules, notes
  GET   /erp-screen-map/maps/{id}              the map: its screens (with counts) and visits
  POST  /erp-screen-map/maps/{id}/snapshot     add one visit (a snapshot, see the core module)
  GET   /erp-screen-map/screens/{id}           one screen: fields, buttons, where it leads
  PATCH /erp-screen-map/screens/{id}           a person's review: meaning, note, reviewed
  PATCH /erp-screen-map/elements/{id}          a person's review: meaning, standard field, safe / blocked
  GET   /erp-screen-map/screens/{id}/screenshot  the explorer's screenshot of the screen
  GET   /erp-screen-map/maps/{id}/export       the whole map as one .zip (any ERP) - to copy it to another server
  POST  /erp-screen-map/import                 load such a .zip (same ERP + site + customer = replaced)
"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Body, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core import erp_map_transfer
from app.core import erp_screen_map as esm
from app.core.deps import get_db, require_role
from app.core.skill_library import STANDARD_FIELDS
from app.models.erp_screen_map import ErpMapElement, ErpMapLink, ErpMapRun, ErpMapScreen, ErpScreenMap
from app.models.tenant import Tenant
from app.models.user import SUPER_ADMIN, User

router = APIRouter(prefix="/erp-screen-map", tags=["erp screen map"])
_admin = require_role(SUPER_ADMIN)


def _iso(dt) -> str | None:
    return dt.isoformat() if dt else None


def _tenant_names(db: Session) -> dict[str, str]:
    return {t.id: t.name for t in db.query(Tenant.id, Tenant.name)}


def _map_out(m: ErpScreenMap, tenants: dict[str, str], counts: dict | None = None) -> dict:
    return {"id": m.id, "erp_name": m.erp_name, "site_label": m.site_label, "tenant_id": m.tenant_id,
            "tenant_name": tenants.get(m.tenant_id or "", ""), "streams": m.streams or [],
            "modules": m.modules or [], "notes": m.notes, "created_by_name": m.created_by_name,
            "created_at": _iso(m.created_at), **(counts or {})}


def _get_map(db: Session, map_id: str) -> ErpScreenMap:
    m = db.get(ErpScreenMap, map_id)
    if not m:
        raise HTTPException(status_code=404, detail="Map not found")
    return m


def _clean(values: list[str]) -> list[str]:
    out: list[str] = []
    for v in values:
        v = str(v).strip()[:100]
        if v and v not in out:
            out.append(v)
    return out


@router.get("/meta")
def meta(db: Session = Depends(get_db), _u: User = Depends(_admin)) -> dict:
    return {
        "screen_types": list(esm.SCREEN_TYPES), "element_kinds": list(esm.ELEMENT_KINDS),
        "safety": list(esm.SAFETY), "standard_fields": STANDARD_FIELDS,
        "customers": [{"id": t.id, "name": t.name} for t in db.query(Tenant).order_by(Tenant.name)],
    }


@router.get("/maps")
def list_maps(db: Session = Depends(get_db), _u: User = Depends(_admin)) -> dict:
    tenants = _tenant_names(db)
    screens = dict(db.query(ErpMapScreen.map_id, func.count(ErpMapScreen.id)).group_by(ErpMapScreen.map_id))
    runs = dict(db.query(ErpMapRun.map_id, func.max(ErpMapRun.finished_at)).group_by(ErpMapRun.map_id))
    maps = db.query(ErpScreenMap).order_by(ErpScreenMap.created_at.desc()).all()
    return {"maps": [_map_out(m, tenants, {"screens": screens.get(m.id, 0), "last_visit_at": _iso(runs.get(m.id))})
                     for m in maps]}


class MapIn(BaseModel):
    erp_name: str = Field(min_length=1, max_length=100)
    site_label: str = Field(default="", max_length=150)
    tenant_id: str | None = None
    streams: list[str] = Field(default_factory=list)
    modules: list[str] = Field(default_factory=list)
    notes: str = ""


@router.post("/maps")
def create_map(payload: MapIn, db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    if payload.tenant_id and not db.get(Tenant, payload.tenant_id):
        raise HTTPException(status_code=400, detail="Customer not found")
    m = ErpScreenMap(erp_name=payload.erp_name.strip(), site_label=payload.site_label.strip(),
                     tenant_id=payload.tenant_id or None, streams=_clean(payload.streams),
                     modules=_clean(payload.modules), notes=payload.notes.strip(),
                     created_by_name=user.full_name or user.email)
    db.add(m)
    db.commit()
    db.refresh(m)
    return _map_out(m, _tenant_names(db), {"screens": 0, "last_visit_at": None})


class MapPatch(BaseModel):
    site_label: str | None = Field(default=None, max_length=150)
    streams: list[str] | None = None
    modules: list[str] | None = None
    notes: str | None = None


@router.patch("/maps/{map_id}")
def patch_map(map_id: str, payload: MapPatch, db: Session = Depends(get_db), _u: User = Depends(_admin)) -> dict:
    m = _get_map(db, map_id)
    if payload.site_label is not None:
        m.site_label = payload.site_label.strip()
    if payload.streams is not None:
        m.streams = _clean(payload.streams)
    if payload.modules is not None:
        m.modules = _clean(payload.modules)
    if payload.notes is not None:
        m.notes = payload.notes.strip()
    db.commit()
    db.refresh(m)
    return _map_out(m, _tenant_names(db))


@router.get("/maps/{map_id}")
def get_map(map_id: str, db: Session = Depends(get_db), _u: User = Depends(_admin)) -> dict:
    m = _get_map(db, map_id)
    screens = db.query(ErpMapScreen).filter(ErpMapScreen.map_id == m.id).all()
    ids = [s.id for s in screens]
    stats: dict[str, dict] = {i: {"elements": 0, "fields": 0, "mandatory": 0, "actions": 0, "blocked": 0,
                                  "mapped": 0, "reviewed": 0} for i in ids}
    if ids:
        for el in db.query(ErpMapElement).filter(ErpMapElement.screen_id.in_(ids)):
            st = stats[el.screen_id]
            if el.status == "missing":
                continue
            st["elements"] += 1
            if el.kind in esm.ACTION_KINDS:
                st["actions"] += 1
                st["blocked"] += 0 if esm.is_pressable(el) else 1
            else:
                st["fields"] += 1
                st["mandatory"] += 1 if el.mandatory else 0
                st["mapped"] += 1 if el.standard_field else 0
            st["reviewed"] += 1 if el.status == "reviewed" else 0
    runs = (db.query(ErpMapRun).filter(ErpMapRun.map_id == m.id)
            .order_by(ErpMapRun.created_at.desc()).limit(20).all())
    out = _map_out(m, _tenant_names(db), {"screens": len(screens)})
    out["screen_list"] = [{
        "id": s.id, "key": s.key, "module": s.module, "menu_path": s.menu_path or [], "title": s.title,
        "screen_type": s.screen_type, "parent_id": s.parent_id, "streams": s.streams or [],
        "needs_job_data": s.needs_job_data, "meaning": s.meaning, "status": s.status,
        "position": s.position, "last_seen_at": _iso(s.last_seen_at), **stats[s.id],
    } for s in sorted(screens, key=lambda s: (s.module, s.menu_path or [], s.position, s.title))]
    out["runs"] = [{"id": r.id, "source": r.source, "scope": r.scope, "status": r.status,
                    "started_at": _iso(r.started_at), "finished_at": _iso(r.finished_at),
                    "counts": r.counts or {}, "blocked_skipped": r.blocked_skipped, "error": r.error,
                    "started_by_name": r.started_by_name} for r in runs]
    return out


@router.post("/maps/{map_id}/snapshot")
def load_snapshot(map_id: str, snapshot: dict = Body(...), db: Session = Depends(get_db),
                  user: User = Depends(_admin)) -> dict:
    """Add one visit from a snapshot JSON (the format the read-only explorer will send)."""
    m = _get_map(db, map_id)
    if not isinstance(snapshot.get("screens"), list):
        raise HTTPException(status_code=400, detail="The snapshot has no screens list")
    run = esm.save_snapshot(db, m, snapshot, source="snapshot", started_by_name=user.full_name or user.email)
    return {"run_id": run.id, "counts": run.counts}


def _element_out(e: ErpMapElement) -> dict:
    return {"id": e.id, "key": e.key, "kind": e.kind, "label": e.label, "section": e.section,
            "input_type": e.input_type, "mandatory": e.mandatory, "read_only": e.read_only,
            "options": e.options or [], "locator": e.locator or {}, "position": e.position,
            "standard_field": e.standard_field, "meaning": e.meaning, "action_safety": e.action_safety,
            "status": e.status, "review_note": e.review_note, "reviewed_by_name": e.reviewed_by_name}


@router.get("/screens/{screen_id}")
def get_screen(screen_id: str, db: Session = Depends(get_db), _u: User = Depends(_admin)) -> dict:
    s = db.get(ErpMapScreen, screen_id)
    if not s:
        raise HTTPException(status_code=404, detail="Screen not found")
    elements = (db.query(ErpMapElement).filter(ErpMapElement.screen_id == s.id)
                .order_by(ErpMapElement.section, ErpMapElement.position).all())
    links = db.query(ErpMapLink).filter((ErpMapLink.from_screen_id == s.id) | (ErpMapLink.to_screen_id == s.id)).all()
    other_ids = {lk.to_screen_id for lk in links} | {lk.from_screen_id for lk in links} | ({s.parent_id} if s.parent_id else set())
    titles = {o.id: o.title for o in db.query(ErpMapScreen).filter(ErpMapScreen.id.in_(other_ids))} if other_ids else {}
    return {
        "id": s.id, "map_id": s.map_id, "key": s.key, "module": s.module, "menu_path": s.menu_path or [],
        "title": s.title, "screen_type": s.screen_type, "url_pattern": s.url_pattern,
        "parent_id": s.parent_id, "parent_title": titles.get(s.parent_id or "", ""),
        "streams": s.streams or [], "needs_job_data": s.needs_job_data, "meaning": s.meaning,
        "status": s.status, "first_seen_at": _iso(s.first_seen_at), "last_seen_at": _iso(s.last_seen_at),
        "review_note": s.review_note, "reviewed_by_name": s.reviewed_by_name,
        "has_screenshot": bool(s.screenshot_path and Path(s.screenshot_path).is_file()),
        "elements": [_element_out(e) for e in elements],
        "leads_to": [{"screen_id": lk.to_screen_id, "title": titles.get(lk.to_screen_id, ""), "action": lk.action,
                      "label": lk.label} for lk in links if lk.from_screen_id == s.id],
        "comes_from": [{"screen_id": lk.from_screen_id, "title": titles.get(lk.from_screen_id, ""),
                        "action": lk.action, "label": lk.label} for lk in links if lk.to_screen_id == s.id],
    }


@router.get("/screens/{screen_id}/screenshot")
def screen_screenshot(screen_id: str, db: Session = Depends(get_db), _u: User = Depends(_admin)) -> FileResponse:
    s = db.get(ErpMapScreen, screen_id)
    if not s or not s.screenshot_path or not Path(s.screenshot_path).is_file():
        raise HTTPException(status_code=404, detail="No screenshot for this screen")
    return FileResponse(s.screenshot_path, media_type="image/png")


class ScreenPatch(BaseModel):
    meaning: str | None = None
    review_note: str | None = None
    reviewed: bool | None = None
    needs_job_data: bool | None = None


@router.patch("/screens/{screen_id}")
def patch_screen(screen_id: str, payload: ScreenPatch, db: Session = Depends(get_db),
                 user: User = Depends(_admin)) -> dict:
    s = db.get(ErpMapScreen, screen_id)
    if not s:
        raise HTTPException(status_code=404, detail="Screen not found")
    if payload.meaning is not None:
        s.meaning = payload.meaning.strip()
    if payload.review_note is not None:
        s.review_note = payload.review_note.strip()
    if payload.needs_job_data is not None:
        s.needs_job_data = payload.needs_job_data
    if payload.reviewed is not None:
        s.status = "reviewed" if payload.reviewed else "discovered"
        s.reviewed_by_name = (user.full_name or user.email) if payload.reviewed else None
    db.commit()
    return get_screen(screen_id, db, user)


class ElementPatch(BaseModel):
    meaning: str | None = None
    standard_field: str | None = None
    review_note: str | None = None
    reviewed: bool | None = None
    action_safety: str | None = None


@router.patch("/elements/{element_id}")
def patch_element(element_id: str, payload: ElementPatch, db: Session = Depends(get_db),
                  user: User = Depends(_admin)) -> dict:
    e = db.get(ErpMapElement, element_id)
    if not e:
        raise HTTPException(status_code=404, detail="Element not found")
    who = user.full_name or user.email
    if payload.standard_field is not None:
        sf = payload.standard_field.strip()
        if sf and sf not in STANDARD_FIELDS:
            raise HTTPException(status_code=400, detail=f"Unknown standard field: {sf}")
        e.standard_field = sf
    if payload.meaning is not None:
        e.meaning = payload.meaning.strip()
    if payload.review_note is not None:
        e.review_note = payload.review_note.strip()
    elif (payload.meaning is not None or payload.standard_field is not None) and e.review_note.startswith("AI suggestion"):
        # a person changed the AI's suggestion: it is theirs now, and a later AI run leaves it alone
        e.review_note = f"Changed by {who}"
    if payload.action_safety is not None:
        if e.kind not in esm.ACTION_KINDS:
            raise HTTPException(status_code=400, detail="Only a button, tab, link or menu entry has a safety")
        if payload.action_safety not in ("safe", "blocked"):
            raise HTTPException(status_code=400, detail="Safety must be safe or blocked")
        e.action_safety = payload.action_safety
        e.reviewed_by_name = who
    if payload.reviewed is not None:
        e.status = "reviewed" if payload.reviewed else "discovered"
        e.reviewed_by_name = who if payload.reviewed else (e.reviewed_by_name if payload.action_safety else None)
    db.commit()
    db.refresh(e)
    return _element_out(e)


@router.get("/maps/{map_id}/export")
def export_map(map_id: str, db: Session = Depends(get_db), _u: User = Depends(_admin)) -> Response:
    """The whole map (screens, fields, meanings, links, work paths, screenshots) as one .zip."""
    m = _get_map(db, map_id)
    data, _counts = erp_map_transfer.export_map(db, m)
    safe = "".join(ch if ch.isalnum() else "-" for ch in f"{m.erp_name} {m.site_label}").strip("-").lower() or "erp-map"
    return Response(content=data, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="erp-map-{safe}.zip"'})


@router.post("/import")
async def import_map(file: UploadFile = File(...), db: Session = Depends(get_db), user: User = Depends(_admin)) -> dict:
    """Load a map exported from another server. The customer is matched by name; a map for the same
    ERP + site + customer is replaced (keeps its id), otherwise a new map is made."""
    data = await file.read(erp_map_transfer.MAX_ZIP + 1)
    try:
        return erp_map_transfer.import_map(db, data, started_by_name=user.full_name or user.email)
    except erp_map_transfer.TransferError as e:
        raise HTTPException(status_code=400, detail=str(e))
