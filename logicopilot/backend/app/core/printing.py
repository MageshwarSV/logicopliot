"""Office printing - the queue rules (2026-11-29, P1). Models: app/models/print_agent.py.

    queue_pdf()       put a PDF in the queue for one printer
    claim_next()      an agent takes the next job for one of ITS printers (a 5-minute lease)
    report_result()   printed / failed; a retryable failure waits and goes back to the queue
    pair_agent()      a one-time pairing code becomes the agent's own token

Rules:
  - A job is only ever given to the agent its printer belongs to, and only one agent holds it
    (the lease: PICKUP until it downloads the PDF, then LEASE). If the agent goes silent past
    the lease, the job is offered again. Only a job whose PDF was already downloaded is marked
    possibly_duplicate (it may have printed); one never downloaded simply goes back.
  - A failure is retried MAX_ATTEMPTS times in all, waiting 1, 2, 4 ... minutes.
  - A job past its expires_at is never printed (status expired) - no flood of old paper.
  - The PDF is deleted once the job is printed, expired or cancelled. A FAILED job keeps it, so
    Support / the Tenant Admin can Retry; purge_failed_files() removes those after 7 days.
  - Printing never touches the job itself and is never billed.
"""
from __future__ import annotations

import secrets
import string
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_token
from app.models.print_agent import PrintAgent, Printer, PrintJob, PrintProfile

MAX_ATTEMPTS = 3
LEASE = timedelta(minutes=5)          # once the agent has the PDF (printing may take a while)
PICKUP = timedelta(minutes=1)         # claimed but not downloaded yet
PAIRING_VALID = timedelta(minutes=30)
AGENT_OFFLINE_AFTER = timedelta(minutes=3)
FINISHED = ("printed", "failed", "expired", "cancelled")
TOKEN_PREFIX = "cpa_"            # Cargora print agent - easy to recognise in a config file


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(d: datetime | None) -> datetime | None:
    """SQLite hands back naive datetimes; treat them as UTC so comparisons work everywhere."""
    if d is None:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def print_dir() -> Path:
    d = Path(get_settings().uploads_dir) / "print_jobs"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------------------------------------------------------------- agents

def new_pairing_code() -> str:
    """8 characters, no look-alikes (0/O, 1/I/L), shown once, typed into the agent."""
    alphabet = "".join(c for c in string.ascii_uppercase + string.digits if c not in "0O1IL")
    return "".join(secrets.choice(alphabet) for _ in range(8))


def set_pairing_code(agent: PrintAgent) -> str:
    code = new_pairing_code()
    agent.pairing_code_hash = hash_token(code)
    agent.pairing_expires_at = _now() + PAIRING_VALID
    return code


def pair_agent(db: Session, code: str, *, platform: str = "", version: str = "") -> tuple[PrintAgent, str] | None:
    """A valid, unexpired, unused code -> (agent, its new token). The code then stops working;
    pairing again needs a new code (which also replaces the old token)."""
    code = (code or "").strip().upper().replace("-", "").replace(" ", "")
    if len(code) != 8:
        return None
    agent = db.query(PrintAgent).filter(PrintAgent.pairing_code_hash == hash_token(code)).first()
    if agent is None or agent.revoked_at is not None:
        return None
    if not agent.pairing_expires_at or _aware(agent.pairing_expires_at) < _now():
        return None
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    agent.token_hash = hash_token(token)
    agent.pairing_code_hash = None
    agent.pairing_expires_at = None
    agent.paired_at = agent.last_seen_at = _now()
    agent.platform = (platform or "")[:40]
    agent.version = (version or "")[:20]
    return agent, token


def agent_for_token(db: Session, token: str | None) -> PrintAgent | None:
    if not token or not token.startswith(TOKEN_PREFIX):
        return None
    agent = db.query(PrintAgent).filter(PrintAgent.token_hash == hash_token(token)).first()
    if agent is None or agent.revoked_at is not None:
        return None
    return agent


