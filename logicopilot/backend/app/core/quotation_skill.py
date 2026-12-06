"""Quotation skill (self-healing level 3, 2026-12-06): learn which quotation names actually work in
the ERP, per branch, from Cargora's own jobs - and stop a job early instead of letting the robot get
stuck on the ERP's quotation screen.

Learned from the jobs themselves (no table, no robot change): for each Excel-entry template with a
ready ERP script, every job of the last LOOKBACK_DAYS gives (branch, quotation name) and its outcome:
  worked - the job went into the ERP (it has its ERP job number)
  failed - it failed with failure code "quotation_not_found" (app/core/failure_codes.py)
The quotation box is the one the template's ERP script uses ("Erp Quotation name" or "Quotation
Name") - or, when the ERP picks the quotation itself and the script names none, the one the
template's jobs fill; the branch is the script's branch field (one branch when it has none).

Two uses:
  check()   - before sending (erp_rules.pre_check), only for templates switched on
              (erp_column_rules["_quotation_check"], ERP Field Configuration): an EMPTY quotation, or
              a name that has never worked at this branch and failed there before, stops the job with
              what to do (and the name that works there, when there is one).
  suggest() - a failed spelling with exactly one working name of the same start at the same branch
              ("Federal Express" -> "FedEx") becomes a SUGGESTED value fix (Level 3 list); the SaaS
              Admin approves it before anything changes.
"""
from __future__ import annotations

import re
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

LOOKBACK_DAYS = 90
SWITCH_KEY = "_quotation_check"
QUOTATION_LABELS = ("Erp Quotation name", "Quotation Name")
_CACHE_SECONDS = 600
_cache: dict[str, tuple[float, dict]] = {}


def _squash(v) -> str:
    return re.sub(r"[^a-z0-9]", "", str(v or "").lower())


def _script_for(db, group):
    from app.models.erp_script import ErpScript

    return next((s for s in db.query(ErpScript).filter(ErpScript.tenant_id == group.tenant_id,
                                                       ErpScript.status == "ready").all()
                 if group.id in (s.template_ids or [])), None)


def labels_for(db, group) -> tuple[str | None, str | None]:
    """(quotation box, branch box) the template's ERP script uses; (None, None) = no quotation step."""
    from app.core.erp_ui_fields import script_labels

    script = _script_for(db, group)
    if script is None:
        return None, None
    used = script_labels(script.steps, script.branch_field)
    quot = next((q for q in QUOTATION_LABELS if q in used), None)
    if quot is None:
        # The ERP may pick the quotation itself (4S: the script's quotation steps are off and no
        # Excel column carries it) - then learn on the quotation box the template's jobs fill.
        from app.models.job import Job, JobFieldValue

        for q in QUOTATION_LABELS:
            if db.query(JobFieldValue.id).join(Job, Job.id == JobFieldValue.job_id).filter(
                    Job.group_id == group.id, JobFieldValue.label_name == q).first():
                quot = q
                break
    return quot, (script.branch_field or "").strip() or None


def switched_on(group) -> bool:
    return bool((getattr(group, "erp_column_rules", None) or {}).get(SWITCH_KEY))


def stats(db, group, *, fresh: bool = False) -> dict:
    """{"quotation": label, "branch": label, "rows": {(branch_key, quot_key): {"name", "branch",
    "worked", "failed"}}} learned from the template's jobs (cached 10 minutes)."""
    hit = _cache.get(group.id)
    if hit and not fresh and time.time() - hit[0] < _CACHE_SECONDS:
        return hit[1]
    from app.models.job import Job, JobFieldValue

    quot, branch = labels_for(db, group)
    out: dict = {"quotation": quot, "branch": branch, "rows": {}}
    if quot:
        since = datetime.now(timezone.utc) - timedelta(days=LOOKBACK_DAYS)
        jobs = {j.id: j for j in db.query(Job).filter(Job.group_id == group.id, Job.created_at >= since).all()}
        vals: dict[str, dict[str, str]] = defaultdict(dict)
        wanted = [quot] + ([branch] if branch else [])
        for fv in db.query(JobFieldValue).filter(JobFieldValue.job_id.in_(list(jobs) or [""]),
                                                 JobFieldValue.label_name.in_(wanted),
                                                 JobFieldValue.row_index.is_(None)).all():
            v = (fv.corrected_value if fv.corrected_value not in (None, "") else fv.extracted_value) or ""
            if v.strip():
                vals[fv.job_id][fv.label_name] = v.strip()
        rows: dict = {}
        for jid, j in jobs.items():
            name = vals[jid].get(quot, "")
            captured = (j.erp_captured or {}).get("ERP_Job_No")
            worked = "/" in str((captured.get("value") if isinstance(captured, dict) else captured) or "")
            failed = j.failure_code == "quotation_not_found"
            if not name or not (worked or failed):
                continue
            b = vals[jid].get(branch, "") if branch else ""
            r = rows.setdefault((_squash(b), _squash(name)), {"name": name, "branch": b, "worked": 0, "failed": 0})
            r["worked" if worked else "failed"] += 1
        out["rows"] = rows
    _cache[group.id] = (time.time(), out)
    return out


