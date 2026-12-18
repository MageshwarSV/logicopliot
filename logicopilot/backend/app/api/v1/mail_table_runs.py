"""Super Admin → Email Puller → the "Mail table → ERP" runs (Ex-Bond): every mail whose table is
being entered into the ERP, its groups (BOEs), job numbers, failures and anything stuck - and
the buttons to run failed / stuck groups again or send the answer mail again.
See app/core/mail_table_runs.py."""
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.deps import get_db, require_role
from app.models.mail_table_run import MailTableRun, MailTableRunItem
from app.models.user import SUPER_ADMIN, User

router = APIRouter(prefix="/email-puller/table-runs", tags=["email puller table runs"])


class RetryIn(BaseModel):
    item_ids: list[str] | None = None   # none = every failed / stuck group of the run


def _run_or_404(db: Session, run_id: str) -> MailTableRun:
    run = db.get(MailTableRun, run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    return run


@router.get("")
def list_runs(
    mailbox_id: str | None = None,
    limit: int = 50,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    """The newest runs first, with each one's group counts and stuck groups; plus the queue."""
    from app.core.mail_table_runs import queue_depth, run_out

    q = db.query(MailTableRun)
    if mailbox_id:
        q = q.filter(MailTableRun.mailbox_id == mailbox_id)
    runs = q.order_by(MailTableRun.created_at.desc()).limit(max(1, min(limit, 200))).all()
    ids = [r.id for r in runs]
    items: dict[str, list] = {i: [] for i in ids}
    if ids:
        for it in db.query(MailTableRunItem).filter(MailTableRunItem.run_id.in_(ids)).all():
            items[it.run_id].append(it)
    return {"queue": queue_depth(), "runs": [run_out(r, items[r.id]) for r in runs]}


@router.get("/{run_id}")
def get_run(run_id: str, db: Session = Depends(get_db),
            _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    from app.core.mail_table_runs import item_out, run_out

    run = _run_or_404(db, run_id)
    items = (db.query(MailTableRunItem).filter(MailTableRunItem.run_id == run_id)
             .order_by(MailTableRunItem.position).all())
    return {**run_out(run, items), "items": [item_out(i) for i in items],
            "config": run.config, "table": run.table}


@router.post("/{run_id}/retry")
def retry(run_id: str, payload: RetryIn, db: Session = Depends(get_db),
          _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """Run failed or stuck groups again. When they finish, the answer mail is sent again with
    the whole table."""
    from app.core.mail_table_runs import retry_items

    run = _run_or_404(db, run_id)
    return {"queued": retry_items(db, run, payload.item_ids)}


@router.post("/{run_id}/read-again")
def read_mail_again(run_id: str, db: Session = Depends(get_db),
                    _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """Read a mail whose table was not found (0 BOEs) again, with the mailbox's setup as it is
    now - e.g. after switching on "let the AI read the mail". The run is replaced by the new one."""
    from app.core.mail_table_runs import read_again

    run = _run_or_404(db, run_id)
    try:
        new_id = read_again(db, run)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    new = _run_or_404(db, new_id)
    return {"run_id": new.id, "status": new.status, "groups_total": new.groups_total, "note": new.note}


@router.post("/{run_id}/send-reply")
def send_reply_again(run_id: str, db: Session = Depends(get_db),
                     _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    from app.core.mail_table_runs import send_reply

    run = _run_or_404(db, run_id)
    items = db.query(MailTableRunItem).filter(MailTableRunItem.run_id == run_id).all()
    if any(i.status in ("waiting", "running") for i in items):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="Some groups are still running - the reply goes when they finish.")
    send_reply(db, run, items)
    db.refresh(run)
    return {"replied_at": run.replied_at.isoformat() if run.replied_at else None,
            "reply_error": run.reply_error}


class ResultIn(BaseModel):
    result: str


@router.post("/items/{item_id}/result")
def set_item_result(item_id: str, payload: ResultIn, db: Session = Depends(get_db),
                    _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """The job number typed in by hand (read off the ERP) - for a group marked "check ERP"
    or failed. The answer mail goes again with it once nothing is left running."""
    from app.core.mail_table_runs import item_out, set_result

    item = db.get(MailTableRunItem, item_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Group not found")
    if not payload.result.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Enter the job number.")
    if item.status in ("waiting", "running"):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This group is still running.")
    set_result(db, item, payload.result)
    db.refresh(item)
    return item_out(item)


@router.get("/items/{item_id}/screenshot")
def item_screenshot(item_id: str, db: Session = Depends(get_db),
                    _: User = Depends(require_role(SUPER_ADMIN))):
    item = db.get(MailTableRunItem, item_id)
    if item is None or not item.screenshot_path or not Path(item.screenshot_path).exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No screenshot")
    return FileResponse(item.screenshot_path, media_type="image/png")