def agent_online(agent: PrintAgent) -> bool:
    seen = _aware(agent.last_seen_at)
    return bool(seen and _now() - seen < AGENT_OFFLINE_AFTER and agent.revoked_at is None)


# ---------------------------------------------------------------- queue

def queue_pdf(db: Session, printer: Printer, pdf: bytes, *, kind: str, title: str, pages: int,
              job_id: str | None = None, requested_by_id: str | None = None,
              copies: int | None = None, expires_in: timedelta | None = None) -> PrintJob:
    pj = PrintJob(tenant_id=printer.tenant_id, printer_id=printer.id, job_id=job_id, kind=kind,
                  title=title[:200], pages=pages, copies=max(1, copies or printer.copies or 1),
                  requested_by_id=requested_by_id, status="queued",
                  expires_at=(_now() + expires_in) if expires_in else None)
    db.add(pj)
    db.flush()
    path = print_dir() / f"{pj.id}.pdf"
    path.write_bytes(pdf)
    pj.file_path = str(path)
    return pj


def _drop_file(pj: PrintJob) -> None:
    if pj.file_path:
        try:
            Path(pj.file_path).unlink(missing_ok=True)
        except OSError:
            pass
        pj.file_path = None


def _finish(pj: PrintJob, status: str, error: str | None = None) -> None:
    pj.status = status
    pj.error = error
    pj.claimed_until = None
    if status != "failed":
        _drop_file(pj)


def claim_next(db: Session, agent: PrintAgent) -> PrintJob | None:
    """The oldest job this agent may print now, leased to it for LEASE. Expired jobs found on
    the way are closed. A job whose previous lease ran out is offered again (possibly_duplicate)."""
    now = _now()
    printer_ids = [p.id for p in db.query(Printer.id).filter(Printer.agent_id == agent.id, Printer.active.is_(True))]
    if not printer_ids:
        return None
    candidates = (
        db.query(PrintJob)
        .filter(PrintJob.printer_id.in_(printer_ids),
                or_(PrintJob.status == "queued",
                    (PrintJob.status == "printing") & (PrintJob.claimed_until < now)))
        .order_by(PrintJob.created_at.asc())
        .limit(20)
        .with_for_update(skip_locked=True)
        .all()
    )
    for pj in candidates:
        if pj.expires_at and _aware(pj.expires_at) < now:
            _finish(pj, "expired", "Not printed: waited longer than allowed.")
            continue
        if pj.not_before and _aware(pj.not_before) > now:
            continue
        if pj.status == "printing" and pj.downloaded_at is not None:   # went silent mid-print
            pj.possibly_duplicate = True
            pj.attempts += 1
            if pj.attempts >= MAX_ATTEMPTS:
                _finish(pj, "failed", "The print agent stopped answering while printing.")
                continue
        pj.status = "printing"
        pj.claimed_by_agent_id = agent.id
        pj.claimed_until = now + PICKUP
        pj.downloaded_at = None
        return pj
    return None


def mark_downloaded(pj: PrintJob) -> None:
    pj.downloaded_at = _now()
    pj.claimed_until = pj.downloaded_at + LEASE


def report_result(db: Session, agent: PrintAgent, pj: PrintJob, *, ok: bool, error: str = "",
                  retryable: bool = True) -> PrintJob:
    if ok:
        pj.printed_at = _now()
        _finish(pj, "printed")
        return pj
    pj.attempts += 1
    msg = (error or "Printing failed.")[:1000]
    if retryable and pj.attempts < MAX_ATTEMPTS:
        pj.status = "queued"
        pj.error = msg
        pj.claimed_until = None
        pj.not_before = _now() + timedelta(minutes=2 ** (pj.attempts - 1))
    else:
        _finish(pj, "failed", msg)
    return pj


def cancel(pj: PrintJob) -> bool:
    if pj.status in FINISHED:
        return False
    _finish(pj, "cancelled")
    return True


