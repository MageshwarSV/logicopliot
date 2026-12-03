"""ERP Screen Map (step 1, 2026-12-03) - the store for what the ERP robot learns about WHERE
things are in a customer's ERP. Models: app/models/erp_screen_map.py. API: api/v1/erp_screen_map.py.

Three kinds of learning, built one by one (Air Import first):
  1. screen map  (where)      - this module: screens, fields, buttons, links
  2. work paths  (how)        - later: click order per office / stream / job type, from recordings
  3. decisions   (what, when) - the Skill Library (app/core/skill_library.py)

READ-ONLY. The map is filled by a read-only explorer (step 2, not built yet) that sends one
snapshot per visit to save_snapshot(). The explorer must never press an action whose
classify_action() is not "safe": it never saves, submits, deletes, files, signs or sends, and never
creates or changes a job. A person's work on the map (meaning, standard field, review, a button
marked safe) is never overwritten by a later visit.

Snapshot (one explorer visit, or a JSON file loaded by a Super Admin):
  {"scope": "Import / Air Import", "complete": false, "blocked_skipped": 0,
   "screens": [{"key", "module", "menu_path": [...], "title", "screen_type", "url_pattern",
                "parent_key", "streams": [...], "needs_job_data",
                "elements": [{"key", "kind", "label", "section", "input_type", "mandatory",
                              "read_only", "options": [...], "locator": {...}, "position"}]}],
   "links": [{"from", "to", "action", "label", "via"}]}     (from / to / via are keys)
"complete": true says the visit covered every module it lists, so a screen of those modules that
was not seen is marked "missing". Nothing in the job pipeline or the ERP robot reads the map."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.erp_screen_map import ErpMapElement, ErpMapLink, ErpMapRun, ErpMapScreen, ErpScreenMap

SCREEN_TYPES = ("form", "list", "tab", "popup", "other")
ELEMENT_KINDS = ("field", "dropdown", "checkbox", "date", "button", "tab", "link", "menu", "grid", "grid_column", "other")
ACTION_KINDS = ("button", "tab", "link", "menu")
LINK_ACTIONS = ("menu", "tab", "button", "link", "row_open")
SAFETY = ("safe", "blocked", "unknown")

# Words that make an action unsafe to press while exploring: anything that could save, send,
# create, change or remove data, or start ERP / ICEGATE work. Checked as whole words.
BLOCKED_WORDS = {
    "save", "saved", "submit", "delete", "del", "remove", "cancel", "file", "filing", "sign", "signature",
    "dsc", "send", "mail", "email", "update", "approve", "approval", "reject", "post", "posting",
    "generate", "upload", "create", "new", "add", "insert", "clear", "reset", "lock", "unlock",
    "finalise", "finalize", "final", "transmit", "ok", "yes", "confirm", "print", "fetch", "copy",
    "duplicate", "amend", "edit", "modify", "change", "assign", "release", "close", "complete",
    "apply", "attach", "download", "export", "import", "process", "run", "execute", "pay", "payment",
    "rename", "move", "merge", "split", "restore", "archive", "logout", "sync", "transfer", "register",
}
# Words that only open or show something. An action is "safe" only when it has one of these and
# no blocked word. Menu entries and tabs are safe unless they carry a blocked word, because they
# only change which screen is shown.
SAFE_WORDS = {
    "view", "open", "show", "search", "find", "list", "details", "detail", "back", "go", "filter",
    "expand", "collapse", "more", "info", "information", "preview", "refresh", "history", "summary",
}
# Menu entries and tabs named like a module or stream ("Import", "Air Import", "Export Jobs") are
# navigation, not the import / export action: allowed when every other word is one of these.
MODULE_WORDS = {"import", "export"}
NAV_CONTEXT = {"air", "sea", "rail", "land", "road", "courier", "job", "jobs", "module", "cargo",
               "shipment", "shipments", "lcl", "fcl", "consol"}


def _words(label: str) -> set[str]:
    return set(re.findall(r"[a-z]+", (label or "").lower()))


def classify_action(label: str, kind: str = "button") -> str:
    """"safe", "blocked" or "unknown" for a button / tab / link / menu entry. Unknown is treated as
    blocked by the explorer (is_pressable) until a person marks it safe on the map."""
    words = _words(label)
    blocked = words & BLOCKED_WORDS
    if kind in ("menu", "tab"):
        if not blocked:
            return "safe"
        if blocked <= MODULE_WORDS and (words - MODULE_WORDS) <= NAV_CONTEXT:
            return "safe"
        return "blocked"
    if blocked:
        return "blocked"
    if kind == "link" and words:
        return "safe" if words & SAFE_WORDS else "unknown"
    return "safe" if words & SAFE_WORDS else "unknown"


def is_pressable(element: ErpMapElement | dict) -> bool:
    """True only for an action marked "safe" - the one test the explorer must pass before a click."""
    safety = element.get("action_safety") if isinstance(element, dict) else element.action_safety
    return safety == "safe"


def fingerprint(elements: list[dict]) -> str:
    """A hash of a screen's fields and buttons (kind + key + label). It changes when the ERP vendor
    adds, removes or renames something on the screen."""
    items = sorted((str(e.get("kind", "")), str(e.get("key", "")), str(e.get("label", ""))) for e in elements)
    return hashlib.sha256(json.dumps(items).encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _clean_list(value) -> list:
    return [str(v) for v in value if str(v).strip()] if isinstance(value, list) else []


def _clip(value, n: int) -> str:
    return str(value or "").strip()[:n]


def save_snapshot(db: Session, smap: ErpScreenMap, snap: dict, *, source: str = "explorer",
                  started_by_name: str = "") -> ErpMapRun:
    """Add one visit to the map and return its run. Screens and elements are matched by key and
    updated; a person's fields (meaning, standard_field, review_note, status "reviewed", a button
    marked safe or blocked by a person) are kept. Commits."""
    now = _now()
    run = ErpMapRun(map_id=smap.id, source=source, scope=_clip(snap.get("scope"), 255), status="running",
                    started_at=now, started_by_name=started_by_name, counts={},
                    blocked_skipped=int(snap.get("blocked_skipped") or 0))
    db.add(run)
    counts = {"screens_added": 0, "screens_updated": 0, "screens_changed": 0, "screens_missing": 0,
              "elements_added": 0, "elements_missing": 0, "links_added": 0, "actions_blocked": 0}

    existing = {s.key: s for s in db.query(ErpMapScreen).filter(ErpMapScreen.map_id == smap.id)}
    seen: dict[str, ErpMapScreen] = {}
    parents: dict[str, str] = {}
    for pos, raw in enumerate(snap.get("screens") or []):
        key = _clip(raw.get("key"), 300)
        if not key or key in seen:
            continue
        elements = [e for e in (raw.get("elements") or []) if isinstance(e, dict) and _clip(e.get("key"), 300)]
        fp = fingerprint(elements)
        scr = existing.get(key)
        if scr is None:
            scr = ErpMapScreen(map_id=smap.id, key=key, first_seen_at=now, status="discovered", fingerprint=fp)
            db.add(scr)
            db.flush()
            counts["screens_added"] += 1
        else:
            counts["screens_updated"] += 1
            if scr.fingerprint and scr.fingerprint != fp:
                scr.status = "changed"
                counts["screens_changed"] += 1
            elif scr.status == "missing":
                scr.status = "discovered"
            scr.fingerprint = fp
        scr.module = _clip(raw.get("module"), 100)
        scr.menu_path = _clean_list(raw.get("menu_path"))
        scr.title = _clip(raw.get("title"), 255) or (scr.menu_path[-1] if scr.menu_path else key)
        stype = raw.get("screen_type")
        scr.screen_type = stype if stype in SCREEN_TYPES else "form"
        scr.url_pattern = _clip(raw.get("url_pattern"), 500)
        scr.streams = sorted(set(_clean_list(scr.streams) + _clean_list(raw.get("streams"))))
        scr.needs_job_data = bool(raw.get("needs_job_data"))
        scr.position = int(raw.get("position") if isinstance(raw.get("position"), int) else pos)
        scr.last_seen_at = now
        if raw.get("parent_key"):
            parents[key] = _clip(raw.get("parent_key"), 300)
        seen[key] = scr
        counts["elements_added"] += _save_elements(db, scr, elements, counts)

    for key, parent_key in parents.items():
        parent = seen.get(parent_key) or existing.get(parent_key)
        seen[key].parent_id = parent.id if parent else None

    if snap.get("complete"):
        modules = {s.module for s in seen.values()}
        for key, scr in existing.items():
            if key not in seen and scr.module in modules and scr.status != "missing":
                scr.status = "missing"
                counts["screens_missing"] += 1

    by_key = {**existing, **seen}
    have = {(lk.from_screen_id, lk.to_screen_id, lk.action, lk.label)
            for lk in db.query(ErpMapLink).filter(ErpMapLink.map_id == smap.id)}
    for raw in snap.get("links") or []:
        a, b = by_key.get(_clip(raw.get("from"), 300)), by_key.get(_clip(raw.get("to"), 300))
        if not a or not b:
            continue
        action = raw.get("action") if raw.get("action") in LINK_ACTIONS else "menu"
        label = _clip(raw.get("label"), 255)
        sig = (a.id, b.id, action, label)
        if sig in have:
            continue
        via = None
        if raw.get("via"):
            el = db.query(ErpMapElement).filter(ErpMapElement.screen_id == a.id,
                                                ErpMapElement.key == _clip(raw.get("via"), 300)).first()
            via = el.id if el else None
        db.add(ErpMapLink(map_id=smap.id, from_screen_id=a.id, to_screen_id=b.id, via_element_id=via,
                          action=action, label=label))
        have.add(sig)
        counts["links_added"] += 1

    run.counts = counts
    run.status = "done"
    run.finished_at = _now()
    db.commit()
    db.refresh(run)
    return run


def _save_elements(db: Session, scr: ErpMapScreen, elements: list[dict], counts: dict) -> int:
    existing = {e.key: e for e in db.query(ErpMapElement).filter(ErpMapElement.screen_id == scr.id)}
    added, seen = 0, set()
    for pos, raw in enumerate(elements):
        key = _clip(raw.get("key"), 300)
        if key in seen:
            continue
        seen.add(key)
        el = existing.get(key)
        if el is None:
            el = ErpMapElement(screen_id=scr.id, key=key, status="discovered")
            db.add(el)
            added += 1
        elif el.status == "missing":
            el.status = "discovered"
        kind = raw.get("kind") if raw.get("kind") in ELEMENT_KINDS else "other"
        label = _clip(raw.get("label"), 255)
        if kind in ACTION_KINDS:
            # A person's safe / blocked choice stays; otherwise re-judge from the (maybe new) label.
            if not (el.reviewed_by_name and el.action_safety in ("safe", "blocked")):
                el.action_safety = classify_action(label, kind)
            if el.action_safety != "safe":
                counts["actions_blocked"] += 1
        else:
            el.action_safety = ""
        el.kind, el.label = kind, label
        el.section = _clip(raw.get("section"), 255)
        el.input_type = _clip(raw.get("input_type"), 50)
        el.mandatory = bool(raw.get("mandatory"))
        el.read_only = bool(raw.get("read_only"))
        el.options = _clean_list(raw.get("options"))[:500]
        el.locator = raw.get("locator") if isinstance(raw.get("locator"), dict) else {}
        el.position = int(raw.get("position") if isinstance(raw.get("position"), int) else pos)
    for key, el in existing.items():
        if key not in seen and el.status != "missing":
            el.status = "missing"
            counts["elements_missing"] += 1
    return added
