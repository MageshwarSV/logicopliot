"""Gap check (Super Admin > Mail Intake > Gap check): which ERP jobs have no Cargora job, and why.

Users said "not every pre-alert is picked up". At 4S Air Import Chennai, 17-19 Dec 2026, 222 of 439 ERP
jobs had no Cargora job; finding out why took a hand reconciliation of the ERP export, Cargora's jobs and
the mail intake log. This does the same for any customer, shipment type and days:

  1. The ERP side is the ERP job register (app/core/erp_job_register.py - the robot reads it three
     times a day; an uploaded Pending / Completed Jobs export fills in what it lacks, e.g. HAWB numbers).
  2. An ERP job is in Cargora when the register already matched it by ERP job number, or when one of the
     customer's Cargora jobs read the same house bill ("HBL No", as the duplicate check uses), or when the
     mail that named it made a Cargora job.
  3. For every ERP job Cargora does not have, its HAWB (else its MAWB) is looked for in the subjects of the
     mails the customer's mailboxes saw (mail intake log), a few days before the job date onwards. The
     best decision found says why it was missed: skipped by a rule, Watch only, waiting for a rule's
     approval, held as the same shipment, a copy error, forwarded but no job made (and the email puller's
     note why), or not in any of the mailboxes at all.

Nothing is forwarded here: the screen's Forward now (mail_intake.forward_late) and Suggest rule (the
mailbox's own rule form, then the rule's own approval) are separate, deliberate steps.

Limits: only the subject is searched (a pre-alert naming its AWB only inside a PDF shows as "not in the
mailboxes"); an ERP job with neither HAWB nor MAWB cannot be traced.
"""
from __future__ import annotations

import copy
import re
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

IST = timezone(timedelta(hours=5, minutes=30))
# a pre-alert reaches the mailbox before the ERP job is opened; a Cargora job can be made days before too
MAIL_DAYS_BEFORE = 10
JOB_DAYS_BEFORE = 20
DAYS_AFTER = 2

# Which log decision explains a missing job best, when several mails named its number.
_RANK = ("forwarded", "waiting", "watch", "skipped", "repeat", "error")
REASONS = {
    "no_number": "The ERP job has no HAWB or MAWB, so its mail cannot be traced",
    "not_in_mailbox": "No mail in these mailboxes names its HAWB / MAWB in the subject",
    "skipped": "Reached the mailbox, but no rule took it",
    "watch": "Mailbox in Watch only - it would have been forwarded",
    "waiting": "Held: the rule that takes it waits for approval",
    "repeat": "Held as the same shipment (a reply in an earlier mail's thread)",
    "error": "The copy to Cargora failed",
    "forwarded_no_job": "Forwarded to Cargora, but no job was made",
    "forwarded_late": "Forwarded late from the Gap check",
}


def _key(value: str | None) -> str | None:
    """A house / master bill as compared everywhere (duplicate_hbl.usable): letters and digits, 6-25 long."""
    from app.core.duplicate_hbl import usable

    return usable(value)


def _flat(text: str | None) -> str:
    return re.sub(r"[^A-Z0-9]", "", (text or "").upper())


def _bounds(d_from: date, d_to: date, before: int) -> tuple[datetime, datetime]:
    lo = datetime.combine(d_from - timedelta(days=before), time.min, tzinfo=IST)
    hi = datetime.combine(d_to + timedelta(days=DAYS_AFTER + 1), time.min, tzinfo=IST)
    return lo, hi


def _house_bills(db: Session, tenant_id: str, lo: datetime, hi: datetime) -> dict[str, str]:
    """house bill -> the earliest Cargora job of the customer, made in [lo, hi), that read it."""
    from app.core.duplicate_hbl import HOUSE_BILL_KEY, _label_key
    from app.models.job import Job, JobFieldValue

    out: dict[str, str] = {}
    q = (db.query(Job.id, JobFieldValue.label_name, JobFieldValue.corrected_value, JobFieldValue.extracted_value)
         .join(JobFieldValue, JobFieldValue.job_id == Job.id)
         .filter(Job.tenant_id == tenant_id, Job.created_at >= lo, Job.created_at < hi, Job.status != "draft",
                 JobFieldValue.row_index.is_(None), func.lower(JobFieldValue.label_name).like("%hbl%"))
         .order_by(Job.created_at))
    for job_id, label, corrected, extracted in q.all():
        if _label_key(label) != HOUSE_BILL_KEY:
            continue
        k = _key(corrected if corrected not in (None, "") else extracted)
        if k:
            out.setdefault(k, job_id)
    return out


