"""ERP Screen Map step 4: the AI suggests what each recorded field MEANS.

For every field the explorer recorded (label, kind, section, dropdown choices, the page's own
field name) the AI is shown the screen's screenshot and asked for:
  - meaning: one plain line ("Port where the goods were loaded"),
  - standard_field: the matching key from Cargora's standard field list (skill_library.STANDARD_FIELDS),
    or none,
  - confidence (0-1).

These are SUGGESTIONS: they are written only to fields nobody has reviewed yet, the review note says
"AI suggestion", and a person accepts or corrects them in Super Admin > ERP Screen Map. A field that
appears on many screens (the job header shows on every tab) or in many grid rows (dgX$ctl02$...,
dgX$ctl03$...) is asked about once and the answer is used for every copy.

Nothing here talks to the ERP: it reads the map and the screenshots the explorer already saved.
"""
from __future__ import annotations

import base64
import json
import logging
import re
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.skill_library import STANDARD_FIELDS
from app.models.erp_screen_map import ErpMapElement, ErpMapScreen, ErpScreenMap

logger = logging.getLogger(__name__)

FIELD_KINDS = ("field", "dropdown", "checkbox", "date")
AI_NOTE = "AI suggestion"
BATCH = 60                     # fields per AI call
MAX_IMAGE_BYTES = 4_000_000    # a bigger screenshot is sent without the image


def field_group(key: str) -> str:
    """The key copies of one field share: grid rows dgX$ctl02$txtAmt / dgX_ctl03_txtAmt -> dgX$ctlN$txtAmt."""
    return re.sub(r"([$_])ctl\d+([$_])", r"\1ctlN\2", key)


def _unreviewed(el: ErpMapElement) -> bool:
    """Not reviewed, and nothing a person typed: a meaning or link set by hand is never overwritten."""
    by_hand = bool(el.meaning or el.standard_field) and not (el.review_note or "").startswith(AI_NOTE)
    return el.status != "reviewed" and not el.reviewed_by_name and not by_hand


def _ask_ai(screen: ErpMapScreen, items: list[dict], png: bytes | None, tenant_id: str | None) -> list[dict]:
    from app.core.llm import create_chat_completion_with_retry, reasoning_safe_chat_params

    model = get_settings().openai_model
    content: list[dict] = [{"type": "text", "text": (
        f"Screen: {' > '.join(screen.menu_path or [])} ({screen.title})\n"
        "Fields (id, label, kind, section, page field name, first choices):\n"
        + json.dumps([[i["id"], i["label"], i["kind"], i["section"], i["name"], i["options"]] for i in items]))}]
    if png:
        content.append({"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(png).decode()}})
    resp = create_chat_completion_with_retry(
        timeout=120, model=model, tenant_id=tenant_id, response_format={"type": "json_object"},
        **reasoning_safe_chat_params(model, temperature=0, max_tokens=6000),
        messages=[{"role": "system", "content": (
            "You help map the screens of an Indian customs broker's ERP (customs import / export jobs: "
            "Bill of Entry, invoice, items, duty, IGM, airway bill / bill of lading, ICEGATE). For each field "
            "say in ONE short plain line what it holds, as a customs documentation specialist would explain "
            "it. A label may be missing or be the page's own field name (txtInvNo, dgExcRate$ctlN$neBaseExchRates): "
            "read the name, the column, the section and the screenshot. Then pick the ONE matching key from "
            "this standard field list, or null when none matches (do not force a match):\n"
            + json.dumps(STANDARD_FIELDS) + "\n"
            'Reply with JSON only: {"fields": [{"id": <id>, "meaning": "...", "standard_field": "<key>"|null, '
            '"confidence": 0.0-1.0}]}')},
            {"role": "user", "content": content}])
    raw = resp.choices[0].message.content or ""
    try:
        data = json.loads(raw)
    except ValueError:
        m = re.search(r"\{.*\}", raw, re.S)
        data = json.loads(m.group(0)) if m else {}
    return [f for f in (data.get("fields") or []) if isinstance(f, dict)]


def suggest_meanings(db: Session, smap: ErpScreenMap, *, key_like: str = "job:%", max_screens: int = 0,
                     dry_run: bool = False, ai=None) -> dict:
    """Ask the AI about every unreviewed field of the map's screens whose key matches key_like.
    Returns counts and, with dry_run, the suggestions without saving them. `ai` replaces the AI call
    (tests)."""
    ask = ai or _ask_ai
    screens = (db.query(ErpMapScreen).filter(ErpMapScreen.map_id == smap.id, ErpMapScreen.key.like(key_like))
               .order_by(ErpMapScreen.position).all())
    if max_screens:
        screens = screens[:max_screens]
    by_screen = {s.id: s for s in screens}
    elements = (db.query(ErpMapElement).filter(ErpMapElement.screen_id.in_(list(by_screen) or [""]),
                                               ErpMapElement.kind.in_(FIELD_KINDS)).all())
    copies: dict[str, list[ErpMapElement]] = {}
    for el in elements:
        if _unreviewed(el):
            copies.setdefault(field_group(el.key), []).append(el)

    out: dict = {"screens": len(screens), "fields": len(copies), "asked": 0, "suggested": 0, "linked": 0,
                 "calls": 0, "errors": [], "suggestions": []}
    asked: set[str] = set()
    for screen in screens:
        todo = [g for g, els in copies.items() if g not in asked and any(e.screen_id == screen.id for e in els)]
        if not todo:
            continue
        png = None
        if screen.screenshot_path and Path(screen.screenshot_path).is_file():
            data = Path(screen.screenshot_path).read_bytes()
            png = data if len(data) <= MAX_IMAGE_BYTES else None
        for start in range(0, len(todo), BATCH):
            batch = todo[start:start + BATCH]
            items = []
            for n, g in enumerate(batch):
                el = next(e for e in copies[g] if e.screen_id == screen.id)
                items.append({"id": n, "group": g, "label": el.label, "kind": el.kind, "section": el.section,
                              "name": (el.locator or {}).get("name") or (el.locator or {}).get("id") or "",
                              "options": (el.options or [])[:8]})
            try:
                answers = ask(screen, items, png, smap.tenant_id)
                out["calls"] += 1
            except Exception as exc:  # noqa: BLE001 - reported, the next screen still runs
                out["errors"].append(f"{screen.key}: {type(exc).__name__}: {str(exc)[:160]}")
                logger.warning("field meaning AI failed on %s", screen.key, exc_info=True)
                continue
            asked.update(batch)
            out["asked"] += len(batch)
            by_id = {a.get("id"): a for a in answers}
            for item in items:
                a = by_id.get(item["id"])
                if not a or not str(a.get("meaning") or "").strip():
                    continue
                sf = a.get("standard_field")
                sf = sf if isinstance(sf, str) and sf in STANDARD_FIELDS else ""
                try:
                    conf = max(0.0, min(1.0, float(a.get("confidence") or 0)))
                except (TypeError, ValueError):
                    conf = 0.0
                meaning = str(a["meaning"]).strip()[:500]
                out["suggested"] += 1
                out["linked"] += 1 if sf else 0
                out["suggestions"].append({"screen": screen.key, "label": item["label"] or item["name"],
                                           "meaning": meaning, "standard_field": sf, "confidence": round(conf, 2)})
                if dry_run:
                    continue
                for el in copies[item["group"]]:
                    el.meaning = meaning
                    el.standard_field = sf
                    el.review_note = f"{AI_NOTE} ({conf:.0%} sure) - not reviewed yet"
    if not dry_run:
        db.commit()
    return out
