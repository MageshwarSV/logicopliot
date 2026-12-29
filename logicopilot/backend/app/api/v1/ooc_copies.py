"""Super Admin > OOC Copy Automation (app/core/ooc_copies.py). Separate from Mail intake: its own
mailboxes, its own reading - nothing here reads or changes Mail intake's sources, rules or log.

/mailboxes                 the customers' ICEGATE mailboxes: add (login tested), name, Watch / On /
                           Paused, read from, every N minutes, new app password, remove; /check reads now.
/copies                    every final OOC copy handled: what was read, the ERP job, quotation + branch,
                           addresses, status; /copies/{id}/send sends one again (On only);
                           /copies/{id}/read-quotation asks the quotation read robot for its job now;
                           /mailboxes/{id}/rematch matches the waiting copies again now ("Check again").
copy_kind                  "ooc" (import, the default) or "leo" (export): its own mailboxes, copies, customer
                           emails and sent log.
/quotation-emails          per tenant: every ERP quotation name + branch of its Quotation Master, with
                           the customer email(s) set for it; PUT sets / clears one pair.
"""
from datetime import date, datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from app.core import ooc_copies as oc
from app.core.deps import get_db, require_role
from app.core.mail_crypto import encrypt_secret
from app.models.connected_mailbox import ConnectedMailbox
from app.models.ooc_copies import MODES, SEND_FROM, OocCopy, OocMailbox, OocQuotationEmail, OocSendLog
from app.models.tenant import Tenant
from app.models.user import SUPER_ADMIN, TENANT_ADMIN, User

router = APIRouter(prefix="/ooc-copies", tags=["ooc copy automation"])


def _iso(t: datetime | None) -> str | None:
    return t.isoformat() if t else None


def _branches(db: Session, m: OocMailbox) -> list[str]:
    """The branches a LEO mailbox can be set for: the customer's export branches in the ERP job register."""
    from app.models.erp_job_register import ErpJobRegister as R

    if m.copy_kind != "leo":
        return []
    got = {b for (b,) in db.query(R.branch).filter(R.tenant_id == m.tenant_id, R.job_type == "Export", R.branch != "").distinct()}
    return sorted(got | set(m.branch_how or {}))


def _mailbox_out(db: Session, m: OocMailbox) -> dict:
    tenant = db.get(Tenant, m.tenant_id)
    counts = dict(db.query(OocCopy.status, func.count(OocCopy.id)).filter(OocCopy.mailbox_id == m.id)
                  .group_by(OocCopy.status).all())
    return {"id": m.id, "tenant_id": m.tenant_id, "tenant": tenant.name if tenant else "", "email": m.email,
            "copy_kind": m.copy_kind, "name": m.name, "provider": m.provider, "mode": m.mode, "start_from": _iso(m.start_from),
            "live_from": _iso(m.live_from),
            "check_every_minutes": m.check_every_minutes, "last_check_at": _iso(m.last_check_at),
            "last_error": m.last_error, "test_email": m.test_email, "changed_by": m.changed_by, "updated_at": _iso(m.updated_at),
            "send_from": m.send_from or "own", "send_how": m.send_how or "emails", "branch_how": m.branch_how or {},
            "branches": _branches(db, m), "reply_to": m.reply_to or "", "cargora_sender_ready": oc.cargora_sender_ready(),
            "footer_on": bool(m.footer_on), "footer_text": m.footer_text or "", "footer_default": oc.footer_default(m.copy_kind),
            "footer_preview": oc.footer_for(m), "counts": counts}


def _mailbox(db: Session, mailbox_id: str) -> OocMailbox:
    m = db.get(OocMailbox, mailbox_id)
    if m is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mailbox not found")
    return m


def _who(user: User) -> str:
    return (user.full_name or user.email or "")[:255]