def retry(pj: PrintJob) -> bool:
    """Support / Tenant Admin: a failed job, once more from the start (its PDF is kept)."""
    if pj.status != "failed" or not pj.file_path or not Path(pj.file_path).exists():
        return False
    pj.status = "queued"
    pj.attempts = 0
    pj.not_before = None
    pj.error = None
    pj.possibly_duplicate = False
    return True


def purge_failed_files(db: Session, older_than: timedelta = timedelta(days=7)) -> int:
    cutoff = _now() - older_than
    n = 0
    for pj in db.query(PrintJob).filter(PrintJob.status == "failed", PrintJob.file_path.isnot(None),
                                        PrintJob.updated_at < cutoff):
        _drop_file(pj)
        n += 1
    return n


# ---------------------------------------------------------------- per-user settings (P3)

PRINT_WHEN = ("ready_for_review", "after_erp")
PROFILE_FIELDS = ("auto_print", "print_when", "printer_id", "desk", "copies", "hours_from", "hours_to")


def get_profile(db: Session, tenant_id: str, user_id: str | None) -> PrintProfile | None:
    """user_id None = the company's "Unassigned" row."""
    q = db.query(PrintProfile).filter(PrintProfile.tenant_id == tenant_id)
    q = q.filter(PrintProfile.user_id.is_(None)) if user_id is None else q.filter(PrintProfile.user_id == user_id)
    return q.order_by(PrintProfile.created_at).first()


def profile_dict(pp: PrintProfile | None) -> dict:
    if pp is None:
        return {"auto_print": False, "print_when": "ready_for_review", "printer_id": None, "desk": "",
                "copies": None, "hours_from": "", "hours_to": ""}
    return {k: getattr(pp, k) for k in PROFILE_FIELDS}


def _hhmm(v: str) -> str:
    v = (v or "").strip()
    if not v:
        return ""
    try:
        h, m = v.split(":")
        if 0 <= int(h) <= 23 and 0 <= int(m) <= 59 and len(m) == 2:
            return f"{int(h):02d}:{m}"
    except ValueError:
        pass
    raise ValueError(f"'{v}' is not a time like 09:00")


def save_profile(db: Session, tenant_id: str, user_id: str | None, changes: dict) -> PrintProfile:
    """Apply only the given fields. Raises ValueError with a plain message on a bad value."""
    pp = get_profile(db, tenant_id, user_id)
    if pp is None:
        pp = PrintProfile(tenant_id=tenant_id, user_id=user_id)
        db.add(pp)
    for k, v in changes.items():
        if k not in PROFILE_FIELDS:
            continue
        if k == "print_when":
            if v not in PRINT_WHEN:
                raise ValueError("When to print must be 'Ready for review' or 'After ERP submitted'.")
        elif k == "printer_id" and v:
            p = db.get(Printer, v)
            if p is None or p.tenant_id != tenant_id or not p.active:
                raise ValueError("That printer is not available.")
        elif k == "copies" and v is not None:
            v = int(v)
            if not 1 <= v <= 10:
                raise ValueError("Copies must be between 1 and 10.")
        elif k in ("hours_from", "hours_to"):
            v = _hhmm(v)
        elif k == "desk":
            v = (v or "").strip()[:120]
        elif k == "auto_print":
            v = bool(v)
        if k == "printer_id":
            v = v or None
        setattr(pp, k, v)
    if pp.auto_print and not pp.printer_id:
        raise ValueError("Choose a printer before switching automatic printing on.")
    return pp


def profile_for_job(db: Session, job) -> PrintProfile | None:
    """Whose settings decide this job's automatic print: its assigned operator, else Unassigned."""
    return get_profile(db, job.tenant_id, job.assigned_operator_id or None)


# ---------------------------------------------------------------- cover sheet + sending a job's PDF

_IST = timezone(timedelta(hours=5, minutes=30))
KIND_LABEL = {"manual": "Sent by hand", "ready_for_review": "Ready for review", "after_erp": "After ERP submitted",
              "test": "Test print"}