def _jobs(db: Session, ids: set[str]) -> dict[str, dict]:
    from app.models.job import Job

    out: dict[str, dict] = {}
    ids = {i for i in ids if i}
    for chunk in [list(ids)[i:i + 500] for i in range(0, len(ids), 500)]:
        for j in db.query(Job.id, Job.reference, Job.status, Job.gk2_status, Job.erp_status).filter(Job.id.in_(chunk)):
            out[j.id] = {"id": j.id, "reference": j.reference, "status": j.erp_status or j.gk2_status or j.status}
    return out


def _sources(db: Session, tenant_id: str, source_ids: list[str] | None) -> list:
    from app.models.mail_intake import MailIntakeSource

    q = db.query(MailIntakeSource).filter(MailIntakeSource.tenant_id == tenant_id)
    if source_ids:
        q = q.filter(MailIntakeSource.id.in_(source_ids))
    return q.all()


def _mails(db: Session, sources: list, lo: datetime, hi: datetime) -> list[dict]:
    """The mail intake log of these mailboxes in [lo, hi), each with its subject flattened for searching."""
    from app.models.mail_intake import MailIntakeLog

    if not sources:
        return []
    email = {s.id: s.email for s in sources}
    rows = (db.query(MailIntakeLog).filter(MailIntakeLog.source_id.in_(list(email)), MailIntakeLog.created_at >= lo,
                                           MailIntakeLog.created_at < hi).order_by(MailIntakeLog.created_at).all())
    return [{"row": r, "flat": _flat(r.subject), "source_email": email[r.source_id]} for r in rows]


def _seen(db: Session, message_ids: set[str]) -> dict[str, object]:
    """What the email puller did with these mails (email_seen, by Message-ID - a copy keeps the original's)."""
    from app.models.email_seen import EmailSeen

    out: dict[str, object] = {}
    ids = [m for m in message_ids if m]
    for i in range(0, len(ids), 500):
        for e in db.query(EmailSeen).filter(EmailSeen.message_id.in_(ids[i:i + 500])):
            out[e.message_id] = e
    return out


NO_MESSAGE_ID = "<no-message-id"
SEEN_WITHIN = timedelta(days=3)


def _seen_without_id(db: Session, logs: list) -> dict[str, object]:
    """{log id: the email puller's row} for forwarded mails that had no Message-ID. The intake log names such a
    mail by its UID, the puller by a digest of From / Subject / Date ("synthetic:..."), so they are matched on
    the same sender and subject, read by the puller within 3 days after the copy (the earliest such row).
    19 Dec 2026: Expeditors' "Arrival-Alert" mails carry no Message-ID, and the Gap check showed their jobs as
    missing."""
    from app.models.email_seen import EmailSeen

    out: dict[str, object] = {}
    for r in logs:
        at = r.created_at
        q = db.query(EmailSeen).filter(EmailSeen.message_id.like("synthetic:%"),
                                       func.lower(EmailSeen.sender) == (r.sender or "").lower(),
                                       EmailSeen.subject == (r.subject or "")[:500])
        if at is not None:
            q = q.filter(EmailSeen.created_at >= at - timedelta(minutes=5), EmailSeen.created_at <= at + SEEN_WITHIN)
        e = q.order_by(EmailSeen.created_at).first()
        if e is not None:
            out[r.id] = e
    return out


def _best(found: list[dict]) -> dict:
    return min(found, key=lambda m: (_RANK.index(m["row"].decision) if m["row"].decision in _RANK else len(_RANK),
                                     -m["row"].created_at.timestamp()))


