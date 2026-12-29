"""Questions to the customer about one job, asked in the customer's own WhatsApp group (29 Dec 2026).

A job that waits because only the customer knows something (which branch files it, a missing invoice
date, a credit limit in their ERP) used to wait until somebody asked by hand. ask() puts one short
question in the group that handles such jobs, from the owner's linked WhatsApp.

- Only a ticked group of the job's OWN customer, never a test group. Which one: pick_group().
- The same thing about the same job is asked once. At most PER_DAY questions a day in one group, and
  only in office hours (not Sunday).
- The WhatsApp worker checks the group again itself and never sends the same question twice.
- An answer (a reply to the question, or what the AI sees as one) goes on the question and in the
  job's history. It makes no ticket, and it never changes the job: a person or Claude acts on it.
"""
from __future__ import annotations

import re
import uuid
from datetime import timedelta

from sqlalchemy.orm import Session

from app.core import bi_queue, support_inbox as inbox
from app.models.support_whatsapp import SupportWaChannel, SupportWaGroup, SupportWaMessage, SupportWaQuestion

PER_DAY = 10
HOURS = (9, 19)                 # IST, from - until
OPEN_DAYS = 3                   # how long an unanswered question is offered to the AI as "waiting"
MAX_TEXT = 700


def pick_group(db: Session, job) -> SupportWaGroup | None:
    """The ticked group of this customer for the job's kind of work: the one whose name says the most
    of "Air" / "Sea" / "Import" / "Export" and nothing that contradicts it, else the general support
    group. Test groups never. None = no group fits, nothing is asked."""
    from app.models.template_group import TemplateGroup

    tpl = db.get(TemplateGroup, job.group_id) if job.group_id else None
    mode = set(re.findall(r"[a-z]+", ((tpl.mode if tpl else "") or "").lower()))
    against = {"air", "sea", "import", "export"} - mode if mode else set()
    best, best_score = None, -1
    for g in (db.query(SupportWaGroup).filter(SupportWaGroup.tenant_id == job.tenant_id,
                                              SupportWaGroup.watching.is_(True)).order_by(SupportWaGroup.name)):
        words = set(re.findall(r"[a-z]+", g.name.lower()))
        if any(w.startswith("test") for w in words) or words & against:
            continue
        said = len(words & mode)
        if not said and "support" not in words:
            continue
        if said > best_score:
            best, best_score = g, said
    return best


def ask(db: Session, job, topic: str, text: str, by: str) -> SupportWaQuestion:
    """Ask one question about this job. ValueError = why it is not asked."""
    topic, text = " ".join((topic or "").lower().split())[:60], (text or "").strip()
    if not topic or not 10 <= len(text) <= MAX_TEXT:
        raise ValueError(f"Say what it is about, and write a question of 10 to {MAX_TEXT} letters.")
    g = pick_group(db, job)
    if g is None:
        raise ValueError("No WhatsApp group of this customer fits this job.")
    if db.query(SupportWaQuestion).filter(SupportWaQuestion.job_id == job.id, SupportWaQuestion.topic == topic,
                                          SupportWaQuestion.status != "failed").first():
        raise ValueError("This was already asked for this job.")
    t = inbox.now().astimezone(inbox._LOCAL)
    if t.weekday() == 6 or not HOURS[0] <= t.hour < HOURS[1]:
        raise ValueError("Questions go out in office hours only.")
    today = db.query(SupportWaQuestion).filter(
        SupportWaQuestion.group_id == g.id, SupportWaQuestion.status != "failed",
        SupportWaQuestion.created_at >= t.replace(hour=0, minute=0, second=0, microsecond=0)).count()
    if today >= PER_DAY:
        raise ValueError(f"{PER_DAY} questions were already asked in this group today.")
    ch = db.get(SupportWaChannel, inbox.INBOX_ID)
    if ch is None or ch.status != "connected" or not bi_queue.live(inbox.INBOX_ID).get("worker"):
        raise ValueError("WhatsApp is not connected.")
    # Written down before it is queued: a crash in between loses one question, never asks twice.
    q = SupportWaQuestion(id=str(uuid.uuid4()), group_id=g.id, job_id=job.id, topic=topic,
                          text=f"*{job.reference}*\n{text}", asked_by=by[:255], status="sending", answers=[])
    db.add(q)
    db.commit()
    bi_queue.enqueue_send(inbox.INBOX_ID, {"send_id": q.id, "kind": "question", "jid": g.jid,
                                           "at": inbox.now().timestamp(), "text": q.text})
    return q


def _history(db: Session, q: SupportWaQuestion, note: str) -> None:
    from app.models.job import Job
    from app.models.job_event import JobEvent

    job = db.get(Job, q.job_id)
    if job is not None:
        db.add(JobEvent(tenant_id=job.tenant_id, job_id=job.id, status=job.status, note=note))


def handle_event(db: Session, ev: dict) -> bool:
    """The worker says a question went out, or why it did not. False = not a question."""
    q = db.get(SupportWaQuestion, str(ev.get("send_id") or ""))
    if q is None:
        return False
    if q.status == "sending":
        g = db.get(SupportWaGroup, q.group_id)
        if ev.get("type") == "sent":
            q.status, q.wa_id = "sent", str(ev.get("wa_id") or "")[:128]
            _history(db, q, f'Asked in the WhatsApp group "{g.name if g else ""}": {q.text}')
        else:
            q.status, q.error = "failed", str(ev.get("error") or "")[:300]
        db.commit()
    return True


def replied_to(db: Session, group_id: str, wa_id: str) -> SupportWaQuestion | None:
    """The question a message is a WhatsApp reply to."""
    if not wa_id:
        return None
    return db.query(SupportWaQuestion).filter(SupportWaQuestion.group_id == group_id,
                                              SupportWaQuestion.wa_id == wa_id).first()


def waiting(db: Session, group_id: str) -> list[SupportWaQuestion]:
    return (db.query(SupportWaQuestion).filter(
        SupportWaQuestion.group_id == group_id, SupportWaQuestion.status == "sent",
        SupportWaQuestion.created_at >= inbox.now() - timedelta(days=OPEN_DAYS))
        .order_by(SupportWaQuestion.created_at).all())


def answered(db: Session, q: SupportWaQuestion, msgs: list[SupportWaMessage]) -> None:
    """Keep the answer. The caller commits."""
    who = next((m.sender_name for m in msgs if m.sender_name), "") or "Someone"
    said = inbox._said(msgs) or "(photo only - see the group)"
    q.answers = [*(q.answers or []), {"by": who, "text": said[:4000], "at": inbox.aware(msgs[0].sent_at).isoformat(),
                                      "message_ids": [m.id for m in msgs]}]
    q.status = "answered"
    _history(db, q, f'{who} answered on WhatsApp ({q.topic}): {said[:1500]}')