def cover_sheet_pdf(*, assigned: str | None, desk: str = "", job_reference: str, hbl: str | None,
                    mode: str | None, customer: str | None, branch: str | None, pages: int, kind: str,
                    sent_by: str | None = None) -> bytes:
    """One A4 page in front of a printed set, so the person sorting the output tray can see at a
    glance whose desk it goes to: the assigned user's name, very large, then the job."""
    import fitz

    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    name = (assigned or "UNASSIGNED").strip()
    size = 54 if len(name) <= 16 else 40 if len(name) <= 24 else 30
    page.draw_rect(fitz.Rect(36, 36, 559, 250), color=(0.29, 0.27, 0.86), width=3)
    page.insert_textbox(fitz.Rect(56, 70, 539, 170), name.upper(), fontsize=size, fontname="hebo",
                        color=(0.06, 0.09, 0.16), align=fitz.TEXT_ALIGN_CENTER)
    page.insert_textbox(fitz.Rect(56, 180, 539, 230), desk or ("Give to the team lead" if not assigned else ""),
                        fontsize=18, fontname="helv", color=(0.25, 0.3, 0.4), align=fitz.TEXT_ALIGN_CENTER)
    rows = [("Job", job_reference), ("BL / HAWB", hbl or "-"), ("Shipment", mode or "-"),
            ("Customer", customer or "-"), ("Branch", branch or "-"), ("Pages", str(pages)),
            ("Printed", f"{datetime.now(_IST).strftime('%d %b %Y, %I:%M %p')} · {KIND_LABEL.get(kind, kind)}")]
    if sent_by:
        rows.append(("Sent by", sent_by))
    y = 310
    for label, value in rows:
        page.insert_text((70, y), label, fontsize=12, fontname="helv", color=(0.4, 0.45, 0.55))
        page.insert_text((200, y), str(value)[:60], fontsize=16 if label == "Job" else 14,
                         fontname="hebo" if label == "Job" else "helv", color=(0.06, 0.09, 0.16))
        y += 40
    page.insert_text((70, 800), "Cargora · cover sheet", fontsize=9, fontname="helv", color=(0.55, 0.6, 0.68))
    data = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return data


def pdf_page_count(pdf: bytes) -> int:
    import fitz

    try:
        with fitz.open(stream=pdf, filetype="pdf") as d:
            return d.page_count
    except Exception:  # noqa: BLE001 - not a readable PDF
        return 0


def prepend(cover: bytes, pdf: bytes) -> bytes:
    import fitz

    out = fitz.open(stream=cover, filetype="pdf")
    with fitz.open(stream=pdf, filetype="pdf") as body:
        out.insert_pdf(body)
    data = out.tobytes(garbage=3, deflate=True)
    out.close()
    return data


# ---------------------------------------------------------------- test page

def test_page_pdf(printer: Printer, agent: PrintAgent, tenant_name: str) -> bytes:
    """One A4 page: 'Cargora test print', which printer, which agent, when."""
    import fitz

    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.draw_rect(fitz.Rect(40, 40, 555, 160), color=(0.29, 0.27, 0.86), fill=(0.29, 0.27, 0.86))
    page.insert_text((60, 95), "Cargora", fontsize=30, fontname="helv", color=(1, 1, 1))
    page.insert_text((60, 130), "Test print - your office printer is connected", fontsize=14,
                     fontname="helv", color=(1, 1, 1))
    lines = [
        ("Customer", tenant_name),
        ("Printer", f"{printer.name}" + (f"  ({printer.location})" if printer.location else "")),
        ("Device", printer.device),
        ("Print agent", agent.name),
        ("Sent", _now().astimezone(timezone(timedelta(hours=5, minutes=30))).strftime("%d %b %Y, %I:%M %p IST")),
    ]
    y = 220
    for label, value in lines:
        page.insert_text((60, y), label, fontsize=11, fontname="helv", color=(0.4, 0.45, 0.55))
        page.insert_text((190, y), value[:70], fontsize=13, fontname="helv", color=(0.06, 0.09, 0.16))
        y += 34
    page.insert_text((60, 780), "If this page came out, automatic printing can reach this printer.",
                     fontsize=10, fontname="helv", color=(0.4, 0.45, 0.55))
    data = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return data