def _mail_out(m: dict) -> dict:
    r = m["row"]
    return {"log_id": r.id, "source_id": r.source_id, "source_email": m["source_email"], "decision": r.decision,
            "rule_name": r.rule_name, "reason": r.reason[:500], "subject": r.subject, "sender": r.sender,
            "at": r.created_at.isoformat() if r.created_at else None, "destination_email": r.destination_email}


def run(db: Session, tenant_id: str, shipment_type: str, date_from: date, date_to: date, *, branch: str = "",
        source_ids: list[str] | None = None, by: str = "", save: bool = True):
    """One Gap check. Returns the saved MailGapRun (or, with save=False, an unsaved one)."""
    from app.core import erp_job_register as reg
    from app.models.mail_intake import MailGapRun

    erp = sorted(reg._rows(db, tenant_id, date_from, date_to, branch or None, shipment_type),
                 key=lambda r: (r.job_date or date.min, r.erp_job_no))
    bills = _house_bills(db, tenant_id, *_bounds(date_from, date_to, JOB_DAYS_BEFORE))
    sources = _sources(db, tenant_id, source_ids)
    mails = _mails(db, sources, *_bounds(date_from, date_to, MAIL_DAYS_BEFORE))

    rows: list[dict] = []
    for e in erp:
        hawb, mawb = _key(e.hbl_no), _key(e.mbl_no)
        job_id, how = (e.cargora_job_id, "job_no") if e.cargora_job_id else (None, "")
        if not job_id and hawb and bills.get(hawb):
            job_id, how = bills[hawb], "hawb"
        row = {"erp_job_no": e.erp_job_no, "job_date": e.job_date.isoformat() if e.job_date else None,
               "branch": e.branch, "party_name": e.party_name, "customer": e.customer, "hawb": e.hbl_no,
               "mawb": e.mbl_no, "pending_for": e.pending_for, "in_cargora": bool(job_id), "matched_by": how,
               "job_id": job_id, "reason": "", "found_by": "", "mail": None, "puller": None}
        if not job_id:
            found, by_what = [], ""
            for k, label in ((hawb, "hawb"), (mawb, "mawb")):
                if k:
                    found = [m for m in mails if k in m["flat"]]
                    if found:
                        by_what = label
                        break
            if not (hawb or mawb):
                row["reason"] = "no_number"
            elif not found:
                row["reason"] = "not_in_mailbox"
            else:
                best = _best(found)
                row["found_by"], row["mail"] = by_what, _mail_out(best)
                row["mails_found"] = len(found)
                row["reason"] = "forwarded_no_job" if best["row"].decision == "forwarded" else best["row"].decision
        rows.append(row)

    # a forwarded mail that DID make a job: the shipment is in Cargora (its house bill read differently,
    # or the job has not reached the ERP yet)
    msg_of = {m["row"].id: m["row"].message_id for m in mails}
    seen = _seen(db, {msg_of.get(r["mail"]["log_id"], "") for r in rows if r["reason"] == "forwarded_no_job"})
    row_of = {m["row"].id: m["row"] for m in mails}
    seen_by_log = _seen_without_id(db, [row_of[r["mail"]["log_id"]] for r in rows if r["reason"] == "forwarded_no_job"
                                        and (msg_of.get(r["mail"]["log_id"]) or "").startswith(NO_MESSAGE_ID)])
    for r in rows:
        if r["reason"] != "forwarded_no_job":
            continue
        e = seen.get(msg_of.get(r["mail"]["log_id"], "")) or seen_by_log.get(r["mail"]["log_id"])
        if e is not None and getattr(e, "job_id", None):
            r.update(in_cargora=True, matched_by="mail", job_id=e.job_id, reason="")
        else:
            if e is None:
                r["puller"] = {"verdict": "not_read", "note": "The email puller has not read it (yet)"}
            elif e.verdict == "matched":
                r["puller"] = {"verdict": "job_gone", "note": "A job was made from it, but that job is no longer there (deleted or merged)"}
            else:
                r["puller"] = {"verdict": e.verdict, "note": (e.note or "")[:300]}

    jobs = _jobs(db, {r["job_id"] for r in rows if r["job_id"]})
    for r in rows:
        r["job"] = jobs.get(r["job_id"]) if r["job_id"] else None

    totals = _totals(rows)
    totals["mailboxes"] = [s.email for s in sources]
    totals["mails_read"] = len(mails)
    gap = MailGapRun(tenant_id=tenant_id, shipment_type=shipment_type, branch=branch or "", date_from=date_from,
                     date_to=date_to, source_ids=[s.id for s in sources] if source_ids else [], run_by=by,
                     created_at=datetime.now(timezone.utc), totals=totals, rows=rows)
    if save:
        db.add(gap)
        db.commit()
        db.refresh(gap)
    return gap


