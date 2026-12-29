"""Resubmit to the ERP: send a job that is already in the ERP again, into the SAME ERP job.

Offered only where the job's own entry script says it can: the script carries an IF step testing
"ERP_Job_No has a value" (browser._if_condition_met, cond "has_value"). Its IF branch opens the
existing ERP job by that number and updates it with the job's Excel; its ELSE branch is the
ordinary "+ New" entry. A template whose script has no such IF never shows the button, and the
"already in the ERP" gate (duplicate_hbl.erp_block_reason) stays shut for it exactly as before.

Pressing Resubmit marks the job "allowed once" (RESUBMIT_TAG). The gate lets a marked job through
and the run takes the mark off as it starts, so one press is one run - never a standing pass.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

RESUBMIT_TAG = "resubmit_erp_once"
KEY = "ERP_Job_No"


def _steps(steps):
    for s in steps or []:
        if isinstance(s, dict):
            yield s
            yield from _steps(s.get("then_steps"))
            yield from _steps(s.get("else_steps"))


def script_can_resubmit(script) -> bool:
    """The script branches on the job's ERP job number: IF it has one, update that ERP job."""
    return script is not None and any(
        s.get("action") == "if_else" and (s.get("cond") or "") == "has_value"
        and (s.get("field_label") or "").strip() == KEY
        for s in _steps(script.steps))


def erp_job_no(job) -> str:
    """The ERP job number the entry read back - what the script's IF tests."""
    cap = (job.erp_captured or {}).get(KEY) if isinstance(job.erp_captured, dict) else None
    return str((cap.get("value") if isinstance(cap, dict) else cap) or "").strip()


def resubmit_script(db: Session, job):
    """The job's entry script, when it can resubmit this job; else None."""
    from app.core.erp_script_pick import script_for

    if not erp_job_no(job):
        return None
    try:
        script = script_for(db, job)
    except Exception:  # noqa: BLE001 - never break the job screen over this
        db.rollback()
        return None
    from app.core.erp_cell_update import script_updates_cells

    # Such a script changes only the cells corrected in Job Buddy; it has no whole Excel to send again.
    return script if script_can_resubmit(script) and not script_updates_cells(script) else None


def can_resubmit(db: Session, job) -> bool:
    return resubmit_script(db, job) is not None


def running(job) -> bool:
    return (job.gk2_status or "") in ("preparing_erp", "entering_erp")


def mark(job) -> None:
    tags = list(job.accepted_verifications or [])
    if RESUBMIT_TAG not in tags:
        tags.append(RESUBMIT_TAG)
    job.accepted_verifications = tags


def marked(job) -> bool:
    return RESUBMIT_TAG in (job.accepted_verifications or [])


def consume(job) -> bool:
    """Take the one-run mark off; True when it was there."""
    tags = list(job.accepted_verifications or [])
    if RESUBMIT_TAG not in tags:
        return False
    job.accepted_verifications = [t for t in tags if t != RESUBMIT_TAG]
    return True