def _working_names(st: dict, branch_key: str) -> list[dict]:
    return [r for (b, _q), r in st["rows"].items() if b == branch_key and r["worked"] > 0]


def _same_start(a: str, b: str) -> bool:
    a, b = _squash(a), _squash(b)
    return len(a) >= 3 and len(b) >= 3 and a[:3] == b[:3]


def check(db, job, group, values: dict) -> dict | None:
    """A problem for the pre-send card, or None. Only for templates switched on."""
    if not switched_on(group):
        return None
    st = stats(db, group)
    quot, branch = st["quotation"], st["branch"]
    if not quot:
        return None
    name = str(values.get(quot) or "").strip()
    b = str(values.get(branch) or "").strip() if branch else ""
    if not name:
        return {"field": quot, "value": "", "message": f"{quot} is empty - the ERP needs a quotation for this job."}
    r = st["rows"].get((_squash(b), _squash(name)))
    if not r or r["worked"] > 0 or r["failed"] == 0:
        return None                                       # worked before, or no history: let it go
    good = [w["name"] for w in _working_names(st, _squash(b)) if _same_start(w["name"], name)]
    where = f" at {b}" if b else ""
    msg = (f"The ERP found no approved quotation '{name}'{where} the last {r['failed']} time(s). "
           + (f"'{good[0]}' works{where} - use that, or " if good else "")
           + "check / approve the quotation in the ERP, then submit.")
    return {"field": quot, "value": name, "message": msg, "suggest": good[0] if good else ""}


def problem_item(db, job, problem: dict) -> dict:
    """The pre-check card item for a quotation problem (same shape as erp_rejection.build_items)."""
    from app.models.job import JobFieldValue

    ids = [fv.id for fv in db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id,
                                                          JobFieldValue.label_name == problem["field"],
                                                          JobFieldValue.row_index.is_(None)).all()]
    return {"field": problem["field"], "display": problem["field"], "erp_columns": [], "sheet": "", "places": [],
            "sent": [problem["value"]] if problem["value"] else [], "rules": [problem["message"]],
            "fixable": bool(ids), "support_reason": None if ids else "There is no box for the quotation on this job.",
            "support_action": None, "field_value_ids": ids, "where": "", "needs": problem["message"],
            "example": problem.get("suggest") or "", "suggest": problem.get("suggest") or ""}


def suggest(db) -> int:
    """Failed spellings with exactly one working name of the same start at the same branch ->
    suggested value fixes (Level 3), across every template with a quotation step."""
    from app.core.value_fixes import norm
    from app.models.template_group import TemplateGroup
    from app.models.value_fix import ValueFix

    made = 0
    for g in db.query(TemplateGroup).filter(TemplateGroup.entry_mode == "excel").all():
        st = stats(db, g, fresh=True)
        if not st["quotation"]:
            continue
        for (bkey, _q), r in st["rows"].items():
            if r["worked"] or not r["failed"]:
                continue
            good = [w for w in _working_names(st, bkey) if _same_start(w["name"], r["name"])]
            if len(good) != 1:
                continue
            exists = db.query(ValueFix.id).filter_by(group_id=g.id, field_label=st["quotation"],
                                                     from_norm=norm(r["name"])[:255]).first()
            if exists:
                continue
            db.add(ValueFix(tenant_id=g.tenant_id, group_id=g.id, field_label=st["quotation"],
                            from_value=r["name"][:255], from_norm=norm(r["name"])[:255], to_value=good[0]["name"][:255],
                            source="quotation",
                            note=(f"Quotation skill: '{r['name']}' failed {r['failed']} time(s)"
                                  f"{' at ' + r['branch'] if r['branch'] else ''}; '{good[0]['name']}' went in "
                                  f"{good[0]['worked']} time(s) there.")))
            made += 1
    if made:
        db.commit()
    return made
