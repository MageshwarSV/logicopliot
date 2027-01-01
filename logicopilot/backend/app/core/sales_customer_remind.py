"""The customer's own messages about a demo (Senthil, 30 Dec 2026 and 1 Jan 2027): one WhatsApp from Cargora AI's official
number (Meta Cloud API) the moment it is booked (send_booked) and one an hour before, to each person at the customer chosen in the demo (the operations team, not the owner, say). The texts are
templates Meta approves; nothing else can be sent to someone who has not written to us first.

The teammate who joins every demo (Sales > Team) needs no login: at 09:00 one WhatsApp with
all of today's demos, and one an hour before each.

Claimed before it is sent, so it never goes twice. When it cannot go (no link, not approved yet, Meta refuses),
who conducts and who booked the demo get a phone notification to call the customer instead."""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.core import sales_push, wa_cloud

log = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")
ONLINE, OFFICE = "cargora_ai_demo_online", "cargora_ai_demo_office"
BOOKED_ONLINE, BOOKED_OFFICE = "cargora_ai_demo_booked_online", "cargora_ai_demo_booked_office"
TEAM, TEAM_DAY = "cargora_ai_demo_team", "cargora_ai_demo_team_day"
EARLIEST, LATEST = timedelta(minutes=62), timedelta(minutes=45)      # the text says "in 1 hour"
CONTACT = "Viswa"                                                    # who the customer calls; Sales > Team changes it


def contact(db: Session) -> dict:
    from app.core.system_settings import get_system_settings
    c = get_system_settings(db).sales_config or {}
    return {"contact_name": c.get("contact_name") or CONTACT, "contact_phone": c.get("contact_phone") or "",
            "join_name": c.get("join_name") or "", "join_phone": c.get("join_phone") or ""}


def numbers(phone: str) -> list[str]:
    """The numbers in a phone field; some leads hold two people's: "98400 00001 / 98400 00002"."""
    return [n.strip() for n in re.split(r"[/,;|&\n]+", phone or "") if len(wa_cloud.digits(n)) >= 10]


def chosen(a) -> list[dict]:
    """Who gets this demo's reminder. The first form of the column held one person, not a list."""
    r = a.remind or []
    return [p for p in ([r] if isinstance(r, dict) else r) if p.get("phone")]


def people(db: Session, lead) -> list[dict]:
    """Everyone at the lead with a number, once each: its People, then the main contact."""
    from app.models.sales import SalesContact

    rows = [(p.name, p.role, n) for p in db.query(SalesContact).filter(SalesContact.lead_id == lead.id).order_by(SalesContact.created_at)
            for n in numbers(p.phone)[:1]]
    mine = numbers(lead.phone) + numbers(lead.alt_phone)
    names = [n.strip() for n in (lead.contact_name or "").split("/") if n.strip()]
    names = names if len(names) == len(mine) else [(lead.contact_name or "").strip()] * len(mine)     # "Kumar / Ram" with two numbers
    rows += [(n, lead.contact_role if i == 0 else "", p) for i, (n, p) in enumerate(zip(names, mine))]
    out: dict[str, dict] = {}
    for name, role, phone in rows:
        out.setdefault(wa_number(phone)[-10:], {"name": name, "role": role, "phone": phone})
    return list(out.values())


def _when(a) -> list[str]:
    at = (a.at if a.at.tzinfo else a.at.replace(tzinfo=timezone.utc)).astimezone(IST)
    return [f"{at:%A}, {at.day} {at:%b}", at.strftime("%I:%M %p").lstrip("0")]


def message(db: Session, a, name: str, booked: bool = False) -> tuple[str, list[str]]:
    """The template and its values for one demo and one person; the booking's templates take the same values."""
    c = contact(db)
    call = c["contact_name"] + (f": {c['contact_phone']}" if c["contact_phone"] else "")
    values = [name or "Sir / Madam", *_when(a)]
    if a.demo_type == "online":
        return BOOKED_ONLINE if booked else ONLINE, [*values, a.place.strip(), call]
    return BOOKED_OFFICE if booked else OFFICE, [*values, call]


def _send(db: Session, to: str, template: str, values: list[str], key: str, client) -> str:
    """"" when Meta accepted it, else why not."""
    try:
        m = wa_cloud.send_template(
            db, to=wa_number(to), template=template, purpose="demo_reminder", dedupe_key=key, client=client,
            components=[{"type": "body", "parameters": [{"type": "text", "text": wa_cloud.clean_param(v, 600)} for v in values]}])
    except wa_cloud.WaCloudError as e:
        log.warning("%s not sent (%s): %s", template, key, e)
        return "WhatsApp is not open for this number"
    return "WhatsApp did not accept it" if m.status == "failed" else ""


