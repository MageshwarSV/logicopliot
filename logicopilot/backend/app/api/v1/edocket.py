"""The E-Docket page's saved choices for one job (Job.edocket_state). The page saves as the
operator edits; Print pages renders the same saved docket in front of the documents."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.deps import TenantScope, get_db, get_tenant_scope, require_role, require_write_access
from app.models.user import ADMIN, GK2, MANAGER, OPERATOR, SUPER_ADMIN, TENANT_ADMIN, User

router = APIRouter(tags=["e-docket"])

MAX_STATE_BYTES = 200_000


class EDocketState(BaseModel):
    state: dict


def _source_email(db: Session, job_id: str) -> str | None:
    """Who sent the mail this job was made from - GATE-I's "Prepared By Mr./Mrs. (Email)".

    The gate block on the back of the Sea Import docket names the person the paperwork came
    in from, which for an email-pulled job is the address Cargora read it at. Stored by the
    puller as the bare address (parseaddr), e.g. "airimport@4slogistics.com".

    A job someone uploaded by hand has no such mail, and the box is simply left empty for them
    to write in - a guess there would put a name on a signed checklist that never sent it.
    """
    from app.models.email_seen import EmailSeen
    from app.models.pending_email import PendingEmail

    found = (db.query(EmailSeen.sender)
             .filter(EmailSeen.job_id == job_id, EmailSeen.sender.isnot(None))
             .order_by(EmailSeen.created_at.desc()).first())
    if found and found[0]:
        return found[0]
    # A mail that waited in the Pending tray before an operator pointed it at this job never
    # gets an email_seen row of its own, so ask there too.
    found = (db.query(PendingEmail.sender)
             .filter(PendingEmail.resolved_job_id == job_id, PendingEmail.sender.isnot(None))
             .order_by(PendingEmail.created_at.desc()).first())
    return found[0] if found and found[0] else None


@router.get("/jobs/{job_id}/edocket")
def get_edocket(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
) -> dict:
    from app.api.v1.jobs import _load_job

    job = _load_job(db, job_id, scope, user)
    saved = dict(job.edocket_state or {"state": None, "saved_at": None, "saved_by": None})
    # Not part of what the operator saved - read fresh each time, so a docket opened before the
    # mail was linked picks the sender up on its next open instead of staying blank for ever.
    saved["source_email"] = _source_email(db, job.id)
    return saved


@router.put("/jobs/{job_id}/edocket")
def save_edocket(
    job_id: str,
    body: EDocketState,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN, GK2)),
) -> dict:
    from app.api.v1.jobs import _load_job

    job = _load_job(db, job_id, scope, user)
    if len(json.dumps(body.state)) > MAX_STATE_BYTES:
        raise HTTPException(status_code=400, detail="The e-docket is too large to save.")
    job.edocket_state = {"state": body.state, "saved_at": datetime.now(timezone.utc).isoformat(),
                         "saved_by": user.full_name or user.email}
    db.commit()
    return job.edocket_state
