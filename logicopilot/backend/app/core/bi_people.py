"""Cargora BI Snapshots - people (2026-12-23).

A person is a BiDestination with kind "person": a number the Tenant Admin added, with the name of
who confirmed the person agreed to receive WhatsApp reports. Their snapshots go from Cargora's
official WhatsApp number (Cloud API, app/core/wa_cloud.py) as the approved Meta template
cargora_bi_snapshot (the picture + report / company / period / summary).

Every send is also a BiSend row (message_id = Meta's wamid), so the Sent log shows people and
groups together; a person's sent / delivered / read comes from Meta's receipts
(wa_cloud_messages, kept up to date by the webhook).
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.bi_whatsapp import BiChannel, BiDestination, BiRender, BiSend

CLOUD_KIND = "whatsapp_cloud"
PERSON = "person"


class PersonError(ValueError):
    pass


def normalize_phone(raw: str) -> str:
    """Digits with the country code. A bare 10-digit Indian mobile gets 91 in front."""
    from app.core.wa_cloud import digits

    d = digits(raw or "")
    if len(d) == 11 and d.startswith("0"):
        d = d[1:]
    if len(d) == 10 and d[0] in "6789":
        d = "91" + d
    if not 10 <= len(d) <= 15:
        raise PersonError("Give the full WhatsApp number with country code, e.g. +91 98765 43210.")
    return d


def masked(phone: str) -> str:
    return f"+{phone[:2]} ••••• {phone[-4:]}" if len(phone) > 6 else phone


def cloud_channel(db: Session, tenant_id: str) -> BiChannel:
    ch = db.query(BiChannel).filter(BiChannel.tenant_id == tenant_id, BiChannel.kind == CLOUD_KIND).first()
    if ch is None:
        ch = BiChannel(tenant_id=tenant_id, kind=CLOUD_KIND, status="connected")
        db.add(ch)
        db.flush()
    return ch


def people(db: Session, tenant_id: str) -> list[BiDestination]:
    return (db.query(BiDestination).filter(BiDestination.tenant_id == tenant_id, BiDestination.kind == PERSON)
            .order_by(BiDestination.name).all())


def save_person(db: Session, tenant_id: str, *, person: BiDestination | None, name: str, role: str, phone: str,
                agreed: bool, active: bool, by: str, max_people: int) -> BiDestination:
    name = (name or "").strip()
    if not name:
        raise PersonError("Give the person's name.")
    number = normalize_phone(phone)
    if not agreed:
        raise PersonError("Tick that this person agreed to receive WhatsApp reports - WhatsApp requires it.")
    ch = cloud_channel(db, tenant_id)
    clash = (db.query(BiDestination).filter(BiDestination.channel_id == ch.id, BiDestination.external_id == number,
                                            BiDestination.id != (person.id if person else "")).first())
    if clash is not None:
        raise PersonError(f"This number is already added, as {clash.name}.")
    if person is None:
        if len(people(db, tenant_id)) >= max_people:
            raise PersonError(f"At most {max_people} people. Remove one first, or ask the SaaS Admin to raise the limit.")
        person = BiDestination(tenant_id=tenant_id, channel_id=ch.id, kind=PERSON, participants=1, present=True)
        db.add(person)
    if person.external_id != number or person.consent_at is None:
        person.consent_at, person.consent_by_name = datetime.now(timezone.utc), by
    person.external_id, person.name, person.role = number, name[:255], (role or "").strip()[:60]
    person.ticked = bool(active)
    db.flush()
    return person


def person_out(p: BiDestination, last: dict | None = None) -> dict:
    return {"id": p.id, "name": p.name, "role": p.role, "phone": p.external_id, "phone_masked": masked(p.external_id),
            "active": p.ticked, "agreed_at": p.consent_at, "agreed_by": p.consent_by_name,
            "last": last}


# ------------------------------------------------------------------ sending

def send_to_person(db: Session, *, tenant_name: str, render: BiRender, person: BiDestination, title: str,
                   kind: str, dedupe_key: str, by: str = "", client=None, sleep=None) -> BiSend | None:
    """One snapshot picture to one person from the official number. None when this exact send was
    already made (same dedupe key). A refusal or Meta error is kept on the send as failed."""
    from app.core import bi_cloud, wa_cloud

    if db.query(BiSend.id).filter(BiSend.dedupe_key == dedupe_key).first():
        return None
    meta = render.meta or {}
    label, headline = meta.get("label", ""), meta.get("headline", "")
    s = BiSend(tenant_id=person.tenant_id, destination_id=person.id, render_id=render.id, dedupe_key=dedupe_key,
               caption=f"{title} · {label}\n{headline}", kind=kind, status="queued", requested_by_name=by, attempts=1)
    db.add(s)
    db.flush()
    kw = {"client": client}
    if sleep is not None:
        kw["sleep"] = sleep
    try:
        msg = wa_cloud.send_image_template(
            db, to=person.external_id, template=bi_cloud.template(), language=bi_cloud.LANGUAGE,
            image_path=render.file_path, body_values=bi_cloud.body_values(title, tenant_name, label, headline),
            tenant_id=person.tenant_id, purpose=bi_cloud.PURPOSE, dedupe_key=f"bisend:{s.id}", **kw)
    except wa_cloud.WaCloudBlocked as exc:
        s.status, s.error = "failed", str(exc)
        return s
    if msg.status == "failed":
        s.status, s.error = "failed", (msg.error_title or "WhatsApp refused it")[:500]
    else:
        s.status, s.message_id, s.sent_at = "sent", msg.wamid or "", datetime.now(timezone.utc)
    return s


def receipts(db: Session, wamids: list[str]) -> dict[str, dict]:
    """Meta's latest word on each official-number message: status (sent / delivered / read /
    failed), when, and the error."""
    from app.models.wa_cloud import WaCloudMessage

    ids = [w for w in wamids if w]
    if not ids:
        return {}
    return {m.wamid: {"status": m.status, "at": m.status_at, "error": m.error_title}
            for m in db.query(WaCloudMessage).filter(WaCloudMessage.wamid.in_(ids)).all()}