def _day(db: Session, now: datetime, join: dict, client) -> int:
    """From 09:00: today's demos in one message, once a day. A day without demos sends nothing."""
    from app.models.sales import SalesAppointment, SalesLead

    start, end = sales_push._day_bounds(now)
    if not join["join_phone"] or now.astimezone(IST).hour < sales_push.DIGEST_HOUR:
        return 0
    rows = db.query(SalesAppointment).filter(SalesAppointment.status == "planned", SalesAppointment.at > now,
                                             SalesAppointment.at < end).order_by(SalesAppointment.at).all()
    day = now.astimezone(IST)
    if not rows or not sales_push.claim(db, f"joins-day:{day.date().isoformat()}"):
        return 0
    names = dict(db.query(SalesLead.id, SalesLead.company).filter(SalesLead.id.in_({a.lead_id for a in rows})).all())
    # one line: a template's value may not hold line breaks
    text = "; ".join(f"{_when(a)[1]} {names.get(a.lead_id, 'a lead')} ({'online' if a.demo_type == 'online' else 'at their office'})" for a in rows)
    return int(not _send(db, join["join_phone"], TEAM_DAY, [join["join_name"] or "Team", f"{day:%A}, {day.day} {day:%b}", str(len(rows)), text],
                         f"joins-day:{day.date().isoformat()}", client))


def _to_customer(db: Session, a, company: str, client, booked: bool = False, now: datetime | None = None) -> int:
    """The booking's message or the reminder, once to each person chosen; the team is told when one cannot go."""
    at = a.at if a.at.tzinfo else a.at.replace(tzinfo=timezone.utc)
    sent, failed = 0, {}
    for p in chosen(a):
        phone = wa_number(p["phone"])[-10:]
        mark = f"booked:{a.id}:{phone}" if booked else f"customer:{a.id}:{at.isoformat()}:{phone}"
        if not sales_push.claim(db, mark):
            continue
        why = "the demo has no meeting link"
        if a.demo_type != "online" or a.place.strip().startswith("https://"):
            key = f"demo-booked:{a.id}:{phone}" if booked else f"demo:{a.id}:{int(at.timestamp())}:{phone}"
            why = _send(db, p["phone"], *message(db, a, p.get("name") or "", booked), key, client)
        sent += not why
        if why:
            failed[p.get("name") or p["phone"]] = why
    if failed:
        title = "Booking WhatsApp not sent - please tell the customer" if booked else "Customer not reminded - please call"
        sales_push.notify(db, [a.with_id, a.booked_by_id], title, f"{company}, {', '.join(failed)}: {next(iter(failed.values()))}.",
                          f"/sales/lead/{a.lead_id}", f"{'booked' if booked else 'customer'}-{a.id}", now=now)
    return sent


def send_booked(db: Session, demo_id: str, client=None) -> int:
    """"Your demo is booked", to the same people as the reminder. Not for a demo already past or cancelled."""
    from app.models.sales import SalesAppointment, SalesLead

    a = db.get(SalesAppointment, demo_id)
    if a is None or a.status != "planned" or (a.at if a.at.tzinfo else a.at.replace(tzinfo=timezone.utc)) <= datetime.now(timezone.utc):
        return 0
    lead = db.get(SalesLead, a.lead_id)
    return _to_customer(db, a, lead.company if lead else "A lead", client, booked=True)


def booked_later(session_factory, demo_id: str) -> None:
    """For BackgroundTasks: after the reply has gone, in its own session."""
    db = session_factory()
    try:
        send_booked(db, demo_id)
    except Exception:
        log.exception("booking WhatsApp of demo %s", demo_id)
    finally:
        db.close()


def send_due(db: Session, now: datetime | None = None, client=None) -> int:
    """One pass (every 5 minutes, with the team's reminders). Returns how many Meta accepted."""
    from app.models.sales import SalesAppointment, SalesLead

    now = now or datetime.now(timezone.utc)
    join = contact(db)
    sent = _day(db, now, join, client)
    for a in db.query(SalesAppointment).filter(SalesAppointment.status == "planned", SalesAppointment.at > now + LATEST,
                                               SalesAppointment.at <= now + EARLIEST).all():
        at = a.at if a.at.tzinfo else a.at.replace(tzinfo=timezone.utc)
        lead = db.get(SalesLead, a.lead_id)
        company = lead.company if lead else "A lead"
        if join["join_phone"] and sales_push.claim(db, f"joins:{a.id}:{at.isoformat()}"):
            where = (a.place.strip() or "Online, no link yet") if a.demo_type == "online" else (a.place.strip() or "At their office")
            why = _send(db, join["join_phone"], TEAM,
                        [join["join_name"] or "Team", company, *_when(a), a.with_name or "the team", where],
                        f"joins:{a.id}:{int(at.timestamp())}", client)
            sent += not why
            if why:
                sales_push.notify(db, [a.with_id, a.booked_by_id], f"{join['join_name'] or 'Your teammate'} not reminded - please tell them",
                                  f"{company}: {why}.", f"/sales/lead/{a.lead_id}", f"joins-{a.id}", now=now)
        sent += _to_customer(db, a, company, client, now=now)
    return sent


def wa_number(phone: str) -> str:
    d = wa_cloud.digits(phone)
    return "91" + d[-10:] if len(d) in (10, 11) else d