@router.get("/mailboxes")
def list_mailboxes(copy_kind: str = Query("ooc", pattern="^(ooc|leo)$"),
                   db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> list[dict]:
    return [_mailbox_out(db, m) for m in db.query(OocMailbox).filter(OocMailbox.copy_kind == copy_kind)
            .order_by(OocMailbox.email).all()]


class MailboxIn(BaseModel):
    tenant_id: str
    copy_kind: str = Field(default="ooc", pattern="^(ooc|leo)$")
    email: str = Field(min_length=5, max_length=320)
    app_password: str = Field(min_length=4, max_length=200)
    provider: str | None = None
    name: str = Field(default="", max_length=255)
    mode: str = "watch"
    start_from: datetime | None = None
    check_every_minutes: int = Field(default=5, ge=1, le=120)
    test_email: str = Field(default="", max_length=320)


@router.post("/mailboxes", status_code=status.HTTP_201_CREATED)
def add_mailbox(body: MailboxIn, db: Session = Depends(get_db), user: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """The login is tested now (the same check Mail intake uses); it starts in Watch only by default."""
    from app.api.v1.users import _detect_and_verify_mailbox, _normalize_app_password, _verify_mailbox

    if body.mode not in ("watch", "paused"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="A new mailbox starts in Watch only or Paused")
    if db.get(Tenant, body.tenant_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found")
    email = body.email.strip().lower()
    if not oc.EMAIL_RE.match(email):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Not an email address")
    if db.query(OocMailbox.id).filter(OocMailbox.email == email, OocMailbox.copy_kind == body.copy_kind).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"{email} is already {'a LEO' if body.copy_kind == 'leo' else 'an OOC'} mailbox.")
    if db.query(ConnectedMailbox.id).filter(func.lower(ConnectedMailbox.email) == email).first():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"{email} is one of Cargora's own mailboxes - this mailbox is the customer's.")
    pw = _normalize_app_password(body.app_password)
    if body.provider:
        provider, host = body.provider, _verify_mailbox(body.provider, email, pw)
    else:
        provider, host = _detect_and_verify_mailbox(email, pw)
    m = OocMailbox(tenant_id=body.tenant_id, copy_kind=body.copy_kind, email=email, name=" ".join(body.name.split()), provider=provider,
                   host=host, folder="INBOX", app_password_encrypted=encrypt_secret(pw), mode=body.mode,
                   send_how="off" if body.copy_kind == "leo" else "emails",   # LEO: each branch is chosen first
                   start_from=body.start_from, check_every_minutes=body.check_every_minutes,
                   test_email=", ".join(oc.split_emails(body.test_email)), changed_by=_who(user))
    db.add(m)
    db.commit()
    return _mailbox_out(db, m)


class MailboxUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=255)
    mode: str | None = None
    start_from: datetime | None = None
    clear_start: bool = False
    live_from: datetime | None = None
    clear_live_from: bool = False
    check_every_minutes: int | None = Field(default=None, ge=1, le=120)
    app_password: str | None = Field(default=None, max_length=200)
    test_email: str | None = Field(default=None, max_length=320)
    send_from: str | None = None
    branch_how: dict[str, Literal["reply", "emails", "off"]] | None = None     # only the branches that change
    reply_to: str | None = Field(default=None, max_length=320)
    footer_on: bool | None = None
    footer_text: str | None = Field(default=None, max_length=500)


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
    if data.get("test_email") is not None:
        good, bad = oc.recipients_ok(data["test_email"])
        if bad:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Not an email address: {', '.join(bad)}")
        m.test_email = ", ".join(good)
    if data.get("reply_to") is not None:
        good, bad = oc.recipients_ok(data["reply_to"])
        if bad or len(good) > 1:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Reply-To must be one email address")
        m.reply_to = good[0] if good else ""
    if data.get("footer_on") is not None:
        m.footer_on = bool(data["footer_on"])
    if data.get("footer_text") is not None:
        t = " ".join(data["footer_text"].split())
        m.footer_text = "" if t == oc.footer_default(m.copy_kind) else t
    if data.get("branch_how"):
        unknown = set(data["branch_how"]) - set(_branches(db, m))
        if unknown:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Not an export branch: {', '.join(sorted(unknown))}")
        m.branch_how = {**(m.branch_how or {}), **data["branch_how"]}
    if data.get("send_from"):
        if data["send_from"] not in SEND_FROM:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Send from must be own or cargora")
        if data["send_from"] == "cargora" and not oc.cargora_sender_ready():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail="Cargora's sending account is not set up yet - Send from stays Own mailbox.")
        m.send_from = data["send_from"]
    if data.get("mode"):
        if data["mode"] not in MODES:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Mode must be watch, test, on or paused")
        if data["mode"] == "test" and not oc.split_emails(m.test_email):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Set a test email first - Test mode sends only there.")
        m.mode = data["mode"]
    if data.get("check_every_minutes"):
        m.check_every_minutes = data["check_every_minutes"]
    if data.get("live_from") or data.get("clear_live_from"):
        m.live_from = None if data.get("clear_live_from") else data["live_from"]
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


