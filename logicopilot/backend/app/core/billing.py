"""Usage aggregation and bill math for the Billing & Usage feature, plus the lazy
month-end invoice finalization that stands in for a real scheduler (see
ensure_invoices_finalized - there is no cron/APScheduler/Celery anywhere in this codebase,
only email_puller.py's own plain while-True polling thread, so this runs inline on access
instead of on a timer)."""
from __future__ import annotations

import calendar
import logging
from datetime import date, datetime, timedelta, timezone
from typing import NamedTuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.billable_page_event import BillablePageEvent
from app.models.invoice import Invoice
from app.models.job import Job
from app.models.template_group import TemplateGroup
from app.models.tenant_billing_config import TenantBillingConfig

UNASSIGNED_SHIPMENT_TYPE = "Unassigned"
# BillablePageEvent.job_id of pages read for an ERP job Cargora has no job for (app/core/job_mail_lookup.py): this +
# the ERP job number. It is no deleted job.
ERP_JOB = "erp:"

# Cargora platform plans (pricing from 30 Nov 2026). monthly_price = the standard price per
# month on that plan; a plan is billed in advance, fee x months, every `months` months. A
# customer's own fee (TenantBillingConfig.cargora_monthly_fee) may differ - a negotiated price.
PLATFORM_PLANS: dict[str, dict] = {
    "monthly": {"label": "Monthly", "months": 1, "monthly_price": 8999.0},
    "quarterly": {"label": "Quarterly", "months": 3, "monthly_price": 7499.0},
    "semi_annual": {"label": "Semi-Annually", "months": 6, "monthly_price": 6999.0},
    "annual": {"label": "Annually", "months": 12, "monthly_price": 4999.0},
}

logger = logging.getLogger(__name__)


def plan_months(plan: str | None) -> int:
    return PLATFORM_PLANS.get(plan or "monthly", PLATFORM_PLANS["monthly"])["months"]


def platform_plans_list() -> list[dict]:
    """The plans as the pricing screens show them: price per month, billed amount, discount."""
    base = PLATFORM_PLANS["monthly"]["monthly_price"]
    return [{"key": k, "label": v["label"], "months": v["months"], "monthly_price": v["monthly_price"],
             "billed_amount": round(v["monthly_price"] * v["months"], 2),
             "discount_percent": round((1 - v["monthly_price"] / base) * 100, 2)}
            for k, v in PLATFORM_PLANS.items()]