# ---------------------------------------------------------------- monitoring (P5)

AGENT_ALERT_AFTER = timedelta(minutes=10)      # silent this long (with printers) = a problem
OFFICE_HOURS = (9, 19)                          # IST, Monday-Saturday: offline outside is expected
WAITING_TOO_LONG = timedelta(minutes=30)


def in_office_hours(now: datetime | None = None) -> bool:
    local = (now or _now()).astimezone(timezone(timedelta(hours=5, minutes=30)))
    return local.weekday() < 6 and OFFICE_HOURS[0] <= local.hour < OFFICE_HOURS[1]


def overview(db: Session, tenant_id: str | None = None) -> dict:
    """Agents, today's counts and recent failed prints - for Application Health, the Support
    panel, the Tenant Admin's Printers banner and the alerts. tenant_id None = every customer."""
    from app.models.tenant import Tenant

    now = _now()
    ist = timezone(timedelta(hours=5, minutes=30))
    day_start = now.astimezone(ist).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)

    def scoped(q, model):
        return q.filter(model.tenant_id == tenant_id) if tenant_id else q

    names = {t.id: t.name for t in db.query(Tenant.id, Tenant.name)}
    printers_by_agent: dict[str, int] = {}
    printer_names: dict[str, str] = {}
    for p in scoped(db.query(Printer), Printer):
        printer_names[p.id] = p.name
        if p.active:
            printers_by_agent[p.agent_id] = printers_by_agent.get(p.agent_id, 0) + 1
    agents = []
    for a in scoped(db.query(PrintAgent).filter(PrintAgent.revoked_at.is_(None), PrintAgent.paired_at.isnot(None)), PrintAgent):
        seen = _aware(a.last_seen_at)
        silent = (now - seen) if seen else None
        agents.append({
            "id": a.id, "tenant_id": a.tenant_id, "tenant_name": names.get(a.tenant_id, ""), "name": a.name,
            "online": agent_online(a), "last_seen_at": a.last_seen_at, "version": a.version,
            "printers": printers_by_agent.get(a.id, 0),
            "offline_minutes": int(silent.total_seconds() // 60) if silent and not agent_online(a) else 0,
            "problem": bool(printers_by_agent.get(a.id) and (silent is None or silent > AGENT_ALERT_AFTER)),
        })
    jobs = scoped(db.query(PrintJob), PrintJob)
    printed_today = jobs.filter(PrintJob.status == "printed", PrintJob.printed_at >= day_start).count()
    failed_today = jobs.filter(PrintJob.status == "failed", PrintJob.updated_at >= day_start).count()
    waiting_long = jobs.filter(PrintJob.status == "queued", PrintJob.created_at < now - WAITING_TOO_LONG,
                               (PrintJob.not_before.is_(None)) | (PrintJob.not_before < now)).count()
    failed = [{"id": j.id, "tenant_id": j.tenant_id, "tenant_name": names.get(j.tenant_id, ""), "title": j.title,
               "printer": printer_names.get(j.printer_id, ""), "error": j.error, "kind": j.kind, "job_id": j.job_id,
               "updated_at": j.updated_at, "can_retry": bool(j.file_path) or j.kind in ("ready_for_review", "after_erp")}
              for j in jobs.filter(PrintJob.status == "failed", PrintJob.updated_at >= now - timedelta(days=7))
              .order_by(PrintJob.updated_at.desc()).limit(50)]
    return {"agents": agents, "printed_today": printed_today, "failed_today": failed_today,
            "waiting_long": waiting_long, "failed": failed, "office_hours": in_office_hours(now)}
