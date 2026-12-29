"""Late ticket reminders in our own WhatsApp group (2026-12-24).

One message to ONE group - the internal group the owner picks on the WhatsApp inbox page - with the
tickets still not fixed after LATE_HOURS, under the person who has them, tagged by name.

- Once a day at the chosen hour (IST), never on Sunday, nothing when nothing is late.
- Nothing goes out by itself until the owner has sent the first one with "Send now" and WhatsApp
  took it (reminders["started"]).
- A group whose messages become tickets can never be the reminder group. The WhatsApp worker checks
  the group again itself (logicopilot/whatsapp-worker/src/inbox.js) and never sends the same one twice.
- No AI: plain rules. Settings live in SupportWaChannel.reminders:
  {jid, name, hour, on, members: {login id: WhatsApp member id}, started, day, last: {...}}.
"""
from __future__ import annotations

import json
import re
import uuid
from datetime import timedelta

from sqlalchemy.orm import Session

from app.core import bi_queue, support_inbox as inbox
from app.models.support_whatsapp import SupportWaChannel, SupportWaGroup

DEFAULT_HOUR = 10
LATEST_HOURS = 3            # link down at the hour: still sent up to this much later, else tomorrow
PER_PERSON = 8              # tickets named per person; the rest are counted


def k_members() -> str:
    return f"wa:members:{inbox.INBOX_ID}"


def settings(ch: SupportWaChannel) -> dict:
    return {"jid": "", "name": "", "hour": DEFAULT_HOUR, "on": True, "members": {}, "started": False,
            "day": "", "last": None, **(ch.reminders or {})}


def group_jid(db: Session) -> str:
    """The one group the worker may send to ("" = none)."""
    ch = db.get(SupportWaChannel, inbox.INBOX_ID)
    jid = settings(ch)["jid"] if ch is not None else ""
    return "" if jid and _is_read(db, jid) else jid


def _is_read(db: Session, jid: str) -> bool:
    return db.query(SupportWaGroup).filter(SupportWaGroup.jid == jid, SupportWaGroup.watching.is_(True)).first() is not None


def members() -> list[dict]:
    """The reminder group's members: [{"id", "phone"}] (Redis, kept by the worker, never stored)."""
    c = bi_queue.client()
    try:
        got = json.loads((c.get(k_members()) if c is not None else None) or "{}")
        return got.get("members", []) if isinstance(got, dict) else []
    except Exception:  # noqa: BLE001
        return []


def save(db: Session, *, jid: str, hour: int, on: bool, people: dict[str, str]) -> None:
    ch = inbox.channel(db)
    s = settings(ch)
    if jid and not jid.endswith("@g.us"):
        raise ValueError("Pick a WhatsApp group.")
    if jid and _is_read(db, jid):
        raise ValueError("Messages in this group become tickets, so reminders cannot go there. Pick your internal group.")
    if not 0 <= hour <= 23:
        raise ValueError("Pick an hour of the day.")
    if jid != s["jid"]:
        known = next((g for g in inbox.live_groups() if g.get("id") == jid), None)
        if jid and known is None:
            raise ValueError("This group is not in the list. Press Refresh list on the Groups tab.")
        # Another group: start over - people are matched again, and its first message is sent by hand.
        s.update(jid=jid, name=(known or {}).get("name", "")[:255], members={}, started=False, day="", last=None)
    else:
        s["members"] = {str(k): str(v) for k, v in people.items() if v}
    s.update(hour=hour, on=on)
    ch.reminders = s
    db.commit()
    bi_queue.command(inbox.INBOX_ID, "watch")


def _clean(text: str, limit: int = 70) -> str:
    t = re.sub(r"\s+", " ", re.sub(r"[*_~`@]", " ", text or "")).strip()
    return t if len(t) <= limit else t[: limit - 1].rstrip() + "…"


