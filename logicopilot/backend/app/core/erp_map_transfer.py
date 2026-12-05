"""Copy an ERP Screen Map from one Cargora server to another (2026-12-05) - e.g. the Live IMPEX map
explored on SIT into production, without logging in to the ERP again. Works for any ERP's map.

export_map(): one .zip = map.json (the map, its screens with their fields / buttons, the links
between screens, the work paths) + screens/<n>.png (the explorer's screenshots).
import_map(): reads that .zip. The customer is matched by name (ids differ between servers). If the
target server already has a map for the same ERP + site + customer, its contents are REPLACED
(the map keeps its id); otherwise a new map is made. Screens and fields are matched by their keys,
so links and work paths are re-pointed. Nothing here touches the ERP; it reads and writes the map
tables and the screenshot folder only."""
from __future__ import annotations

import io
import json
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.erp_learning import ErpWorkPath
from app.models.erp_screen_map import ErpMapElement, ErpMapLink, ErpMapRun, ErpMapScreen, ErpScreenMap
from app.models.tenant import Tenant

FORMAT = "cargora-erp-screen-map"
VERSION = 1
MAX_ZIP = 300 * 1024 * 1024
MAX_JSON = 80 * 1024 * 1024
_SHOT = re.compile(r"^screens/\d{1,6}\.png$")

_SCREEN_COLS = ("key", "module", "menu_path", "title", "screen_type", "url_pattern", "streams", "needs_job_data",
                "meaning", "status", "fingerprint", "position", "review_note", "reviewed_by_name")
_ELEMENT_COLS = ("key", "kind", "label", "section", "input_type", "mandatory", "read_only", "options", "locator",
                 "position", "standard_field", "meaning", "action_safety", "status", "review_note", "reviewed_by_name")
_PATH_COLS = ("erp_name", "task_key", "task_title", "steps", "jobs", "status", "note", "set_by_name")


class TransferError(ValueError):
    """A file that is not a map export, or a broken one - the message is shown to the person."""


def _iso(d: datetime | None) -> str | None:
    return d.isoformat() if d else None