def _month_bounds(period_start: date) -> tuple[datetime, datetime]:
    """[start, end) half-open UTC datetime range covering period_start's calendar month. One
    month always ends exactly where the next one starts, so no page is billed twice or missed."""
    nxt = date(period_start.year + period_start.month // 12, period_start.month % 12 + 1, 1)
    return _month_opens(period_start), _month_opens(nxt)


# Months used to turn at midnight UTC (5:30 AM in India). From the 1st of this month they turn at
# midnight India time, so the invoice can be raised and emailed right after midnight. The month
# before it is 5 1/2 hours shorter: those hours count in the new month. Never move this date to a
# month already invoiced - its first hours would be billed twice.
IST = timezone(timedelta(hours=5, minutes=30))
INDIA_MONTHS_FROM = date(2027, 2, 1)
RAISE_AFTER = timedelta(minutes=30)     # 12:30 AM: pages read just before midnight are in by then


def _month_opens(first: date) -> datetime:
    tz = IST if first >= INDIA_MONTHS_FROM else timezone.utc
    return datetime(first.year, first.month, 1, tzinfo=tz).astimezone(timezone.utc)


def billing_today(now: datetime | None = None) -> date:
    """Today, as billing counts it: a month before this date's month is over and may be invoiced."""
    now = now or datetime.now(timezone.utc)
    india = (now.astimezone(IST) - RAISE_AFTER).date()
    return india if india >= INDIA_MONTHS_FROM else now.astimezone(timezone.utc).date()


class UsageResult(NamedTuple):
    total_jobs: int
    total_pages: int
    by_shipment_type: dict[str, dict[str, int]]
    # Of total_pages: billed as a job's own first-time processing vs an explicit
    # reclassify_documents re-run - see BillablePageEvent.is_rerun's own docstring.
    # pages_original + pages_rerun always equals total_pages.
    pages_original: int = 0
    pages_rerun: int = 0
    # Of every job with at least one billing event THIS PERIOD (by event date, same scoping as
    # total_pages - not total_jobs above, which counts by the job's own creation date instead),
    # how many currently still have real content in a document slot vs still sitting in the
    # Unclassified pile. Read live, not from the ledger (the ledger only ever recorded how many
    # pages were processed, never where they ended up) - so this can drift from pages_original
    # if a page was deleted afterward without a matching rerun. final_classified_pages +
    # final_unclassified_pages is normally close to pages_original, not guaranteed identical.
    final_classified_pages: int = 0
    final_unclassified_pages: int = 0
    # Of that same set of billed-this-period jobs, how many still exist vs have been hard-
    # deleted since (DELETE /jobs/{id} removes the row entirely - see BillablePageEvent's own
    # docstring for why the ledger has to survive that). Deliberately a DIFFERENT count from
    # total_jobs above (which is scoped by job creation date, not billing-event date) - this
    # answers "of what we billed this period, what's still here," not "what got created here."
    active_jobs_billed: int = 0
    deleted_jobs_billed: int = 0
    # pages_original minus whatever of it is still accounted for live (final_classified_pages +
    # final_unclassified_pages) - see JobBillingRow.deleted_pages' own docstring for the exact
    # same idea at the per-job level. Never negative.
    deleted_pages: int = 0


def compute_usage(db: Session, tenant_id: str, period_start: date, *,
                  bounds: tuple[datetime, datetime] | None = None,
                  job_dates: tuple[date, date] | None = None) -> UsageResult:
    """Every page actually processed counts toward the bill regardless of what happened to its
    job afterward (rejected, duplicate, failed extraction, a later delete, or even the job
    itself being deleted) - the AI-page-processing cost was already incurred the moment the
    page was read. Pages are summed from the permanent BillablePageEvent ledger (written once,
    at the moment each page was processed), NOT from JobDocument.page_count - a delete can zero
    that out or remove the row entirely (see _remove_document_file / DELETE /jobs/{id} in
    app/api/v1/jobs.py), silently erasing cost that was already incurred.

    "Jobs" counts still come straight from Job - a job's own count isn't subject to the same
    delete-erases-history problem an individual page's cost is. A duplicate job (flagged
    "possible_duplicate", archived or not - app/core/duplicate_archive.py) is not counted as a job,
    and its pages are not billed either (BillablePageEvent.not_billed - see set_duplicate_pages).

    `bounds` (with `job_dates`, the same window as calendar days) narrows it to a shorter window
    than the month - the finance screen's Today / This week. Usage figures only: a bill is
    always for a whole month."""
    start_dt, end_dt = bounds or _month_bounds(period_start)

    jobs = (
        db.query(Job.id, Job.group_id)
        .filter(Job.tenant_id == tenant_id, Job.created_at >= start_dt, Job.created_at < end_dt,
                Job.status != "possible_duplicate")
        .all()
    )
    job_group = {j.id: j.group_id for j in jobs}
    group_ids = {g for g in job_group.values() if g}
    group_mode: dict[str, str] = {}
    if group_ids:
        group_mode = {
            row.id: (row.mode or UNASSIGNED_SHIPMENT_TYPE)
            for row in db.query(TemplateGroup.id, TemplateGroup.mode)
            .filter(TemplateGroup.id.in_(group_ids)).all()
        }

    by_type: dict[str, dict[str, int]] = {}
    for job_id, group_id in job_group.items():
        shipment_type = group_mode.get(group_id, UNASSIGNED_SHIPMENT_TYPE)
        by_type.setdefault(shipment_type, {"jobs": 0, "pages": 0})["jobs"] += 1

    events = (
        db.query(
            BillablePageEvent.job_id, BillablePageEvent.shipment_type,
            BillablePageEvent.page_count, BillablePageEvent.is_rerun,
        )
        .filter(
            BillablePageEvent.tenant_id == tenant_id,
            BillablePageEvent.created_at >= start_dt, BillablePageEvent.created_at < end_dt,
            BillablePageEvent.not_billed.is_(None),
        )
        .all()
    )
    total_pages = 0
    pages_original = 0
    pages_rerun = 0
    billed_job_ids: set[str] = set()
    for event_job_id, shipment_type, page_count, is_rerun in events:
        page_count = page_count or 0
        by_type.setdefault(shipment_type, {"jobs": 0, "pages": 0})["pages"] += page_count
        total_pages += page_count
        if is_rerun:
            pages_rerun += page_count
        else:
            pages_original += page_count
        billed_job_ids.add(event_job_id)

    # Of the jobs this period actually billed for (by event date, not creation date - see
    # UsageResult's own docstring), how many still exist, and - for those - how many of their
    # pages are currently sitting in a real document slot vs still unresolved in Unclassified.
    # Read live, deliberately: the ledger only ever recorded that pages WERE processed, never
    # where they ended up.
    from app.models.job import JobDocument, UnmatchedUploadPage

    still_exist = {
        row.id for row in db.query(Job.id).filter(Job.id.in_(billed_job_ids)).all()
    } if billed_job_ids else set()
    final_classified_pages = 0
    final_unclassified_pages = 0
    classified_by_job: dict[str, int] = {}
    unclassified_by_job: dict[str, int] = {}
    if still_exist:
        classified_by_job = dict(
            db.query(JobDocument.job_id, func.coalesce(func.sum(JobDocument.page_count), 0))
            .filter(JobDocument.job_id.in_(still_exist), JobDocument.file_path.isnot(None))
            .group_by(JobDocument.job_id)
            .all()
        )
        unclassified_by_job = dict(
            db.query(UnmatchedUploadPage.job_id, func.count(UnmatchedUploadPage.id))
            .filter(UnmatchedUploadPage.job_id.in_(still_exist), UnmatchedUploadPage.used_for.is_(None))
            .group_by(UnmatchedUploadPage.job_id)
            .all()
        )
        for jid, used in _reference_doc_pages(db, still_exist).items():
            classified_by_job[jid] = classified_by_job.get(jid, 0) + used
        final_classified_pages = sum(classified_by_job.values())
        final_unclassified_pages = sum(unclassified_by_job.values())

    # Deleted Pages is scoped differently from every other field above (on purpose, by request):
    # "how many of THIS MONTH'S OWN JOBS have a page that was billed once and is now gone" - the
    # same job-by-real-start-time scope list_job_billing's own table already uses, not this
    # function's own billing-EVENT-date scope. Those two scopes can legitimately disagree (an
    # old job touched by a rerun/backfill this period counts toward active_jobs_billed/
    # pages_original above, but was never "this month's job" the way the table means it), and a
    # tenant reading this page wants Deleted Pages to match what they can count in the table
    # below, not a number inflated by unrelated older jobs. Every OTHER field here stays
    # event-date scoped on purpose - see compute_usage's own docstring and calculate_bill's
    # caller, which must never lose a later-month rerun's cost just because the job it belongs
    # to started in an earlier, already-finalized month.
    if job_dates:
        # A window may start in the previous month (a week over the 1st) - each month's part.
        month_rows = []
        m = job_dates[0].replace(day=1)
        while m <= job_dates[1]:
            month_rows += _resolve_job_billing_rows(db, _job_billing_query(
                db, tenant_id, m, date_from=job_dates[0], date_to=job_dates[1]).all())
            m = (m.replace(day=28) + timedelta(days=4)).replace(day=1)
    else:
        month_rows = _resolve_job_billing_rows(db, _job_billing_query(db, tenant_id, period_start).all())
    deleted_pages = sum(r.deleted_pages for r in month_rows)

    return UsageResult(
        total_jobs=len(job_group), total_pages=total_pages, by_shipment_type=by_type,
        pages_original=pages_original, pages_rerun=pages_rerun,
        final_classified_pages=final_classified_pages,
        final_unclassified_pages=final_unclassified_pages,
        active_jobs_billed=len(still_exist),
        deleted_jobs_billed=len({j for j in billed_job_ids if not j.startswith(ERP_JOB)}) - len(still_exist),
        deleted_pages=deleted_pages,
    )


class JobBillingRow(NamedTuple):
    job_id: str
    job_reference: str
    shipment_type: str
    status: str  # a live Job.status value, or "deleted" if the job no longer exists
    started_at: datetime
    original_pages: int
    rerun_pages: int
    # Read live, same as compute_usage's own final_classified_pages/final_unclassified_pages -
    # always 0/0 for a deleted job, since there is no live state left to read. See that
    # function's own docstring for why these are not guaranteed to equal original_pages.
    final_classified_pages: int
    final_unclassified_pages: int
    # original_pages minus whatever of it is still accounted for live (classified +
    # unclassified) - a page that was billed once (real OCR cost incurred) and later removed
    # (a duplicate/wrong upload deleted, with no rerun to replace it) stays billed forever, by
    # design - see record_billable_pages' own docstring - but is no longer counted as
    # classified or unclassified anywhere. Never negative: a rerun's own extra pages land in
    # rerun_pages, not here, so they can't make this go below zero.
    deleted_pages: int
    # For a deleted job only: who deleted it and when (JobDeletion), as recorded at the time.
    # None for a live job, and for a job deleted before deletions were recorded. The API hands
    # these to a Super Admin only.
    deleted_by: str | None = None
    deleted_at: datetime | None = None


def _job_billing_query(
    db: Session, tenant_id: str, period_start: date, *,
    search: str | None = None, shipment_type: str | None = None,
    date_from: date | None = None, date_to: date | None = None,
):
    """Shared query behind list_job_billing/list_job_billing_export - finds which jobs belong to
    this period, by each job's own REAL start time: the live Job.created_at when the job still
    exists, else the ledger's own earliest billing-event time for a since-deleted job (there is
    no other record of a deleted job's start). This is the exact value shown in the table's own
    "Job Start Time" column and what it sorts by - picking a month, or narrowing with the date
    range picker, filters by that same real start time, so what you see is what you asked for:
    a job whose Job Start Time doesn't fall in the window you picked is deliberately excluded,
    not included because it merely had unrelated billing activity (e.g. a rerun, or this
    session's one-time backfill) land inside that window.

    Does NOT compute original_pages/rerun_pages - see _resolve_job_billing_rows, which sums
    those ALL-TIME per job (not scoped to this period) because "Original Pages" means every
    page this job has ever had OCR'd for it (e.g. "how many pages came in by email"), independent
    of which period its Job Start Time falls into."""
    start_dt, end_dt = _month_bounds(period_start)

    ledger = (
        db.query(
            BillablePageEvent.job_id.label("job_id"),
            func.max(BillablePageEvent.job_reference).label("job_reference"),
            func.max(BillablePageEvent.shipment_type).label("shipment_type"),
            func.min(BillablePageEvent.created_at).label("ledger_started_at"),
        )
        .filter(BillablePageEvent.tenant_id == tenant_id)
        .group_by(BillablePageEvent.job_id)
        .subquery()
    )
    real_started_at = func.coalesce(Job.created_at, ledger.c.ledger_started_at)

    q = (
        db.query(
            ledger.c.job_id, ledger.c.job_reference, ledger.c.shipment_type,
            real_started_at.label("started_at"),
        )
        .outerjoin(Job, Job.id == ledger.c.job_id)
        .filter(real_started_at >= start_dt, real_started_at < end_dt)
    )
    if search:
        q = q.filter(ledger.c.job_reference.ilike(f"%{search}%"))
    if shipment_type:
        q = q.filter(ledger.c.shipment_type == shipment_type)
    if date_from:
        q = q.filter(real_started_at >= datetime(date_from.year, date_from.month, date_from.day, tzinfo=timezone.utc))
    if date_to:
        exclusive_end = datetime(date_to.year, date_to.month, date_to.day, tzinfo=timezone.utc) + timedelta(days=1)
        q = q.filter(real_started_at < exclusive_end)
    return q


def _resolve_job_billing_rows(db: Session, agg_rows: list) -> list[JobBillingRow]:
    """Turn query rows into JobBillingRow: status comes from the live Job row when one still
    exists, else "deleted"; started_at is already each row's real start time (see
    _job_billing_query's own docstring); classified/unclassified counts are read live, same as
    compute_usage's own fields; original_pages/rerun_pages are each job's ALL-TIME ledger
    totals (see _job_billing_query's own docstring for why this is deliberately not scoped to
    the period that selected these jobs)."""
    job_ids = [r.job_id for r in agg_rows]
    jobs_by_id = (
        {j.id: j for j in db.query(Job.id, Job.status).filter(Job.id.in_(job_ids)).all()}
        if job_ids else {}
    )

    pages_by_job: dict[str, tuple[int, int]] = {}
    if job_ids:
        for jid, orig, rerun in (
            db.query(
                BillablePageEvent.job_id,
                func.sum(
                    func.coalesce(BillablePageEvent.page_count, 0)
                ).filter(BillablePageEvent.is_rerun.is_(False)),
                func.sum(
                    func.coalesce(BillablePageEvent.page_count, 0)
                ).filter(BillablePageEvent.is_rerun.is_(True)),
            )
            .filter(BillablePageEvent.job_id.in_(job_ids), BillablePageEvent.not_billed.is_(None))
            .group_by(BillablePageEvent.job_id)
            .all()
        ):
            pages_by_job[jid] = (orig or 0, rerun or 0)

    from app.models.job import JobDocument, UnmatchedUploadPage

    classified_by_job: dict[str, int] = {}
    unclassified_by_job: dict[str, int] = {}
    live_ids = [jid for jid in job_ids if jid in jobs_by_id]
    if live_ids:
        for jid, total_pages_row in (
            db.query(JobDocument.job_id, func.coalesce(func.sum(JobDocument.page_count), 0))
            .filter(JobDocument.job_id.in_(live_ids), JobDocument.file_path.isnot(None))
            .group_by(JobDocument.job_id)
            .all()
        ):
            classified_by_job[jid] = total_pages_row
        for jid, cnt in (
            db.query(UnmatchedUploadPage.job_id, func.count(UnmatchedUploadPage.id))
            .filter(UnmatchedUploadPage.job_id.in_(live_ids), UnmatchedUploadPage.used_for.is_(None))
            .group_by(UnmatchedUploadPage.job_id)
            .all()
        ):
            unclassified_by_job[jid] = cnt
        for jid, used in _reference_doc_pages(db, live_ids).items():
            classified_by_job[jid] = classified_by_job.get(jid, 0) + used

    # Who deleted each job that no longer exists - one query for the whole page of rows.
    from app.models.job_deletion import JobDeletion

    gone_ids = [r.job_id for r in agg_rows if r.job_id not in jobs_by_id]
    deletions: dict[str, JobDeletion] = {}
    for i in range(0, len(gone_ids), 500):
        for d in (db.query(JobDeletion).filter(JobDeletion.job_id.in_(gone_ids[i:i + 500]))
                  .order_by(JobDeletion.created_at).all()):
            deletions[d.job_id] = d

    def _who(d: JobDeletion | None) -> str | None:
        if d is None:
            return None
        if d.deleted_by_id is None and not d.deleted_by_name:
            return d.how or "The system"
        person = d.deleted_by_name or d.deleted_by_email or "A user"
        if d.deleted_by_email and d.deleted_by_email != person:
            person = f"{person} ({d.deleted_by_email})"
        return person

    rows = []
    for r in agg_rows:
        live = jobs_by_id.get(r.job_id)
        orig, rerun = pages_by_job.get(r.job_id, (0, 0))
        classified = classified_by_job.get(r.job_id, 0)
        unclassified = unclassified_by_job.get(r.job_id, 0)
        rows.append(JobBillingRow(
            job_id=r.job_id, job_reference=r.job_reference, shipment_type=r.shipment_type,
            status=live.status if live else "erp_job_only" if r.job_id.startswith(ERP_JOB) else "deleted",
            started_at=r.started_at,
            original_pages=orig, rerun_pages=rerun,
            final_classified_pages=classified,
            final_unclassified_pages=unclassified,
            deleted_pages=max(0, orig - classified - unclassified),
            deleted_by=None if live else _who(deletions.get(r.job_id)),
            deleted_at=None if live or r.job_id not in deletions else deletions[r.job_id].created_at,
        ))
    return rows


HIGHLIGHTS = ("deleted_jobs", "unclassified", "deleted_pages", "rerun")


def _apply_highlight(rows: list[JobBillingRow], highlight: str | None) -> list[JobBillingRow]:
    """Narrows an already-resolved row list to whichever stat card the Billing & Usage page's
    own row of StatCards was clicked - clicking one filters the Job Details table below to just
    the jobs that number is counting, so "how many" and "which ones" are never more than one
    click apart. None (Total Jobs, or clicking the active one again) means no filter."""
    if highlight == "deleted_jobs":
        return [r for r in rows if r.status == "deleted"]
    if highlight == "unclassified":
        return [r for r in rows if r.final_unclassified_pages > 0]
    if highlight == "deleted_pages":
        return [r for r in rows if r.deleted_pages > 0]
    if highlight == "rerun":
        return [r for r in rows if r.rerun_pages > 0]
    return rows


def list_job_billing(
    db: Session, tenant_id: str, period_start: date, *,
    search: str | None = None, shipment_type: str | None = None,
    date_from: date | None = None, date_to: date | None = None,
    highlight: str | None = None,
    page: int = 1, page_size: int = 10,
) -> tuple[list[JobBillingRow], int]:
    """Per-job breakdown for the Billing & Usage page's own job table - one row per job whose
    REAL start time (live Job.created_at, or the ledger's own earliest event for a since-deleted
    job) falls in this period - a DIFFERENT scoping from compute_usage's own active_jobs_billed/
    deleted_jobs_billed (which count by billing-EVENT date instead), see _job_billing_query's
    own docstring for why. job_reference/shipment_type come from the ledger's own snapshot
    (survives a later hard delete - see BillablePageEvent's own docstring).

    highlight: one of HIGHLIGHTS, or None for no extra filter - see _apply_highlight. Resolved
    (not just queried) before pagination, since classified/unclassified/rerun/deleted_pages are
    all computed per-job, not plain SQL columns a WHERE could filter before counting/paginating.

    Returns (rows, total_matching_jobs) - total is BEFORE pagination (but AFTER highlight), for
    the caller's own page count. Rows are returned newest-started-first."""
    agg_rows = _job_billing_query(
        db, tenant_id, period_start,
        search=search, shipment_type=shipment_type, date_from=date_from, date_to=date_to,
    ).all()
    rows = _apply_highlight(_resolve_job_billing_rows(db, agg_rows), highlight)
    rows.sort(key=lambda r: r.started_at, reverse=True)
    total = len(rows)
    page_rows = rows[(page - 1) * page_size: (page - 1) * page_size + page_size]
    return page_rows, total


def list_job_billing_export(
    db: Session, tenant_id: str, period_start: date, *,
    search: str | None = None, shipment_type: str | None = None,
    date_from: date | None = None, date_to: date | None = None,
    highlight: str | None = None,
) -> list[JobBillingRow]:
    """Same filters as list_job_billing, with no pagination - every matching row, for the
    "Export" button's CSV download."""
    agg_rows = _job_billing_query(
        db, tenant_id, period_start,
        search=search, shipment_type=shipment_type, date_from=date_from, date_to=date_to,
    ).all()
    all_rows = _apply_highlight(_resolve_job_billing_rows(db, agg_rows), highlight)
    all_rows.sort(key=lambda r: r.started_at, reverse=True)
    return all_rows


def _reference_doc_pages(db: Session, job_ids) -> dict[str, int]:
    """Pages of each job read as a reference document (app/core/reference_document.py - the
    DEEC declaration for Scheme Code 03): still in Unclassified, but USED, so counted with the
    job's classified pages. A PDF / image page counts as one page each; an Excel workbook as one
    page per sheet, exactly as it was billed when it arrived (excel_intake)."""
    from app.models.job import UnclassifiedFile, UnmatchedUploadPage

    ids = list(job_ids)
    out: dict[str, int] = {}
    if not ids:
        return out
    for jid, cnt in (db.query(UnmatchedUploadPage.job_id, func.count(UnmatchedUploadPage.id))
                     .filter(UnmatchedUploadPage.job_id.in_(ids), UnmatchedUploadPage.used_for.isnot(None))
                     .group_by(UnmatchedUploadPage.job_id).all()):
        out[jid] = out.get(jid, 0) + cnt
    for f in (db.query(UnclassifiedFile)
              .filter(UnclassifiedFile.job_id.in_(ids), UnclassifiedFile.used_for.isnot(None)).all()):
        out[f.job_id] = out.get(f.job_id, 0) + max(1, len(f.sheets or []))
    return out


def record_billable_pages(
    db: Session, job: Job, page_count: int, *, is_rerun: bool = False,
) -> None:
    """Write one permanent ledger row the moment pages are actually processed - call this at
    every page-OCR call site (email-pulled job creation, a manual upload/re-upload on Document
    Capture, Smart Upload's own classification pass, and reclassify_documents), in the same
    transaction as the JobDocument/staging write so both commit or roll back together. A
    page_count of 0 writes nothing - there is nothing billable about an empty/failed read.
    Snapshots job_reference and shipment_type now, since the job (or its template group) can be
    changed or deleted later.

    is_rerun: True only for reclassify_documents - an explicit admin re-run of an already-
    processed job's classification, genuinely re-reading pages already billed once before.
    False (the default) covers everything else, including a large file's own multi-pass OCR
    past the per-file cap - that is still ONE original pass, not a rerun, even though it writes
    more than one ledger row for the same job. See BillablePageEvent.is_rerun's own docstring."""
    if not page_count:
        return
    shipment_type = UNASSIGNED_SHIPMENT_TYPE
    if job.group_id:
        group = db.get(TemplateGroup, job.group_id)
        if group is not None and group.mode:
            shipment_type = group.mode
    db.add(BillablePageEvent(
        tenant_id=job.tenant_id, job_id=job.id, job_reference=job.reference,
        shipment_type=shipment_type, page_count=page_count, is_rerun=is_rerun,
        not_billed=DUPLICATE_PAGES if job.status == "possible_duplicate" else None,
    ))


# BillablePageEvent.not_billed for pages read for a duplicate job.
DUPLICATE_PAGES = "duplicate"


def set_duplicate_pages(db: Session, job_id: str, duplicate: bool) -> int:
    """Mark (duplicate=True) or unmark the pages read for this job as not billed.

    Billing rule (owner's decision, 18 Dec 2026): a second job Cargora made for a shipment it
    already had (flagged possible_duplicate - the same house bill or the same contents) is
    Cargora's mistake, so its pages are NOT billed. A person who approves it as a separate
    shipment, or a re-read that no longer finds a duplicate, makes it billed again. A job the
    ERP reports as already there ("Job Already Exists") is the customer's own duplicate and is
    billed as usual - nothing here touches it. Does not commit; returns the rows changed."""
    if not job_id:
        return 0
    q = db.query(BillablePageEvent).filter(BillablePageEvent.job_id == job_id)
    if duplicate:
        q = q.filter(BillablePageEvent.not_billed.is_(None))
        value = DUPLICATE_PAGES
    else:
        q = q.filter(BillablePageEvent.not_billed == DUPLICATE_PAGES)
        value = None
    days = {at for (at,) in q.with_entities(BillablePageEvent.created_at).all()}
    n = q.update({BillablePageEvent.not_billed: value}, synchronize_session=False)
    if n:
        # AI Cost counts billed pages only: refresh the days already saved there (22 Dec 2026).
        from app.core import api_cost
        api_cost.refresh_pages(db, {api_cost.utc_day(at) for at in days})
    return n


class BillBreakdown(NamedTuple):
    platform_fee: float
    platform_fee_billed_days: int
    platform_fee_month_days: int
    # The plan, and the months the platform fee covers (YYYY-MM-01 .. last day). On a plan
    # longer than a month only the cycle's first month carries the fee; the others are 0.
    platform_plan: str
    platform_cycle_start: str
    platform_cycle_end: str
    tier1_rate: float
    tier1_pages: int
    tier1_amount: float
    tier2_rate: float
    tier2_pages: int
    tier2_amount: float
    # Pages never matched to any document ("Not Required") - billed at this flat rate INSTEAD
    # of Tier 1/2, not counted in tier1_pages/tier2_pages at all. See calculate_bill.
    not_required_rate: float
    not_required_pages: int
    not_required_amount: float
    usage_charges: float
    subtotal: float
    gst_percent: float
    gst_amount: float
    total_amount: float
    # False when the customer has not gone live for this month (no billing_start_date yet, or
    # a later month): nothing is billed - see billing_started.
    billing_started: bool = True
    # OOC Copy Automation: copies SENT to the customer in the month (OocCharge), each at the rate it was
    # sent at; ooc_rate = ooc_amount / ooc_copies. Included in usage_charges.
    ooc_copies: int = 0
    ooc_rate: float = 0.0
    ooc_amount: float = 0.0
    # Add-ons billed "Usage based" (addon_usage rows from the add-on start date). In usage_charges.
    exbond_entries: int = 0
    exbond_rate: float = 0.0
    exbond_amount: float = 0.0
    bond_pages: int = 0
    bond_page_rate: float = 0.0
    bond_amount: float = 0.0


def record_addon_use(db: Session, *, tenant_id: str, kind: str, ref: str, quantity: int = 1,
                     at: datetime | None = None) -> bool:
    """Write one billable add-on use (app/models/addon_usage.py) - once per kind + ref, so a re-run
    or a re-save never counts twice. Commits; never raises (billing must not break the work it
    follows). True when a new row was written."""
    from sqlalchemy.exc import IntegrityError

    from app.models.addon_usage import AddonUsage

    try:
        if db.query(AddonUsage.id).filter(AddonUsage.kind == kind, AddonUsage.ref == ref).first():
            return False
        db.add(AddonUsage(tenant_id=tenant_id, kind=kind, ref=ref, quantity=quantity,
                          used_at=at or datetime.now(timezone.utc)))
        db.commit()
        return True
    except IntegrityError:
        db.rollback()
        return False
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("add-on use not recorded (%s %s)", kind, ref)
        return False


def addon_usage(db: Session, config: TenantBillingConfig, period_start: date, *,
                bounds: tuple[datetime, datetime] | None = None) -> dict[str, int]:
    """{"exbond_entries": n, "bond_pages": n} billable in the month (or the window `bounds`): only
    when the customer is on "Usage based", and only uses from its add-on start date. Off = zeros."""
    from app.models.addon_usage import BOND_PACK, EXBOND, AddonUsage

    out = {"exbond_entries": 0, "bond_pages": 0}
    if (getattr(config, "addon_billing", None) or "off") != "usage":
        return out
    start_dt, end_dt = bounds or _month_bounds(period_start)
    raw = getattr(config, "addon_start_date", None)
    if raw:
        try:
            from_dt = datetime.combine(date.fromisoformat(raw), datetime.min.time(), tzinfo=timezone.utc)
        except ValueError:
            from_dt = None
        if from_dt is not None and from_dt > start_dt:
            start_dt = from_dt
    if start_dt >= end_dt:
        return out
    rows = (db.query(AddonUsage.kind, func.coalesce(func.sum(AddonUsage.quantity), 0))
            .filter(AddonUsage.tenant_id == config.tenant_id, AddonUsage.used_at >= start_dt,
                    AddonUsage.used_at < end_dt).group_by(AddonUsage.kind).all())
    got = {k: int(n or 0) for k, n in rows}
    out["exbond_entries"] = got.get(EXBOND, 0)
    out["bond_pages"] = got.get(BOND_PACK, 0)
    return out


def ooc_usage(db: Session, tenant_id: str, period_start: date, *,
              bounds: tuple[datetime, datetime] | None = None) -> tuple[int, float]:
    """(OOC copies sent, their amount) in the month - or the shorter window `bounds` - from OocCharge."""
    from app.models.ooc_copies import OocCharge

    start_dt, end_dt = bounds or _month_bounds(period_start)
    n, amount = (db.query(func.count(OocCharge.id), func.coalesce(func.sum(OocCharge.rate), 0.0))
                 .filter(OocCharge.tenant_id == tenant_id, OocCharge.sent_at >= start_dt,
                         OocCharge.sent_at < end_dt).one())
    return int(n or 0), round(float(amount or 0.0), 2)


def billing_started(config: TenantBillingConfig, period_start: date) -> bool:
    """Billing starts only from the customer's go-live date (billing_start_date, set by Finance
    once the work actually starts). No date yet, or a month before it: nothing is billed and no
    invoice is raised - not even the platform fee (since 1 Dec 2026; before that a customer with
    no date was billed from the month pricing was saved)."""
    raw = getattr(config, "billing_start_date", None)
    if not raw:
        return False
    try:
        start = date.fromisoformat(raw)
    except ValueError:
        return False
    return (period_start.year, period_start.month) >= (start.year, start.month)


def _platform_fee_proration(config: TenantBillingConfig, period_start: date) -> tuple[int, int]:
    """(billed_days, month_days) for period_start's calendar month. Without a
    billing_start_date set, every month bills in full (billed_days == month_days) - the
    original, pre-proration behavior, unchanged for every tenant that never sets one. With one
    set: the calendar month it falls in bills only for the days from that date onward (go-live
    on the 15th of a 31-day month bills 17 of 31 days); every month strictly before it bills
    nothing (not yet live); every month after it bills in full."""
    month_days = calendar.monthrange(period_start.year, period_start.month)[1]
    if not config.billing_start_date:
        return month_days, month_days
    try:
        start_date = date.fromisoformat(config.billing_start_date)
    except ValueError:
        return month_days, month_days
    period_month = (period_start.year, period_start.month)
    start_month = (start_date.year, start_date.month)
    if period_month < start_month:
        return 0, month_days
    if period_month == start_month:
        return max(month_days - start_date.day + 1, 0), month_days
    return month_days, month_days


def _add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, 1)


