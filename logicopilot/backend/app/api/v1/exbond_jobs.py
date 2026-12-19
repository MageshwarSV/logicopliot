"""Ex-Bond Jobs - the sidebar page under Duplicate Jobs (18 Dec 2026).

A person the Super Admin has switched on (User.exbond_access) sees their company's Ex-Bond mails
- "My mails" (MailTableRun.sender = their login or mailbox address, the default) or "All mails"
- and, per BOE, the job number or the exact reason it failed / was not entered, the ERP screen
the robot last saw and its step log, "Run failed BOEs again" (failed / stuck ones; a "check" BOE
- saved in the ERP? no job number read - only one at a time, after the person confirms it is NOT
in the ERP), "Save job no" (the number read off the ERP by hand) and "Send the reply again" (to
the mail's own sender). A Super Admin sees every
company's mails."""
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db, require_role
from app.models.mail_table_run import MailTableRun, MailTableRunItem
from app.models.user import SUPER_ADMIN, User

router = APIRouter(prefix="/exbond-jobs", tags=["exbond jobs"])


class AccessIn(BaseModel):
    enabled: bool


class RetryIn(BaseModel):
    item_ids: list[str] | None = None   # none = every failed / stuck BOE of the mail
    # a named "check" BOE is run again only when the person confirmed it is NOT in the ERP
    include_check: bool = False


class JobNoIn(BaseModel):
    job_no: str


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


def _company(q, user: User):
    """A Super Admin: every company. Anyone else: their own company's mails only."""
    if user.role == SUPER_ADMIN:
        return q
    return q.filter(MailTableRun.tenant_id == user.tenant_id) if user.tenant_id else q.filter(False)


def _scoped(db: Session, user: User, everyone: bool = False):
    q = _company(db.query(MailTableRun), user)
    return q if everyone else _mine(q, user)


def _visible_run(db: Session, user: User, run_id: str) -> MailTableRun:
    run = _company(db.query(MailTableRun), user).filter(MailTableRun.id == run_id).first()
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mail not found")
    return run


def _item(i: MailTableRunItem) -> dict:
    return {"id": i.id, "position": i.position, "boe": i.group_key, "status": i.status,
            "job_no": i.result if i.status == "done" else None,
            # the exact words the reply mail carries - the result for a group the rules left
            # out ("NOT ENTERED - ..."), the error for a failed / check one
            "reason": (i.error or None) if i.status in ("failed", "check") else
                      (i.result if i.status == "skipped" else None),
            "has_screenshot": bool(i.screenshot_path),
            "has_log": bool(i.run_log),
            "finished_at": i.finished_at.isoformat() if i.finished_at else None}


@router.get("")
def list_exbond_jobs(scope: str = "mine", limit: int = 100, db: Session = Depends(get_db),
                     user: User = Depends(_allowed)) -> dict:
    """The newest Ex-Bond mails, each with its BOEs: scope "mine" = the ones this person sent,
    "all" = every one of their company's."""
    runs = (_scoped(db, user, everyone=(scope == "all")).order_by(MailTableRun.created_at.desc())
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
        out.append({"id": r.id, "sender": r.sender, "mine": _is_mine(r, user), "subject": r.subject, "status": r.status,
                    "boes_total": len(its), "counts": counts,
                    # a mail read with no BOE at all says why (no table found ...)
                    "note": r.note if not its else None,
                    "replied_at": r.replied_at.isoformat() if r.replied_at else None,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                    "items": [_item(i) for i in its]})
    return {"runs": out}


def _is_mine(run: MailTableRun, user: User) -> bool:
    sender = (run.sender or "").strip().lower()
    return any(a and (sender == a.strip().lower() or sender.endswith(f"<{a.strip().lower()}>"))
               for a in (user.email, user.mail_email))


@router.post("/{run_id}/retry")
def retry_failed_boes(run_id: str, payload: RetryIn | None = None, db: Session = Depends(get_db),
                      user: User = Depends(_allowed)) -> dict:
    """Run this mail's failed / stuck BOEs again. A "check" BOE (it may already be in the ERP)
    only when named and include_check is set - the screen asks first. The reply goes again
    when they finish."""
    from app.core.mail_table_runs import retry_items

    run = _visible_run(db, user, run_id)
    wanted = (payload.item_ids if payload else None) or None
    if wanted:
        # a "check" BOE may be in the ERP already: only after the person said it is not
        q = db.query(MailTableRunItem).filter(MailTableRunItem.run_id == run.id)
        if not (payload and payload.include_check):
            q = q.filter(MailTableRunItem.status != "check")
        allowed = {i.id for i in q.all()}
        wanted = [i for i in wanted if i in allowed]
        if not wanted:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail="That BOE cannot be run again from here.")
    n = retry_items(db, run, wanted)
    if not n:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="No failed BOE to run again on this mail.")
    return {"queued": n}


@router.post("/{run_id}/send-reply")
def send_reply_to_sender(run_id: str, db: Session = Depends(get_db),
                         user: User = Depends(_allowed)) -> dict:
    """Send this mail's reply again - to the person who SENT the mail (its Reply-To), whatever
    the setup's "Send replies to" test address says: the same job numbers / reasons table."""
    from app.core.mail_table_runs import send_reply

    run = _visible_run(db, user, run_id)
    items = (db.query(MailTableRunItem).filter(MailTableRunItem.run_id == run.id)
             .order_by(MailTableRunItem.position).all())
    if not items:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="No BOE was read from this mail, so there is nothing to reply with.")
    if any(i.status in ("waiting", "running") for i in items):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="Some BOEs are still running - the reply can go when they finish.")
    to = send_reply(db, run, items, to_sender=True)
    db.refresh(run)
    if not to:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY,
                            detail=f"The reply could not be sent: {run.reply_error or 'unknown error'}")
    return {"sent_to": to, "replied_at": run.replied_at.isoformat() if run.replied_at else None}


@router.get("/items/{item_id}/screenshot")
def boe_screenshot(item_id: str, db: Session = Depends(get_db), user: User = Depends(_allowed)):
    """The ERP screen the robot last saw for this BOE."""
    item = db.get(MailTableRunItem, item_id)
    if item is not None:
        _visible_run(db, user, item.run_id)
    if item is None or not item.screenshot_path or not Path(item.screenshot_path).exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No screenshot")
    return FileResponse(item.screenshot_path, media_type="image/png")


@router.put("/items/{item_id}/job-no")
def save_boe_job_no(item_id: str, payload: JobNoIn, db: Session = Depends(get_db),
                    user: User = Depends(_allowed)) -> dict:
    """Save job no: the person read this BOE's job number off the ERP (a "check" or failed BOE
    that IS in the ERP). The BOE becomes done and the reply goes again once nothing runs."""
    from app.core.mail_table_runs import set_result

    item = db.get(MailTableRunItem, item_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="BOE not found")
    _visible_run(db, user, item.run_id)
    job_no = (payload.job_no or "").strip()
    if not job_no:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="Type the job number from the ERP.")
    if item.status not in ("check", "failed"):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="Only a BOE that failed or needs checking takes a job number here.")
    set_result(db, item, job_no)
    return {"id": item.id, "status": item.status, "job_no": item.result}


@router.get("/items/{item_id}/log")
def boe_run_log(item_id: str, db: Session = Depends(get_db), user: User = Depends(_allowed)) -> dict:
    """The robot's step-by-step log of this BOE's last ERP run."""
    item = db.get(MailTableRunItem, item_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="BOE not found")
    _visible_run(db, user, item.run_id)
    return {"log": item.run_log or ""}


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
