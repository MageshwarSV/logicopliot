"""Emailing a Cargora invoice (SaaS Finance, 1 Dec 2026): the tax invoice as a PDF attachment and a
short summary in the message.

    To   the customer's billing email (Tenant.billing_email, comma-separated for several)
    CC   the customer's own CC (Tenant.billing_email_cc) + the organisation CC on Invoice
         Settings (InvoiceSettings.email_cc)
    From Invoice Settings' sender (email_from_name <email_from>, default sales@axioralabs.ai),
         sent through the billing mailbox (BILLING_SMTP_* in .env, else SMTP_*)

The PDF is the same tax invoice page Finance previews (frontend InvoicePrintPage.tsx), opened in a
headless browser (Playwright's Chromium, as auto-print does) and printed to PDF - so the PDF and
the screen can never differ. Finance checks and edits the addresses and message before sending.

Also here: the due date rule (due_date_for) used when an invoice is raised.
"""
from __future__ import annotations

import re
import smtplib
import ssl
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr, getaddresses, parseaddr

from sqlalchemy.orm import Session

DEFAULT_FROM = "sales@axioralabs.ai"
DEFAULT_FROM_NAME = "Axiora Labs"
DUE_RULES = ("next_month_first", "days")
_EMAIL = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")


# ------------------------------------------------------------------ due date

def due_date_for(settings, invoice_date: date) -> date:
    """The 1st of the month after the invoice date (Invoice Settings' default), or the invoice
    date + due_days when the rule is "days"."""
    if (getattr(settings, "due_rule", None) or "next_month_first") == "days":
        return invoice_date + timedelta(days=getattr(settings, "due_days", 0) or 0)
    y, m = (invoice_date.year + 1, 1) if invoice_date.month == 12 else (invoice_date.year, invoice_date.month + 1)
    return date(y, m, 1)


# ------------------------------------------------------------------ addresses

def split_addresses(text: str | list[str] | None) -> list[str]:
    """"a@x.com, "Senthil" <b@y.in>; c@z.co" -> each address once, in order. A display name is
    kept ("Senthil" <b@y.in>), as pasted from a mail program; the same address twice counts once."""
    raw = ", ".join(text) if isinstance(text, list) else (text or "")
    out: list[str] = []
    seen: set[str] = set()
    for name, addr in getaddresses([raw.replace(";", ",")]):
        addr = addr.strip()
        if not addr:
            if name.strip():
                out.append(name.strip())          # left for check_addresses to refuse
            continue
        if addr.lower() in seen:
            continue
        seen.add(addr.lower())
        out.append(formataddr((name.strip(), addr)) if name.strip() else addr)
    return out


def check_addresses(addrs: list[str]) -> None:
    bad = [a for a in addrs if not _EMAIL.match(parseaddr(a)[1] or "")]
    if bad:
        raise ValueError(f"Not an email address: {', '.join(bad)}")


def _ddmmyyyy(iso: str | None) -> str:
    return f"{iso[8:10]}/{iso[5:7]}/{iso[0:4]}" if iso and len(iso) >= 10 else (iso or "")


def _money(n: float) -> str:
    whole, frac = f"{n:.2f}".split(".")
    # Indian grouping: 12,34,567.89
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return "₹" + ",".join(groups + [tail]) + "." + frac


def _period(kind: str, inv) -> str:
    if kind == "manual":
        return inv.period_label or ""
    d = date.fromisoformat(inv.period_start)
    return d.strftime("%B %Y")


def draft(db: Session, kind: str, inv, tenant, settings) -> dict:
    """The email as Finance first sees it: addresses from the customer and Invoice Settings, a
    subject, and a summary message (all editable before sending)."""
    from app.core.config import get_settings

    to = split_addresses(getattr(tenant, "billing_email", None))
    cc = split_addresses(getattr(tenant, "billing_email_cc", None))
    have = {parseaddr(x)[1].lower() for x in to + cc}
    for a in split_addresses(getattr(settings, "email_cc", None)):
        if parseaddr(a)[1].lower() not in have:
            cc.append(a)
    seller = (settings.seller_name or "Axiora Labs").strip()
    customer = (getattr(tenant, "billing_legal_name", None) or tenant.name or "").strip()
    period = _period(kind, inv)
    subject = f"Invoice {inv.invoice_number}" + (f" - {period}" if period else "") + f" - {seller}"
    lines = [
        f"Dear {customer} team,",
        "",
        f"Please find attached our invoice {inv.invoice_number}" + (f" for {period}" if period else "") + ".",
        "",
        f"Invoice number : {inv.invoice_number}",
        f"Invoice date   : {_ddmmyyyy(inv.invoice_date)}",
    ]
    if period:
        lines.append(f"Period         : {period}")
    lines += [
        f"Amount (incl. GST) : {_money(inv.total_amount)}",
        f"Due date       : {_ddmmyyyy(inv.due_date)}",
        "",
    ]
    base = _site_base(get_settings())
    if kind == "usage" and base:
        lines += [f"You can view and pay it online at {base}/tenant-admin/invoices", ""]
    if settings.bank_details:
        lines += ["Bank details for transfer:", settings.bank_details.strip(), "Please quote the invoice number.", ""]
    lines += ["Thank you for your business.", "", "Regards,", seller]
    if settings.email or settings.phone:
        lines.append(" | ".join(x for x in (settings.email, settings.phone) if x))
    sender = (settings.email_from or DEFAULT_FROM).strip()
    return {
        "to": to, "cc": cc, "subject": subject, "body": "\n".join(lines),
        "from": formataddr(((settings.email_from_name or DEFAULT_FROM_NAME).strip(), sender)),
        "filename": pdf_filename(inv.invoice_number),
    }


