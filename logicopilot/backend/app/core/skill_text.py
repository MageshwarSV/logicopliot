"""Plain wording for every skill, written by the AI (2026-12-05).

A skill's own title is technical ("PriorNormal: N for FLOWSERVE INDIA CONTROLS PRIVATE LIMITED").
The AI reads the skill - its technical title, field, value or check, conditions, customer,
importer, stream and its plain description - and writes, in simple Indian business English:

  title     a short heading of what Cargora does    ("Set Prior Normal = N")
  what      what Cargora should do, one sentence    ("For this importer, always enter N in the Prior Normal field.")
  why       why it is suggested, one sentence       (from the description - only for a learned skill)
  evidence  a short count, if the description has one ("3 out of 3 jobs matched")

Stored on the skill (SkillRule.simple_text) with a fingerprint of what it was written from
(`src`). It is DISPLAY TEXT ONLY: the technical title, conditions (`when`) and action (`then`)
are never changed, and nothing that runs a skill reads it.

When it is written: a background thread (kick) fills every skill whose wording is missing or
whose fingerprint no longer matches (the skill was created or changed) - kicked when Skill
Studio or a customer's Skills page lists skills, and after a skill is saved. Lists never wait
for the AI; a skill shows its own title until its wording is ready. An admin may edit the
wording (by = "admin"): that is never overwritten automatically ("Rewrite with AI" does it).
A failed or doubtful answer (a number or value the skill does not have) is dropped and the
skill keeps its own title. Every AI call runs OUTSIDE an open transaction."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
from datetime import datetime, timezone

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

AUTO = True               # tests switch the background thread off (tests/conftest.py)
FILL_BATCH = 40
_lock = threading.Lock()
_running = False


def source(db: Session, rule) -> dict:
    """Everything the AI may use - and the only facts it may use."""
    from app.models.tenant import Tenant

    t = db.get(Tenant, rule.tenant_id) if rule.tenant_id else None
    then = rule.then or {}
    return {
        "technical_title": rule.title or "", "description": rule.plain or "", "rule_type": rule.rule_type or "",
        "field": rule.job_field_display or rule.job_field or str(then.get("field") or ""),
        "value": "" if then.get("value") is None else str(then.get("value")), "check": str(then.get("check") or ""),
        "conditions": [{"field": c.get("field"), "op": c.get("op"), "value": c.get("value")} for c in (rule.when or [])],
        "customer": t.name if t else "every customer", "importer": rule.party_name or "every importer",
        "stream": rule.stream or " ".join(x for x in (rule.mode, rule.direction) if x) or "every stream",
        "where": "inside the ERP" + (f" ({rule.erp_screen})" if rule.erp_screen else "") if rule.applies_in == "erp" else "in Cargora",
        "learned": (rule.taught_by_name or "") == "Cargora ERP learning",
    }


def builtin_source(item: dict) -> dict:
    """The same facts for a built-in skill (app/core/builtin_skills.py - a dict, never stored)."""
    then = item.get("then") or {}
    return {
        "technical_title": item.get("title") or "", "description": item.get("plain") or "", "rule_type": item.get("rule_type") or "",
        "field": item.get("job_field_display") or item.get("job_field") or str(then.get("field") or ""),
        "value": "" if then.get("value") is None else str(then.get("value")), "check": str(then.get("check") or ""),
        "conditions": [{"field": c.get("field"), "op": c.get("op"), "value": c.get("value")} for c in (item.get("when") or [])],
        "customer": item.get("tenant_name") or "every customer", "importer": "every importer",
        "stream": item.get("template_name") or item.get("stream") or "every stream", "where": "in Cargora",
        "learned": False, "built_in": True,
    }


def fingerprint(src: dict) -> str:
    return hashlib.sha1(json.dumps(src, sort_keys=True, default=str).encode()).hexdigest()[:16]


_NUM = re.compile(r"(?<![A-Za-z0-9.])\d+(?:\.\d+)?(?![A-Za-z0-9])")    # stand-alone numbers, not digits inside a code


def _numbers(text: str) -> set[str]:
    return {n.lstrip("0") or "0" for n in _NUM.findall(text or "")}


def check(src: dict, out: dict) -> str:
    """"" = fine, else why the answer is not used. The AI may not bring a number or value the skill
    does not have, and a skill that sets a value must name that value in its heading or sentence."""
    known = _numbers(json.dumps(src, default=str))
    said = " ".join(str(out.get(k) or "") for k in ("title", "what", "why", "evidence"))
    new = _numbers(said) - known
    if new:
        return f"numbers not in the skill: {', '.join(sorted(new))}"
    v = src["value"].strip()
    if v and len(v) <= 60 and src["field"] and not src.get("built_in"):
        shown = f"{out.get('title', '')} {out.get('what', '')}"
        words = (v, *{"y": ("yes",), "yes": ("y",), "n": ("no",), "no": ("n",)}.get(v.casefold(), ()))
        if not any(re.search(rf"(?<![A-Za-z0-9]){re.escape(w)}(?![A-Za-z0-9])", shown, re.I) for w in words):
            return f"the value {v} is missing"
    if not str(out.get("title") or "").strip():
        return "no heading"
    return ""


PROMPT = (
    "You write the wording customs operators in India read for one automation skill in Cargora, a "
    "customs-documentation system. You are given the skill's facts as JSON. Write in simple, clear "
    "Indian business English that an operator or manager understands at once. Rules: use ONLY the "
    "facts given - never add a value, number, condition, field or business rule that is not there, "
    "and never change what the skill does. Write field names as normal words (\"PriorNormal\" -> "
    "\"Prior Normal\", \"IsBondsCertificates\" -> \"Bond Certificate\"); write a Y / N value of a yes / "
    "no field as Yes / No. Call Air Import / Sea Export etc. the \"shipment type\" - never \"stream\" "
    "(the facts' \"stream\" is the shipment type). Do not put the customer or importer name in the title (they are shown "
    "beside it). Reply with JSON only:\n"
    '{"title": "a short heading, at most 8 words, starting with a verb, e.g. Set Prior Normal = N, '
    'Mark Bond Certificate = Yes, Check 8-digit CTH Code, Group Documents by Invoice Number", '
    '"what": "one sentence: what Cargora should do, e.g. For this importer, always enter N in the Prior Normal field.", '
    '"why": "one sentence: why it is suggested, from the description only (empty if the description gives no reason)", '
    '"evidence": "a short count from the description only, e.g. 3 out of 3 jobs matched (empty if none)"}'
)


def _ask(src: dict) -> dict:
    from app.core.config import get_settings
    from app.core.llm import create_chat_completion_with_retry

    resp = create_chat_completion_with_retry(
        timeout=45, model=get_settings().openai_model, temperature=0, max_tokens=400,
        response_format={"type": "json_object"},
        messages=[{"role": "system", "content": PROMPT},
                  {"role": "user", "content": json.dumps(src, ensure_ascii=False, default=str)}])
    raw = resp.choices[0].message.content or ""
    try:
        data = json.loads(raw)
    except ValueError:
        m = re.search(r"\{.*\}", raw, re.S)
        data = json.loads(m.group(0)) if m else {}
    return {"title": str(data.get("title") or "").strip()[:120], "what": str(data.get("what") or "").strip()[:500],
            "why": str(data.get("why") or "").strip()[:500], "evidence": str(data.get("evidence") or "").strip()[:120]}


def write(db: Session, rule) -> dict | None:
    """Ask the AI for one skill's wording and keep it (committed). None = not changed (the skill
    keeps its own title). Ends the session's transaction BEFORE the AI call."""
    src = source(db, rule)
    rule_id = rule.id
    db.commit()                                    # no open transaction while the AI thinks
    try:
        out = _ask(src)
    except Exception:  # noqa: BLE001 - wording is a help; the skill keeps its own title
        logger.exception("skill %s: wording failed", rule_id)
        return None
    why = check(src, out)
    if why:
        logger.warning("skill %s: wording not used - %s", rule_id, why)
        return None
    if not src["learned"]:
        out["evidence"] = out["evidence"] if _numbers(src["description"]) else ""
    from app.models.skill import SkillRule

    r = db.get(SkillRule, rule_id)
    if r is None:
        return None
    r.simple_text = {**out, "by": "ai", "src": fingerprint(src), "at": datetime.now(timezone.utc).isoformat()}
    db.commit()
    return r.simple_text


