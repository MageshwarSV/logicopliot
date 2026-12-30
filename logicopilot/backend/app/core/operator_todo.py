"""The operator's To do list on the phone (8 Dec 2026, 4S): jobs Cargora put into the ERP whose checklist
is not sent yet - the operator finishes in Live IMPEX, then swipes "Checklist sent".

  to do      my jobs with an ERP job number, checklist not sent, in the ERP in the last TODO_DAYS
  needs you  my jobs of the last NEEDS_DAYS with no ERP job number that stopped (failed, ERP refused, or
             Auto ERP held them back) - fixed on the website
  sent today my jobs whose checklist was sent today (India time), with Undo

  on the way jobs of today still being read or going into the ERP (Cargora AI app, 19 Dec 2026)

Which jobs (19 Dec 2026, Cargora AI app): the operator's own jobs (assigned to them, else made by
them) AND every job that fits their My work picks - app/core/my_work.py. Nothing picked = the
Shipment Types of their login. A manager / customer admin sees everyone's, with the owner's name.
Pushes still go to the job's owner only.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core.operator_app import LEAD_ROLES

TODO_DAYS = 7
NEEDS_DAYS = 3
IST = timezone(timedelta(hours=5, minutes=30))
# The To do list went live on 8 Dec 2026: jobs that reached the ERP (or stopped) before 9 Dec had their
# checklists sent the old way, so they never show - else every operator started with ~40 old jobs to swipe.
TODO_SINCE = datetime(2026, 12, 9, tzinfo=IST)


def _fresh(t, now: datetime, days: int) -> bool:
    """t is within the last `days` and not before the To do list went live."""
    if t is None:
        return False
    t = t.replace(tzinfo=t.tzinfo or timezone.utc)
    return t >= max(now - timedelta(days=days), TODO_SINCE)


def erp_no(job) -> str:
    cap = job.erp_captured if isinstance(job.erp_captured, dict) else {}
    v = cap.get("ERP_Job_No")
    v = v.get("value") if isinstance(v, dict) else v
    return str(v or "").strip()


def in_erp_at(job):
    return job.erp_first_submitted_at or job.completed_at or job.erp_submitted_at


# The BL / AWB number shown in bold on the phone's job cards (19 Dec 2026): the house number first
# (HBL / HAWB), else the master (MBL / MAWB). Found by the field's label, like the invoice number.
_BL_KINDS = ["HBL", "HAWB", "MBL", "MAWB", "BL", "AWB"]


def _bl_rank(low: str) -> int | None:
    """Where a field label (lower case) stands in _BL_KINDS, or None if it is not a BL / AWB number."""
    if "date" in low or not ("no" in low or "number" in low or "#" in low):
        return None
    words = low.replace(".", " ").replace("/", "").split()
    for i, kind in enumerate(_BL_KINDS):
        if kind.lower() in words:
            return i
    if "lading" in low:
        return _BL_KINDS.index("BL")
    if "airway" in low or "air way" in low or "waybill" in low:
        return _BL_KINDS.index("AWB")
    return None


def _values(db: Session, job_ids: list[str]) -> dict[str, list[tuple[str, str]]]:
    """job_id -> [(label, value)] in the database's order (a label can be there twice), job-level
    values only, in one query per 500 jobs."""
    from app.models.job import JobFieldValue

    out: dict[str, dict[str, str]] = {}
    for i in range(0, len(job_ids), 500):
        for jid, label, corrected, extracted in db.query(
                JobFieldValue.job_id, JobFieldValue.label_name, JobFieldValue.corrected_value,
                JobFieldValue.extracted_value).filter(
                JobFieldValue.job_id.in_(job_ids[i:i + 500]), JobFieldValue.row_index.is_(None)).all():
            v = corrected if corrected is not None else extracted
            out.setdefault(jid, []).append((label or "", v or ""))
    return out


def _row(db: Session, job, names: dict, facts: dict | None = None, me: str | None = None,
         values: list[tuple[str, str]] | None = None) -> dict:
    from app.core.job_owner import job_facts

    f = facts or job_facts(db, job)
    if values is None:
        values = _values(db, [job.id]).get(job.id, [])
    inv = ""
    bl: dict[int, tuple[str, str]] = {}
    for label, raw in values:
        low = (label or "").lower()
        val = (raw or "").strip()
        if not val:
            continue
        if not inv and "invoice" in low and ("no" in low or "number" in low):
            inv = val
        rank = _bl_rank(low)
        if rank is not None and rank not in bl:
            bl[rank] = (_BL_KINDS[rank], val)
    bl_label, bl_no = bl[min(bl)] if bl else ("", "")
    at = in_erp_at(job)
    owner = job.assigned_operator_id or job.created_by_id
    return {"id": job.id, "reference": job.reference, "erp_job_no": erp_no(job), "client": f["client"],
            "stream": f["stream"], "branch": f["branch"], "invoice_no": inv,
            "bl_no": bl_no, "bl_label": bl_label,
            "in_erp_at": at.isoformat() if at else None,
            "created_at": job.created_at.isoformat() if job.created_at else None,
            "checklist_sent_at": job.checklist_sent_at.isoformat() if job.checklist_sent_at else None,
            "owner": names.get(owner or "", ""), "mine": bool(me) and owner == me}


def _stop_reason(job) -> str | None:
    """Why a job with no ERP number needs a person, or None while it is still on its way."""
    if job.status == "failed":
        return job.erp_reason or "Cargora could not finish this job"
    if job.gk2_status == "already_submitted" or job.erp_status == "already_submitted":
        return job.erp_reason or "The ERP already has a job for this importer and invoice"
    if job.erp_status == "failed":
        return job.erp_reason or "The ERP refused this job"
    if job.auto_erp_note and not job.auto_erp_submitted and job.status == "extracted":
        return f"Held back for review: {job.auto_erp_note}"[:300]
    return None


WAY_STATUS = ("extracting", "extracted", "processing", "queued", "classifying")


def _way(job) -> str:
    """Where a job of today with no ERP number is, in a few words."""
    if job.status in ("queued", "classifying", "extracting"):
        return "Reading the documents"
    if job.status == "processing" or (job.erp_status or "") in ("queued", "running", "submitting", "in_progress"):
        return "Going into the ERP"
    return "Read - waiting to go into the ERP"


# Job columns the lists never read - big JSON / text, left in the database (19 Dec 2026: loading them
# for ~2,500 jobs on every refresh was most of the phone's 5 s wait).
_HEAVY = ("accepted_verifications", "edocket_state", "bond_state", "extracted_keyouted_data", "erp_diagnosis",
          "erp_failed_value", "erp_help", "auto_erp_items", "line_extra_sets", "attachment_notes", "erp_log",
          "archived_note")


def _light(query):
    from sqlalchemy.orm import defer

    from app.models.job import Job

    return query.options(*[defer(getattr(Job, c)) for c in _HEAVY if hasattr(Job, c)])


# The Jobs tab's three tabs, by the job's Cargora status word (the website's): the ERP refused it or
# it stopped = Failed; it is in the ERP = Submitted; anything else waits for a person or the AI.
FAILED_WORDS = {"Failed", "Job Already Exists"}
SUBMITTED_WORDS = {"AI - ERP Submitted", "Submitted"}


def tab_of(status: str) -> str:
    if status in FAILED_WORDS:
        return "failed"
    if status in SUBMITTED_WORDS:
        return "submitted"
    return "review"


def job_status(db: Session, job) -> str:
    """The job's status word exactly as the website shows it (Jobs list / job header) - the phone's
    status pill (19 Dec 2026: Cargora's own words only, nothing new). A job the ERP robot has
    finished answers from its own columns at once; the rest use the website's own check."""
    from app.api.v1.jobs import _outer_status

    try:
        return _outer_status(db, job)
    except Exception:  # noqa: BLE001 - a card without its word beats a list that does not load
        logging.getLogger(__name__).warning("job status for %s failed", job.id, exc_info=True)
        return ""


def lists(db: Session, user, now: datetime | None = None) -> dict:
    """Everything the phone's Home and Jobs tabs show. First a cheap pass picks the jobs by their own
    columns; then their facts (client, branch, Shipment Type) and field values come in a few bulk
    queries - not a few per job."""
    from app.core.my_work import Seer
    from app.models.job import Job
    from app.models.user import User

    now = now or datetime.now(timezone.utc)
    seer = Seer(db, user)
    names = {u.id: (u.full_name or u.email) for u in db.query(User).filter(User.tenant_id == user.tenant_id).all()}
    base = _light(db.query(Job).filter(Job.tenant_id == user.tenant_id))
    # Midnight India time, given to the database in UTC (SQLite in the tests keeps no time zone).
    day_start = datetime.combine(now.astimezone(IST).date(), datetime.min.time(), tzinfo=IST).astimezone(timezone.utc)

    picked: list[tuple[str, object, dict]] = []          # (list, job, extra)
    since = now - timedelta(days=max(TODO_DAYS, NEEDS_DAYS))
    for j in base.filter(Job.checklist_sent_at.is_(None), Job.created_at >= since - timedelta(days=7)) \
            .order_by(Job.created_at.desc()).limit(2500).all():
        no = erp_no(j)
        if no:
            if _fresh(in_erp_at(j), now, TODO_DAYS):
                picked.append(("todo", j, {}))
        elif _fresh(j.created_at, now, NEEDS_DAYS):
            why = _stop_reason(j)
            if why:
                picked.append(("needs", j, {"reason": why}))
            elif j.status in WAY_STATUS and _aware(j.created_at) >= day_start:
                picked.append(("way", j, {"reason": _way(j)}))
    for j in base.filter(Job.checklist_sent_at >= day_start).order_by(Job.checklist_sent_at.desc()).limit(400).all():
        picked.append(("sent", j, {}))

    jobs = [j for _, j, _ in picked]
    seer.prefetch(jobs)
    picked = [p for p in picked if seer.sees(p[1])]
    values = _values(db, [j.id for _, j, _ in picked])
    lists_: dict[str, list] = {"todo": [], "needs": [], "way": [], "sent": []}
    for kind, j, extra in picked:
        lists_[kind].append({**_row(db, j, names, seer.facts_of(j), user.id, values.get(j.id, [])), **extra,
                             "status": job_status(db, j)})
    todo, needs, way, sent = lists_["todo"], lists_["needs"], lists_["way"], lists_["sent"]
    # The Jobs tab (19 Dec 2026): one list - every job above that is not sent yet - newest mail first,
    # each in its tab: Failed / Submitted / In Review (by the job's own Cargora status word).
    seen_ids: set[str] = set()
    jobs = []
    for r in todo + needs + way:
        if r["id"] not in seen_ids:
            seen_ids.add(r["id"])
            jobs.append({**r, "tab": tab_of(r["status"])})
    jobs.sort(key=lambda r: r["created_at"] or "", reverse=True)       # no time = last
    counts = {"all": len(jobs), **{t: sum(1 for r in jobs if r["tab"] == t) for t in ("failed", "submitted", "review")}}
    todo.sort(key=lambda r: r["in_erp_at"] or "")
    way.sort(key=lambda r: r["created_at"] or "", reverse=True)

    # Today's numbers for Home: jobs that came in today, and jobs that went into the ERP today.
    received = in_erp = 0
    recent = [j for j in base.filter(Job.created_at >= day_start - timedelta(days=3), Job.status != "draft")
              .limit(3000).all()]
    counted = []
    for j in recent:
        came = _aware(j.created_at) >= day_start
        went = bool(erp_no(j)) and (_aware(in_erp_at(j)) or day_start - timedelta(days=1)) >= day_start
        if came or went:
            counted.append((j, came, went))
    if seer.needs_facts:
        seer.prefetch([j for j, _, _ in counted])
    for j, came, went in counted:
        if seer.sees(j):
            received += came
            in_erp += went

    lead = user.role in LEAD_ROLES
    out = {"todo": todo, "needs_you": needs, "on_the_way": way, "sent_today": sent, "sees_all": lead,
           "jobs": jobs, "counts": counts,
           "name": user.full_name or user.email, "role": user.role,
           "today": {"received": received, "in_erp": in_erp, "todo": len(todo), "needs_you": len(needs),
                     "on_the_way": len(way), "sent_today": len(sent)},
           "my_work": {"chosen": seer.chosen, **seer.rule}}
    if lead:
        from app.core.my_work import team as work_team

        out["team"] = team(db, user.tenant_id, todo, sent)
        out["gaps"] = work_team(db, user.tenant_id)["gaps"]
        out["today"]["no_owner"] = base.filter(Job.assigned_operator_id.is_(None), Job.created_by_id.is_(None),
                                               Job.status != "draft", Job.created_at >= now - timedelta(days=1)).count()
    return out


def team(db: Session, tenant_id: str, todo: list[dict], sent: list[dict]) -> list[dict]:
    """A manager's view, one row per operator: checklists to send, sent today, the oldest one waiting.
    Jobs with no owner get their own row. Busiest first."""
    from app.core.job_owner import operators

    rows: dict[str, dict] = {(u.full_name or u.email): {"owner": u.full_name or u.email, "todo": 0, "sent_today": 0,
                                                      "oldest_in_erp_at": None} for u in operators(db, tenant_id)}
    for r in todo:
        x = rows.setdefault(r["owner"] or "No owner", {"owner": r["owner"] or "No owner", "todo": 0, "sent_today": 0,
                                                       "oldest_in_erp_at": None})
        x["todo"] += 1
        if r["in_erp_at"] and (x["oldest_in_erp_at"] is None or r["in_erp_at"] < x["oldest_in_erp_at"]):
            x["oldest_in_erp_at"] = r["in_erp_at"]
    for r in sent:
        if r["owner"] in rows:
            rows[r["owner"]]["sent_today"] += 1
    return sorted(rows.values(), key=lambda x: (-x["todo"], x["oldest_in_erp_at"] or "9", x["owner"]))


def mark_sent(db: Session, user, job_id: str, sent: bool) -> dict:
    """Checklist sent (or Undo). Only my own job, or any job of my company for a manager / admin."""
    from app.models.job import Job

    from app.core.my_work import Seer

    # Anyone who sees the job (its owner, a person whose My work fits it, a manager) may mark it.
    job = db.query(Job).filter(Job.tenant_id == user.tenant_id, Job.id == job_id).first()
    if job is None or not Seer(db, user).sees(job):        return {"error": "No such job on your list"}
    if sent:
        if job.checklist_sent_at is None:
            job.checklist_sent_at, job.checklist_sent_by_id = datetime.now(timezone.utc), user.id
    else:
        job.checklist_sent_at, job.checklist_sent_by_id = None, None
    db.commit()
    return {"id": job.id, "checklist_sent_at": job.checklist_sent_at.isoformat() if job.checklist_sent_at else None}


# ------------------------------------------------------------------ phone pushes (every PUSH_EVERY_S)
# New jobs in the ERP and stopped jobs go to the owner's phone grouped - one push per round per person
# ("3 new jobs in ERP"); each job is told once. At 2 PM and 6 PM India time an operator with checklists
# still to send gets "3 checklists not sent yet"; managers get the team's count and the jobs with no
# owner. Nothing 10 PM - 7 AM: what came in waits for the 7 AM round.
PUSH_EVERY_S = 300
REMIND_HOURS = (14, 18)
NEW_WINDOW = timedelta(hours=10)        # a job is "new" this long after it reached the ERP (covers the quiet night)
QUIET_FROM, QUIET_TO = 22, 7


def quiet(now: datetime) -> bool:
    h = now.astimezone(IST).hour
    return h >= QUIET_FROM or h < QUIET_TO


def _aware(t):
    return t.replace(tzinfo=t.tzinfo or timezone.utc) if t else None


def _push_new(db: Session, tenant_id: str, now: datetime) -> int:
    """New jobs in the ERP, grouped per person: the owner and everyone whose My work fits (19 Dec 2026)."""
    from app.core.my_work import recipients, watchers
    from app.core.operator_app import push, tokens
    from app.models.job import Job

    jobs = db.query(Job).filter(Job.tenant_id == tenant_id, Job.todo_pushed_at.is_(None), Job.checklist_sent_at.is_(None),
                                Job.created_at >= now - timedelta(days=TODO_DAYS + 7)).all()
    seers = watchers(db, tenant_id)
    per: dict[str, list] = {}
    fresh = []
    for j in jobs:
        at = _aware(in_erp_at(j))
        if erp_no(j) and at and at >= max(now - NEW_WINDOW, TODO_SINCE):
            fresh.append(j)
            for uid in recipients(j, seers):
                per.setdefault(uid, []).append(j)
    sent = 0
    for uid, js in per.items():
        js.sort(key=lambda j: _aware(in_erp_at(j)))
        toks = tokens(db, [uid])
        if toks:
            if len(js) == 1:
                from app.core.job_owner import job_facts

                title, body = "New job in ERP", f"{erp_no(js[0])} · {job_facts(db, js[0])['client'] or js[0].reference}"
            else:
                title = f"{len(js)} new jobs in ERP"
                body = ", ".join(erp_no(j) for j in js[:3]) + (f" +{len(js) - 3} more" if len(js) > 3 else "")
            sent += push(db, toks, title, body + " - checklist to send", {"kind": "todo", "screen": "todo"})
    for j in fresh:
        j.todo_pushed_at = now
    db.commit()
    return sent


def _push_needs(db: Session, tenant_id: str, now: datetime) -> int:
    """Jobs that stopped before the ERP: the owner and everyone whose My work fits. An unowned job
    with nobody following it goes to the managers instead (_push_unowned)."""
    from app.core.my_work import recipients, watchers
    from app.core.operator_app import push, tokens
    from app.models.job import Job

    jobs = db.query(Job).filter(Job.tenant_id == tenant_id, Job.needs_pushed_at.is_(None),
                                Job.created_at >= now - timedelta(days=NEEDS_DAYS)).all()
    seers = watchers(db, tenant_id)
    per: dict[str, list] = {}
    told = []
    for j in jobs:
        if not erp_no(j) and _stop_reason(j) and _fresh(j.created_at, now, NEEDS_DAYS):
            who = recipients(j, seers)
            if who:
                told.append(j)
            for uid in who:
                per.setdefault(uid, []).append(j)
    sent = 0
    for uid, js in per.items():
        toks = tokens(db, [uid])
        if toks:
            title = "A job needs you" if len(js) == 1 else f"{len(js)} jobs need you"
            sent += push(db, toks, title, f"{js[0].reference}: {_stop_reason(js[0])}"[:200], {"kind": "needs_you", "screen": "todo"})
    for j in told:
        j.needs_pushed_at = now
    db.commit()
    return sent


def _push_unowned(db: Session, tenant_id: str, now: datetime) -> int:
    """Jobs read by Cargora that no owner rule matched: the managers hear at once (grouped), so they give
    each one an owner in Job Owners. needs_pushed_at marks it told (an unowned job gets no Needs-you push;
    assigning it clears the mark, so the new owner is told)."""
    from app.core.job_owner import job_facts
    from app.core.my_work import Seer
    from app.core.operator_app import leads, push, tokens
    from app.models.job import Job
    from app.models.user import User

    jobs = db.query(Job).filter(Job.tenant_id == tenant_id, Job.assigned_operator_id.is_(None), Job.created_by_id.is_(None),
                                Job.needs_pushed_at.is_(None), Job.extraction_finished_at.isnot(None),
                                Job.status != "draft", Job.created_at >= now - timedelta(days=1)).all()
    jobs = [j for j in jobs if _fresh(j.created_at, now, 1)]
    if not jobs:
        return 0
    sent = 0
    for uid in leads(db, tenant_id):
        toks = tokens(db, [uid])
        mine = [j for j in jobs if Seer(db, db.get(User, uid)).sees(j)] if toks else []       # what they look after
        if not mine:
            continue
        f = job_facts(db, mine[0])
        title = "A job has no owner" if len(mine) == 1 else f"{len(mine)} jobs have no owner"
        first = " · ".join(x for x in (f["client"], f["stream"]) if x) or mine[0].reference
        sent += push(db, toks, title, f"{first} - give it an owner in Job Owners",
                    {"kind": "unowned", "url": "/tenant-admin/job-owners"})
    for j in jobs:
        j.needs_pushed_at = now
    db.commit()
    return sent


def _remind(db: Session, tenant_id: str, now: datetime) -> int:
    from app.core.job_owner import operators
    from app.core.operator_app import leads, push, tokens
    from app.models.job import Job
    from app.models.user import User

    ist = now.astimezone(IST)
    if ist.hour not in REMIND_HOURS:
        return 0
    slot = f"{ist.date().isoformat()}T{ist.hour:02d}"
    sent = 0
    team = 0
    for u in operators(db, tenant_id):
        n = len(lists(db, u, now)["todo"])
        team += n
        if n and u.todo_reminded != slot:
            toks = tokens(db, [u.id])
            if toks:
                sent += push(db, toks, f"{n} checklist{'s' if n > 1 else ''} not sent yet",
                             "Open To do and swipe each one when it is sent", {"kind": "reminder", "screen": "todo"})
            u.todo_reminded = slot
    unowned = db.query(Job).filter(Job.tenant_id == tenant_id, Job.assigned_operator_id.is_(None), Job.created_by_id.is_(None),
                                   Job.status != "draft", Job.created_at >= now - timedelta(days=1)).count()
    for uid in leads(db, tenant_id):
        lead = db.get(User, uid)
        if lead is None or lead.todo_reminded == slot or not (team or unowned):
            continue
        toks = tokens(db, [uid])
        if toks:
            parts = [f"{team} checklist{'s' if team != 1 else ''} not sent"] + ([f"{unowned} job{'s' if unowned != 1 else ''} with no owner"] if unowned else [])
            sent += push(db, toks, "Team To do", " · ".join(parts), {"kind": "reminder", "screen": "todo"})
        lead.todo_reminded = slot
    db.commit()
    return sent


def tenants_with_phones(db: Session) -> list[str]:
    from app.models.operator_app import OperatorDevice
    from app.models.user import User

    return [t for (t,) in db.query(User.tenant_id).join(OperatorDevice, OperatorDevice.user_id == User.id)
            .filter(User.tenant_id.isnot(None)).distinct().all()]


def push_round(now: datetime | None = None) -> dict:
    """One round for every customer with an operator phone. Never raises."""
    from app.db.session import SessionLocal

    now = now or datetime.now(timezone.utc)
    if quiet(now):
        return {}
    out = {}
    with SessionLocal() as db:
        for tid in tenants_with_phones(db):
            try:
                out[tid] = {"new": _push_new(db, tid, now), "needs": _push_needs(db, tid, now),
                            "unowned": _push_unowned(db, tid, now), "remind": _remind(db, tid, now)}
            except Exception:  # noqa: BLE001 - one customer must not stop the others
                db.rollback()
                import logging

                logging.getLogger(__name__).exception("operator To do pushes failed for %s", tid)
    return out


def start_loop() -> None:
    import logging
    import threading
    import time

    def _loop() -> None:
        time.sleep(120)
        while True:
            try:
                got = push_round()
                if any(sum(v.values()) for v in got.values()):
                    logging.getLogger(__name__).info("operator To do pushes: %s", got)
            except Exception:  # noqa: BLE001 - the loop must survive anything
                logging.getLogger(__name__).exception("operator To do loop failed")
            time.sleep(PUSH_EVERY_S)

    threading.Thread(target=_loop, daemon=True, name="operator-todo").start()
