"""Skill Studio / self-learning ERP, phase 7 (2026-12-04): approved skills on real jobs.

7.1 PREVIEW (every customer, no effect): when the ERP's final data is compared (compare_job), each
    approved skill that applies to the job is checked - would it have been right? One
    SkillJobCheck per (skill, job): what Cargora sent, what the skill says, what the ERP ended with,
    verdict "right" / "wrong".
7.2 APPLY (only a customer the Cargora team switched on - Tenant.skills_apply_enabled for created skills,
    Tenant.skills_apply_learned_enabled for Cargora-learned ones): when the ERP
    Excel is built, an approved skill sets its field's value IN THE WORKBOOK ONLY - the job keeps what
    was read, like Auto ERP's fills. A value the operator corrected by hand is never overridden.
7.3 WATCH: a skill whose last WATCH_LAST verdicts hold fewer than SKILL_MIN_ACCURACY right (with at
    least SKILL_MIN_CHECKS of them) is PAUSED - no longer applied until a person approves it again.

Which skills: status approved (paused ones are still previewed, never applied), applies in Cargora,
a value to set ("default_value" with no extra conditions), on a job-level field; scope matched with
app/core/skill_scope.py (tenant, stream, direction / mode, importer) and the template when it names
one. When two skills set the same field, the most specific wins (skill_scope.specificity).
Skills with conditions (when) or for item lines are left for later (judgement / AI skills).

ONLY WHEN EMPTY (2026-12-05): a skill whose then holds only_if_empty=True fills the field only when
the documents left it empty - a value read from the documents is kept, and such a job is not
judged for that skill. Without it (the default) the skill's value is used always.
The client a skill is limited to (party_name) is the job's importer, or on an export job its
exporter (app/core/skill_party.py)."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core import skill_scope

logger = logging.getLogger(__name__)

WATCH_LAST = 10
SKILL_MIN_CHECKS = 5
SKILL_MIN_ACCURACY = 0.8


def _key(v) -> str:
    """Numbers as numbers, text without case or extra spaces (as the ERP compare does)."""
    t = " ".join(str(v or "").split())
    try:
        return repr(float(t.replace(",", "")))
    except ValueError:
        return t.upper()


def _importer_matches(rule_importer: str, job_importer: str) -> bool:
    from app.core.auto_erp_match import norm_company

    if not rule_importer:
        return True
    from app.core.skill_party import client_key

    want, have = norm_company(rule_importer), norm_company(job_importer or "")
    if want and have and (want in have or have in want):
        return True
    ck = client_key(rule_importer)                 # another spelling of the same client ((I) PVT LTD / (INDIA) PRIVATE LIMITED)
    return bool(ck) and ck == client_key(job_importer or "")


def only_if_empty(rule) -> bool:
    return bool((rule.then or {}).get("only_if_empty"))


def origin(rule) -> str:
    """"learned" (Cargora suggested it from ERP corrections) or "created" (a person taught it)."""
    from app.core.erp_learning_suggest import LEARNED_BY

    return "learned" if (rule.taught_by_name or "") == LEARNED_BY else "created"


def allowed_kinds(tenant) -> set[str]:
    """The kinds of skill this customer is switched on for."""
    if tenant is None:
        return set()
    return ({"created"} if getattr(tenant, "skills_apply_enabled", False) else set()) | \
        ({"learned"} if getattr(tenant, "skills_apply_learned_enabled", False) else set())


def skills_for_job(db: Session, job, *, statuses: tuple[str, ...] = ("approved",), importer: str | None = None,
                   kinds: set[str] | None = None) -> dict:
    """job_field -> the one skill that sets it on this job (the most specific). kinds: only these
    kinds of skill ("created" / "learned"); None = both."""
    from app.core import skill_party
    from app.models.skill import SkillRule
    from app.models.template_group import TemplateGroup

    grp = db.get(TemplateGroup, job.group_id) if job.group_id else None
    stream = (grp.mode if grp else "") or ""
    rules = (db.query(SkillRule).filter(SkillRule.status.in_(statuses), SkillRule.active.is_(True),
                                        SkillRule.applies_in == "cargora",
                                        SkillRule.rule_type == "default_value", SkillRule.job_field != "")
             .filter((SkillRule.tenant_id.is_(None)) | (SkillRule.tenant_id == job.tenant_id)).all())
    if importer is None and any(r.party_name for r in rules):
        importer = skill_party.job_party(db, job, stream)
    best: dict[str, object] = {}
    for r in rules:
        value = str((r.then or {}).get("value") or "").strip()
        if not value or (r.when or []):
            continue
        if kinds is not None and origin(r) not in kinds:
            continue
        if r.template_id and r.template_id != job.group_id:
            continue
        if not skill_scope.applies(r, tenant_id=job.tenant_id, stream=stream, importer=r.party_name or ""):
            continue                                  # tenant / direction / mode (importer below)
        if not _importer_matches(r.party_name or "", importer or ""):
            continue
        cur = best.get(r.job_field)
        if cur is None or (skill_scope.specificity(r), -(r.priority or 100)) > (skill_scope.specificity(cur), -(cur.priority or 100)):
            best[r.job_field] = r
    return best


def apply_to_values(db: Session, job, values: dict) -> list[str]:
    """7.2 - called while the ERP Excel is built. Changes `values` (the workbook's) in place for a
    customer that is switched on; returns what it set ("Insurance Rate (%): 1.125 -> 0.018"). The job's
    own values are not touched. Records each use (SkillJobCheck, applied) in the caller's session."""
    from app.models.job import JobFieldValue
    from app.models.skill import SkillJobCheck
    from app.models.tenant import Tenant

    kinds = allowed_kinds(db.get(Tenant, job.tenant_id))
    if not kinds:
        return []
    skills = skills_for_job(db, job, kinds=kinds)
    if not skills:
        return []
    by_hand = {fv.label_name for fv in db.query(JobFieldValue.label_name).filter(
        JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None), JobFieldValue.corrected_value.isnot(None))}
    done: list[str] = []
    for field, r in skills.items():
        if field in by_hand or field not in values:
            continue                                  # the operator decided / not on this workbook
        want = str(r.then.get("value")).strip()
        before = str(values.get(field) or "")
        if only_if_empty(r) and before.strip():
            continue                                  # the documents gave a value: kept
        row = db.query(SkillJobCheck).filter(SkillJobCheck.rule_id == r.id, SkillJobCheck.job_id == job.id).first()
        if row is None:
            row = SkillJobCheck(tenant_id=job.tenant_id, rule_id=r.id, job_id=job.id, job_reference=job.reference or "",
                                job_field=field)
            db.add(row)
        row.before_value, row.skill_value, row.applied = before, want, True
        if _key(before) != _key(want):
            values[field] = want
            done.append(f"{r.job_field_display or field}: {before or '(empty)'} -> {want}")
    db.flush()
    return done


