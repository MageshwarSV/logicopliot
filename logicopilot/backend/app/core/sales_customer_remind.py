"""The customer's own reminder of a demo (Senthil, 30 Dec 2026): one WhatsApp message from Cargora AI's official number
(Meta Cloud API) an hour before, when the person who booked it left "WhatsApp reminder" on. The two texts are
templates Meta approves; nothing else can be sent to someone who has not written to us first.

Claimed before it is sent, so it never goes twice. When it cannot go (no link, not approved yet, Meta refuses),
who conducts and who booked the demo get a phone notification to call the customer instead."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.core import sales_push, wa_cloud

log = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")
ONLINE, OFFICE = "cargora_ai_demo_online", "cargora_ai_demo_office"
EARLIEST, LATEST = timedelta(minutes=62), timedelta(minutes=45)      # the text says "in 1 hour"
CONTACT = "Viswa"                                                    # who the customer calls; Sales > Team changes it


def contact(db: Session) -> dict:
    from app.core.system_settings import get_system_settings
    c = get_system_settings(db).sales_config or {}
    return {"contact_name": c.get("contact_name") or CONTACT, "contact_phone": c.get("contact_phone") or ""}


def message(db: Session, a) -> tuple[str, list[str]]:
    """The template and its values for one demo."""
    at = a.at if a.at.tzinfo else a.at.replace(tzinfo=timezone.utc)
    at = at.astimezone(IST)
    c = contact(db)
    call = c["contact_name"] + (f": {c['contact_phone']}" if c["contact_phone"] else "")
    values = [a.remind.get("name") or "Sir / Madam", f"{at:%A}, {at.day} {at:%b}", at.strftime("%I:%M %p").lstrip("0")]
    if a.demo_type == "online":
        return ONLINE, [*values, a.place.strip(), call]
    return OFFICE, [*values, call]


def send_due(db: Session, now: datetime | None = None, client=None) -> int:
    """One pass (every 5 minutes, with the team's reminders). Returns how many Meta accepted."""
    from app.models.sales import SalesAppointment, SalesLead

    now = now or datetime.now(timezone.utc)
    sent = 0
    for a in db.query(SalesAppointment).filter(SalesAppointment.status == "planned", SalesAppointment.at > now + LATEST,
                                               SalesAppointment.at <= now + EARLIEST).all():
        if not a.remind or not a.remind.get("phone"):
            continue
        at = a.at if a.at.tzinfo else a.at.replace(tzinfo=timezone.utc)
        if not sales_push.claim(db, f"customer:{a.id}:{at.isoformat()}"):
            continue
        why = ""
        if a.demo_type == "online" and not a.place.strip().startswith("https://"):
            why = "the demo has no meeting link"
        else:
            template, values = message(db, a)
            try:
                m = wa_cloud.send_template(
                    db, to=wa_number(a.remind["phone"]), template=template, purpose="demo_reminder",
                    components=[{"type": "body", "parameters": [{"type": "text", "text": wa_cloud.clean_param(v, 300)} for v in values]}],
                    dedupe_key=f"demo:{a.id}:{int(at.timestamp())}", client=client)
                if m.status == "failed":
                    why = "WhatsApp did not accept it"
            except wa_cloud.WaCloudError as e:
                log.warning("demo reminder for %s not sent: %s", a.id, e)
                why = "WhatsApp is not open for this number"
        if not why:
            sent += 1
            continue
        lead = db.get(SalesLead, a.lead_id)
        sales_push.notify(db, [a.with_id, a.booked_by_id], "Customer not reminded - please call",
                          f"{lead.company if lead else 'A demo'}: {why}.", f"/sales/lead/{a.lead_id}", f"customer-{a.id}", now=now)
    return sent


def wa_number(phone: str) -> str:
    d = wa_cloud.digits(phone)
    return "91" + d[-10:] if len(d) in (10, 11) else d