def _reply_out(r: OocCopy) -> dict | None:
    """The conversation a copy replies to, and the others a person can pick."""
    if not r.reply:
        return None
    one = lambda c: {"key": c["key"], "subject": c["subject"], "mails": c["mails"], "last_at": c["last_at"],  # noqa: E731
                     "checklist": c["checklist"], "from": c["target"]["from"], "date": c["target"]["date"],
                     "to": c["target"]["to"], "cc": c["target"]["cc"]}
    chains = [one(c) for c in r.reply.get("chains") or []]
    return {"why": r.reply.get("reason", ""), "chain": r.reply.get("chain", "") if r.reply.get("status") == "ready" else "",
            "chains": chains, "picked_by": r.reply.get("picked_by", "")}


def _copy_out(r: OocCopy) -> dict:
    return {"id": r.id, "received_at": _iso(r.received_at), "checked_at": _iso(r.created_at), "subject": r.subject,
            "be_no": r.be_no, "be_date": r.be_date, "port_code": r.port_code, "mode": r.mode,
            "received_mode": r.received_mode or "", "last_checked_at": _iso(r.last_checked_at), "erp_job_no": r.erp_job_no, "party_name": r.party_name, "quotation": r.quotation,
            "quotation_branch": r.quotation_branch, "quotation_from": r.quotation_from, "emails": r.emails,
            "status": r.status, "reason": r.reason, "sent_at": _iso(r.sent_at), "test_sent_at": _iso(r.test_sent_at),
            "reply": _reply_out(r)}


