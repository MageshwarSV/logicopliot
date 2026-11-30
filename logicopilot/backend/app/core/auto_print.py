"""Automatic printing (office printing P4, 2026-11-29).

A job prints by itself, ONCE, on its assigned operator's printer (or the company's
"Unassigned" settings when nobody is assigned) - at the moment that user's settings say:

    ready_for_review   extraction finished (jobs.extraction_finished_at)
    after_erp          the ERP entry succeeded (jobs.completed_at, status completed)

What prints is what the Print pages dialog prints by default: the E-Docket's two sheets first,
then every classified document in template order, with the cover sheet in front when the
company has it on.

How it runs: a sweeper (every SWEEP_SECONDS, one process - the worker) looks for jobs that
reached their print moment. It never touches extraction or the ERP robot - it only reads the
stamps they already leave - so it cannot slow or break them.

  - Once per job: the first automatic PrintJob for a job (kind ready_for_review / after_erp,
    any status) is the marker. A correction re-entered in the ERP, a re-extraction or a
    reassignment never prints again.
  - Never the backlog: only jobs whose print moment is after automatic printing was switched
    on (tenants.auto_print_enabled_at) and within LOOKBACK.
  - Print hours: outside the user's hours the print waits (not_before) and expires EXPIRE_AFTER
    after it could first print, so the office is not flooded the next morning.
  - The E-Docket is drawn by the real E-Docket page in a headless browser (Playwright), exactly
    as Print pages draws it. If that fails, the documents still print and the print says why.
"""
from __future__ import annotations

import base64
import logging
import threading
from datetime import datetime, time as dtime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core import printing as pr
from app.models.print_agent import Printer, PrintJob, PrintProfile

logger = logging.getLogger(__name__)

SWEEP_SECONDS = 20
LOOKBACK = timedelta(hours=6)
EXPIRE_AFTER = timedelta(hours=12)
PER_SWEEP = 10
AUTO_KINDS = ("ready_for_review", "after_erp")
IST = timezone(timedelta(hours=5, minutes=30))


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------- when may it print

def not_before_for(pp: PrintProfile, now: datetime | None = None) -> datetime | None:
    """None = print now. Otherwise the next start of the user's print hours (IST)."""
    if not pp.hours_from or not pp.hours_to:
        return None
    now = now or _now()
    local = now.astimezone(IST)
    h1, m1 = map(int, pp.hours_from.split(":"))
    h2, m2 = map(int, pp.hours_to.split(":"))
    start, end, t = dtime(h1, m1), dtime(h2, m2), local.time()
    inside = (start <= t < end) if start <= end else (t >= start or t < end)   # overnight shifts too
    if inside:
        return None
    nxt = local.replace(hour=h1, minute=m1, second=0, microsecond=0)
    if nxt <= local:
        nxt += timedelta(days=1)
    return nxt.astimezone(timezone.utc)


# ---------------------------------------------------------------- the PDF

def documents_pdf(db: Session, job) -> tuple[bytes | None, int]:
    """Every classified document of the job, in template order - the Print pages default."""
    import fitz

    from app.api.v1.jobs import _excel_sheet, _image_page, _job_doc_dir, _sheet_pages
    from app.models.job import JobDocument
    from app.models.template_group import TemplateGroup

    group = db.get(TemplateGroup, job.group_id)
    order = {d.id: i for i, d in enumerate(group.documents)} if group else {}
    docs = sorted((d for d in db.query(JobDocument).filter(JobDocument.job_id == job.id) if d.file_path),
                  key=lambda d: (order.get(d.template_document_id, 999), d.file_index))
    out = fitz.open()
    for jd in docs:
        if (getattr(jd, "source_kind", None) or "pdf") == "excel":
            sheet = _excel_sheet(jd)
            if sheet is not None:
                _sheet_pages(out, jd.original_name or "Excel sheet", sheet)
            continue
        pages_dir = _job_doc_dir(jd.id) / "pages"
        for n in range(1, (jd.page_count or 0) + 1):
            _image_page(out, pages_dir / f"page_{n}.png")
    if out.page_count == 0:
        out.close()
        return None, 0
    n = out.page_count
    data = out.tobytes(garbage=3, deflate=True)
    out.close()
    return data, n


def _render_user(db: Session, job):
    """Who the headless browser reads the job as: an active Tenant Admin of the job's company
    (read only - the E-Docket page saves nothing in embed mode)."""
    from app.models.user import TENANT_ADMIN, User

    return (db.query(User).filter(User.tenant_id == job.tenant_id, User.role == TENANT_ADMIN,
                                  User.is_active.is_(True)).order_by(User.created_at).first())


