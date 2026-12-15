"""Super Admin > OOC Copy Automation (app/core/ooc_copies.py).

/overview          which ICEGATE copies reached a Mail intake mailbox, by type (Mail intake log).
/settings          off / watch / on per ICEGATE mailbox, start time, interval.
/check             read the mailbox now.
/copies            every final OOC copy handled: what was read, the ERP job, quotation, addresses,
                   status; /copies/{id}/send sends one again (On only).
/quotation-emails  the customer's address(es) per ERP quotation.
"""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core import icegate_copies as ic
from app.core import ooc_copies as oc
from app.core.deps import get_db, require_role
from app.models.mail_intake import MailIntakeLog, MailIntakeSource
from app.models.ooc_copies import MODES, OocCopy, OocQuotationEmail, OocSetting
from app.models.tenant import Tenant
from app.models.user import SUPER_ADMIN, User

router = APIRouter(prefix="/ooc-copies", tags=["ooc copy automation"])


@router.get("/overview")
def overview(source_id: str | None = None, days: int = Query(7, ge=1, le=60),
             db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    tenants = {t.id: t.name for t in db.query(Tenant.id, Tenant.name)}
    sources = db.query(MailIntakeSource).order_by(MailIntakeSource.email).all()
    out = {
        "sources": [{"id": s.id, "email": s.email, "name": s.name or "", "mode": s.mode,
                     "tenant_id": s.tenant_id, "tenant": tenants.get(s.tenant_id, "")} for s in sources],
        "source": None, "days": days, "total": 0, "kinds": [], "latest_ooc": [],
    }
    if not source_id:
        return out
    src = next((s for s in sources if s.id == source_id), None)
    if src is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mailbox not found")
    out["source"] = next(x for x in out["sources"] if x["id"] == source_id)
    since = datetime.now(timezone.utc) - timedelta(days=days)
    rows = (db.query(MailIntakeLog.message_id, MailIntakeLog.subject, MailIntakeLog.sender, MailIntakeLog.created_at)
            .filter(MailIntakeLog.source_id == source_id, MailIntakeLog.created_at >= since)
            .order_by(MailIntakeLog.created_at.desc()).all())
    seen: set[str] = set()
    counts: dict[str, int] = {}
    latest: list[dict] = []
    for message_id, subject, sender, created_at in rows:
        key = message_id or f"{subject}|{created_at}"
        if key in seen:                       # a re-check logs the same mail again
            continue
        seen.add(key)
        kind = ic.kind_of(subject or "")
        counts[kind] = counts.get(kind, 0) + 1
        if kind == "ooc_boe" and len(latest) < 50:
            be_no, be_date = ic.number_and_date(subject or "")
            latest.append({"received_at": created_at.isoformat() if created_at else None, "be_no": be_no,
                           "be_date": be_date, "subject": subject or "", "sender": sender or ""})
    order = [k for k, _l, _w in ic.KINDS] + ["other"]
    out["total"] = len(seen)
    out["kinds"] = [{"kind": k, "label": ic.LABELS[k], "count": counts[k]} for k in order if counts.get(k)]
    out["latest_ooc"] = latest
    return out


# --- the automation (app/core/ooc_copies.py) ---------------------------------------------------


def _source(db: Session, source_id: str) -> MailIntakeSource:
    src = db.get(MailIntakeSource, source_id)
    if src is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mailbox not found")
    return src


def _setting_out(st: OocSetting | None) -> dict | None:
    if st is None:
        return None
    return {"source_id": st.source_id, "mode": st.mode, "check_every_minutes": st.check_every_minutes,
            "start_from": st.start_from.isoformat() if st.start_from else None,
            "last_check_at": st.last_check_at.isoformat() if st.last_check_at else None,
            "last_error": st.last_error, "changed_by": st.changed_by,
            "updated_at": st.updated_at.isoformat() if st.updated_at else None}


@router.get("/settings")
def get_setting(source_id: str, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    _source(db, source_id)
    st = db.query(OocSetting).filter(OocSetting.source_id == source_id).first()
    return {"setting": _setting_out(st)}


class SettingIn(BaseModel):
    source_id: str
    mode: str = Field(default="watch")
    start_from: datetime | None = None
    check_every_minutes: int = Field(default=5, ge=1, le=120)


@router.put("/settings")
def put_setting(body: SettingIn, db: Session = Depends(get_db),
                user: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    if body.mode not in MODES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Mode must be off, watch or on")
    src = _source(db, body.source_id)
    st = db.query(OocSetting).filter(OocSetting.source_id == src.id).first()
    if st is None:
        st = OocSetting(tenant_id=src.tenant_id, source_id=src.id)
        db.add(st)
    new_start = body.start_from.replace(tzinfo=body.start_from.tzinfo or timezone.utc) if body.start_from else None
    if new_start != (st.start_from if st.start_from is None or st.start_from.tzinfo else st.start_from.replace(tzinfo=timezone.utc)):
        st.last_uid, st.uid_validity = None, None          # read again from the new start
    st.mode, st.start_from, st.check_every_minutes = body.mode, new_start, body.check_every_minutes
    st.changed_by = (user.full_name or user.email or "")[:255]
    db.commit()
    db.refresh(st)
    return {"setting": _setting_out(st)}


@router.post("/check")
def check_now(body: dict, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    st = db.query(OocSetting).filter(OocSetting.source_id == str(body.get("source_id") or "")).first()
    if st is None or st.mode == "off":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Set the mailbox to Watch or On first")
    try:
        with oc._check_lock:
            return {"counts": oc.check(db, st)}
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        st = db.get(OocSetting, st.id)
        st.last_error, st.last_check_at = f"{type(exc).__name__}: {exc}"[:2000], datetime.now(timezone.utc)
        db.commit()
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Could not read the mailbox: {exc}")


def _copy_out(r: OocCopy) -> dict:
    return {"id": r.id, "received_at": r.received_at.isoformat() if r.received_at else None,
            "checked_at": r.created_at.isoformat() if r.created_at else None, "subject": r.subject,
            "be_no": r.be_no, "be_date": r.be_date, "port_code": r.port_code, "mode": r.mode, "mawb": r.mawb,
            "hawb": r.hawb, "erp_job_no": r.erp_job_no, "party_name": r.party_name, "quotation": r.quotation,
            "emails": r.emails, "status": r.status, "reason": r.reason,
            "sent_at": r.sent_at.isoformat() if r.sent_at else None}


@router.get("/copies")
def list_copies(source_id: str, status_: str | None = Query(None, alias="status"), limit: int = Query(200, ge=1, le=1000),
                db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    q = db.query(OocCopy).filter(OocCopy.source_id == source_id)
    counts: dict[str, int] = {}
    for s, in q.with_entities(OocCopy.status):
        counts[s] = counts.get(s, 0) + 1
    if status_:
        q = q.filter(OocCopy.status == status_)
    rows = q.order_by(OocCopy.created_at.desc()).limit(limit).all()
    return {"counts": counts, "rows": [_copy_out(r) for r in rows]}


@router.post("/copies/{copy_id}/send")
def send_copy(copy_id: str, db: Session = Depends(get_db), _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    row = db.get(OocCopy, copy_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    st = db.query(OocSetting).filter(OocSetting.source_id == row.source_id).first()
    if st is None or st.mode != "on":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Sending is off (Watch only). Switch the mailbox to On to send.")
    if row.status == "sent":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Already sent")
    try:
        oc.resend(db, row)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return _copy_out(row)


def _email_out(r: OocQuotationEmail) -> dict:
    return {"id": r.id, "quotation": r.quotation, "emails": r.emails, "note": r.note,
            "updated_at": r.updated_at.isoformat() if r.updated_at else None}


@router.get("/quotation-emails")
def list_quotation_emails(tenant_id: str, db: Session = Depends(get_db),
                          _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    rows = db.query(OocQuotationEmail).filter(OocQuotationEmail.tenant_id == tenant_id).order_by(
        OocQuotationEmail.quotation).all()
    have = {r.quotation_key for r in rows}
    # quotations that already had an OOC copy but have no address yet - the list to fill first
    missing = sorted({q for q, in db.query(OocCopy.quotation).filter(
        OocCopy.tenant_id == tenant_id, OocCopy.status == "no_email") if q and oc.key(q) not in have})
    return {"rows": [_email_out(r) for r in rows], "missing": missing}


class QuotationEmailIn(BaseModel):
    tenant_id: str
    quotation: str = Field(min_length=1, max_length=255)
    emails: str = Field(min_length=3, max_length=2000)
    note: str = Field(default="", max_length=255)


def _clean_emails(text: str) -> str:
    good, bad = oc.recipients_ok(text)
    if bad:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Not an email address: {', '.join(bad)}")
    if not good:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Give at least one email address")
    return ", ".join(good)


@router.post("/quotation-emails")
def add_quotation_email(body: QuotationEmailIn, db: Session = Depends(get_db),
                        _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    k = oc.key(body.quotation)
    if db.query(OocQuotationEmail.id).filter(OocQuotationEmail.tenant_id == body.tenant_id,
                                             OocQuotationEmail.quotation_key == k).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This quotation already has emails - edit it")
    row = OocQuotationEmail(tenant_id=body.tenant_id, quotation=" ".join(body.quotation.split()), quotation_key=k,
                            emails=_clean_emails(body.emails), note=body.note.strip())
    db.add(row)
    db.commit()
    return _email_out(row)


@router.put("/quotation-emails/{row_id}")
def edit_quotation_email(row_id: str, body: QuotationEmailIn, db: Session = Depends(get_db),
                         _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    row = db.get(OocQuotationEmail, row_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    k = oc.key(body.quotation)
    clash = db.query(OocQuotationEmail.id).filter(OocQuotationEmail.tenant_id == row.tenant_id,
                                                  OocQuotationEmail.quotation_key == k,
                                                  OocQuotationEmail.id != row.id).first()
    if clash:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Another row has this quotation")
    row.quotation, row.quotation_key = " ".join(body.quotation.split()), k
    row.emails, row.note = _clean_emails(body.emails), body.note.strip()
    db.commit()
    return _email_out(row)


@router.delete("/quotation-emails/{row_id}")
def delete_quotation_email(row_id: str, db: Session = Depends(get_db),
                           _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    row = db.get(OocQuotationEmail, row_id)
    if row is not None:
        db.delete(row)
        db.commit()
    return {"ok": True}
