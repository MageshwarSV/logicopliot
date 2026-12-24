"""Job actions - ERP scripts offered as buttons on finished jobs ("Get checklist").

See app/core/job_actions.py. Listed on the job screen for the job's template; pressing one runs
it in the background on the job's branch login, and any file it downloads is kept with the job.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core import job_actions
from app.core.deps import TenantScope, get_db, get_tenant_scope, require_role, require_write_access
from app.models.user import ADMIN, GK2, MANAGER, OPERATOR, SUPER_ADMIN, TENANT_ADMIN, User

router = APIRouter(tags=["job actions"])


def _job(db: Session, job_id: str, scope: TenantScope, user: User):
    from app.api.v1.jobs import _load_job

    return _load_job(db, job_id, scope, user)


def _has_erp_job(job) -> bool:
    item = (job.erp_captured or {}).get("ERP_Job_No")
    value = item.get("value") if isinstance(item, dict) else item
    return bool(str(value or "").strip())


@router.get("/jobs/{job_id}/erp-actions")
def list_actions(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
) -> list[dict]:
    """The action buttons for this job, each with its last run (running / done / failed)."""
    job = _job(db, job_id, scope, user)
    cap = job.erp_captured or {}
    out = []
    for s in job_actions.actions_for(db, job):
        st = cap.get(job_actions.state_key(s.id)) or {}
        # The files this action's download steps have already put on the job - the screen
        # offers "Download <name>" instead of the action once they are there.
        files = []
        for step in s.steps or []:
            name = str(step.get("capture_as") or "").strip() if step.get("action") == "download" else ""
            item = cap.get(name) if name else None
            if isinstance(item, dict) and item.get("file"):
                files.append({"label": name, "file": item["file"]})
        out.append({
            "files": files,
            "script_id": s.id, "label": s.action_label.strip(),
            # Sends the job's Excel again into its ERP job: the button stays beside its files.
            "resubmit": job_actions.sends_excel(s),
            "erp_job_no": str((cap.get("ERP_Job_No") or {}).get("value") or "")
            if isinstance(cap.get("ERP_Job_No"), dict) else str(cap.get("ERP_Job_No") or ""),
            # Only once the job is in the ERP: an action opens the job there by its number.
            "available": _has_erp_job(job),
            "state": st.get("value") if isinstance(st, dict) else None,
            "note": st.get("description") if isinstance(st, dict) else None,
            "at": st.get("at") if isinstance(st, dict) else None,
        })
    return out


@router.post("/jobs/{job_id}/erp-actions/{script_id}", status_code=status.HTTP_202_ACCEPTED)
def run_action(
    job_id: str,
    script_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2)),
) -> dict:
    job = _job(db, job_id, scope, user)
    script = next((s for s in job_actions.actions_for(db, job) if s.id == script_id), None)
    if script is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This action is not offered on this job.")
    if not _has_erp_job(job):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="This job has no ERP job number yet - it must be in the ERP first.")
    if job_actions.is_running(job, script_id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"{script.action_label} is already running.")
    job_actions._set_state(db, job, script_id, "running")
    job_actions.enqueue(job_id, script_id)
    return {"state": "running"}