def price_for_month(config: TenantBillingConfig, plan: str, period: date) -> float:
    """The price per month billed for `period`: the customer's own price, unless a special price
    has ended (special_price_until's month is before `period`) - then the plan's standard price."""
    until = getattr(config, "special_price_until", None)
    if until:
        try:
            end = date.fromisoformat(until).replace(day=1)
        except ValueError:
            end = None
        if end is not None and period > end:
            return PLATFORM_PLANS[plan]["monthly_price"]
    return config.cargora_monthly_fee


def _platform_fee(config: TenantBillingConfig, period_start: date) -> tuple[float, int, int, str, date, date]:
    """(fee, billed_days, month_days, plan, cycle_start, cycle_end) for one calendar month.

    Monthly plan: the fee every month, pro-rated in the go-live month (_platform_fee_proration).
    Longer plans: cycles of `months` months counted from the later of the go-live month
    (billing_start_date) and the plan's start (plan_start_date), else from the month pricing
    was first saved; the whole fee x months is on the cycle's first
    month, the other months of the cycle carry 0. No proration - the cycle starts in the
    go-live month. Before go-live: nothing."""
    plan = config.platform_plan or "monthly"
    if plan not in PLATFORM_PLANS:
        plan = "monthly"
    months = plan_months(plan)
    month_days = calendar.monthrange(period_start.year, period_start.month)[1]
    period = period_start.replace(day=1)
    price = price_for_month(config, plan, period)
    if months == 1:
        billed_days, month_days = _platform_fee_proration(config, period_start)
        fee = round(price * billed_days / month_days, 2)
        end = period.replace(day=month_days)
        return fee, billed_days, month_days, plan, period, end
    starts = []
    for raw in (config.billing_start_date, getattr(config, "plan_start_date", None)):
        try:
            starts.append(date.fromisoformat(raw).replace(day=1)) if raw else None
        except ValueError:
            pass
    if starts:
        anchor = max(starts)
    else:
        anchor = config.created_at.date().replace(day=1) if getattr(config, "created_at", None) else period
    if period < anchor:
        return 0.0, 0, month_days, plan, period, period.replace(day=month_days)
    offset = (period.year - anchor.year) * 12 + period.month - anchor.month
    start = _add_months(anchor, offset - offset % months)
    last = _add_months(start, months - 1)
    end = last.replace(day=calendar.monthrange(last.year, last.month)[1])
    fee = round(price * months, 2) if offset % months == 0 else 0.0
    return fee, month_days, month_days, plan, start, end


