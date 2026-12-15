"""Super Admin > OOC Copy Automation (first step, read-only).

Shows, for one customer mailbox already connected in Mail intake (e.g. a customer's ICEGATE
mailbox), which ICEGATE copies arrived (app/core/icegate_copies.py) and the latest final OOC
copies with their Bill of Entry number and date. Reads the Mail intake log only: nothing is
saved, sent or changed here yet.
"""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core import icegate_copies as ic
from app.core.deps import get_db, require_role
from app.models.mail_intake import MailIntakeLog, MailIntakeSource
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
                     "tenant": tenants.get(s.tenant_id, "")} for s in sources],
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
