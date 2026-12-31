"""Invoice mails that go by themselves (SaaS Finance, 31 Dec 2026).

  Invoice   Once a month is over (12:30 AM on the 1st, India time - billing.billing_today), every
            customer's usage invoice is raised and emailed: the same PDF, addresses and message as
            Finance's own Email button (app/core/invoice_email.py). On New Year's Day it is raised
            as always, but the mail waits for 2 January.
  Receipt   Once an invoice is marked paid - by Finance, or by an online payment - a payment
            receipt PDF goes to the same addresses. Two minutes later, so that a wrong click can
            be taken back.

Each is switched on in Invoice Settings > Email, and only counts from then on: an older invoice or
payment is never mailed. An invoice Finance already emailed by hand, or already paid, is not
mailed again. One website process works (a Redis lock, a file lock without Redis). What cannot be
sent is tried again every 10 minutes for 3 days; the reason stands beside the invoice.
"""
from __future__ import annotations

import fcntl
import html
import logging
import os
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core import invoice_email as ie

logger = logging.getLogger(__name__)

CHECK_EVERY = 60
GRACE = timedelta(minutes=2)            # after "paid", before the receipt goes
WINDOW = timedelta(days=3)              # older than this is left to Finance
RETRY = timedelta(minutes=10)
LOCK_KEY, LOCK_SECONDS = "finance:invoice-auto:lock", 300

_me = uuid.uuid4().hex
_started = False
_guard = threading.Lock()
_lock_file = None
_next_try: dict[tuple[str, str], datetime] = {}
_went: dict[tuple[str, str], tuple[list[str], list[str]]] = {}   # sent, but not yet written down


def _when(text: str | None) -> datetime | None:
    try:
        d = datetime.fromisoformat(text or "")
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _utc(d: datetime | None) -> datetime | None:
    return d if d is None or d.tzinfo else d.replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------- the receipt

def receipt_draft(db: Session, kind: str, inv, tenant, settings) -> dict:
    """Subject, message, addresses and the receipt page of a paid invoice."""
    from app.core.billing import IST
    from app.core.tax_invoice import amount_in_words, buyer_snapshot, seller_snapshot
    from app.models.invoice_payment import InvoicePayment

    base = ie.draft(db, kind, inv, tenant, settings)
    seller, buyer = inv.seller or seller_snapshot(settings), inv.buyer or buyer_snapshot(tenant)
    paid = _when(inv.paid_at) or datetime.now(timezone.utc)
    paid_on = paid.astimezone(IST).strftime("%d/%m/%Y")
    online = None
    if kind == "usage":
        online = (db.query(InvoicePayment)
                  .filter(InvoicePayment.invoice_id == inv.id, InvoicePayment.status == "paid").first())
    rows = [("Invoice number", inv.invoice_number), ("Invoice date", ie._ddmmyyyy(inv.invoice_date)),
            ("For", ie._period(kind, inv)), ("Payment recorded on", paid_on)]
    if online is not None:
        rows += [("Paid by", "Online payment" + (f" ({online.method})" if online.method else "")),
                 ("Payment reference", online.razorpay_payment_id)]
        if round(online.total_amount - online.invoice_amount, 2) > 0:
            rows.append(("Online payment charge, paid on top", ie._money(online.total_amount - online.invoice_amount)))
    rows = [(k, v) for k, v in rows if v]
    amount = ie._money(inv.total_amount)
    who = (seller.get("name") or "Axiora Labs").strip()
    body = [f"Dear {(buyer.get('name') or tenant.name or '').strip()} team,", "",
            f"Thank you. We have received your payment for invoice {inv.invoice_number}. The receipt is attached.", "",
            f"Amount : {amount}", *(f"{k} : {v}" for k, v in rows), "", "Regards,", who]
    if settings.email or settings.phone:
        body.append(" | ".join(x for x in (settings.email, settings.phone) if x))
    return {**base, "subject": f"Payment receipt - {inv.invoice_number} - {who}", "body": "\n".join(body),
            "filename": "Receipt-" + ie.pdf_filename(inv.invoice_number),
            "html": _receipt_page(seller, buyer, rows, amount, amount_in_words(inv.total_amount))}