def _dt(s: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(s) if s else None
    except ValueError:
        return None


def export_map(db: Session, smap: ErpScreenMap) -> tuple[bytes, dict]:
    """The .zip bytes and the counts in it."""
    tenant = db.get(Tenant, smap.tenant_id) if smap.tenant_id else None
    screens = db.query(ErpMapScreen).filter(ErpMapScreen.map_id == smap.id).order_by(ErpMapScreen.position).all()
    by_id = {s.id: s for s in screens}
    elements = db.query(ErpMapElement).filter(ErpMapElement.screen_id.in_(list(by_id) or [""])).order_by(ErpMapElement.position).all()
    el_by_id = {e.id: e for e in elements}
    per_screen: dict[str, list] = {}
    for e in elements:
        per_screen.setdefault(e.screen_id, []).append(e)

    buf = io.BytesIO()
    shots = 0
    out_screens = []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n, s in enumerate(screens, 1):
            row = {c: getattr(s, c) for c in _SCREEN_COLS}
            row["parent_key"] = by_id[s.parent_id].key if s.parent_id in by_id else None
            row["first_seen_at"], row["last_seen_at"] = _iso(s.first_seen_at), _iso(s.last_seen_at)
            row["screenshot"] = None
            if s.screenshot_path and Path(s.screenshot_path).is_file():
                name = f"screens/{n}.png"
                z.write(s.screenshot_path, name)
                row["screenshot"] = name
                shots += 1
            row["elements"] = [{c: getattr(e, c) for c in _ELEMENT_COLS} for e in per_screen.get(s.id, [])]
            out_screens.append(row)

        def ref(element_id: str | None) -> dict | None:
            e = el_by_id.get(element_id or "")
            return {"screen_key": by_id[e.screen_id].key, "key": e.key} if e else None

        links = []
        for lk in db.query(ErpMapLink).filter(ErpMapLink.map_id == smap.id).all():
            if lk.from_screen_id in by_id and lk.to_screen_id in by_id:
                links.append({"from_key": by_id[lk.from_screen_id].key, "to_key": by_id[lk.to_screen_id].key,
                              "via": ref(lk.via_element_id), "action": lk.action, "label": lk.label})
        paths = []
        for wp in db.query(ErpWorkPath).filter(ErpWorkPath.map_id == smap.id).all():
            row = {c: getattr(wp, c) for c in _PATH_COLS}
            row["screen_key"] = by_id[wp.screen_id].key if wp.screen_id in by_id else ""
            row["fields"] = [{**f, "element": ref(f.get("element_id")), "element_id": None} for f in (wp.fields or [])]
            paths.append(row)

        counts = {"screens": len(out_screens), "elements": len(elements), "links": len(links),
                  "work_paths": len(paths), "screenshots": shots}
        doc = {"format": FORMAT, "version": VERSION, "exported_at": datetime.now(timezone.utc).isoformat(),
               "map": {"erp_name": smap.erp_name, "site_label": smap.site_label, "tenant_name": tenant.name if tenant else "",
                       "streams": smap.streams, "modules": smap.modules, "notes": smap.notes},
               "counts": counts, "screens": out_screens, "links": links, "work_paths": paths}
        z.writestr("map.json", json.dumps(doc, ensure_ascii=False, default=str))
    return buf.getvalue(), counts


def _read(data: bytes) -> tuple[zipfile.ZipFile, dict]:
    if len(data) > MAX_ZIP:
        raise TransferError("The file is too big.")
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        info = z.getinfo("map.json")
    except (zipfile.BadZipFile, KeyError):
        raise TransferError("This is not an ERP map export (.zip with map.json).")
    if info.file_size > MAX_JSON:
        raise TransferError("map.json is too big.")
    try:
        doc = json.loads(z.read(info))
    except ValueError:
        raise TransferError("map.json is broken.")
    if doc.get("format") != FORMAT or not isinstance(doc.get("screens"), list) or not isinstance(doc.get("map"), dict):
        raise TransferError("This is not an ERP map export.")
    if int(doc.get("version") or 0) > VERSION:
        raise TransferError("This export is from a newer Cargora - update this server first.")
    return z, doc


def import_map(db: Session, data: bytes, *, started_by_name: str = "") -> dict:
    """Load an export. Returns what happened (map id, new or replaced, customer found, counts)."""
    z, doc = _read(data)
    meta = doc["map"]
    erp_name = str(meta.get("erp_name") or "").strip()[:100]
    if not erp_name:
        raise TransferError("The export has no ERP name.")
    site_label = str(meta.get("site_label") or "").strip()[:150]
    tenant_name = str(meta.get("tenant_name") or "").strip()
    tenant = db.query(Tenant).filter(Tenant.name == tenant_name).first() if tenant_name else None
    tenant_id = tenant.id if tenant else None

    smap = (db.query(ErpScreenMap).filter(ErpScreenMap.erp_name == erp_name, ErpScreenMap.site_label == site_label,
                                          ErpScreenMap.tenant_id.is_(None) if tenant_id is None else ErpScreenMap.tenant_id == tenant_id)
            .first())
    replaced = smap is not None
    if smap is None:
        smap = ErpScreenMap(erp_name=erp_name, site_label=site_label, tenant_id=tenant_id, created_by_name=started_by_name)
        db.add(smap)
        db.flush()
    else:
        old = [s.id for s in db.query(ErpMapScreen.id).filter(ErpMapScreen.map_id == smap.id)]
        if old:
            db.query(ErpMapElement).filter(ErpMapElement.screen_id.in_(old)).delete(synchronize_session=False)
        db.query(ErpMapScreen).filter(ErpMapScreen.map_id == smap.id).delete(synchronize_session=False)
        db.query(ErpMapLink).filter(ErpMapLink.map_id == smap.id).delete(synchronize_session=False)
        db.query(ErpWorkPath).filter(ErpWorkPath.map_id == smap.id).delete(synchronize_session=False)
    smap.streams = list(meta.get("streams") or [])
    smap.modules = list(meta.get("modules") or [])
    smap.notes = str(meta.get("notes") or "")

    folder = Path(get_settings().uploads_dir or ".") / "erp_screen_map" / smap.id / "imported"
    folder.mkdir(parents=True, exist_ok=True)
    for old_shot in folder.glob("*.png"):
        old_shot.unlink()
    names = set(z.namelist())

    screen_by_key: dict[str, ErpMapScreen] = {}
    el_by_ref: dict[tuple[str, str], ErpMapElement] = {}
    parents: list[tuple[ErpMapScreen, str]] = []
    n_el = shots = 0
    for row in doc["screens"]:
        key = str(row.get("key") or "")[:300]
        if not key or key in screen_by_key:
            continue
        s = ErpMapScreen(map_id=smap.id, **{c: row[c] for c in _SCREEN_COLS if c in row and c != "key"}, key=key,
                         first_seen_at=_dt(row.get("first_seen_at")), last_seen_at=_dt(row.get("last_seen_at")))
        shot = row.get("screenshot")
        if isinstance(shot, str) and _SHOT.match(shot) and shot in names:
            path = folder / shot.split("/", 1)[1]
            path.write_bytes(z.read(shot))
            s.screenshot_path = str(path)
            shots += 1
        db.add(s)
        db.flush()
        screen_by_key[key] = s
        if row.get("parent_key"):
            parents.append((s, row["parent_key"]))
        seen: set[str] = set()
        for e in row.get("elements") or []:
            ek = str(e.get("key") or "")[:300]
            if not ek or ek in seen:
                continue
            seen.add(ek)
            el = ErpMapElement(screen_id=s.id, **{c: e[c] for c in _ELEMENT_COLS if c in e and c != "key"}, key=ek)
            db.add(el)
            el_by_ref[(key, ek)] = el
            n_el += 1
    db.flush()
    for s, pk in parents:
        if pk in screen_by_key:
            s.parent_id = screen_by_key[pk].id

    def el_id(ref: dict | None) -> str | None:
        e = el_by_ref.get((ref.get("screen_key"), ref.get("key"))) if isinstance(ref, dict) else None
        return e.id if e else None

    n_links = 0
    for lk in doc.get("links") or []:
        a, b = screen_by_key.get(lk.get("from_key")), screen_by_key.get(lk.get("to_key"))
        if a and b:
            db.add(ErpMapLink(map_id=smap.id, from_screen_id=a.id, to_screen_id=b.id, via_element_id=el_id(lk.get("via")),
                              action=str(lk.get("action") or "menu")[:20], label=str(lk.get("label") or "")[:255]))
            n_links += 1
    n_paths = 0
    for wp in doc.get("work_paths") or []:
        if not wp.get("task_key"):
            continue
        scr = screen_by_key.get(wp.get("screen_key") or "")
        fields = [{**{k: v for k, v in f.items() if k != "element"}, "element_id": el_id(f.get("element"))} for f in wp.get("fields") or []]
        db.add(ErpWorkPath(map_id=smap.id, screen_id=scr.id if scr else "", fields=fields,
                           **{c: wp[c] for c in _PATH_COLS if c in wp}))
        n_paths += 1

    counts = {"screens": len(screen_by_key), "elements": n_el, "links": n_links, "work_paths": n_paths, "screenshots": shots}
    now = datetime.now(timezone.utc)
    db.add(ErpMapRun(map_id=smap.id, source="import", scope=f"copied from another server ({doc.get('exported_at', '')[:10]})",
                     status="done", started_at=now, finished_at=now, counts=counts, started_by_name=started_by_name))
    db.commit()
    return {"map_id": smap.id, "replaced": replaced, "customer": tenant.name if tenant else "",
            "customer_missing": bool(tenant_name and not tenant), "counts": counts}