def default_billing_config(tenant_id: str) -> TenantBillingConfig:
    """A transient (never added to the session) config carrying the standard published rates,
    for a tenant with no TenantBillingConfig row saved yet. Assigned explicitly rather than
    relying on the model's own `default=` kwargs, which only apply at actual INSERT/flush
    time - a plain unflushed instance would otherwise read back None on every column and
    blow up calculate_bill's arithmetic. Keep in sync with TenantBillingConfig's own defaults."""
    config = TenantBillingConfig(tenant_id=tenant_id)
    config.platform_plan = "monthly"
    config.cargora_monthly_fee = PLATFORM_PLANS["monthly"]["monthly_price"]
    config.cargora_tier1_rate_per_page = 2.50
    config.cargora_tier1_page_limit = 25000
    config.cargora_tier2_rate_per_page = 2.00
    config.not_required_page_rate = 1.00
    config.ooc_copy_rate = 1.00
    config.addon_billing = "off"
    config.addon_start_date = None
    config.exbond_entry_rate = 10.0
    config.bond_page_rate = 2.5
    config.gst_percent = 18.0
    config.billing_start_date = None
    return config


def calculate_bill(
    config: TenantBillingConfig, total_pages: int, period_start: date, not_required_pages: int = 0,
    ooc_copies: int = 0, ooc_amount: float = 0.0, addons: dict[str, int] | None = None,
) -> BillBreakdown:
    """total_pages is EVERY billed page - Not Required pages are NOT carved out, they count
    toward tier1_pages exactly like any other page. The ₹/page flat-rate
    Not Required billing tried earlier (2026-11-09) was reverted by the user the same day:
    those pages must be billed like any other page, not at a separate rate. The
    not_required_pages param and BillBreakdown's not_required_* fields are kept only so the
    already-migrated columns/schema stay populated (always 0), not because they affect billing."""
    platform_fee, billed_days, month_days, plan, cycle_start, cycle_end = _platform_fee(config, period_start)
    started = billing_started(config, period_start)
    if not started:
        platform_fee, billed_days, total_pages = 0.0, 0, 0
        ooc_copies, ooc_amount = 0, 0.0
        addons = None
    ooc_amount = round(float(ooc_amount or 0.0), 2)
    addons = addons or {}
    exbond_entries, bond_pages = int(addons.get("exbond_entries") or 0), int(addons.get("bond_pages") or 0)
    exbond_rate = float(getattr(config, "exbond_entry_rate", None) or 0.0) if exbond_entries else 0.0
    bond_page_rate = float(getattr(config, "bond_page_rate", None) or 0.0) if bond_pages else 0.0
    exbond_amount = round(exbond_entries * exbond_rate, 2)
    bond_amount = round(bond_pages * bond_page_rate, 2)
    not_required_pages = 0
    # One rate for every page, however many (Senthil, 1 Jan 2027): the customer's own
    # cargora_tier1_rate_per_page. The limit and the lower rate above it are no longer used; the
    # tier 2 columns stay for invoices of before (no customer ever went over the limit).
    tier1_pages, tier2_pages = total_pages, 0
    tier1_amount = round(tier1_pages * config.cargora_tier1_rate_per_page, 2)
    tier2_amount = round(tier2_pages * config.cargora_tier2_rate_per_page, 2)
    not_required_amount = 0.0
    usage_charges = round(tier1_amount + tier2_amount + ooc_amount + exbond_amount + bond_amount, 2)
    subtotal = round(platform_fee + usage_charges, 2)
    gst_amount = round(subtotal * config.gst_percent / 100, 2)
    total_amount = round(subtotal + gst_amount, 2)
    return BillBreakdown(
        platform_fee=platform_fee, platform_fee_billed_days=billed_days, platform_fee_month_days=month_days,
        platform_plan=plan, platform_cycle_start=cycle_start.isoformat(), platform_cycle_end=cycle_end.isoformat(),
        tier1_rate=config.cargora_tier1_rate_per_page, tier1_pages=tier1_pages, tier1_amount=tier1_amount,
        tier2_rate=config.cargora_tier2_rate_per_page, tier2_pages=tier2_pages, tier2_amount=tier2_amount,
        not_required_rate=config.not_required_page_rate, not_required_pages=not_required_pages,
        not_required_amount=not_required_amount,
        usage_charges=usage_charges, subtotal=subtotal,
        gst_percent=config.gst_percent, gst_amount=gst_amount, total_amount=total_amount,
        billing_started=started,
        ooc_copies=int(ooc_copies or 0), ooc_amount=ooc_amount,
        ooc_rate=round(ooc_amount / ooc_copies, 2) if ooc_copies else 0.0,
        exbond_entries=exbond_entries, exbond_rate=exbond_rate, exbond_amount=exbond_amount,
        bond_pages=bond_pages, bond_page_rate=bond_page_rate, bond_amount=bond_amount,
    )