def _receipt_page(seller: dict, buyer: dict, rows: list[tuple[str, str]], amount: str, words: str) -> str:
    def e(v) -> str:
        return html.escape(str(v or "")).replace("\n", "<br>")

    def party(p: dict) -> str:
        lines = [p.get("address"), p.get("state_name"), f"GSTIN {p['gstin']}" if p.get("gstin") else ""]
        return f"<b>{e(p.get('name'))}</b>" + "".join(f"<br>{e(x)}" for x in lines if x)

    table = "".join(f"<tr><td>{e(k)}</td><td>{e(v)}</td></tr>" for k, v in rows)
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>
body{{font:14px/1.55 -apple-system,"Segoe UI",Roboto,"Noto Sans",Arial,sans-serif;color:#1e293b;margin:0}}
h1{{font-size:24px;margin:0;letter-spacing:.02em}} .top{{display:flex;justify-content:space-between;gap:40px;border-bottom:2px solid #1e293b;padding-bottom:18px}}
.k{{color:#64748b;font-size:12px}} .amt{{background:#ecfdf5;border:1px solid #a7f3d0;border-radius:10px;padding:18px 22px;margin:26px 0}}
.amt b{{font-size:28px;display:block}} table{{width:100%;border-collapse:collapse}} td{{padding:9px 0;border-bottom:1px solid #e2e8f0}}
td:first-child{{color:#64748b;width:45%}} td:last-child{{font-weight:600}} .foot{{color:#64748b;font-size:12px;margin-top:28px}}
</style></head><body><div class="top"><div>{party(seller)}</div><h1>PAYMENT RECEIPT</h1></div>
<p style="margin-top:22px"><span class="k">Received from</span><br>{party(buyer)}</p>
<div class="amt"><span class="k">Amount received</span><b>{e(amount)}</b>{e(words)}</div>
<table>{table}</table><p class="foot">This is a computer generated receipt and needs no signature.</p></body></html>"""


# ---------------------------------------------------------------- sending

def _sender_user(db: Session):
    """The invoice page is drawn signed in; nobody pressed Send here, so as a Super Admin."""
    from app.models.user import SUPER_ADMIN, User

    u = db.query(User).filter(User.role == SUPER_ADMIN, User.is_active.is_(True)).order_by(User.created_at).first()
    if u is None:
        raise RuntimeError("No active Super Admin to draw the invoice as.")
    return u


def _send(db: Session, what: str, kind: str, inv, settings, now: datetime) -> bool:
    from app.models.tenant import Tenant

    key = (what, inv.id)
    try:
        if key not in _went:
            tenant = db.get(Tenant, inv.tenant_id)
            d = ie.draft(db, kind, inv, tenant, settings) if what == "invoice" else receipt_draft(db, kind, inv, tenant, settings)
            if not d["to"]:
                raise RuntimeError("the customer has no billing email (Customers > billing details)")
            ie.check_addresses(d["to"] + d["cc"])
            pdf = ie.render_pdf(_sender_user(db), kind, tenant.id, inv.id) if what == "invoice" else ie.html_pdf(d["html"])
            # Taking the PDF takes a while: paid / unpaid / emailed by hand in the meantime?
            db.commit()
            db.refresh(inv)
            if not (_invoice_due(inv) if what == "invoice" else _receipt_due(inv)):
                return False
            ie.deliver(d["from"], d["to"], d["cc"], d["subject"], d["body"], pdf, d["filename"],
                       reply_to=(settings.email_from or None))
            _went[key] = (d["to"], d["cc"])
        to, cc = _went[key]
        if what == "invoice":
            ie.stamp(inv, to, cc)
        else:
            inv.receipt_emailed_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            inv.receipt_emailed_to = ", ".join(to + cc)[:2000]
        inv.auto_email_error = None
        db.commit()
        _went.pop(key, None)
        _next_try.pop(key, None)
        logger.info("%s of %s emailed by itself", what, inv.invoice_number)
        return True
    except Exception as exc:  # noqa: BLE001 - the others must still go
        db.rollback()
        logger.warning("%s mail of invoice %s did not go", what, inv.id, exc_info=True)
        _next_try[key] = now + RETRY
        if key not in _went:
            try:
                inv.auto_email_error = f"{what.capitalize()} not emailed: {exc}"[:500]
                db.commit()
            except Exception:  # noqa: BLE001
                db.rollback()
        return False


def _invoice_due(inv) -> bool:
    return inv.emailed_at is None and inv.status == "unpaid" and (inv.total_amount or 0) > 0


def _receipt_due(inv) -> bool:
    return inv.receipt_emailed_at is None and inv.status == "paid" and (inv.total_amount or 0) > 0


def run_once(db: Session, now: datetime | None = None, keep_lock=lambda: True) -> int:
    """Raises and mails what is due. Returns how many mails went."""
    from app.core.billing import billing_today, ensure_invoices_finalized
    from app.models.invoice import Invoice
    from app.models.invoice_settings import SINGLETON_ID, InvoiceSettings
    from app.models.manual_invoice import ManualInvoice
    from app.models.tenant import Tenant

    now = now or datetime.now(timezone.utc)
    settings = db.get(InvoiceSettings, SINGLETON_ID)
    if settings is None or not (settings.auto_invoice_since or settings.auto_receipt_since) or not ie.mail_configured():
        return 0
    due: list[tuple[str, str, object]] = []

    since = _when(settings.auto_invoice_since)
    today = billing_today(now)
    if since and today.day <= WINDOW.days + 1:
        for (tid,) in db.query(Tenant.id).all():
            try:
                ensure_invoices_finalized(db, tid)
            except Exception:  # noqa: BLE001 - one customer's setting must not hold the others
                db.rollback()
                logger.exception("could not raise the invoice of customer %s", tid)
        last = (today.replace(day=1) - timedelta(days=1)).replace(day=1)
        new_year = (today.month, today.day) == (1, 1)       # no bill as a New Year's greeting
        for inv in db.query(Invoice).filter(Invoice.period_start == last.isoformat()).order_by(Invoice.fy_sequence).all():
            if not new_year and _invoice_due(inv) and _utc(inv.created_at) >= max(since, now - WINDOW):
                due.append(("invoice", "usage", inv))

    since = _when(settings.auto_receipt_since)
    if since:
        for kind, model in (("usage", Invoice), ("manual", ManualInvoice)):
            for inv in db.query(model).filter(model.status == "paid", model.receipt_emailed_at.is_(None)).all():
                paid = _when(inv.paid_at)
                if paid and _receipt_due(inv) and max(since, now - WINDOW) <= paid <= now - GRACE:
                    due.append(("receipt", kind, inv))

    sent = 0
    for what, kind, inv in due:
        if _next_try.get((what, inv.id), now) > now:
            continue
        if not keep_lock():
            break
        sent += _send(db, what, kind, inv, settings, now)
    return sent


# ---------------------------------------------------------------- the loop

def _hold_lock() -> bool:
    """One process sends, and keeps doing so while it runs. Redis first; a file lock without it."""
    from app.core.erp_redis_queue import _redis

    client = _redis()
    if client is not None:
        if client.set(LOCK_KEY, _me, nx=True, ex=LOCK_SECONDS):
            return True
        holder = client.get(LOCK_KEY)
        if (holder.decode() if isinstance(holder, bytes) else holder) != _me:
            return False
        client.expire(LOCK_KEY, LOCK_SECONDS)
        return True
    global _lock_file
    try:
        if _lock_file is None:
            from app.core.config import get_settings

            _lock_file = open(os.path.join(get_settings().uploads_dir or ".", ".invoice_auto.lock"), "a")
        fcntl.flock(_lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def start_loop() -> None:
    """main.py, website / all-in-one processes. Idempotent."""
    global _started
    from app.core.process_role import role

    with _guard:
        if _started or role() not in ("all", "web"):
            return
        _started = True

    def _loop() -> None:
        from app.db.session import SessionLocal

        while True:
            time.sleep(CHECK_EVERY)
            try:
                if _hold_lock():
                    db = SessionLocal()
                    try:
                        run_once(db, keep_lock=_hold_lock)
                    finally:
                        db.close()
            except Exception:  # noqa: BLE001 - tried again in a minute
                logger.exception("automatic invoice mails: the check failed")

    threading.Thread(target=_loop, daemon=True, name="invoice-auto").start()
