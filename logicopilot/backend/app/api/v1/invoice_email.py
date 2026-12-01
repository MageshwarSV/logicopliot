"""Invoice email (SaaS Finance / Super Admin, 1 Dec 2026) - app/core/invoice_email.py.

  GET  /finance/invoice-email/draft?kind=usage|manual&invoice_id=...   addresses, subject, message
  POST /finance/invoice-email/send                                     PDF attached, sent, stamped

kind "usage" = a monthly invoice (invoices), "manual" = a manual invoice (issued, paid - never a
draft or a cancelled one).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core import invoice_email as ie
from app.core.deps import get_db, require_role
from app.models.tenant import Tenant
from app.models.user import SAAS_FINANCE, SUPER_ADMIN, User

router = APIRouter(prefix="/finance/invoice-email", tags=["invoice email"])
_finance = require_role(SUPER_ADMIN, SAAS_FINANCE)


class SendIn(BaseModel):
    kind: str
    invoice_id: str
    to: list[str] = []
    cc: list[str] = []
    subject: str = ""
    body: str = ""


def _settings(db: Session):
    from app.models.invoice_settings import SINGLETON_ID, InvoiceSettings

    return db.get(InvoiceSettings, SINGLETON_ID) or InvoiceSettings()


def _load(db: Session, kind: str, invoice_id: str):
    from app.models.invoice import Invoice
    from app.models.manual_invoice import ManualInvoice

    if kind == "usage":
        inv = db.get(Invoice, invoice_id)
    elif kind == "manual":
        inv = db.get(ManualInvoice, invoice_id)
        if inv is not None and inv.status in ("draft", "cancelled"):
            raise HTTPException(status_code=409, detail=f"A {inv.status} invoice cannot be emailed")
    else:
        raise HTTPException(status_code=422, detail="kind must be usage or manual")
    if inv is None:
        raise HTTPException(status_code=404, detail="Invoice not found")
    tenant = db.get(Tenant, inv.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return inv, tenant


@router.get("/draft")
def get_draft(kind: str, invoice_id: str, db: Session = Depends(get_db), _: User = Depends(_finance)) -> dict:
    inv, tenant = _load(db, kind, invoice_id)
    out = ie.draft(db, kind, inv, tenant, _settings(db))
    out.update(invoice_number=inv.invoice_number, emailed_at=inv.emailed_at, emailed_to=inv.emailed_to,
               mail_configured=ie.mail_configured(), customer=tenant.name)
    return out


@router.post("/send")
def send(p: SendIn, db: Session = Depends(get_db), user: User = Depends(_finance)) -> dict:
    """Checks the addresses, makes the PDF from the tax invoice page, sends, and records when and
    to whom. Nothing is recorded when sending fails (502, with the reason)."""
    inv, tenant = _load(db, p.kind, p.invoice_id)
    to = ie.split_addresses(p.to)                      # "Name <email>" accepted, repeats dropped
    to_addrs = {x.lower() for x in (ie.parseaddr(a)[1] for a in to)}
    cc = [a for a in ie.split_addresses(p.cc) if ie.parseaddr(a)[1].lower() not in to_addrs]
    if not to:
        raise HTTPException(status_code=422, detail="Add at least one To address")
    try:
        ie.check_addresses(to + cc)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if not p.subject.strip() or not p.body.strip():
        raise HTTPException(status_code=422, detail="The subject and message cannot be empty")
    if not ie.mail_configured():
        raise HTTPException(status_code=503, detail="Email is not set up on the server yet (BILLING_SMTP_* in .env).")
    settings = _settings(db)
    d = ie.draft(db, p.kind, inv, tenant, settings)
    try:
        pdf = ie.render_pdf(user, p.kind, tenant.id, inv.id)
        ie.deliver(d["from"], to, cc, p.subject.strip(), p.body, pdf, d["filename"],
                   reply_to=(settings.email_from or None))
    except Exception as exc:  # noqa: BLE001 - say why, record nothing
        raise HTTPException(status_code=502, detail=f"Not sent: {exc}")
    ie.stamp(inv, to, cc)
    db.commit()
    return {"emailed_at": inv.emailed_at, "emailed_to": inv.emailed_to}