def _invoice_number(tenant_id: str, period_start: date) -> str:
    return f"INV-{period_start:%Y%m}-{tenant_id[:8].upper()}"


def ensure_invoices_finalized(db: Session, tenant_id: str) -> None:
    """Raises an invoice for every calendar month that has fully ended since this tenant's
    billing was first configured, if one doesn't already exist for it. Called on every access
    to this tenant's billing data (list_invoices, get_billing_usage) - cheap once caught up,
    since it's a no-op the moment every past month already has its row. The current,
    still-running month is never finalized here - callers always compute that one live.

    Starts counting from billing_start_date's month (the go-live date), or from
    TenantBillingConfig.created_at's month when that is later. A tenant with no billing config,
    or no go-live date yet (work not started), has nothing to raise - see billing_started."""
    config = db.get(TenantBillingConfig, tenant_id)
    if config is None or not config.billing_start_date:
        return

    today = billing_today()
    current_month_start = today.replace(day=1)
    start_basis = config.created_at.date()
    if config.billing_start_date:
        try:
            parsed = date.fromisoformat(config.billing_start_date)
            start_basis = max(start_basis, parsed)
        except ValueError:
            pass
    month = start_basis.replace(day=1)

    # Proper tax invoice (app/core/tax_invoice.py): numbered in the financial year it is raised
    # in (INV/2026-27/0001), with Axiora's and the customer's details frozen on it.
    from sqlalchemy import func as _func

    from app.core.invoice_email import due_date_for
    from app.core.tax_invoice import buyer_snapshot, financial_year, seller_snapshot, split_tax
    from app.models.invoice_settings import SINGLETON_ID, InvoiceSettings
    from app.models.tenant import Tenant

    inv_settings = db.get(InvoiceSettings, SINGLETON_ID) or InvoiceSettings()
    tenant_row = db.get(Tenant, tenant_id)
    raised = today
    fy = financial_year(raised)
    prefix = (inv_settings.number_prefix or "INV").strip() or "INV"
    # One number series for usage AND manual invoices (app/core/manual_invoices.py).
    from app.models.manual_invoice import ManualInvoice as _MI

    next_seq = max(
        db.query(_func.max(Invoice.fy_sequence)).filter(Invoice.financial_year == fy).scalar() or 0,
        db.query(_func.max(_MI.fy_sequence)).filter(_MI.financial_year == fy).scalar() or 0,
    ) + 1

    while month < current_month_start:
        exists = (
            db.query(Invoice.id)
            .filter(Invoice.tenant_id == tenant_id, Invoice.period_start == month.isoformat())
            .first()
        )
        if exists is None:
            usage = compute_usage(db, tenant_id, month)
            bill = calculate_bill(config, usage.total_pages, month, usage.final_unclassified_pages,
                                  *ooc_usage(db, tenant_id, month), addons=addon_usage(db, config, month))
            last_day = calendar.monthrange(month.year, month.month)[1]
            seller = seller_snapshot(inv_settings)
            buyer = buyer_snapshot(tenant_row) if tenant_row is not None else {}
            tax_mode, cgst, sgst, igst = split_tax(bill.gst_amount, seller.get("state_code"), buyer.get("state_code"))
            due = due_date_for(inv_settings, raised)   # 1st of next month by default
            db.add(Invoice(
                tenant_id=tenant_id,
                invoice_number=f"{prefix}/{fy}/{next_seq:04d}",
                invoice_date=raised.isoformat(), due_date=due.isoformat(),
                financial_year=fy, fy_sequence=next_seq,
                seller=seller, buyer=buyer, tax_mode=tax_mode,
                cgst_amount=cgst, sgst_amount=sgst, igst_amount=igst,
                period_start=month.isoformat(),
                period_end=month.replace(day=last_day).isoformat(),
                platform_fee=bill.platform_fee,
                platform_fee_billed_days=bill.platform_fee_billed_days,
                platform_fee_month_days=bill.platform_fee_month_days,
                platform_plan=bill.platform_plan, platform_cycle_start=bill.platform_cycle_start,
                platform_cycle_end=bill.platform_cycle_end,
                total_jobs=usage.total_jobs, total_pages=usage.total_pages,
                tier1_rate=bill.tier1_rate, tier1_pages=bill.tier1_pages, tier1_amount=bill.tier1_amount,
                tier2_rate=bill.tier2_rate, tier2_pages=bill.tier2_pages, tier2_amount=bill.tier2_amount,
                not_required_rate=bill.not_required_rate, not_required_pages=bill.not_required_pages,
                not_required_amount=bill.not_required_amount,
                ooc_copies=bill.ooc_copies, ooc_rate=bill.ooc_rate, ooc_amount=bill.ooc_amount,
                exbond_entries=bill.exbond_entries, exbond_rate=bill.exbond_rate, exbond_amount=bill.exbond_amount,
                bond_pages=bill.bond_pages, bond_page_rate=bill.bond_page_rate, bond_amount=bill.bond_amount,
                usage_charges=bill.usage_charges, subtotal=bill.subtotal,
                gst_percent=bill.gst_percent, gst_amount=bill.gst_amount, total_amount=bill.total_amount,
                by_shipment_type=usage.by_shipment_type,
                status="unpaid",
            ))
            next_seq += 1
        if month.month == 12:
            month = date(month.year + 1, 1, 1)
        else:
            month = date(month.year, month.month + 1, 1)
    db.commit()