def pdf_filename(number: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "-", number or "invoice").strip("-") + ".pdf"


# ------------------------------------------------------------------ PDF

def _site_base(s) -> str:
    return (getattr(s, "print_render_base_url", "") or (s.cors_origins_list[0] if s.cors_origins_list else "")).rstrip("/")


@contextmanager
def _browser():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover - playwright is in requirements.txt
        raise RuntimeError("The PDF maker (Playwright) is not installed on this server.") from exc
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
        except Exception:  # noqa: BLE001 - Playwright's own Chromium not downloaded: try installed Chrome
            try:
                browser = p.chromium.launch(headless=True, channel="chrome")
            except Exception as exc:  # noqa: BLE001
                raise RuntimeError("The PDF browser is not installed on this server "
                                   "(run: venv/bin/playwright install --with-deps chromium).") from exc
        try:
            yield browser
        finally:
            browser.close()


def html_pdf(html: str) -> bytes:
    """A page of our own, complete in itself (nothing is loaded from anywhere), as an A4 PDF."""
    with _browser() as browser:
        page = browser.new_page()
        page.set_content(html, wait_until="load", timeout=30000)
        return page.pdf(format="A4", print_background=True,
                        margin={"top": "14mm", "bottom": "14mm", "left": "14mm", "right": "14mm"})


def render_pdf(user, kind: str, tenant_id: str, invoice_id: str) -> bytes:
    """The tax invoice page, printed to A4 PDF by a headless browser signed in as `user` (the
    Finance user pressing Send). Raises RuntimeError with a plain reason on failure."""
    from app.core.config import get_settings
    from app.core.deps import ACCESS_TOKEN_COOKIE
    from app.core.security import create_access_token

    s = get_settings()
    base = _site_base(s)
    if not base:
        raise RuntimeError("No website address to draw the invoice from (PRINT_RENDER_BASE_URL).")
    url = f"{base}/saas-finance/invoices/{tenant_id}/{invoice_id}/print" + ("?manual=1" if kind == "manual" else "")
    token = create_access_token(user_id=user.id, role=user.role, tenant_id=user.tenant_id)
    with _browser() as browser:
        ctx = browser.new_context(viewport={"width": 1000, "height": 1400})
        ctx.add_cookies([{"name": ACCESS_TOKEN_COOKIE, "value": token, "url": base}])
        page = ctx.new_page()
        page.goto(url, wait_until="networkidle", timeout=45000)
        try:
            page.get_by_text("TAX INVOICE", exact=False).first.wait_for(timeout=20000)
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError("The invoice page did not load for the PDF.") from exc
        page.add_style_tag(content="html,body,#root,#root>div{background:#fff !important}")   # white page
        return page.pdf(format="A4", print_background=True,
                        margin={"top": "10mm", "bottom": "10mm", "left": "8mm", "right": "8mm"})


# ------------------------------------------------------------------ sending

def mail_configured() -> bool:
    from app.core.config import get_settings

    s = get_settings()
    return bool((s.billing_smtp_host or s.smtp_host) and (s.billing_smtp_user or s.smtp_user))


def deliver(sender: str, to: list[str], cc: list[str], subject: str, body: str,
            attachment: bytes, filename: str, reply_to: str | None = None) -> None:
    """Sends through the billing mailbox (BILLING_SMTP_*), else the general SMTP_* one."""
    from app.core.config import get_settings

    s = get_settings()
    host = s.billing_smtp_host or s.smtp_host
    port = int(s.billing_smtp_port or s.smtp_port or 465)
    user = s.billing_smtp_user or s.smtp_user
    password = s.billing_smtp_password if s.billing_smtp_user else s.smtp_password
    if not host or not user:
        raise RuntimeError("Email is not set up on the server (BILLING_SMTP_HOST / BILLING_SMTP_USER / "
                           "BILLING_SMTP_PASSWORD in .env).")
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    if reply_to:
        msg["Reply-To"] = reply_to
    msg["Subject"] = subject
    msg.set_content(body)
    msg.add_attachment(attachment, maintype="application", subtype="pdf", filename=filename)
    if port == 465:
        with smtplib.SMTP_SSL(host, 465, context=ssl.create_default_context(), timeout=30) as smtp:
            smtp.login(user, password)
            smtp.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=30) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            smtp.login(user, password)
            smtp.send_message(msg)


def stamp(inv, to: list[str], cc: list[str]) -> None:
    inv.emailed_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    inv.emailed_to = ", ".join(to + cc)[:2000]
