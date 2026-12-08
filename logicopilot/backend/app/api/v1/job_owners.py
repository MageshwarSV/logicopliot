"""Job owners: which operator owns an unowned job (auto-forwarded pre-alert) - app/core/job_owner.py.

Tenant Admin and Manager, their own company only.
  GET  /job-owners                  operators with their rule, the choices, and the unassigned jobs
  GET  /job-owners/clients          clients to pick from (?stream=...&q=...)
  GET  /job-owners/suggest          a starting rule per operator from the jobs they owned before
  PUT  /job-owners/{user_id}        save one operator's rule {clients, branches, streams}
  POST /job-owners/assign           give an unassigned job to an operator (and add its client to their rule)
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core import job_owner as core
from app.core.deps import get_db, require_role
from app.models.user import MANAGER, OPERATOR, TENANT_ADMIN, User

router = APIRouter(prefix="/job-owners", tags=["job owners"])
_who = require_role(TENANT_ADMIN, MANAGER)
UNASSIGNED_DAYS = 7


class RuleIn(BaseModel):
    clients: list[str] = []
    branches: list[str] = []
    streams: list[str] = []


class AssignIn(BaseModel):
    job_id: str
    user_id: str
    add_client: bool = False


def _operator(db: Session, user: User, user_id: str) -> User:
    op = db.get(User, user_id)
    if op is None or op.tenant_id != user.tenant_id or op.role != OPERATOR:
        raise HTTPException(status_code=404, detail="No such operator in your company")
    return op


def _branches(db: Session, tenant_id: str) -> list[str]:
    from app.models.erp_branch_session import ErpBranchSession

    names = {(b.branch or "").strip() for b in db.query(ErpBranchSession).filter(ErpBranchSession.tenant_id == tenant_id).all()}
    return sorted(n for n in names if n)


def _unassigned(db: Session, tenant_id: str) -> list[dict]:
    from app.models.job import Job

    since = datetime.now(timezone.utc) - timedelta(days=UNASSIGNED_DAYS)
    jobs = (db.query(Job).filter(Job.tenant_id == tenant_id, Job.assigned_operator_id.is_(None), Job.created_at >= since,
                                 Job.status != "draft").order_by(Job.created_at.desc()).limit(100).all())
    out = []
    for j in jobs:
        f = core.job_facts(db, j)
        out.append({"id": j.id, "reference": j.reference, "created_at": j.created_at.isoformat() if j.created_at else None,
                    "status": j.status, **f})
    return out


@router.get("")
def overview(db: Session = Depends(get_db), user: User = Depends(_who)) -> dict:
    from app.core.skill_party import streams

    return {
        "operators": [{"id": u.id, "name": u.full_name or u.email, "email": u.email, "rule": core.clean_rule(u.job_owner_rule)}
                      for u in core.operators(db, user.tenant_id)],
        "streams": [s["stream"] for s in streams(db, user.tenant_id)],
        "branches": _branches(db, user.tenant_id),
        "unassigned": _unassigned(db, user.tenant_id),
    }


@router.get("/clients")
def clients(stream: str = "", q: str = "", db: Session = Depends(get_db), user: User = Depends(_who)) -> dict:
    from app.core.skill_party import client_key, clients as stream_clients, streams

    names = [stream] if stream else [s["stream"] for s in streams(db, user.tenant_id)]
    seen: dict[str, dict] = {}
    for s in names:
        for c in stream_clients(db, user.tenant_id, s, q=q, limit=60):
            x = seen.setdefault(client_key(c["name"]), {"name": c["name"], "jobs": 0})
            x["jobs"] += c["jobs"]
    return {"clients": sorted(seen.values(), key=lambda c: (-c["jobs"], c["name"]))[:60]}


@router.get("/suggest")
def suggest(db: Session = Depends(get_db), user: User = Depends(_who)) -> dict:
    return {"suggestions": core.suggest(db, user.tenant_id)}


@router.put("/{user_id}")
def save_rule(user_id: str, body: RuleIn, db: Session = Depends(get_db), user: User = Depends(_who)) -> dict:
    op = _operator(db, user, user_id)
    rule = core.clean_rule(body.model_dump())
    op.job_owner_rule = None if core.is_empty(rule) else rule
    db.commit()
    return {"id": op.id, "rule": core.clean_rule(op.job_owner_rule)}


@router.post("/assign")
def assign(body: AssignIn, db: Session = Depends(get_db), user: User = Depends(_who)) -> dict:
    from app.models.job import Job

    op = _operator(db, user, body.user_id)
    job = db.get(Job, body.job_id)
    if job is None or job.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="No such job")
    job.assigned_operator_id = op.id
    added = ""
    if body.add_client:
        client = core.job_facts(db, job)["client"]
        if client:
            rule = core.clean_rule(op.job_owner_rule)
            rule["clients"] = rule["clients"] + [client]
            op.job_owner_rule = core.clean_rule(rule)
            added = client
    db.commit()
    return {"job_id": job.id, "user_id": op.id, "client_added": added}
