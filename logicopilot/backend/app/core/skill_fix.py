"""A paused skill gets a proposed fix (2026-12-05).

When the watch pauses a skill (app/core/skill_apply.py - right on too few of its last jobs), Cargora
looks at what the ERP finally held on those jobs and proposes a corrected skill:

  code first - most of the checked jobs ended with ONE other value (at least FIX_MIN_SHARE of
               them): propose that value. No AI needed.
  AI         - otherwise the AI reads the skill and its checked jobs (importer, what Cargora sent,
               what the skill said, what the ERP ended with) and proposes: a new value, a narrower
               importer, or to retire the skill. It never invents a value the jobs do not show.

The proposal is stored on the skill (SkillRule.proposal) and shown on its card - in Skill Studio
and on the customer's Skills page. "Use it" changes the skill and sends it back to draft (it is
tested and approved again, as any change); "Dismiss" keeps it paused and stops proposals for it.
Runs at the end of a learning run, AFTER the comparison is committed (never inside an open
transaction - an AI call can take a minute)."""
from __future__ import annotations

import json
import logging
import re
from collections import Counter
from datetime import datetime, timezone

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

FIX_LAST = 20             # checked jobs looked at
FIX_MIN_SHARE = 0.8       # one other value on this share of them = propose it (no AI)
FIX_MIN_JOBS = 3


def _checks(db: Session, rule) -> list[dict]:
    from app.core.erp_learning import _importer
    from app.models.job import Job
    from app.models.skill import SkillJobCheck

    rows = (db.query(SkillJobCheck).filter(SkillJobCheck.rule_id == rule.id, SkillJobCheck.verdict != "")
            .order_by(SkillJobCheck.checked_at.desc()).limit(FIX_LAST).all())
    out = []
    for c in rows:
        job = db.get(Job, c.job_id)
        out.append({"job": c.job_reference, "importer": _importer(db, job) if job else "", "sent": c.before_value,
                    "skill": c.skill_value, "final": c.final_value, "verdict": c.verdict})
    return out


def _key(v: str) -> str:
    from app.core.skill_apply import _key as k

    return k(v)


def _by_code(rule, checks: list[dict]) -> dict | None:
    finals = Counter(_key(c["final"]) for c in checks if c["final"])
    if not finals:
        return None
    top, n = finals.most_common(1)[0]
    total = sum(finals.values())
    if n < FIX_MIN_JOBS or n / total < FIX_MIN_SHARE or top == _key(str((rule.then or {}).get("value", ""))):
        return None
    value = next(c["final"] for c in checks if _key(c["final"]) == top)
    return {"by": "code", "action": "change_value", "value": value.strip(), "party_name": rule.party_name or "",
            "reason": f"The ERP ended with {value.strip()} on {n} of the last {total} checked jobs."}