def render_edocket_png(db: Session, job) -> list[bytes]:
    """The E-Docket's two sheets as PNGs, drawn by the real page (frontend EDocketPage.tsx,
    ?embed=1 -> window.renderEDocketPages), like Print pages does. Raises on failure."""
    from playwright.sync_api import sync_playwright

    from app.core.config import get_settings
    from app.core.deps import ACCESS_TOKEN_COOKIE
    from app.core.security import create_access_token

    s = get_settings()
    base = (getattr(s, "print_render_base_url", "") or (s.cors_origins_list[0] if s.cors_origins_list else "")).rstrip("/")
    if not base:
        raise RuntimeError("No website address to draw the E-Docket from (PRINT_RENDER_BASE_URL).")
    user = _render_user(db, job)
    if user is None:
        raise RuntimeError("The company has no active Tenant Admin to draw the E-Docket as.")
    token = create_access_token(user_id=user.id, role=user.role, tenant_id=user.tenant_id)
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
        except Exception:  # noqa: BLE001 - Playwright's own Chromium not downloaded: use installed Chrome
            browser = p.chromium.launch(headless=True, channel="chrome")
        try:
            ctx = browser.new_context(viewport={"width": 1000, "height": 3000})
            ctx.add_cookies([{"name": ACCESS_TOKEN_COOKIE, "value": token, "url": base}])
            page = ctx.new_page()
            page.goto(f"{base}/jobs/{job.id}/e-docket?embed=1", wait_until="domcontentloaded", timeout=45000)
            page.wait_for_function("() => typeof window.renderEDocketPages === 'function'", timeout=45000)
            urls = page.evaluate("p => window.renderEDocketPages(p)", [1, 2])
        finally:
            browser.close()
    return [base64.b64decode(u.split(",", 1)[1]) for u in urls if isinstance(u, str) and "," in u]


def edocket_pdf(pngs: list[bytes]) -> bytes:
    import fitz

    out = fitz.open()
    for png in pngs:
        page = out.new_page(width=595.28, height=841.89)
        page.insert_image(page.rect, stream=png)
    data = out.tobytes(garbage=3, deflate=True)
    out.close()
    return data


def merge(*parts: bytes | None) -> bytes:
    import fitz

    out = fitz.open()
    for part in parts:
        if part:
            with fitz.open(stream=part, filetype="pdf") as d:
                out.insert_pdf(d)
    data = out.tobytes(garbage=3, deflate=True)
    out.close()
    return data


# ---------------------------------------------------------------- preparing one print

def prepare(db: Session, pj: PrintJob) -> None:
    """Build the PDF for a 'preparing' automatic print and put it in the queue."""
    from app.api.v1.jobs import _customer_name, _erp_branch, _hbl_no, _operator_name, _shipment_mode
    from app.models.job import Job
    from app.models.tenant import Tenant

    job = db.get(Job, pj.job_id) if pj.job_id else None
    printer = db.get(Printer, pj.printer_id)
    tenant = db.get(Tenant, pj.tenant_id)
    if job is None or printer is None or not printer.active or tenant is None or not tenant.print_allowed:
        pr._finish(pj, "cancelled", "The job, printer or printing permission is gone.")
        return
    docs, doc_pages = documents_pdf(db, job)
    note = None
    from app.models.template_group import TemplateGroup

    grp = db.get(TemplateGroup, job.group_id) if job.group_id else None
    try:
        # A template with no docket (TemplateGroup.docket_format None) prints its documents only.
        docket = edocket_pdf(render_edocket_png(db, job)) if grp is not None and grp.docket_format else None
    except Exception as e:  # noqa: BLE001 - no browser, page did not load ...: print the documents anyway
        logger.warning("auto print %s: E-Docket not drawn: %s", job.reference, e)
        docket, note = None, f"E-Docket could not be drawn ({str(e)[:160]}) - printed the documents only."
    body = merge(docket, docs)
    pages = pr.pdf_page_count(body) if (docket or docs) else 0
    if pages == 0:
        pr._finish(pj, "failed", "Nothing to print: the job has no documents yet.")
        return
    owner = pr.profile_for_job(db, job)
    if tenant.print_cover_sheet:
        cover = pr.cover_sheet_pdf(assigned=_operator_name(db, job), desk=owner.desk if owner else "",
                                   job_reference=job.reference, hbl=_hbl_no(db, job), mode=_shipment_mode(db, job),
                                   customer=_customer_name(db, job), branch=_erp_branch(db, job),
                                   pages=pages, kind=pj.kind)
        body = pr.prepend(cover, body)
        pages += 1
    path = pr.print_dir() / f"{pj.id}.pdf"
    path.write_bytes(body)
    pj.file_path = str(path)
    pj.pages = pages
    pj.status = "queued"
    pj.error = note
    logger.info("auto print %s queued: %s pages on %s (%s, %s document pages)", job.reference, pages,
                printer.name, pj.kind, doc_pages)