def check_job(db: Session, job, sent: dict, final: dict) -> dict:
    """7.1 - with the job's SENT and FINAL job-level values: was each skill right? Approved and paused
    skills are checked (a paused one can earn its way back with the numbers). Then 7.3 watch."""
    from app.models.skill import SkillJobCheck

    skills = skills_for_job(db, job, statuses=("approved", "paused"))
    now = datetime.now(timezone.utc)
    out = {"right": 0, "wrong": 0, "no_final": 0, "paused": []}
    for field, r in skills.items():
        fin = str(final.get(field, "") or "").strip()
        row = db.query(SkillJobCheck).filter(SkillJobCheck.rule_id == r.id, SkillJobCheck.job_id == job.id).first()
        if row is None:
            row = SkillJobCheck(tenant_id=job.tenant_id, rule_id=r.id, job_id=job.id, job_reference=job.reference or "",
                                job_field=field, before_value=str(sent.get(field, "") or ""), applied=False)
            db.add(row)
        row.skill_value = str(r.then.get("value")).strip()
        row.final_value = fin
        from_docs = row.before_value if row.applied else str(sent.get(field, "") or "")
        if only_if_empty(r) and (from_docs or "").strip():
            row.verdict = ""                         # the documents' value was kept: not this skill's job
            out["no_final"] += 1
            continue
        if not fin:
            row.verdict = ""                         # the ERP left it empty: nothing to judge
            out["no_final"] += 1
            continue
        row.verdict = "right" if _key(fin) == _key(row.skill_value) else "wrong"
        row.checked_at = now
        out[row.verdict] += 1
    db.flush()
    out["paused"] = watch(db, [r.id for r in skills.values()])
    return out


def watch(db: Session, rule_ids: list[str]) -> list[str]:
    """7.3 - pause an approved skill the ERP's final values keep disagreeing with."""
    from app.models.skill import SkillJobCheck, SkillRule

    paused = []
    for rid in rule_ids:
        r = db.get(SkillRule, rid)
        if r is None or r.status != "approved":
            continue
        last = [v for (v,) in db.query(SkillJobCheck.verdict).filter(SkillJobCheck.rule_id == rid, SkillJobCheck.verdict != "")
                .order_by(SkillJobCheck.checked_at.desc()).limit(WATCH_LAST).all()]
        if len(last) >= SKILL_MIN_CHECKS and last.count("right") / len(last) < SKILL_MIN_ACCURACY:
            r.status = "paused"
            paused.append(rid)
            logger.warning("skill %s paused: right on %d of its last %d jobs", rid, last.count("right"), len(last))
    return paused


def stats(db: Session, rule_ids: list[str] | None = None) -> dict[str, dict]:
    """rule_id -> {"right", "wrong", "waiting", "applied", "jobs", "last_at"} for Skill Studio and the
    customer's Live Skills: jobs = jobs the skill was checked / used on, last_at = the latest one (ISO)."""
    from sqlalchemy import func

    from app.models.skill import SkillJobCheck

    q = db.query(SkillJobCheck.rule_id, SkillJobCheck.verdict, SkillJobCheck.applied, func.count())
    if rule_ids is not None:
        q = q.filter(SkillJobCheck.rule_id.in_(rule_ids))
    out: dict[str, dict] = {}
    for rid, verdict, applied, n in q.group_by(SkillJobCheck.rule_id, SkillJobCheck.verdict, SkillJobCheck.applied).all():
        s = out.setdefault(rid, {"right": 0, "wrong": 0, "waiting": 0, "applied": 0})
        s[verdict if verdict in ("right", "wrong") else "waiting"] += n
        if applied:
            s["applied"] += n
        s["jobs"] = s.get("jobs", 0) + n
    last = db.query(SkillJobCheck.rule_id, func.max(SkillJobCheck.created_at))
    if rule_ids is not None:
        last = last.filter(SkillJobCheck.rule_id.in_(rule_ids))
    for rid, at in last.group_by(SkillJobCheck.rule_id).all():
        if rid in out:
            out[rid]["last_at"] = at.isoformat() if at else None
    return out