@router.get("/copies")
def list_copies(mailbox_id: str, status_: str | None = Query(None, alias="status"), search: str = Query("", max_length=200),
                limit: int = Query(200, ge=1, le=1000), offset: int = Query(0, ge=0),
                db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """One mailbox's OOC copies, newest first. `status` takes one status or several with commas; `search` looks in
    the BE number, ERP job, party, quotation, branch and emails. `total` counts every match, `counts` every copy."""
    q = db.query(OocCopy).filter(OocCopy.mailbox_id == mailbox_id)
    counts = dict(q.with_entities(OocCopy.status, func.count(OocCopy.id)).group_by(OocCopy.status).all())
    if status_:
        q = q.filter(OocCopy.status.in_([s.strip() for s in status_.split(",") if s.strip()]))
    if search.strip():
        q = q.filter(or_(*[c.icontains(search.strip(), autoescape=True) for c in (
            OocCopy.be_no, OocCopy.erp_job_no, OocCopy.party_name, OocCopy.quotation, OocCopy.quotation_branch, OocCopy.emails)]))
    total = q.count()
    rows = q.order_by(OocCopy.created_at.desc(), OocCopy.id).offset(offset).limit(limit).all()
    return {"counts": counts, "total": total, "rows": [_copy_out(r) for r in rows]}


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


class PickChainIn(BaseModel):
    chain: str = Field(min_length=1, max_length=300)


@router.post("/copies/{copy_id}/pick-chain")
def pick_chain(copy_id: str, body: PickChainIn, db: Session = Depends(get_db),
               user: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """A person chooses the mail conversation this copy replies to. Sends nothing."""
    row = db.get(OocCopy, copy_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    try:
        oc.pick_chain(db, row, body.chain, _who(user))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return _copy_out(row)


@router.post("/copies/{copy_id}/read-quotation")
def read_quotation_now(copy_id: str, db: Session = Depends(get_db), user: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """"Read quotation now": the quotation read robot reads this copy's job (and the rest of the queue) from
    Live IMPEX at its next turn; the copy is matched again when it has finished."""
    from app.core import ooc_quotation_read as oq

    row = db.get(OocCopy, copy_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    if row.status != "no_quotation" or not row.erp_job_no:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This copy is not waiting for a quotation.")
    if row.copy_kind == "leo":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="The robot does not read the quotation of export jobs yet.")
    out = oq.request(db, tenant_id=row.tenant_id, by=_who(user))
    if out.get("error"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=out["error"])
    return out


@router.post("/mailboxes/{mailbox_id}/rematch")
def rematch_now(mailbox_id: str, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """"Check again": match the customer's waiting copies (No ERP job / No quotation / No customer email) now."""
    m = _mailbox(db, mailbox_id)
    try:
        return {"counts": oc.rematch(db, m.tenant_id)}
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Could not match again: {exc}")


class TestSinceIn(BaseModel):
    date_from: date


@router.post("/mailboxes/{mailbox_id}/test-since")
def test_since(mailbox_id: str, body: TestSinceIn, db: Session = Depends(get_db),
               _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """"Test from date": the copies since the date (India time) that are ready now go to the mailbox's TEST
    email only, 15 a press, in any mode - customers get nothing. {"done": {status: n}, "left": n}."""
    from zoneinfo import ZoneInfo

    m = _mailbox(db, mailbox_id)
    since = datetime.combine(body.date_from, datetime.min.time(), tzinfo=ZoneInfo("Asia/Kolkata"))
    try:
        return oc.test_since(db, m, since)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("/mailboxes/{mailbox_id}/send-log")
def send_log(mailbox_id: str, kind: str = "", result: str = "", q: str = "", date_from: date | None = None,
             date_to: date | None = None, page: int = 1, page_size: int = 50, export: bool = False,
             db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))):
    """Sent log: every OOC copy mail sent or tried from this mailbox, newest first. kind: live | test;
    result: ok | failed; q: part of the BE, job no, quotation, branch, email or subject; date_from / date_to
    (India days). export=true: the filtered rows as an Excel file."""
    _mailbox(db, mailbox_id)
    return _send_log(db, OocSendLog.mailbox_id == mailbox_id, kind, result, q, date_from, date_to, page, page_size, export)


@router.get("/send-log")
def tenant_send_log(tenant_id: str, copy_kind: str = Query("ooc", pattern="^(ooc|leo)$"), kind: str = "", result: str = "", q: str = "", date_from: date | None = None,
                    date_to: date | None = None, page: int = 1, page_size: int = 50, export: bool = False,
                    db: Session = Depends(get_db), user: User = Depends(require_role(SUPER_ADMIN, TENANT_ADMIN))):
    """The same Sent log for all of one customer's OOC mailboxes - for the customer's own Tenant Admin too
    (16 Dec 2026)."""
    _own_tenant(user, tenant_id)
    return _send_log(db, and_(OocSendLog.tenant_id == tenant_id, OocSendLog.copy_kind == copy_kind), kind, result, q, date_from, date_to, page, page_size, export)


def _send_log(db: Session, where, kind: str, result: str, q: str, date_from: date | None, date_to: date | None,
              page: int, page_size: int, export: bool = False):
    from datetime import timedelta
    from zoneinfo import ZoneInfo


    ist = ZoneInfo("Asia/Kolkata")
    page, page_size = max(page, 1), min(max(page_size, 10), 200)
    L = OocSendLog
    query = db.query(L).filter(where)
    if kind:
        query = query.filter(L.kind == kind)
    if result in ("ok", "failed"):
        query = query.filter(L.ok.is_(result == "ok"))
    if date_from:
        query = query.filter(L.sent_at >= datetime.combine(date_from, datetime.min.time(), tzinfo=ist))
    if date_to:
        query = query.filter(L.sent_at < datetime.combine(date_to + timedelta(days=1), datetime.min.time(), tzinfo=ist))
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(or_(*[c.ilike(like) for c in (L.be_no, L.erp_job_no, L.quotation, L.quotation_branch,
                                                            L.to_emails, L.would_go_to, L.subject)]))
    if export:
        return _send_log_xlsx(query.order_by(L.sent_at.desc()).limit(50_000).all())
    totals = dict(db.query(L.kind, func.count(L.id)).filter(where, L.ok.is_(True)).group_by(L.kind).all())
    failed = db.query(func.count(L.id)).filter(where, L.ok.is_(False)).scalar() or 0
    midnight = datetime.combine(datetime.now(ist).date(), datetime.min.time(), tzinfo=ist)
    today = db.query(func.count(L.id)).filter(where, L.sent_at >= midnight).scalar() or 0
    week = db.query(func.count(L.id)).filter(where, L.sent_at >= midnight - timedelta(days=6)).scalar() or 0
    total = query.count()
    rows = query.order_by(L.sent_at.desc()).offset((page - 1) * page_size).limit(page_size).all()
    keys = ("id", "kind", "from_email", "to_emails", "would_go_to", "subject", "attachments", "be_no", "erp_job_no",
            "quotation", "quotation_branch", "message_id", "ok", "error", "ooc_copy_id")
    ok = totals.get("live", 0) + totals.get("test", 0)
    return {"total": total, "page": page, "page_size": page_size,
            "summary": {"live": totals.get("live", 0), "test": totals.get("test", 0), "failed": failed,
                        "all": ok + failed, "ok": ok, "today": today, "week": week},
            "rows": [{**{k: getattr(r, k) for k in keys}, "sent_at": r.sent_at.isoformat()} for r in rows]}


def _send_log_xlsx(rows):
    import io
    from zoneinfo import ZoneInfo

    from fastapi.responses import StreamingResponse
    from openpyxl import Workbook
    from openpyxl.styles import Font

    ist = ZoneInfo("Asia/Kolkata")
    wb = Workbook()
    ws = wb.active
    ws.title = "Sent log"
    ws.append(["When (India time)", "Type", "Result", "BE / SB no", "ERP job", "Quotation", "Branch", "To", "Would go to (test)",
               "From", "Subject", "PDF", "Message-ID", "Error"])
    for c in ws[1]:
        c.font = Font(bold=True)
    for r in rows:
        ws.append([r.sent_at.astimezone(ist).strftime("%d-%m-%Y %H:%M"), r.kind, "Sent" if r.ok else "Failed", r.be_no,
                   r.erp_job_no, r.quotation, r.quotation_branch, r.to_emails, r.would_go_to, r.from_email, r.subject,
                   r.attachments, r.message_id, r.error])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": 'attachment; filename="ooc-sent-log.xlsx"'})


@router.post("/copies/{copy_id}/test")
def test_copy(copy_id: str, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """Forward one OOC copy to the mailbox's TEST email only ("[TEST]"), in any mode - never to the customer."""
    row = db.get(OocCopy, copy_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    m = db.get(OocMailbox, row.mailbox_id)
    if m is None or not oc.split_emails(m.test_email):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Set a test email in Mailbox settings first.")
    try:
        oc.resend(db, row, test=True)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return _copy_out(row)


def _own_tenant(user: User, tenant_id: str) -> None:
    """A Tenant Admin keeps the OOC customer emails of their own customer only (16 Dec 2026)."""
    if user.role == TENANT_ADMIN and user.tenant_id != tenant_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not your customer")


@router.get("/quotation-emails")
def list_quotation_emails(tenant_id: str, copy_kind: str = Query("ooc", pattern="^(ooc|leo)$"), db: Session = Depends(get_db),
                          user: User = Depends(require_role(SUPER_ADMIN, TENANT_ADMIN))) -> dict:
    """rows: EVERY quotation name + branch of the customer (16 Dec 2026) - its Quotation Master, the pairs the
    quotation read robot found on its ERP jobs, and any saved before - each with its emails and active flag.
    Only an active pair is forwarded; one never set is listed as not active (no emails). Active ones first,
    then the most OOC copies waiting. master: the Quotation Master pairs (kept for older screens).
    waiting: all OOC copies held for a pair with no active emails."""
    set_rows = {(r.quotation_key, r.branch_key): r for r in
                db.query(OocQuotationEmail).filter(OocQuotationEmail.tenant_id == tenant_id,
                                                    OocQuotationEmail.copy_kind == copy_kind)}
    _own_tenant(user, tenant_id)
    waiting: dict[tuple[str, str], int] = {}
    for q, b in db.query(OocCopy.quotation, OocCopy.quotation_branch).filter(
            OocCopy.tenant_id == tenant_id, OocCopy.copy_kind == copy_kind, OocCopy.status == "no_email"):
        k = (oc.key(q), oc.branch_key(b))
        waiting[k] = waiting.get(k, 0) + 1
    master, in_master = [], set()
    for p in oc.quotation_master(db, tenant_id):
        k = (oc.key(p["quotation"]), oc.key(p["branch"]))
        in_master.add(k)
        master.append({"quotation": p["quotation"], "branch": p["branch"], "added": k in set_rows,
                       "waiting": waiting.get((k[0], oc.branch_key(p["branch"])), 0)})
    by_pair: dict[tuple[str, str], dict] = {}
    for k, r in set_rows.items():
        by_pair[(k[0], oc.branch_key(r.branch))] = {
            "id": r.id, "quotation": r.quotation, "branch": r.branch, "emails": r.emails, "note": r.note,
            "active": bool(r.active), "saved": True, "in_master": k in in_master, "updated_at": _iso(r.updated_at)}
    for p in [*oc.quotation_master(db, tenant_id), *oc.register_pairs(db, tenant_id)]:
        k = (oc.key(p["quotation"]), oc.branch_key(p["branch"]))
        if k not in by_pair:
            by_pair[k] = {"id": f"pair:{k[0]}|{k[1]}", "quotation": p["quotation"], "branch": p["branch"], "emails": "",
                          "note": "", "active": False, "saved": False,
                          "in_master": (oc.key(p["quotation"]), oc.key(p["branch"])) in in_master, "updated_at": None}
    for k, row in by_pair.items():
        row["waiting"] = waiting.get(k, 0)
    rows = sorted(by_pair.values(), key=lambda r: (not r["active"], -r["waiting"], oc.key(r["quotation"]), oc.key(r["branch"])))
    return {"rows": rows, "master": master, "waiting": sum(waiting.values()),
            "active": sum(1 for r in rows if r["active"])}


class QuotationEmailIn(BaseModel):
    tenant_id: str
    copy_kind: str = Field(default="ooc", pattern="^(ooc|leo)$")
    quotation: str = Field(min_length=1, max_length=255)
    branch: str = Field(default="", max_length=255)
    emails: str = Field(default="", max_length=2000)
    note: str = Field(default="", max_length=255)
    active: bool | None = None          # None: a new pair with emails starts active, a saved one keeps its flag


@router.put("/quotation-emails")
def set_quotation_email(body: QuotationEmailIn, db: Session = Depends(get_db),
                        user: User = Depends(require_role(SUPER_ADMIN, TENANT_ADMIN))) -> dict:
    """Set the emails, note and active flag of one quotation name + branch (one of the customer's Quotation
    Master or found on its ERP jobs). Active needs at least one email. No emails and not active: the pair goes
    back to not set - its OOC copies are not forwarded. Super Admin, or the customer's own Tenant Admin."""
    _own_tenant(user, body.tenant_id)
    qk, bk = oc.key(body.quotation), oc.key(body.branch)
    row = db.query(OocQuotationEmail).filter(OocQuotationEmail.tenant_id == body.tenant_id,
                                             OocQuotationEmail.copy_kind == body.copy_kind,
                                             OocQuotationEmail.quotation_key == qk,
                                             OocQuotationEmail.branch_key == bk).first()
    if body.active and not body.emails.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Add at least one email to make it active.")
    if not body.emails.strip() and not body.note.strip():
        if row is not None:
            db.delete(row)
            db.commit()
        return {"ok": True, "emails": "", "active": False}
    good, bad = oc.recipients_ok(body.emails)
    if bad:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Not an email address: {', '.join(bad)}")
    if row is None:
        known = {(oc.key(p["quotation"]), oc.key(p["branch"])) for p in oc.quotation_master(db, body.tenant_id)}
        known |= {(oc.key(p["quotation"]), oc.key(p["branch"])) for p in oc.register_pairs(db, body.tenant_id)}
        if (qk, bk) not in known:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail="Pick the quotation name and branch from the customer's Quotation Master.")
        row = OocQuotationEmail(tenant_id=body.tenant_id, copy_kind=body.copy_kind, quotation=" ".join(body.quotation.split()), quotation_key=qk,
                                branch=" ".join(body.branch.split()), branch_key=bk, active=bool(good))
        db.add(row)
    row.emails, row.note = ", ".join(good), body.note.strip()
    if body.active is not None:
        row.active = body.active
    if not good:
        row.active = False
    db.commit()
    return {"ok": True, "id": row.id, "emails": row.emails, "active": row.active}