def _builtin_store(db: Session) -> tuple:
    from app.core.system_settings import get_system_settings

    ss = get_system_settings(db)
    return ss, dict(ss.builtin_skill_text or {})


def builtin_texts(db: Session) -> dict:
    """{"builtin:<id>": wording} - shown on the built-in skills."""
    return _builtin_store(db)[1]


def write_builtin(db: Session, item: dict) -> dict | None:
    src = builtin_source(item)
    db.commit()
    try:
        out = _ask(src)
    except Exception:  # noqa: BLE001
        logger.exception("built-in skill %s: wording failed", item.get("id"))
        return None
    why = check(src, out)
    if why:
        logger.warning("built-in skill %s: wording not used - %s", item.get("id"), why)
        return None
    out["evidence"] = ""
    ss, store = _builtin_store(db)
    store[item["id"]] = {**out, "by": "ai", "src": fingerprint(src), "at": datetime.now(timezone.utc).isoformat()}
    ss.builtin_skill_text = store
    db.commit()
    return store[item["id"]]


def edit_builtin(db: Session, item: dict, *, title: str, what: str, why: str, by: str) -> dict:
    ss, store = _builtin_store(db)
    store[item["id"]] = {"title": title.strip()[:120], "what": what.strip()[:500], "why": why.strip()[:500], "evidence": "",
                         "by": "admin", "edited_by": by, "src": fingerprint(builtin_source(item)),
                         "at": datetime.now(timezone.utc).isoformat()}
    ss.builtin_skill_text = store
    db.commit()
    return store[item["id"]]


