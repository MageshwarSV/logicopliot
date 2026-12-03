"""Self-learning ERP, phase 8 (2026-12-04): SCREEN-ONLY work - what the team does in the ERP that the
ERP Excel cannot carry.

8.1 screen_tasks: the ERP-only data the FINAL download holds (compare_job stores it as corrections
    with job_field "SHEET|Header"), grouped per template and sheet:
      screen_only - the sheet is not in the template's upload Excel at all (Live IMPEX:
                    BONDS_CERTIFICATES, SUPPORTING_DOCS ...) - only the ERP's screens can do it;
      excel_gap   - the sheet IS in the upload Excel but Cargora leaves that column empty - adding
                    the column to the template fixes it, no screen work needed.
8.2 suggest_work_paths: each screen-only task matched to the screen map (app/models/erp_screen_map.py):
    the job tab where it is done (its title and fields against the sheet name and columns) and each
    column -> the tab's field. Saved as ErpWorkPath "suggested"; a person confirms or rejects.
8.3 show_me_step (used through erp_final_pull.run_final_pull(show_me=...)): opens the job's tabs along
    the work path, outlines each field and labels it with what Cargora would fill, screenshots,
    and closes the job with its own Close. It never types, never saves; only the tab clicks of the
    path are made, through the same request guard as every explorer run.
8.4 (doing the work for real) is NOT built: it needs approval per task."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from pathlib import Path

from sqlalchemy.orm import Session

from app.models.erp_learning import ErpCorrection, ErpWorkPath

FIELD_KINDS = ("field", "dropdown", "date", "checkbox", "grid")
MATCH_AT = 0.5


# ---- 8.1 -------------------------------------------------------------------------------------

def _title(sheet: str) -> str:
    return " ".join(w.capitalize() for w in re.split(r"[_\s]+", sheet) if w)


def _upload_sheets(db: Session, template_id: str) -> set[str]:
    from app.core.erp_rules import effective_config
    from app.models.template_group import TemplateGroup

    grp = db.get(TemplateGroup, template_id)
    if grp is None or not grp.excel_config:
        return set()
    return {str(s.get("sheet") or "").strip().upper() for s in (effective_config(grp).get("sheets") or [])}


def screen_tasks(db: Session, *, tenant_id: str | None = None, template_id: str | None = None) -> list[dict]:
    """8.1 - see the module docstring. Most jobs first."""
    q = db.query(ErpCorrection).filter(ErpCorrection.job_field.contains("|"), ErpCorrection.final_value != "",
                                       ErpCorrection.kind.in_(["added", "changed"]))
    if tenant_id:
        q = q.filter(ErpCorrection.tenant_id == tenant_id)
    if template_id:
        q = q.filter(ErpCorrection.template_id == template_id)
    groups: dict[tuple[str, str], dict] = {}
    for c in q.order_by(ErpCorrection.created_at.desc()).all():
        sheet, header = c.job_field.split("|", 1)
        g = groups.setdefault((c.template_id, sheet), {"template_id": c.template_id, "tenant_id": c.tenant_id,
                                                       "erp_name": c.erp_name, "sheet": sheet, "jobs": set(),
                                                       "headers": defaultdict(set), "example": {}})
        g["jobs"].add(c.job_id)
        g["headers"][header].add(c.job_id)
        g["example"].setdefault(header, c.final_value[:80])
    sheets_of: dict[str, set[str]] = {}
    out = []
    for (tpl, sheet), g in groups.items():
        if tpl not in sheets_of:
            sheets_of[tpl] = _upload_sheets(db, tpl)
        out.append({"template_id": tpl, "tenant_id": g["tenant_id"], "erp_name": g["erp_name"], "sheet": sheet,
                    "title": _title(sheet), "kind": "excel_gap" if sheet.upper() in sheets_of[tpl] else "screen_only",
                    "jobs": len(g["jobs"]),
                    "headers": sorted(({"header": h, "jobs": len(j), "example": g["example"].get(h, "")}
                                       for h, j in g["headers"].items()), key=lambda x: -x["jobs"])})
    return sorted(out, key=lambda t: (t["kind"] != "screen_only", -t["jobs"]))


# ---- 8.2 -------------------------------------------------------------------------------------

def _tokens(text: str) -> list[str]:
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text or "")
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t]


def _tok_match(a: str, b: str) -> bool:
    return a == b or (min(len(a), len(b)) >= 3 and (a.startswith(b) or b.startswith(a)))


def similarity(a: str, b: str) -> float:
    """0..1 - share of words that match (a word matches its own start: "cert" ~ "certificates")."""
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    used, hits = set(), 0
    for x in ta:
        for i, y in enumerate(tb):
            if i not in used and _tok_match(x, y):
                used.add(i)
                hits += 1
                break
    return hits / max(len(ta), len(tb))


def _map_for(db: Session, erp_name: str, tenant_id: str):
    from app.core.erp_connectors import get_connector
    from app.models.erp_screen_map import ErpScreenMap

    def same_erp(name: str) -> bool:
        try:
            return get_connector(name).name == get_connector(erp_name).name
        except Exception:  # noqa: BLE001 - an ERP with no connector: by name
            return (name or "").strip().lower() == (erp_name or "").strip().lower()

    maps = [m for m in db.query(ErpScreenMap).all() if same_erp(m.erp_name)]
    return next((m for m in maps if m.tenant_id == tenant_id), None) or next((m for m in maps if not m.tenant_id), None)


def match_task(task: dict, screens: list, elements_of: dict) -> dict | None:
    """The job tab that best fits the task (title + how many columns find a field there)."""
    best = None
    for s in screens:
        if not (s.key or "").startswith("job:"):
            continue
        header = {e.label for e in elements_of.get(s.parent_id or "", [])} if s.parent_id else set()
        els = [e for e in elements_of.get(s.id, []) if e.kind in FIELD_KINDS and (e.label or "").strip()
               and e.label not in header]
        fields = []
        for h in task["headers"]:
            cand = max(((similarity(h["header"], e.label), e) for e in els), key=lambda x: x[0], default=(0.0, None))
            if cand[1] is not None and cand[0] >= MATCH_AT:
                e = cand[1]
                fields.append({"header": h["header"], "element_id": e.id, "label": e.label, "locator": e.locator or {},
                               "score": round(cand[0], 2)})
        title = max(similarity(task["sheet"], s.title or ""), similarity(_title(task["sheet"]), (s.menu_path or [""])[-1]))
        score = 2 * title + len(fields)
        if score > 0 and (best is None or score > best["score"]):
            best = {"screen": s, "fields": fields, "score": score, "title_match": round(title, 2)}
    return best


def suggest_work_paths(db: Session, *, tenant_id: str | None = None) -> dict:
    """8.2 - for every screen-only task: match it on the ERP's screen map and keep the work path
    (a confirmed or rejected one is never changed)."""
    from app.models.erp_screen_map import ErpMapElement, ErpMapScreen

    out = {"tasks": 0, "suggested": [], "kept": 0, "no_map": 0, "no_match": []}
    cache: dict[str, tuple[list, dict]] = {}
    for t in screen_tasks(db, tenant_id=tenant_id):
        if t["kind"] != "screen_only":
            continue
        out["tasks"] += 1
        smap = _map_for(db, t["erp_name"], t["tenant_id"])
        if smap is None:
            out["no_map"] += 1
            continue
        if smap.id not in cache:
            screens = db.query(ErpMapScreen).filter(ErpMapScreen.map_id == smap.id).all()
            els: dict[str, list] = defaultdict(list)
            for e in db.query(ErpMapElement).filter(ErpMapElement.screen_id.in_([s.id for s in screens])).all():
                els[e.screen_id].append(e)
            cache[smap.id] = (screens, els)
        wp = db.query(ErpWorkPath).filter(ErpWorkPath.map_id == smap.id, ErpWorkPath.task_key == t["sheet"]).first()
        if wp is not None and wp.status in ("confirmed", "rejected"):
            out["kept"] += 1
            continue
        hit = match_task(t, *cache[smap.id])
        if hit is None:
            out["no_match"].append(t["sheet"])
            continue
        s = hit["screen"]
        if wp is None:
            wp = ErpWorkPath(map_id=smap.id, task_key=t["sheet"][:100])
            db.add(wp)
        wp.erp_name, wp.task_title, wp.screen_id = smap.erp_name, t["title"][:255], s.id
        wp.steps = list((s.menu_path or [])[2:])            # [module, "Job", tab, sub-tab] -> the tabs
        wp.fields, wp.jobs, wp.status = hit["fields"], t["jobs"], "suggested"
        wp.note = (f"Matched on the screen map: tab {' > '.join(wp.steps) or s.title} (title match "
                   f"{hit['title_match']}); {len(hit['fields'])} of {len(t['headers'])} columns found a field.")
        out["suggested"].append({"task": t["sheet"], "tab": " > ".join(wp.steps), "fields": len(hit["fields"]),
                                 "columns": len(t["headers"])})
    db.commit()
    return out


# ---- 8.3 -------------------------------------------------------------------------------------

def learned_values(db: Session, *, tenant_id: str, importer: str, sheet: str, min_jobs: int = 3,
                   min_share: float = 0.8) -> dict[str, str]:
    """header -> the value the team put in for this importer, when it is the same on most jobs."""
    rows = (db.query(ErpCorrection.job_field, ErpCorrection.final_value, ErpCorrection.job_id)
            .filter(ErpCorrection.tenant_id == tenant_id, ErpCorrection.importer == importer,
                    ErpCorrection.job_field.like(f"{sheet}|%"), ErpCorrection.final_value != "").all())
    per: dict[str, Counter] = defaultdict(Counter)
    for field, value, _ in rows:
        per[field.split("|", 1)[1]][" ".join(value.split())] += 1
    out = {}
    for header, counts in per.items():
        value, n = counts.most_common(1)[0]
        if n >= min_jobs and n / sum(counts.values()) >= min_share:
            out[header] = value
    return out


HIGHLIGHT_JS = r"""
([sel, text]) => {
  let e = null;
  try { e = document.querySelector(sel); } catch (x) { return false; }
  if (!e) return false;
  e.scrollIntoView({block: 'center'});
  e.style.outline = '3px solid #7c3aed'; e.style.outlineOffset = '2px';
  const r = e.getBoundingClientRect();
  const b = document.createElement('div');
  b.setAttribute('data-cargora-badge', '1');
  b.textContent = text;
  b.style.cssText = 'position:absolute;z-index:2147483647;pointer-events:none;background:#7c3aed;color:#fff;'
    + 'font:600 11px sans-serif;padding:1px 5px;border-radius:3px;white-space:nowrap;'
    + 'left:' + (r.left + window.scrollX) + 'px;top:' + Math.max(0, r.top + window.scrollY - 17) + 'px';
  document.body.appendChild(b);
  return true;
}
"""


def _selectors(loc: dict) -> list[str]:
    out = []
    if loc.get("id"):
        out.append("#" + re.sub(r"([^\w-])", r"\\\1", loc["id"]))
    if loc.get("name"):
        out.append(f'[name="{loc["name"]}"]')
    if loc.get("css"):
        out.append(loc["css"])
    return out


def show_me_step(plan: dict):
    """The per-job step for run_final_pull(show_me=...). plan: {"steps": [tab labels], "fields":
    [{"label", "locator", "value"}]}. Only tab clicks; outlines and labels are drawn on top of the
    page (no field's value is touched), so closing asks nothing to save."""
    from app.core import erp_explorer as ex

    def step(job, ctx, folder: Path, jstamp: str, report: dict) -> dict:
        out: dict = {"steps": [], "fields": [], "screenshots": []}
        for label in plan.get("steps") or []:
            if not ex.tab_allowed(label):
                out["steps"].append({"tab": label, "error": "not a safe tab - stopped"})
                return out
            cap = ex.capture_page(job)
            ok = ex._click_label(job, cap, label)
            ex._settle(job, 2500)
            out["steps"].append({"tab": label, "clicked": ok})
            if not ok:
                return out
        for f in plan.get("fields") or []:
            text = f"Cargora: {f['value']}" if f.get("value") else "Cargora: not learned yet"
            found = False
            for fr in job.frames:
                for sel in _selectors(f.get("locator") or {}):
                    try:
                        if fr.evaluate(HIGHLIGHT_JS, [sel, text]):
                            found = True
                            break
                    except Exception:  # noqa: BLE001 - a frame that went away / a bad selector
                        continue
                if found:
                    break
            out["fields"].append({"label": f.get("label", ""), "header": f.get("header", ""),
                                  "value": f.get("value", ""), "found": found})
        shot = folder / f"{jstamp}-show-me.png"
        job.screenshot(path=str(shot), full_page=True)
        out["screenshots"].append(str(shot))
        return out

    step.task = plan.get("task", "")
    return step


def plan_for(db: Session, *, work_path_id: str | None = None, tab: str = "", tenant_id: str = "",
             importer: str = "") -> dict:
    """What show-me does: from a work path (with learned values for the importer), or - to try the
    navigation before any work path exists - every field of one job tab of the screen map."""
    from app.models.erp_screen_map import ErpMapElement, ErpMapScreen

    if work_path_id:
        wp = db.get(ErpWorkPath, work_path_id)
        if wp is None:
            raise LookupError("no such work path")
        vals = learned_values(db, tenant_id=tenant_id, importer=importer, sheet=wp.task_key) if importer else {}
        return {"task": wp.task_key, "steps": list(wp.steps or []),
                "fields": [{**f, "value": vals.get(f["header"], "")} for f in (wp.fields or [])]}
    screen = (db.query(ErpMapScreen).filter(ErpMapScreen.key.like("job:%"), ErpMapScreen.title == tab)
              .order_by(ErpMapScreen.last_seen_at.desc()).first())
    if screen is None:
        raise LookupError(f"no job tab {tab!r} on the screen map")
    # the job's header (Job Number, Job Date ...) shows above every tab: only the tab's own fields
    header = {lbl for (lbl,) in db.query(ErpMapElement.label).filter(ErpMapElement.screen_id == screen.parent_id)} \
        if screen.parent_id else set()
    els = (db.query(ErpMapElement).filter(ErpMapElement.screen_id == screen.id, ErpMapElement.kind.in_(FIELD_KINDS))
           .order_by(ErpMapElement.position).all())
    own = [e for e in els if e.label and e.label not in header][:40]
    return {"task": f"tab {tab}", "steps": list((screen.menu_path or [])[2:]),
            "fields": [{"header": "", "label": e.label, "locator": e.locator or {}, "value": ""} for e in own]}