# ---------------------------------------------------------------- the sweep

def _already_auto_printed(db: Session, job_ids: list[str]) -> set[str]:
    if not job_ids:
        return set()
    return {jid for (jid,) in db.query(PrintJob.job_id).filter(PrintJob.job_id.in_(job_ids),
                                                              PrintJob.kind.in_(AUTO_KINDS))}


def _start(db: Session, job, pp: PrintProfile, kind: str, title_who: str) -> PrintJob | None:
    printer = db.get(Printer, pp.printer_id) if pp.printer_id else None
    if printer is None or not printer.active:
        return None
    nb = not_before_for(pp)
    pj = PrintJob(tenant_id=job.tenant_id, printer_id=printer.id, job_id=job.id, kind=kind, status="preparing",
                  title=f"{job.reference} · auto · {title_who}", copies=pp.copies or printer.copies or 1,
                  not_before=nb, expires_at=(nb or _now()) + EXPIRE_AFTER)
    db.add(pj)
    db.flush()
    return pj


def sweep(db: Session) -> int:
    """Start (mark) the prints that are due, then prepare up to PER_SWEEP of them. Returns how
    many were queued this sweep."""
    from app.models.job import Job
    from app.models.tenant import Tenant
    from app.models.user import User

    now = _now()
    for t in db.query(Tenant).filter(Tenant.print_allowed.is_(True), Tenant.auto_print_enabled.is_(True)):
        profiles = {pp.user_id: pp for pp in db.query(PrintProfile).filter(
            PrintProfile.tenant_id == t.id, PrintProfile.auto_print.is_(True), PrintProfile.printer_id.isnot(None))}
        if not profiles:
            continue
        since = max(pr._aware(t.auto_print_enabled_at) or now, now - LOOKBACK)
        names = {u.id: u.full_name for u in db.query(User.id, User.full_name).filter(User.tenant_id == t.id)}

        ready = (db.query(Job).filter(Job.tenant_id == t.id, Job.extraction_finished_at.isnot(None),
                                      Job.extraction_finished_at >= since,
                                      Job.status.notin_(("draft", "extracting"))).all())
        done = (db.query(Job).filter(Job.tenant_id == t.id, Job.completed_at.isnot(None),
                                     Job.completed_at >= since, Job.status == "completed").all())
        printed = _already_auto_printed(db, [j.id for j in ready + done])
        for kind, jobs in (("ready_for_review", ready), ("after_erp", done)):
            for job in jobs:
                if job.id in printed:
                    continue
                pp = profiles.get(job.assigned_operator_id or None)
                if pp is None or pp.print_when != kind:
                    continue
                who = names.get(job.assigned_operator_id, "Unassigned") if job.assigned_operator_id else "Unassigned"
                if _start(db, job, pp, kind, who) is not None:
                    printed.add(job.id)
        db.commit()

    # Prepare: new marks, crash leftovers, and Retry of a print that failed before its PDF existed.
    queued = 0
    for pj in (db.query(PrintJob).filter(PrintJob.status == "preparing").order_by(PrintJob.created_at)
               .limit(PER_SWEEP).all()):
        try:
            prepare(db, pj)
            queued += int(pj.status == "queued")
        except Exception as e:  # noqa: BLE001 - one bad job must not stop the others
            logger.exception("auto print %s: could not prepare", pj.id)
            pj.attempts += 1
            if pj.attempts >= pr.MAX_ATTEMPTS:
                pr._finish(pj, "failed", f"Could not prepare the print: {str(e)[:300]}")
        db.commit()
    return queued


_started = False


def start() -> None:
    """The sweeper thread (worker process only - see app/main.py)."""
    global _started
    if _started:
        return
    _started = True

    def _loop() -> None:
        import time

        from app.db.session import SessionLocal

        while True:
            time.sleep(SWEEP_SECONDS)
            db = SessionLocal()
            try:
                sweep(db)
                pr.purge_failed_files(db)
                db.commit()
            except Exception:  # noqa: BLE001 - keep sweeping
                logger.exception("auto print sweep failed")
                db.rollback()
            finally:
                db.close()

    threading.Thread(target=_loop, name="auto-print", daemon=True).start()
    logger.info("automatic printing sweeper started (every %ss)", SWEEP_SECONDS)
