"""Super Admin > OOC Copy Automation (app/core/ooc_copies.py). Separate from Mail intake: its own
mailboxes, its own reading - nothing here reads or changes Mail intake's sources, rules or log.

/mailboxes                 the customers' ICEGATE mailboxes: add (login tested), name, Watch / On /
                           Paused, read from, every N minutes, new app password, remove; /check reads now.
/copies                    every final OOC copy handled: what was read, the ERP job, quotation + branch,
                           addresses, status; /copies/{id}/send sends one again (On only).
/quotation-emails          per tenant: every ERP quotation name + branch of its Quotation Master, with
                           the customer email(s) set for it; PUT sets / clears one pair.
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core import ooc_copies as oc
from app.core.deps import get_db, require_role
from app.core.mail_crypto import encrypt_secret
from app.models.connected_mailbox import ConnectedMailbox
from app.models.ooc_copies import MODES, OocCopy, OocMailbox, OocQuotationEmail
from app.models.tenant import Tenant
from app.models.user import SUPER_ADMIN, User

router = APIRouter(prefix="/ooc-copies", tags=["ooc copy automation"])


def _iso(t: datetime | None) -> str | None:
    return t.isoformat() if t else None


def _mailbox_out(db: Session, m: OocMailbox) -> dict:
    tenant = db.get(Tenant, m.tenant_id)
    counts = dict(db.query(OocCopy.status, func.count(OocCopy.id)).filter(OocCopy.mailbox_id == m.id)
                  .group_by(OocCopy.status).all())
    return {"id": m.id, "tenant_id": m.tenant_id, "tenant": tenant.name if tenant else "", "email": m.email,
            "name": m.name, "provider": m.provider, "mode": m.mode, "start_from": _iso(m.start_from),
            "check_every_minutes": m.check_every_minutes, "last_check_at": _iso(m.last_check_at),
            "last_error": m.last_error, "changed_by": m.changed_by, "updated_at": _iso(m.updated_at),
            "counts": counts}


def _mailbox(db: Session, mailbox_id: str) -> OocMailbox:
    m = db.get(OocMailbox, mailbox_id)
    if m is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mailbox not found")
    return m


def _who(user: User) -> str:
    return (user.full_name or user.email or "")[:255]


@router.get("/mailboxes")
def list_mailboxes(db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> list[dict]:
    return [_mailbox_out(db, m) for m in db.query(OocMailbox).order_by(OocMailbox.email).all()]


class MailboxIn(BaseModel):
    tenant_id: str
    email: str = Field(min_length=5, max_length=320)
    app_password: str = Field(min_length=4, max_length=200)
    provider: str | None = None
    name: str = Field(default="", max_length=255)
    mode: str = "watch"
    start_from: datetime | None = None
    check_every_minutes: int = Field(default=5, ge=1, le=120)


@router.post("/mailboxes", status_code=status.HTTP_201_CREATED)
def add_mailbox(body: MailboxIn, db: Session = Depends(get_db), user: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """The login is tested now (the same check Mail intake uses); it starts in Watch only by default."""
    from app.api.v1.users import _detect_and_verify_mailbox, _normalize_app_password, _verify_mailbox

    if body.mode not in MODES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Mode must be watch, on or paused")
    if db.get(Tenant, body.tenant_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found")
    email = body.email.strip().lower()
    if not oc.EMAIL_RE.match(email):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Not an email address")
    if db.query(OocMailbox.id).filter(OocMailbox.email == email).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"{email} is already an OOC mailbox.")
    if db.query(ConnectedMailbox.id).filter(func.lower(ConnectedMailbox.email) == email).first():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"{email} is one of Cargora's own mailboxes - an OOC mailbox is the customer's.")
    pw = _normalize_app_password(body.app_password)
    if body.provider:
        provider, host = body.provider, _verify_mailbox(body.provider, email, pw)
    else:
        provider, host = _detect_and_verify_mailbox(email, pw)
    m = OocMailbox(tenant_id=body.tenant_id, email=email, name=" ".join(body.name.split()), provider=provider,
                   host=host, folder="INBOX", app_password_encrypted=encrypt_secret(pw), mode=body.mode,
                   start_from=body.start_from, check_every_minutes=body.check_every_minutes, changed_by=_who(user))
    db.add(m)
    db.commit()
    return _mailbox_out(db, m)


class MailboxUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=255)
    mode: str | None = None
    start_from: datetime | None = None
    clear_start: bool = False
    check_every_minutes: int | None = Field(default=None, ge=1, le=120)
    app_password: str | None = Field(default=None, max_length=200)


@router.patch("/mailboxes/{mailbox_id}")
def update_mailbox(mailbox_id: str, body: MailboxUpdate, db: Session = Depends(get_db),
                   user: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    from app.api.v1.users import _normalize_app_password, _verify_mailbox

    m = _mailbox(db, mailbox_id)
    data = body.model_dump(exclude_unset=True)
    if data.get("name") is not None:
        m.name = " ".join(data["name"].split())
    if data.get("app_password"):
        pw = _normalize_app_password(data["app_password"])
        m.host = _verify_mailbox(m.provider, m.email, pw)
        m.app_password_encrypted = encrypt_secret(pw)
        m.last_error = ""
    if data.get("mode"):
        if data["mode"] not in MODES:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Mode must be watch, on or paused")
        m.mode = data["mode"]
    if data.get("check_every_minutes"):
        m.check_every_minutes = data["check_every_minutes"]
    if data.get("start_from") or data.get("clear_start"):
        # read again from this time; a mail already handled is never handled twice (mailbox + Message-ID)
        m.start_from = None if data.get("clear_start") else data["start_from"]
        m.last_uid, m.uid_validity = None, None
    m.changed_by = _who(user)
    db.commit()
    return _mailbox_out(db, m)


@router.delete("/mailboxes/{mailbox_id}")
def delete_mailbox(mailbox_id: str, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    m = _mailbox(db, mailbox_id)
    db.query(OocCopy).filter(OocCopy.mailbox_id == m.id).delete()
    db.delete(m)
    db.commit()
    return {"ok": True}


@router.post("/mailboxes/{mailbox_id}/check")
def check_now(mailbox_id: str, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    m = _mailbox(db, mailbox_id)
    if m.mode == "paused":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This mailbox is paused - set it to Watch or On first")
    try:
        with oc._check_lock:
            return {"counts": oc.check(db, m)}
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        m = db.get(OocMailbox, mailbox_id)
        m.last_error, m.last_check_at = f"{type(exc).__name__}: {exc}"[:2000], datetime.now(timezone.utc)
        db.commit()
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Could not read the mailbox: {exc}")


def _copy_out(r: OocCopy) -> dict:
    return {"id": r.id, "received_at": _iso(r.received_at), "checked_at": _iso(r.created_at), "subject": r.subject,
            "be_no": r.be_no, "be_date": r.be_date, "port_code": r.port_code, "mode": r.mode, "mawb": r.mawb,
            "hawb": r.hawb, "erp_job_no": r.erp_job_no, "party_name": r.party_name, "quotation": r.quotation,
            "quotation_branch": r.quotation_branch, "quotation_from": r.quotation_from, "emails": r.emails,
            "status": r.status, "reason": r.reason, "sent_at": _iso(r.sent_at)}


@router.get("/copies")
def list_copies(mailbox_id: str, status_: str | None = Query(None, alias="status"), limit: int = Query(200, ge=1, le=1000),
                db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    q = db.query(OocCopy).filter(OocCopy.mailbox_id == mailbox_id)
    counts = dict(q.with_entities(OocCopy.status, func.count(OocCopy.id)).group_by(OocCopy.status).all())
    if status_:
        q = q.filter(OocCopy.status == status_)
    rows = q.order_by(OocCopy.created_at.desc()).limit(limit).all()
    return {"counts": counts, "rows": [_copy_out(r) for r in rows]}


@router.post("/copies/{copy_id}/send")
def send_copy(copy_id: str, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    row = db.get(OocCopy, copy_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    m = db.get(OocMailbox, row.mailbox_id)
    if m is None or m.mode != "on":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Sending is off (Watch only or Paused). Switch the mailbox On to send.")
    if row.status == "sent":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Already sent")
    try:
        oc.resend(db, row)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return _copy_out(row)


@router.get("/quotation-emails")
def list_quotation_emails(tenant_id: str, db: Session = Depends(get_db),
                          _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """Every quotation name + branch of the tenant's Quotation Master, with its emails (blank = not set),
    plus pairs set earlier that are no longer in the master, and how many OOC copies wait for each."""
    set_rows = {(r.quotation_key, r.branch_key): r for r in
                db.query(OocQuotationEmail).filter(OocQuotationEmail.tenant_id == tenant_id)}
    waiting: dict[tuple[str, str], int] = {}
    for q, b in db.query(OocCopy.quotation, OocCopy.quotation_branch).filter(
            OocCopy.tenant_id == tenant_id, OocCopy.status == "no_email"):
        k = (oc.key(q), oc.key(b))
        waiting[k] = waiting.get(k, 0) + 1
    out, seen = [], set()
    for p in oc.quotation_master(db, tenant_id):
        k = (oc.key(p["quotation"]), oc.key(p["branch"]))
        seen.add(k)
        r = set_rows.get(k)
        out.append({"quotation": p["quotation"], "branch": p["branch"], "in_master": True,
                    "id": r.id if r else None, "emails": r.emails if r else "", "note": r.note if r else "",
                    "waiting": waiting.get(k, 0)})
    for k, r in set_rows.items():
        if k not in seen:
            out.append({"quotation": r.quotation, "branch": r.branch, "in_master": False, "id": r.id,
                        "emails": r.emails, "note": r.note, "waiting": waiting.get(k, 0)})
    return {"rows": out}


class QuotationEmailIn(BaseModel):
    tenant_id: str
    quotation: str = Field(min_length=1, max_length=255)
    branch: str = Field(default="", max_length=255)
    emails: str = Field(default="", max_length=2000)
    note: str = Field(default="", max_length=255)


@router.put("/quotation-emails")
def set_quotation_email(body: QuotationEmailIn, db: Session = Depends(get_db),
                        _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """Set the emails of one quotation name + branch; empty emails removes the setting."""
    qk, bk = oc.key(body.quotation), oc.key(body.branch)
    row = db.query(OocQuotationEmail).filter(OocQuotationEmail.tenant_id == body.tenant_id,
                                             OocQuotationEmail.quotation_key == qk,
                                             OocQuotationEmail.branch_key == bk).first()
    if not body.emails.strip():
        if row is not None:
            db.delete(row)
            db.commit()
        return {"ok": True, "emails": ""}
    good, bad = oc.recipients_ok(body.emails)
    if bad:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Not an email address: {', '.join(bad)}")
    if row is None:
        row = OocQuotationEmail(tenant_id=body.tenant_id, quotation=" ".join(body.quotation.split()), quotation_key=qk,
                                branch=" ".join(body.branch.split()), branch_key=bk)
        db.add(row)
    row.emails, row.note = ", ".join(good), body.note.strip()
    db.commit()
    return {"ok": True, "id": row.id, "emails": row.emails}
