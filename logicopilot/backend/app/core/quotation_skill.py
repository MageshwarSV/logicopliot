"""Quotation skill (self-healing level 3, 2026-12-06): the ERP picks a job's quotation from the ERP
importer and its branch code (4S, Live IMPEX: the "ERP Importer Name" + "ERP Importer Address /
Branch Code" boxes the Excel carries). Cargora learns, from its own jobs, which importer + branch code
pairs actually went into the ERP - and stops a job early instead of the robot getting stuck on the
ERP's quotation screen.

Learned from the jobs themselves (no table, no robot change): every job of the template in the last
LOOKBACK_DAYS gives (importer, branch code) and its outcome -
  worked - the job went into the ERP (it has its ERP job number)
  failed - it failed with failure code "quotation_not_found" (app/core/failure_codes.py)

check() - before sending (erp_rules.pre_check), only for templates switched on
(erp_column_rules["_quotation_check"], ERP Field Configuration > Quotation check): an EMPTY importer
or branch code, or a pair that has never gone in and failed before, stops the job with what to do -
naming the branch code(s) that did go in for that importer. A pair that worked before, or one with
no history, always passes. Nothing is changed on the job: a branch code is right for one importer
only, so it is a hint for the operator, never an automatic fix.
"""
from __future__ import annotations

import re
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

LOOKBACK_DAYS = 90
SWITCH_KEY = "_quotation_check"
# The boxes the ERP's quotation follows (the screen calls the first one "ERP Importer Name").
IMPORTER_LABELS = ("ERP Consignee Name", "ERP Importer Name")
BRANCH_LABELS = ("ERP Importer Address / Branch Code",)
_CACHE_SECONDS = 600
_cache: dict[str, tuple[float, dict]] = {}


def _squash(v) -> str:
    return re.sub(r"[^a-z0-9]", "", str(v or "").lower())


def _first_filled(db, group, labels) -> str | None:
    from app.models.job import Job, JobFieldValue

    for lab in labels:
        if db.query(JobFieldValue.id).join(Job, Job.id == JobFieldValue.job_id).filter(
                Job.group_id == group.id, JobFieldValue.label_name == lab).first():
            return lab
    return None


def labels_for(db, group) -> tuple[str | None, str | None]:
    """(importer box, branch-code box) this template's jobs use; (None, None) when it has none."""
    imp = _first_filled(db, group, IMPORTER_LABELS)
    br = _first_filled(db, group, BRANCH_LABELS) if imp else None
    return (imp, br) if imp and br else (None, None)


def switched_on(group) -> bool:
    return bool((getattr(group, "erp_column_rules", None) or {}).get(SWITCH_KEY))


def stats(db, group, *, fresh: bool = False) -> dict:
    """{"importer": label, "branch": label, "rows": {(importer_key, branch_key): {"importer",
    "branch", "worked", "failed"}}} learned from the template's jobs (cached 10 minutes)."""
    hit = _cache.get(group.id)
    if hit and not fresh and time.time() - hit[0] < _CACHE_SECONDS:
        return hit[1]
    from app.models.job import Job, JobFieldValue

    imp, br = labels_for(db, group)
    out: dict = {"importer": imp, "branch": br, "rows": {}}
    if imp:
        since = datetime.now(timezone.utc) - timedelta(days=LOOKBACK_DAYS)
        jobs = {j.id: j for j in db.query(Job).filter(Job.group_id == group.id, Job.created_at >= since).all()}
        vals: dict[str, dict[str, str]] = defaultdict(dict)
        for fv in db.query(JobFieldValue).filter(JobFieldValue.job_id.in_(list(jobs) or [""]),
                                                 JobFieldValue.label_name.in_([imp, br]),
                                                 JobFieldValue.row_index.is_(None)).all():
            v = (fv.corrected_value if fv.corrected_value not in (None, "") else fv.extracted_value) or ""
            if v.strip():
                vals[fv.job_id][fv.label_name] = v.strip()
        rows: dict = {}
        for jid, j in jobs.items():
            name, code = vals[jid].get(imp, ""), vals[jid].get(br, "")
            captured = (j.erp_captured or {}).get("ERP_Job_No")
            worked = "/" in str((captured.get("value") if isinstance(captured, dict) else captured) or "")
            failed = j.failure_code == "quotation_not_found"
            if not name or not (worked or failed):
                continue
            r = rows.setdefault((_squash(name), _squash(code)), {"importer": name, "branch": code, "worked": 0, "failed": 0})
            r["worked" if worked else "failed"] += 1
        out["rows"] = rows
    _cache[group.id] = (time.time(), out)
    return out


def working_branches(st: dict, importer: str) -> list[str]:
    """Branch codes that went into the ERP for this importer, most used first."""
    key = _squash(importer)
    good = [r for (i, _b), r in st["rows"].items() if i == key and r["worked"] > 0]
    return [r["branch"] for r in sorted(good, key=lambda r: -r["worked"]) if r["branch"]]


def check(db, job, group, values: dict) -> dict | None:
    """A problem for the pre-send card, or None. Only for templates switched on."""
    if not switched_on(group):
        return None
    st = stats(db, group)
    imp, br = st["importer"], st["branch"]
    if not imp:
        return None
    name = str(values.get(imp) or "").strip()
    code = str(values.get(br) or "").strip()
    if not name:
        return {"field": imp, "value": "", "message": "The ERP importer is empty - the ERP picks the quotation from it. "
                                                      "Choose the ERP importer, then submit."}
    if not code:
        good = working_branches(st, name)
        return {"field": br, "value": "", "message": "The ERP branch code is empty - the ERP picks the quotation from the "
                "importer and its branch." + (f" {name} has gone in with: {', '.join(good[:3])}." if good else ""),
                "suggest": good[0] if good else ""}
    r = st["rows"].get((_squash(name), _squash(code)))
    if not r or r["worked"] > 0 or r["failed"] == 0:
        return None                                       # worked before, or no history: let it go
    good = working_branches(st, name)
    msg = (f"The ERP found no approved quotation for {name} with branch '{code}' the last {r['failed']} time(s). "
           + (f"It has gone in with branch {', '.join(good[:3])} - choose that, or " if good else "")
           + "check / approve the quotation in the ERP, then submit.")
    return {"field": br, "value": code, "message": msg, "suggest": good[0] if good else ""}


def problem_item(db, job, problem: dict) -> dict:
    """The pre-check card item for a quotation problem (same shape as erp_rejection.build_items)."""
    from app.models.job import JobFieldValue

    ids = [fv.id for fv in db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id,
                                                          JobFieldValue.label_name == problem["field"],
                                                          JobFieldValue.row_index.is_(None)).all()]
    return {"field": problem["field"], "display": problem["field"], "erp_columns": [], "sheet": "", "places": [],
            "sent": [problem["value"]] if problem["value"] else [], "rules": [problem["message"]],
            "fixable": bool(ids), "support_reason": None if ids else "There is no box for this on the job.",
            "support_action": None, "field_value_ids": ids, "where": "", "needs": problem["message"],
            "example": problem.get("suggest") or "", "suggest": problem.get("suggest") or ""}


def suggest(db) -> int:
    """No automatic value fixes (a branch code is right for one importer only). Clears the earlier
    "quotation" suggestions that were learned on Quotation Name, which does not drive the quotation."""
    from app.models.value_fix import ValueFix

    n = db.query(ValueFix).filter(ValueFix.source == "quotation", ValueFix.status == "suggested").delete()
    if n:
        db.commit()
    return 0
