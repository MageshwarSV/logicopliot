"""WhatsApp BI Snapshots - the rules (2026-12-06, Batch 1). Transport: app/core/bi_queue.py.

- Off by default: the SaaS Admin allows it per customer (BiSettings.whatsapp_allowed).
- The customer links its EXISTING WhatsApp Business number as a linked device; the worker
  discards every incoming message - Cargora only sends.
- Only ticked groups ever receive anything; in test mode (WHATSAPP_TEST_GROUPS) only those ids.
- A daily cap per customer; each send has a unique dedupe key, so it is queued at most once.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from app.core import bi_queue
from app.models.bi_whatsapp import BiChannel, BiDestination, BiRender, BiSend, BiSettings

KIND = "whatsapp_web"


def now() -> datetime:
    return datetime.now(timezone.utc)


def settings_for(db: Session, tenant_id: str, *, create: bool = False) -> BiSettings | None:
    s = db.get(BiSettings, tenant_id)
    if s is None and create:
        s = BiSettings(tenant_id=tenant_id, whatsapp_allowed=False, daily_cap=50)
        db.add(s)
        db.flush()
    return s


def allowed(db: Session, tenant_id: str) -> bool:
    s = settings_for(db, tenant_id)
    return bool(s and s.whatsapp_allowed)


def channel_for(db: Session, tenant_id: str, *, create: bool = False) -> BiChannel | None:
    ch = db.query(BiChannel).filter(BiChannel.tenant_id == tenant_id, BiChannel.kind == KIND).first()
    if ch is None and create:
        ch = BiChannel(tenant_id=tenant_id, kind=KIND, status="off")
        db.add(ch)
        db.flush()
    return ch


def test_groups() -> set[str]:
    from app.core.config import get_settings

    return {g.strip() for g in (get_settings().whatsapp_test_groups or "").split(",") if g.strip()}


def sent_today(db: Session, tenant_id: str) -> int:
    start = now().replace(hour=0, minute=0, second=0, microsecond=0)
    return db.query(BiSend).filter(BiSend.tenant_id == tenant_id, BiSend.created_at >= start,
                                   BiSend.status != "failed").count()


# ------------------------------------------------------------------ connect / disconnect

def set_allowed(db: Session, tenant_id: str, on: bool) -> BiSettings:
    s = settings_for(db, tenant_id, create=True)
    s.whatsapp_allowed = on
    ch = channel_for(db, tenant_id)
    if ch is not None:
        # Off stops the session but keeps the link: switching back on reconnects without a scan.
        bi_queue.want(tenant_id, on and ch.status not in ("off", "logged_out"))
    db.commit()
    return s


def connect(db: Session, tenant_id: str) -> BiChannel:
    ch = channel_for(db, tenant_id, create=True)
    ch.status = "starting"
    ch.last_error = ""
    db.commit()
    bi_queue.want(tenant_id, True)
    return ch


def disconnect(db: Session, tenant_id: str) -> BiChannel:
    """Unlink: the worker logs the linked device out (it disappears from the phone's Linked
    devices) and the saved login is deleted when it confirms."""
    ch = channel_for(db, tenant_id, create=True)
    if ch.status in ("off", "logged_out") or not bi_queue.live(tenant_id).get("worker"):
        _forget(ch)                      # nothing running: forget the login now
        bi_queue.want(tenant_id, False)
    else:
        ch.status = "disconnecting"
        bi_queue.command(tenant_id, "logout")
    db.commit()
    return ch


def _forget(ch: BiChannel) -> None:
    ch.status = "off"
    ch.session_enc = None
    ch.phone = ""
    ch.display_name = ""


# ------------------------------------------------------------------ sending

def make_test_picture(db: Session, tenant_id: str, tenant_name: str) -> BiRender:
    """A simple branded test card (Batch 1). Batch 2 replaces it with real snapshots."""
    from PIL import Image, ImageDraw, ImageFont

    from app.core.config import get_settings

    when = now()
    folder = Path(get_settings().uploads_dir) / "bi" / "renders" / tenant_id
    folder.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (1080, 1080), (238, 242, 255))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, 1080, 220], fill=(55, 48, 163))

    def font(size):
        for name in ("DejaVuSans-Bold.ttf", "Arial Bold.ttf", "Arial.ttf"):
            try:
                return ImageFont.truetype(name, size)
            except OSError:
                continue
        return ImageFont.load_default()

    d.text((60, 70), "Cargora BI Snapshots", fill=(255, 255, 255), font=font(64))
    d.text((60, 300), "WhatsApp test", fill=(30, 27, 75), font=font(72))
    d.text((60, 420), tenant_name[:40], fill=(55, 48, 163), font=font(48))
    d.text((60, 520), when.strftime("%d %b %Y, %H:%M UTC"), fill=(71, 85, 105), font=font(40))
    d.text((60, 900), "If you can see this, Cargora can post snapshots here.", fill=(71, 85, 105), font=font(32))
    r = BiRender(tenant_id=tenant_id, kind="test", period=when.strftime("%Y%m%d%H%M%S"), file_path="")
    db.add(r)
    db.flush()
    path = folder / f"{r.id}.png"
    img.save(path, "PNG")
    r.file_path = str(path)
    return r


def queue_send(db: Session, *, tenant_id: str, render: BiRender, dest: BiDestination, caption: str,
               kind: str, dedupe_key: str, by: str = "") -> BiSend | None:
    """Queue one picture to one group. None when it is already queued (same dedupe key)."""
    if db.query(BiSend.id).filter(BiSend.dedupe_key == dedupe_key).first():
        return None
    s = BiSend(tenant_id=tenant_id, destination_id=dest.id, render_id=render.id, dedupe_key=dedupe_key,
               caption=caption, kind=kind, status="queued", requested_by_name=by)
    db.add(s)
    db.flush()
    if not bi_queue.enqueue_send(tenant_id, {"send_id": s.id, "jid": dest.external_id, "render_id": render.id,
                                             "caption": caption}):
        s.status, s.error = "failed", "The WhatsApp worker cannot be reached."
    return s


class SendRefused(Exception):
    pass


def send_test(db: Session, tenant_id: str, tenant_name: str, destination_ids: list[str] | None, by: str) -> list[BiSend]:
    if not allowed(db, tenant_id):
        raise SendRefused("WhatsApp reports are not allowed for this customer.")
    ch = channel_for(db, tenant_id)
    if ch is None or ch.status != "connected":
        raise SendRefused("Connect WhatsApp first.")
    q = db.query(BiDestination).filter(BiDestination.channel_id == ch.id, BiDestination.ticked.is_(True),
                                       BiDestination.present.is_(True))
    if destination_ids:
        q = q.filter(BiDestination.id.in_(destination_ids))
    dests = q.all()
    if not dests:
        raise SendRefused("Tick at least one group first.")
    allow = test_groups()
    if allow:
        blocked = [d.name for d in dests if d.external_id not in allow]
        if blocked:
            raise SendRefused("Test mode on this server: only the test group(s) may receive messages. "
                              f"Not allowed: {', '.join(blocked)}.")
    cap = (settings_for(db, tenant_id).daily_cap or 50)
    if sent_today(db, tenant_id) + len(dests) > cap:
        raise SendRefused(f"Today's limit of {cap} WhatsApp messages would be passed.")
    render = make_test_picture(db, tenant_id, tenant_name)
    out = []
    for d in dests:
        s = queue_send(db, tenant_id=tenant_id, render=render, dest=d, kind="test",
                       caption="Cargora BI Snapshots - test message", dedupe_key=f"test:{render.id}:{d.id}", by=by)
        if s is not None:
            out.append(s)
    db.commit()
    return out


# ------------------------------------------------------------------ worker events

def handle_event(db: Session, ev: dict) -> None:
    t = ev.get("type")
    tid = str(ev.get("tenant_id") or "")
    if t in ("sent", "delivered", "failed"):
        s = db.get(BiSend, str(ev.get("send_id") or ""))
        if s is None:
            return
        if t == "sent":
            s.status = "sent" if s.status != "delivered" else s.status
            s.message_id = str(ev.get("message_id") or "")[:128]
            s.sent_at = s.sent_at or now()
        elif t == "delivered":
            s.status, s.delivered_at = "delivered", s.delivered_at or now()
        else:
            s.status, s.error = "failed", str(ev.get("error") or "Not sent")[:2000]
            retry_failed(db, s)          # tried again, up to MAX_ATTEMPTS, unless refused on purpose
        db.commit()
        return
    if not tid:
        return
    ch = channel_for(db, tid, create=True)
    if t == "waiting_qr":
        ch.status = "waiting_qr"
    elif t == "connected":
        ch.status = "connected"
        ch.phone = str(ev.get("phone") or "")[:32]
        ch.display_name = str(ev.get("name") or "")[:255]
        ch.linked_at = ch.linked_at or now()
        ch.last_connected_at = now()
        ch.last_error = ""
    elif t == "reconnecting":
        ch.status = "reconnecting"
        ch.last_error = str(ev.get("reason") or "")[:500]
    elif t == "logged_out":
        _forget(ch)
        ch.status = "logged_out" if ev.get("by") != "cargora" else "off"
        ch.last_error = "" if ev.get("by") == "cargora" else "Logged out from the phone - scan the QR again."
        bi_queue.want(tid, False)
    elif t == "qr_expired":
        ch.status = "off"
        ch.last_error = "The QR code was not scanned in time. Press Connect to show a new one."
        bi_queue.want(tid, False)
    elif t == "error":
        ch.last_error = str(ev.get("error") or "")[:2000]
    elif t == "groups":
        _sync_groups(db, ch, ev.get("groups") or [])
    db.commit()


def _sync_groups(db: Session, ch: BiChannel, groups: list) -> None:
    have = {d.external_id: d for d in db.query(BiDestination).filter(BiDestination.channel_id == ch.id)}
    seen = set()
    for g in groups:
        gid = str(g.get("id") or "")
        if not gid.endswith("@g.us"):
            continue
        seen.add(gid)
        d = have.get(gid)
        if d is None:
            d = BiDestination(tenant_id=ch.tenant_id, channel_id=ch.id, external_id=gid, ticked=False)
            db.add(d)
        d.name = str(g.get("name") or "")[:255]
        d.participants = int(g.get("participants") or 0)
        d.present = True
        d.last_synced_at = now()
    for gid, d in have.items():
        if gid not in seen:
            d.present = False            # left the group: kept (with its tick) but never sent to


# ------------------------------------------------------------------ session (internal API)

def save_session(db: Session, tenant_id: str, state: str) -> None:
    from app.core.mail_crypto import encrypt_secret

    ch = channel_for(db, tenant_id, create=True)
    ch.session_enc = encrypt_secret(state)
    db.commit()


def load_session(db: Session, tenant_id: str) -> str | None:
    from app.core.mail_crypto import decrypt_secret

    ch = channel_for(db, tenant_id)
    if ch is None or not ch.session_enc:
        return None
    try:
        return decrypt_secret(ch.session_enc)
    except Exception:  # noqa: BLE001 - key rotated: a new scan is needed
        return None


def delete_session(db: Session, tenant_id: str) -> None:
    ch = channel_for(db, tenant_id)
    if ch is not None:
        ch.session_enc = None
        db.commit()


def history(db: Session, tenant_id: str, limit: int = 50) -> list[dict]:
    """The latest sends, people and groups together. A person's status is Meta's latest receipt
    (sent / delivered / read / failed)."""
    from app.core import bi_library, bi_people
    from app.models.bi_whatsapp import BiSchedule

    dests = {d.id: d for d in db.query(BiDestination).filter(BiDestination.tenant_id == tenant_id)}
    rows = (db.query(BiSend).filter(BiSend.tenant_id == tenant_id).order_by(BiSend.created_at.desc())
            .limit(limit).all())
    rec = bi_people.receipts(db, [s.message_id for s in rows
                                  if dests.get(s.destination_id) is not None
                                  and dests[s.destination_id].kind == bi_people.PERSON])
    sch_ids = {s.schedule_id for s in rows if s.schedule_id}
    snaps = ({x.id: x.template for x in db.query(BiSchedule).filter(BiSchedule.id.in_(sch_ids))} if sch_ids else {})
    out = []
    for s in rows:
        d = dests.get(s.destination_id)
        person = d is not None and d.kind == bi_people.PERSON
        r = rec.get(s.message_id) if person else None
        status, error, read_at = s.status, s.error, None
        if r:
            status = r["status"] if r["status"] in ("sent", "delivered", "read", "failed") else status
            error = r["error"] or error
            read_at = r["at"] if r["status"] == "read" else None
        tmpl = snaps.get(s.schedule_id or "")
        out.append({"id": s.id, "group": d.name if d else "", "to": d.name if d else "",
                    "to_kind": "person" if person else "group",
                    "to_detail": bi_people.masked(d.external_id) if person else "",
                    "snapshot": bi_library.item_name(db, tmpl) if tmpl else "",
                    "kind": s.kind, "status": status, "render_id": s.render_id, "attempts": s.attempts,
                    "error": error, "caption": s.caption, "requested_by": s.requested_by_name,
                    "created_at": s.created_at, "sent_at": s.sent_at, "delivered_at": s.delivered_at,
                    "status_at": r["at"] if r else None, "read_at": read_at})
    return out


# ================================================================== Batch 2: schedules

REFUSALS = ("Only WhatsApp groups", "Test mode")
MAX_ATTEMPTS = 3            # a failed send is tried again twice (the worker's "sent" mark stops doubles)


def _ticked_targets(db: Session, tenant_id: str, destination_ids: list | None) -> list[BiDestination]:
    ch = channel_for(db, tenant_id)
    if ch is None:
        return []
    q = db.query(BiDestination).filter(BiDestination.channel_id == ch.id, BiDestination.ticked.is_(True),
                                       BiDestination.present.is_(True))
    if destination_ids is not None:
        q = q.filter(BiDestination.id.in_(destination_ids or [""]))
    return q.all()


def run_schedule(db: Session, schedule_id: str, cycle_key: str, *, by: str = "") -> str:
    """Build the snapshot for one schedule and queue it to its groups. Returns what happened (also
    kept on the schedule as last_result). Safe to run twice: every send's dedupe key holds the cycle."""
    from app.core import bi_snapshots
    from app.models.bi_whatsapp import BiSchedule
    from app.models.tenant import Tenant

    sch = db.get(BiSchedule, schedule_id)
    if sch is None:
        return "schedule gone"

    def done(msg: str) -> str:
        sch.last_result = msg[:2000]
        sch.last_run_at = now()
        db.commit()
        return msg

    if not allowed(db, sch.tenant_id):
        return done("Not sent: BI Snapshots are switched off for this customer.")
    from app.core import bi_library, bi_people

    if sch.template not in bi_library.approved_keys(db, sch.tenant_id):
        return done("Not sent: this snapshot is not approved for this customer.")
    dests = (db.query(BiDestination).filter(BiDestination.tenant_id == sch.tenant_id,
                                            BiDestination.id.in_(sch.destination_ids or [""]),
                                            BiDestination.ticked.is_(True), BiDestination.present.is_(True)).all())
    persons = [d for d in dests if d.kind == bi_people.PERSON]
    groups = [d for d in dests if d.kind != bi_people.PERSON]
    skipped = ""
    if groups:
        ch = channel_for(db, sch.tenant_id)
        if ch is None or ch.status != "connected":
            groups, skipped = [], " Groups skipped: WhatsApp is not linked."
        else:
            allow = test_groups()
            if allow:
                groups = [d for d in groups if d.external_id in allow]
                if not groups:
                    skipped = " Groups skipped (test mode: only the test group)."
    if not persons and not groups:
        return done("Not sent: no active person or group to send to." + skipped)
    cap = settings_for(db, sch.tenant_id).daily_cap or 50
    if sent_today(db, sch.tenant_id) + len(persons) + len(groups) > cap:
        return done(f"Not sent: today's limit of {cap} WhatsApp messages would be passed.")
    tenant = db.get(Tenant, sch.tenant_id)
    title = sch.title or bi_library.item_name(db, sch.template)
    run_day = bi_snapshots.local_now(sch.timezone).date()
    render, data, label = bi_snapshots.build(db, tenant_id=sch.tenant_id, tenant_name=tenant.name if tenant else "",
                                             template=sch.template, title=title,
                                             frequency=sch.frequency, run_day=run_day, kind="snapshot")
    if render is None:
        return done(f"Nothing to send: no data for {label}.")
    caption = f"{title} · {label}\n{render.meta.get('headline', '')}"
    n_g = n_p = failed = 0
    for d in groups:
        s = queue_send(db, tenant_id=sch.tenant_id, render=render, dest=d, caption=caption, kind="snapshot",
                       dedupe_key=f"sched:{sch.id}:{cycle_key}:{d.id}", by=by or "Schedule")
        if s is not None:
            s.schedule_id = sch.id
            n_g += 1
    for d in persons:
        s = bi_people.send_to_person(db, tenant_name=tenant.name if tenant else "", render=render, person=d,
                                     title=title, kind="snapshot", dedupe_key=f"sched:{sch.id}:{cycle_key}:{d.id}",
                                     by=by or "Schedule")
        if s is not None:
            s.schedule_id = sch.id
            n_p += s.status != "failed"
            failed += s.status == "failed"
        db.commit()
    parts = ([f"{n_p} people"] if n_p else []) + ([f"{n_g} group(s)"] if n_g else [])
    msg = (f"Sent to {' and '.join(parts)} · {label}" if parts else f"Already sent for this period · {label}")
    return done(msg + (f" · {failed} failed (see Sent log)" if failed else "") + skipped)