def builtin_due(db: Session, limit: int = FILL_BATCH) -> list[dict]:
    from app.core import builtin_skills

    store = builtin_texts(db)
    out = []
    for item in builtin_skills.all_builtin(db):
        st = store.get(item["id"]) or {}
        if st.get("by") != "admin" and st.get("src") != fingerprint(builtin_source(item)):
            out.append(item)
            if len(out) >= limit:
                break
    return out


def edit(db: Session, rule, *, title: str, what: str, why: str, by: str) -> dict:
    """An admin's own wording: kept until someone presses "Rewrite with AI"."""
    old = rule.simple_text or {}
    rule.simple_text = {"title": title.strip()[:120], "what": what.strip()[:500], "why": why.strip()[:500],
                        "evidence": old.get("evidence", ""), "by": "admin", "edited_by": by,
                        "src": fingerprint(source(db, rule)), "at": datetime.now(timezone.utc).isoformat()}
    db.commit()
    return rule.simple_text


def due(db: Session, limit: int = FILL_BATCH) -> list[str]:
    """Skills whose wording is missing or out of date (an admin's wording is left alone)."""
    from app.models.skill import SkillRule

    out = []
    for r in db.query(SkillRule).filter(SkillRule.status != "retired").order_by(SkillRule.updated_at.desc()).all():
        st = r.simple_text or {}
        if st.get("by") == "admin":
            continue
        if st.get("src") != fingerprint(source(db, r)):
            out.append(r.id)
            if len(out) >= limit:
                break
    return out


def fill(db: Session, limit: int = FILL_BATCH) -> int:
    from app.models.skill import SkillRule

    n = 0
    for rid in due(db, limit):
        r = db.get(SkillRule, rid)
        if r is not None and write(db, r):
            n += 1
    try:
        for item in builtin_due(db, limit):
            if write_builtin(db, item):
                n += 1
    except Exception:  # noqa: BLE001 - the stored skills' wording is kept either way
        logger.exception("built-in skill wording failed")
        db.rollback()
    return n


def kick() -> None:
    """Fill due wording on a background thread (one at a time). Never blocks the caller."""
    global _running
    if not AUTO:
        return
    with _lock:
        if _running:
            return
        _running = True

    def go() -> None:
        global _running
        from app.db.session import SessionLocal

        db = SessionLocal()
        try:
            n = fill(db)
            if n:
                logger.info("skill wording written for %d skills", n)
        except Exception:  # noqa: BLE001
            logger.exception("skill wording fill failed")
            db.rollback()
        finally:
            db.close()
            with _lock:
                _running = False
    threading.Thread(target=go, name="skill-text", daemon=True).start()