def build(db: Session) -> dict:
    """The message as it stands now: {"count", "text" (with real tags), "preview", "mentions", "untagged"}."""
    from app.api.v1.support_items import LATE_HOURS, URGENT, _key, _names
    from app.models.support_item import SupportItem

    now = inbox.now()
    late = (db.query(SupportItem).filter(SupportItem.status != "fixed",
                                         SupportItem.created_at <= now - timedelta(hours=LATE_HOURS))
            .order_by(SupportItem.created_at).all())
    users, _ = _names(db, late)
    who_is = settings(inbox.channel(db))["members"]
    by: dict[str, list] = {}
    for i in late:
        by.setdefault(i.assigned_to_id if users.get(i.assigned_to_id) else "", []).append(i)
    mentions, untagged, parts, shown = [], [], [], []
    for uid, rows in sorted(by.items(), key=lambda kv: (not kv[0], -len(kv[1]))):
        rows.sort(key=lambda i: i.priority not in URGENT)               # high first, the oldest on top
        name = _clean(users.get(uid, "")) if uid else ""
        wa = who_is.get(uid, "")
        if wa:
            mentions.append(wa)
        elif uid:
            untagged.append(name)
        n = f"{len(rows)} ticket{'' if len(rows) == 1 else 's'}"
        lines = []
        for i in rows[:PER_PERSON]:
            days = (now - inbox.aware(i.created_at)).days
            state = "in progress" if i.status == "in_progress" else "not started"
            lines.append(f"• {_key(i.number)} {_clean(i.title)}: {days} days, {state}{', high priority' if i.priority in URGENT else ''}")
        if len(rows) > PER_PERSON:
            lines.append(f"• and {len(rows) - PER_PERSON} more")
        body = "\n".join(lines)
        name = name or "Not assigned"
        parts.append(f"{'@' + wa.split('@')[0] if wa else name}, {n}\n{body}")
        shown.append(f"{'@' if wa else ''}{name}, {n}\n{body}")
    top = "*Tickets waiting over 2 days*\n\n"
    end = "\n\nPlease press Start on the one you take."
    return {"count": len(late), "mentions": mentions, "untagged": untagged,
            "text": top + "\n\n".join(parts) + end if late else "",
            "preview": top + "\n\n".join(shown) + end if late else ""}


def send(db: Session, by: str) -> None:
    """Queue one reminder for the worker. ValueError = why it cannot go."""
    ch = inbox.channel(db)
    s = settings(ch)
    if not s["jid"] or not group_jid(db):
        raise ValueError("Pick your internal group first.")
    if ch.status != "connected" or not bi_queue.live(inbox.INBOX_ID).get("worker"):
        raise ValueError("WhatsApp is not connected.")
    last = s["last"] or {}
    if last.get("status") == "sending" and inbox.now().timestamp() - last.get("at", 0) < 120:
        raise ValueError("The last reminder is still being sent.")
    m = build(db)
    if not m["count"]:
        raise ValueError("No ticket is waiting over 2 days.")
    send_id, at = uuid.uuid4().hex, inbox.now().timestamp()
    # Written down before it is queued: a crash in between loses one reminder, never sends two.
    ch.reminders = {**s, "day": _today(), "last": {"id": send_id, "at": at, "by": by, "status": "sending",
                                                   "count": m["count"], "error": ""}}
    db.commit()
    bi_queue.enqueue_send(inbox.INBOX_ID, {"send_id": send_id, "kind": "reminder", "jid": s["jid"], "at": at,
                                           "text": m["text"], "mentions": m["mentions"]})


def say(db: Session, text: str) -> bool:
    """One plain line to the same internal group (an alert, app/core/support_alerts.py). Only once the owner has
    sent the first reminder there, and only while WhatsApp is connected. True = queued."""
    ch = db.get(SupportWaChannel, inbox.INBOX_ID)
    if ch is None or not settings(ch)["started"] or not group_jid(db):
        return False
    if ch.status != "connected" or not bi_queue.live(inbox.INBOX_ID).get("worker"):
        return False
    bi_queue.enqueue_send(inbox.INBOX_ID, {"send_id": uuid.uuid4().hex, "kind": "reminder", "jid": group_jid(db),
                                           "at": inbox.now().timestamp(), "text": text, "mentions": []})
    return True


def handle_event(db: Session, ev: dict) -> None:
    """The worker says the reminder went out, or why it did not."""
    ch = inbox.channel(db)
    s = settings(ch)
    last = s["last"] or {}
    if not last or last.get("id") != ev.get("send_id"):
        return
    ok = ev.get("type") == "sent"
    ch.reminders = {**s, "started": s["started"] or ok,
                    "last": {**last, "status": "sent" if ok else "failed", "error": str(ev.get("error") or "")[:300]}}
    db.commit()


def _local():
    return inbox.now().astimezone(inbox._LOCAL)


def _today() -> str:
    return _local().date().isoformat()


def tick(db: Session) -> bool:
    """The daily one, when it is due. True = queued."""
    ch = db.get(SupportWaChannel, inbox.INBOX_ID)
    if ch is None:
        return False
    s, t = settings(ch), _local()
    if not (s["on"] and s["started"] and s["jid"]) or s["day"] == _today() or t.weekday() == 6:
        return False
    if not s["hour"] <= t.hour < s["hour"] + LATEST_HOURS:
        return False
    if ch.status != "connected" or not bi_queue.live(inbox.INBOX_ID).get("worker"):
        return False                                    # looked at again in 20 seconds
    if not build(db)["count"]:
        ch.reminders = {**s, "day": _today()}           # nothing late at the hour: done for today
        db.commit()
        return False
    send(db, "schedule")
    return True