def retry_failed(db: Session, s: BiSend) -> bool:
    """Queue a failed send again (up to MAX_ATTEMPTS) unless it was refused on purpose."""
    if s.attempts + 1 >= MAX_ATTEMPTS or any(s.error.startswith(r) for r in REFUSALS):
        return False
    d = db.get(BiDestination, s.destination_id)
    if d is None or not d.ticked or not d.present:
        return False
    s.attempts += 1
    s.status, s.error = "queued", ""
    return bi_queue.enqueue_send(s.tenant_id, {"send_id": s.id, "jid": d.external_id, "render_id": s.render_id,
                                               "caption": s.caption})


# ================================================================== Production Support

def support_overview(db: Session) -> dict | None:
    """For the health page and alerts: None when no customer has WhatsApp reports allowed."""
    from datetime import timedelta

    from app.models.tenant import Tenant

    allowed_ids = [s.tenant_id for s in db.query(BiSettings).filter(BiSettings.whatsapp_allowed.is_(True))]
    if not allowed_ids:
        return None
    names = dict(db.query(Tenant.id, Tenant.name).filter(Tenant.id.in_(allowed_ids)).all())
    chans = {c.tenant_id: c for c in db.query(BiChannel).filter(BiChannel.tenant_id.in_(allowed_ids))}
    start = now().replace(hour=0, minute=0, second=0, microsecond=0)
    failed = (db.query(BiSend).filter(BiSend.tenant_id.in_(allowed_ids), BiSend.status == "failed",
                                      BiSend.updated_at >= start).all())
    stuck = (db.query(BiSend).filter(BiSend.tenant_id.in_(allowed_ids), BiSend.status == "queued",
                                     BiSend.created_at < now() - timedelta(minutes=30)).count())
    rows = []
    for tid in allowed_ids:
        ch = chans.get(tid)
        status = ch.status if ch else "off"
        problem = status in ("logged_out", "reconnecting") or (ch is not None and ch.status == "connected"
                                                                and not bi_queue.live(tid).get("worker"))
        rows.append({"tenant_id": tid, "tenant_name": names.get(tid, tid), "status": status,
                     "phone": ch.phone if ch else "", "problem": problem,
                     "sent_today": sent_today(db, tid)})
    return {"customers": rows, "failed_today": len(failed), "stuck_sends": stuck,
            "failed": [{"tenant_name": names.get(f.tenant_id, ""), "error": f.error[:120]} for f in failed[:5]]}
