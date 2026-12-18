"""Ex-Bond Jobs - the sidebar page under Duplicate Jobs (18 Dec 2026).

A person the Super Admin has switched on (User.exbond_access) sees the Ex-Bond mails THEY sent
(MailTableRun.sender = their login or mailbox address) and, per BOE, the job number or the
exact reason it failed / was not entered. View only: re-running BOEs and sending the reply stay
on the Super Admin's Email Puller screen (app/api/v1/mail_table_runs.py). A Super Admin sees
every sender's mails here."""
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db, require_role
from app.models.mail_table_run import MailTableRun, MailTableRunItem
from app.models.user import SUPER_ADMIN, User

router = APIRouter(prefix="/exbond-jobs", tags=["exbond jobs"])


class AccessIn(BaseModel):
    enabled: bool


def _allowed(user: User = Depends(get_current_user)) -> User:
    if user.role != SUPER_ADMIN and not user.exbond_access:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Ex-Bond Jobs is not switched on for you.")
    return user


def _mine(q, user: User):
    """Only the mails this person sent - by login and by connected mailbox address. A sender
    stored as "Name <address>" matches too."""
    if user.role == SUPER_ADMIN:
        return q
    addrs = {a.strip().lower() for a in (user.email, user.mail_email) if a and a.strip()}
    sender = func.lower(func.coalesce(MailTableRun.sender, ""))
    conds = []
    for a in addrs:
        conds += [sender == a, sender.like(f"%<{a}>")]
    return q.filter(or_(*conds)) if conds else q.filter(False)


def _scoped(db: Session, user: User):
    q = db.query(MailTableRun)
    if user.role != SUPER_ADMIN and user.tenant_id:
        q = q.filter(MailTableRun.tenant_id == user.tenant_id)
    return _mine(q, user)


def _item(i: MailTableRunItem) -> dict:
    return {"id": i.id, "position": i.position, "boe": i.group_key, "status": i.status,
            "job_no": i.result if i.status == "done" else None,
            # the exact words the reply mail carries - the result for a group the rules left
            # out ("NOT ENTERED - ..."), the error for a failed / check one
            "reason": (i.error or None) if i.status in ("failed", "check") else
                      (i.result if i.status == "skipped" else None),
            "finished_at": i.finished_at.isoformat() if i.finished_at else None}


@router.get("")
def list_exbond_jobs(limit: int = 100, db: Session = Depends(get_db),
                     user: User = Depends(_allowed)) -> dict:
    """The newest Ex-Bond mails this person sent, each with its BOEs."""
    runs = (_scoped(db, user).order_by(MailTableRun.created_at.desc())
            .limit(max(1, min(limit, 300))).all())
    ids = [r.id for r in runs]
    items: dict[str, list] = {i: [] for i in ids}
    if ids:
        for it in (db.query(MailTableRunItem).filter(MailTableRunItem.run_id.in_(ids))
                   .order_by(MailTableRunItem.position).all()):
            items[it.run_id].append(it)
    out = []
    for r in runs:
        its = items[r.id]
        counts: dict[str, int] = {}
        for i in its:
            counts[i.status] = counts.get(i.status, 0) + 1
        out.append({"id": r.id, "sender": r.sender, "subject": r.subject, "status": r.status,
                    "boes_total": len(its), "counts": counts,
                    # a mail read with no BOE at all says why (no table found ...)
                    "note": r.note if not its else None,
                    "replied_at": r.replied_at.isoformat() if r.replied_at else None,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                    "items": [_item(i) for i in its]})
    return {"runs": out}


@router.get("/count")
def exbond_attention_count(db: Session = Depends(get_db), user: User = Depends(_allowed)) -> dict:
    """The sidebar badge: this person's Ex-Bond mails with a BOE that failed or needs checking."""
    q = (_scoped(db, user).join(MailTableRunItem, MailTableRunItem.run_id == MailTableRun.id)
         .filter(MailTableRunItem.status.in_(("failed", "check"))))
    return {"count": q.with_entities(func.count(func.distinct(MailTableRun.id))).scalar() or 0}


@router.put("/access/{user_id}")
def set_exbond_access(user_id: str, payload: AccessIn, db: Session = Depends(get_db),
                      _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """Super Admin: switch the Ex-Bond Jobs page on or off for one person."""
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    target.exbond_access = bool(payload.enabled)
    db.commit()
    return {"user_id": target.id, "exbond_access": target.exbond_access}