def _totals(rows: list[dict]) -> dict:
    missing = [r for r in rows if not r["in_cargora"]]
    imp: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    days: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for r in rows:
        for acc, k in ((imp, r["party_name"] or "Unknown"), (days, r["job_date"] or "?")):
            acc[k][0] += 1
            acc[k][1] += r["in_cargora"]
    return {
        "erp": len(rows), "in_cargora": len(rows) - len(missing), "missing": len(missing),
        "erp_with_hawb": sum(1 for r in rows if _key(r["hawb"])),
        "matched_by": dict(Counter(r["matched_by"] for r in rows if r["in_cargora"])),
        "reasons": dict(Counter(r["reason"] for r in missing)),
        "by_importer": sorted(({"name": k, "erp": v[0], "cargora": v[1], "missing": v[0] - v[1]} for k, v in imp.items()),
                              key=lambda x: (-x["missing"], -x["erp"])),
        "by_day": [{"day": k, "erp": v[0], "cargora": v[1], "missing": v[0] - v[1]} for k, v in sorted(days.items())],
    }


def mark_forwarded(db: Session, log_id: str, destination_email: str) -> int:
    """After a Forward now: every saved Gap check row that pointed at this mail says so. Returns rows changed."""
    from app.models.mail_intake import MailGapRun, MailIntakeLog

    log = db.get(MailIntakeLog, log_id)
    if log is None:
        return 0
    n = 0
    for g in db.query(MailGapRun).filter(MailGapRun.tenant_id == log.tenant_id).order_by(MailGapRun.created_at.desc()).limit(20):
        changed = False
        rows = copy.deepcopy(g.rows or [])          # a new value, so the JSON column is saved
        for r in rows:
            if (r.get("mail") or {}).get("log_id") == log_id and r.get("reason") != "forwarded_late":
                r["reason"] = "forwarded_late"
                r["mail"] = {**r["mail"], "decision": "forwarded", "destination_email": destination_email}
                changed = True
                n += 1
        if changed:
            g.rows = rows
            g.totals = {**_totals(rows), **{k: v for k, v in (g.totals or {}).items() if k in ("mailboxes", "mails_read")}}
    db.commit()
    return n


def suggested_rule(sender: str, subject: str) -> dict:
    """A starting point for a rule that would take this mail: its sender's domain and the first words of its
    subject that are not numbers. A person checks and edits it; it forwards only after its own approval."""
    domain = (sender or "").rsplit("@", 1)[-1].strip(" >").lower() if "@" in (sender or "") else ""
    text = re.sub(r"^\s*((re|fw|fwd)\s*:\s*)+", "", subject or "", flags=re.IGNORECASE)
    words = [w.upper() for w in re.findall(r"[A-Za-z][A-Za-z&]{2,}", text)]
    seen, picked = set(), []
    for w in words:
        if w not in seen and w not in {"THE", "AND", "FOR", "FROM", "WITH", "DATED"}:
            seen.add(w)
            picked.append(w)
        if len(picked) == 2:
            break
    return {"name": f"Suggested - {domain or 'sender'}", "senders_allowed": [f"@{domain}"] if domain else [],
            "must_contain": picked}
