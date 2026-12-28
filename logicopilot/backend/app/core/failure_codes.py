"""Self-healing level 2 (2026-12-06): a code for every ERP failure, and a safe retry of the
temporary ones.

The code is read from what the run already wrote on the job (erp_reason, erp_diagnosis) - the
robot (browser.py) is not changed. Two kinds:

  TEMPORARY - something passing went wrong (a login dropped, the server restarted, a pop-up, the
              robot stuck with no message, a timeout). Retried by itself, at most MAX_RETRIES times
              (after RETRY_AFTER), only for customers switched on, and only when it is certain the
              job is NOT already in the ERP: no ERP job number on the job, and no row of the ERP job
              register (Productivity & Growth) matched to it.
  PERSON    - the data or the setup is wrong (the ERP refused a value, the quotation was not found,
              the entry was empty, no login set up, the success check never came through ...).
              Never retried: the job shows the code and what to fix.

The retry is exactly the desk's own Retry (jobs._finalize_job_approval) - same pre-flight checks.
Every retry is written to Production Support's activity log (kind "auto_retry").
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)

MAX_RETRIES = 2
RETRY_AFTER = (timedelta(minutes=2), timedelta(minutes=10))
LOOKBACK = timedelta(days=60)
KIND = "auto_retry"

# code -> (label, temporary?, what a person should do)
CODES: dict[str, tuple[str, bool, str]] = {
    "value_rejected": ("ERP refused a value", False, "Correct the value(s) the ERP names on the job, then press Retry."),
    "empty_entry": ("ERP entry stayed empty", False, "The ERP created the entry but took no data - check the Excel / template mapping, then Retry."),
    "record_exists": ("Already in the ERP", False, "The ERP says the record already exists - check the ERP; do not run it again."),
    "duplicate_shipment": ("Same shipment already in the ERP", False, "Cargora stopped it: another job of this customer with the same house bill is already in the ERP. Delete this job, or have a Tenant Admin allow it if it really is a separate shipment."),
    "importer_branch_unclear": ("Importer branch not found on the papers", False, "Cargora did not send it: the importer has several branches in the ERP and the papers do not show which one. Choose the ERP Importer Address / Branch Code on the job, then press Retry."),
    "quotation_not_found": ("Quotation not found", False, "No approved quotation matched - check the quotation number / organisation in the ERP, then Retry."),
    "mandatory_missing": ("Mandatory value missing", False, "Fill the mandatory box the ERP asked for, then Retry."),
    "credit_limit": ("Credit limit", False, "The client is over its credit limit in the ERP - sort it out in the ERP, then Retry."),
    "no_login_setup": ("No ERP login for the branch", False, "Add the branch login under ERP Scripts > Branch logins, then Retry."),
    "excel_build": ("Excel could not be built", False, "The import spreadsheet failed - check the template's Excel settings, then Retry."),
    "not_confirmed": ("Success not confirmed", False, "The entry may have been saved - check the ERP before running it again."),
    "stopped_by_hand": ("Stopped by hand", False, "Someone stopped it - check the ERP, then Retry if it is not there."),
    "login_dropped": ("ERP login dropped", True, "Retried automatically; if it keeps failing, check the branch login."),
    "interrupted": ("Server restarted mid-entry", True, "Retried automatically."),
    "popup": ("ERP pop-up blocked the robot", True, "Retried automatically; if it repeats, tell the ERP script owner which pop-up."),
    "timeout": ("ERP too slow / timed out", True, "Retried automatically."),
    "robot_stuck": ("Robot stuck, no message", True, "Retried automatically; if it repeats, check the screenshot against the ERP."),
    "other": ("Other", False, "Read the reason on the job."),
}

# Ordered: the first match decides. (regex on reason, regex on diagnosis or None, code)
_RULES: list[tuple[str, str | None, str]] = [
    (r"same shipment already in the erp", None, "duplicate_shipment"),
    (r"importer branch not found on the papers", None, "importer_branch_unclear"),
    (r"already exists|form is locked", None, "record_exists"),
    (r"would not accept this entry|didn.t accept this entry|invalid data found", None, "value_rejected"),
    (r"nothing went into it", None, "empty_entry"),
    (r"no erp login is set up", None, "no_login_setup"),
    (r"spreadsheet could not be built", None, "excel_build"),
    (r"credit limit", None, "credit_limit"),
    (r"mandatory|is required", None, "mandatory_missing"),
    (r"success check .* never came through", None, "not_confirmed"),
    (r"stopped by hand", None, "stopped_by_hand"),
    (r"login (had )?dropped|session (expired|lost)|logged out", None, "login_dropped"),
    (r"server restarted|stopped automatically|not running any more|parked browser was released", None, "interrupted"),
    (r"timed? ?out|too slow", None, "timeout"),
    (r"web-entry got stuck", r"quotation", "quotation_not_found"),
    (r"web-entry got stuck", r"warn|alert|pop-?up|dialog|being modified|confirm", "popup"),
    (r"web-entry got stuck|stopped accepting data", None, "robot_stuck"),
]


def classify(reason: str | None, diagnosis: object = None) -> str:
    r = (reason or "").lower()
    d = str(diagnosis or "").lower()
    if not r.strip():
        return "other"
    for rr, dr, code in _RULES:
        if re.search(rr, r) and (dr is None or re.search(dr, d)):
            return code
    return "other"


# A NUMBER per code (added 2026-12-07 at the user's request), HTTP-style: the hundreds say WHERE
# the problem is, so a person knows whose turn it is from the number alone.
GROUPS: dict[int, str] = {
    100: "Job data in Cargora - fix the values on the job",
    200: "Data inside the ERP - fix it in the ERP",
    300: "ERP login / setup",
    400: "Robot on the ERP screen",
    500: "Cargora server",
    600: "Person action",
    900: "Unknown",
}
NUMBERS: dict[str, int] = {
    "value_rejected": 101, "mandatory_missing": 102, "empty_entry": 103, "excel_build": 104,
    "importer_branch_unclear": 105,
    "quotation_not_found": 201, "credit_limit": 202, "record_exists": 203, "duplicate_shipment": 204,
    "no_login_setup": 301, "login_dropped": 302,
    "popup": 401, "robot_stuck": 402, "timeout": 403, "not_confirmed": 404,
    "interrupted": 501,
    "stopped_by_hand": 601,
    "other": 900,
}


def number(code: str | None) -> int:
    return NUMBERS.get(code or "other", 900)


def group(code: str | None) -> str:
    return GROUPS.get(number(code) // 100 * 100, GROUPS[900])


def catalogue() -> list[dict]:
    """Every code with its number, group, meaning and what to do - in number order."""
    return [{"number": number(c), "code": c, "group": group(c), "label": v[0], "temporary": v[1], "fix": v[2]}
            for c, v in sorted(CODES.items(), key=lambda kv: number(kv[0]))]


def label(code: str | None) -> str:
    return CODES.get(code or "other", CODES["other"])[0]


def is_temporary(code: str | None) -> bool:
    return CODES.get(code or "other", CODES["other"])[1]


def fix_text(code: str | None) -> str:
    return CODES.get(code or "other", CODES["other"])[2]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(d: datetime | None) -> datetime | None:
    return d.replace(tzinfo=timezone.utc) if d is not None and d.tzinfo is None else d


def failed_now(job) -> bool:
    """Is the job's ERP entry failed RIGHT NOW? erp_failed_at stays on a job that later went
    through, so it alone does not say so."""
    return job.gk2_status == "failed" or job.status == "failed"


def code_failed_jobs(db, now: datetime | None = None) -> int:
    """Give every currently failed job of the last LOOKBACK its code (again, when it failed again),
    and take the code off a job that has since gone through."""
    from app.models.job import Job

    now = now or _now()
    n = 0
    for j in db.query(Job).filter(Job.erp_failed_at.isnot(None), Job.erp_failed_at >= now - LOOKBACK).all():
        if not failed_now(j):
            if j.failure_code is not None:
                j.failure_code = None
                j.failure_code_at = None
                n += 1
            continue
        failed = _aware(j.erp_failed_at)
        if j.failure_code and j.failure_code_at and _aware(j.failure_code_at) >= failed:
            continue
        j.failure_code = classify(j.erp_reason, j.erp_diagnosis)
        j.failure_code_at = now
        n += 1
    if n:
        db.commit()
    return n


def retry_tenants(db) -> set[str]:
    from app.core.support_alerts import get_config

    return set(get_config(db).get("auto_retry_tenants") or [])


def _retries_since(db, job, since: datetime) -> int:
    from app.models.support_activity import SupportActivity

    return db.query(SupportActivity.id).filter(SupportActivity.kind == KIND, SupportActivity.job_id == job.id,
                                                 SupportActivity.created_at >= since).count()


def in_erp_already(db, job) -> bool:
    """Certain enough that the job is NOT in the ERP? False = safe to retry."""
    captured = (job.erp_captured or {}).get("ERP_Job_No")
    if "/" in str((captured.get("value") if isinstance(captured, dict) else captured) or ""):
        return True
    from app.models.erp_job_register import ErpJobRegister

    return db.query(ErpJobRegister.id).filter(ErpJobRegister.tenant_id == job.tenant_id,
                                              ErpJobRegister.cargora_job_id == job.id).first() is not None


def retry_temporary(db, now: datetime | None = None, *, submit=None) -> list[str]:
    """Retry failed GK2 / Auto ERP jobs whose failure is temporary. submit replaces the real
    retry (jobs._finalize_job_approval) in tests."""
    from app.models.job import Job
    from app.models.job_event import JobEvent
    from app.models.support_activity import SupportActivity

    now = now or _now()
    tenants = retry_tenants(db)
    if not tenants:
        return []
    if submit is None:
        from app.api.v1.jobs import _finalize_job_approval as submit
    done: list[str] = []
    for j in db.query(Job).filter(Job.tenant_id.in_(tenants), Job.gk2_status == "failed",
                                  Job.erp_failed_at.isnot(None), Job.erp_failed_at >= now - timedelta(days=2)).all():
        if not is_temporary(j.failure_code) or not (j.gk2_skipped or j.gk2_validation_approved):
            continue
        # count retries in this failure streak: since the job first failed in the last 2 days
        tries = _retries_since(db, j, now - timedelta(days=2))
        if tries >= MAX_RETRIES or now - _aware(j.erp_failed_at) < RETRY_AFTER[min(tries, len(RETRY_AFTER) - 1)]:
            continue
        if in_erp_already(db, j):
            continue
        try:
            submit(db, j)
        except Exception as exc:  # noqa: BLE001 - a pre-flight check refused: a person's turn
            db.rollback()
            logger.info("auto retry of %s refused: %s", j.reference, exc)
            continue
        db.add(JobEvent(tenant_id=j.tenant_id, job_id=j.id, status=j.status, stage="ERP Submission",
                        note=f"ERP entry retried automatically (temporary failure: {label(j.failure_code)}, try {tries + 1} of {MAX_RETRIES})"))
        db.add(SupportActivity(kind=KIND, tenant_id=j.tenant_id, job_id=j.id, outcome="retried",
                               text=f"{j.reference}: retried automatically - {label(j.failure_code)} (try {tries + 1} of {MAX_RETRIES})"))
        db.commit()
        done.append(f"retried {j.reference}")
    return done


def counts(db, days: int = 7, tenant_id: str | None = None) -> list[dict]:
    """Failures per code in the last `days` days, most first (Production Support)."""
    from sqlalchemy import func

    from app.models.job import Job

    q = db.query(Job.failure_code, func.count(Job.id)).filter(Job.erp_failed_at >= _now() - timedelta(days=days),
                                                             Job.failure_code.isnot(None),
                                                             (Job.gk2_status == "failed") | (Job.status == "failed"))
    if tenant_id:
        q = q.filter(Job.tenant_id == tenant_id)
    rows = q.group_by(Job.failure_code).all()
    return sorted(({"code": c, "number": number(c), "label": label(c), "temporary": is_temporary(c), "fix": fix_text(c), "count": n}
                   for c, n in rows), key=lambda x: -x["count"])