def _by_ai(rule, checks: list[dict]) -> dict | None:
    from app.core.config import get_settings
    from app.core.llm import create_chat_completion_with_retry

    lines = "\n".join(f"- {c['job']} | importer: {c['importer'] or '?'} | skill said: {c['skill']} | ERP final: {c['final']} | {c['verdict']}"
                      for c in checks)
    resp = create_chat_completion_with_retry(
        timeout=60, model=get_settings().openai_model, temperature=0, max_tokens=800,
        response_format={"type": "json_object"},
        messages=[{"role": "system", "content": (
            "You review a customs-documentation skill that kept disagreeing with what the team finally "
            "entered in the ERP, and propose ONE fix. Choose: change_value (a value most jobs ended with), "
            "narrow (keep the value but only for one importer whose jobs agree), or retire (no pattern). "
            "Use ONLY values and importer names that appear in the jobs. Reply with JSON only: "
            '{"action": "change_value|narrow|retire", "value": "...", "party_name": "...", '
            '"plain": "the corrected skill in one plain English sentence", "reason": "one short sentence"}')},
            {"role": "user", "content": (
                f"Skill: {rule.plain or rule.title}\nField: {rule.job_field_display or rule.job_field}\n"
                f"Value: {(rule.then or {}).get('value', '')}\nImporter: {rule.party_name or 'every importer'}\n"
                f"Checked jobs (newest first):\n{lines}")}])
    raw = resp.choices[0].message.content or ""
    try:
        data = json.loads(raw)
    except ValueError:
        m = re.search(r"\{.*\}", raw, re.S)
        data = json.loads(m.group(0)) if m else {}
    action = str(data.get("action") or "")
    if action not in ("change_value", "narrow", "retire"):
        return None
    value = str(data.get("value") or "").strip()
    party = str(data.get("party_name") or "").strip()
    seen_values = {_key(c["final"]) for c in checks} | {_key(str((rule.then or {}).get("value", "")))}
    seen_parties = {(c["importer"] or "").casefold() for c in checks} | {(rule.party_name or "").casefold()}
    if action == "change_value" and _key(value) not in seen_values:
        return None                                   # never a value the jobs do not show
    if action == "narrow" and party.casefold() not in seen_parties:
        return None
    return {"by": "ai", "action": action, "value": value if action != "retire" else "",
            "party_name": party if action == "narrow" else (rule.party_name or ""),
            "plain": str(data.get("plain") or "").strip()[:500], "reason": str(data.get("reason") or "").strip()[:500]}


def propose(db: Session, rule, *, use_ai: bool = True) -> dict | None:
    """Work out a fix for one paused skill and keep it on the skill (committed)."""
    checks = _checks(db, rule)
    if len(checks) < FIX_MIN_JOBS:
        return None
    fix = _by_code(rule, checks)
    if fix is None and use_ai:
        try:
            fix = _by_ai(rule, checks)
        except Exception:  # noqa: BLE001 - a proposal is a help; the skill stays paused either way
            logger.exception("skill %s: AI proposal failed", rule.id)
            fix = None
    if fix is None:
        return None
    right = sum(1 for c in checks if c["verdict"] == "right")
    fix.update({"at": datetime.now(timezone.utc).isoformat(), "right": right, "checked": len(checks),
                "examples": checks[:5], "status": "open"})
    rule.proposal = fix
    db.commit()
    logger.info("skill %s: proposed %s (%s)", rule.id, fix["action"], fix["by"])
    return fix


def propose_for_paused(db: Session, *, use_ai: bool = True, limit: int = 20) -> int:
    """Every paused skill without a proposal yet (a dismissed one is left alone)."""
    from app.models.skill import SkillRule

    rules = (db.query(SkillRule).filter(SkillRule.status == "paused", SkillRule.proposal.is_(None))
             .order_by(SkillRule.updated_at.desc()).limit(limit).all())
    n = 0
    for r in rules:
        if propose(db, r, use_ai=use_ai):
            n += 1
    return n


def use(db: Session, rule, *, by: str) -> None:
    """Take the proposal: the skill changes and goes back to draft - tested and approved again."""
    fix = rule.proposal or {}
    if fix.get("status") != "open":
        raise ValueError("No open proposal on this skill.")
    if fix["action"] == "retire":
        rule.status = "retired"
    else:
        then = dict(rule.then or {})
        if fix.get("value"):
            then["value"] = fix["value"]
        rule.then = then
        rule.party_name = fix.get("party_name", rule.party_name or "")
        if fix.get("plain"):
            rule.plain = fix["plain"]
        rule.status = "draft"
        rule.tested_at, rule.test_result = None, None
    rule.proposal = {**fix, "status": "used", "decided_by": by, "decided_at": datetime.now(timezone.utc).isoformat()}
    db.commit()


def dismiss(db: Session, rule, *, by: str) -> None:
    fix = rule.proposal or {}
    rule.proposal = {**fix, "status": "dismissed", "decided_by": by, "decided_at": datetime.now(timezone.utc).isoformat()}
    db.commit()
