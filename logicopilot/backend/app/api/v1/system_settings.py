import logging
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.currency import CurrencyRateError, fetch_usd_to_inr_rate
from app.core.deps import get_db, require_role
from app.core.openai_admin import (
    OpenAIAdminAPIError,
    fetch_daily_costs,
    fetch_daily_costs_by_project,
    fetch_daily_token_usage,
    fetch_projects,
)
from app.core.openai_pool import (
    add_api_key,
    delete_api_key,
    list_api_keys,
    set_api_key_active,
)
from app.core.ai_practice import allowed as ai_practice_allowed
from app.core.extraction_engines import reads_page_images
from app.core.system_settings import (
    VALID_EXTRACTION_ENGINES,
    auto_erp_script_workers,
    get_erp_script_workers,
    set_erp_script_workers_auto,
    InvalidExtractionEngine,
    InvalidOpenAIAdminKey,
    InvalidOpenAIBalance,
    InvalidOpenAIKey,
    InvalidWorkerCount,
    clear_openai_admin_key,
    get_openai_admin_key,
    get_system_settings,
    has_custom_openai_key,
    has_openai_admin_key,
    max_email_poll_workers,
    max_erp_script_workers,
    set_email_poll_workers,
    set_erp_script_workers,
    set_extraction_engine,
    set_openai_admin_key,
    set_openai_api_key,
    set_openai_balance,
)
from app.models.email_seen import EmailSeen
from app.models.job import Job, JobDocument, JobFieldValue
from app.models.user import SAAS_FINANCE, SUPER_ADMIN, User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/system-settings", tags=["system settings"])


class PauseFlag(BaseModel):
    paused: bool


class OpenAIKeyIn(BaseModel):
    api_key: str


class WorkerCountIn(BaseModel):
    count: int


class AutoIn(BaseModel):
    on: bool


class ExtractionEngineIn(BaseModel):
    engine: str


class OpenAIBalanceIn(BaseModel):
    balance_usd: float | None = None
    expiry_date: date | None = None


class OpenAIPoolKeyIn(BaseModel):
    label: str
    api_key: str


class OpenAIPoolKeyActiveIn(BaseModel):
    is_active: bool


@router.get("")
def read_system_settings(
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    row = get_system_settings(db)
    settings = get_settings()
    reads_images = reads_page_images(row.extraction_engine)
    return {
        # Which AI model every template's documents are read with right now - per server, from
        # .env (OPENAI_MODEL / VISION_ENGINE_MODEL), the same on app / ai / erp. Shown on
        # Template List so nobody has to open a server to know.
        "ai_models": {
            "document_model": settings.vision_engine_model if reads_images else settings.openai_model,
            "reads_page_images": reads_images,
            "text_model": settings.openai_model,
            "vision_model": settings.vision_engine_model,
        },
        "email_pull_paused": row.email_pull_paused,
        # Whether the automatic scheduler can even start on THIS server at all - a separate
        # question from email_pull_paused above. EMAIL_POLL_MINUTES<=0 (an env var, set once
        # at deploy time, not from this screen) means the background loop never starts in the
        # first place, no matter what email_pull_paused says - "not paused" used to read as
        # "running" even on a server where the clock was never turned on to begin with.
        "email_poll_minutes": get_settings().email_poll_minutes,
        "extraction_paused": row.extraction_paused,
        # Never the real key, not even masked - a yes/no only. Changing it is write-only,
        # same rule as an operator's own mailbox app password.
        "openai_api_key_set": has_custom_openai_key(db),
        # A SEPARATE key from the one above (see app/core/openai_admin.py) - only ever used
        # to read real spend for Spend Analytics, never to make calls.
        "openai_admin_key_set": has_openai_admin_key(db),
        # The test server's own OpenAI account, read for Finance > Expenses only.
        "openai_sit_admin_key_set": bool(row.openai_sit_admin_key_encrypted),
        "email_poll_workers": row.email_poll_workers,
        # What THIS server can actually sustain - one thread per CPU core - so the UI can
        # show it as a hard ceiling rather than the admin guessing a safe number.
        "max_email_poll_workers": max_email_poll_workers(),
        # How many real ERP submissions (browser automation) run at once - see
        # app/core/erp_queue.py. Defaults to 1.
        "erp_script_workers": row.erp_script_workers,
        # Auto: the server sizes the pool itself (free memory, CPU cores, load) on every
        # queued run - see system_settings.auto_erp_script_workers. The value is what Auto
        # would pick right now.
        "erp_script_workers_auto": bool(row.erp_script_workers_auto),
        "erp_script_workers_auto_value": auto_erp_script_workers(),
        # The large-job lane (app/core/large_job_lane.py) and practice AI (app/core/ai_practice.py).
        "large_job_parallel_calls": row.large_job_parallel_calls,
        "practice_ai_mode": row.practice_ai_mode if ai_practice_allowed() else "off",
        "practice_ai_allowed": ai_practice_allowed(),
        "max_erp_script_workers": max_erp_script_workers(),
        # Manually entered - see app/core/system_settings.set_openai_balance's docstring for
        # why this can never come from OpenAI's own API, not even the Admin key.
        "openai_balance_usd": row.openai_balance_usd,
        "openai_balance_expiry": row.openai_balance_expiry.isoformat() if row.openai_balance_expiry else None,
        # Which engine production document classification/extraction use - see
        # app/models/system_setting.py's extraction_engine column docstring. Never affects
        # the Template Wizard's own training flow, which always stays on OCR + gpt-4o-mini.
        "extraction_engine": row.extraction_engine,
        # How many of the pooled keys below are actually in rotation right now - see
        # app/core/openai_pool.py. 0 means every OpenAI call still uses the single key above.
        "openai_key_pool_active_count": sum(1 for k in list_api_keys(db) if k.is_active),
    }


@router.post("/email-pull")
def set_email_pull_paused(
    payload: PauseFlag,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    """Stop the email poller - scheduled AND manual "Check mail" - before it ever connects
    to a mailbox. Turning it ON also clears any message currently mid-read (verdict
    "working"): that message was opened but nothing was completed for it, so it is left
    exactly as available as it was before this poll ever touched it, and logged as such
    rather than silently blocked from ever being tried again. Turning it back off needs
    nothing further - the very next pull just runs.
    """
    row = get_system_settings(db)
    row.email_pull_paused = payload.paused
    cleared = 0
    if payload.paused:
        stuck = db.query(EmailSeen).filter(EmailSeen.verdict == "working").all()
        for r in stuck:
            logger.warning(
                "email pull paused: message %s (subject: %r) was opened but nothing was "
                "completed for it - clearing the claim so it is retried once resumed",
                r.message_id[:80], r.subject)
            db.delete(r)
            cleared += 1
    db.commit()
    return {"email_pull_paused": row.email_pull_paused, "cleared_in_progress": cleared}


@router.post("/extraction")
def set_extraction_paused(
    payload: PauseFlag,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    """Stop document field extraction - the Extract button, auto-extract after upload, and
    the email puller's own post-classification extraction step - before any OCR/AI call.
    A job already mid-extraction when this is turned on is left to the existing safety net
    (see run_extraction/_start_extraction_background): it reverts to "draft" rather than
    sitting on "AI Processing" forever, and pressing Extract again once resumed is all that
    is needed - nothing to clear here the way email pull's stuck claims need clearing.
    """
    row = get_system_settings(db)
    row.extraction_paused = payload.paused
    db.commit()
    return {"extraction_paused": row.extraction_paused}


@router.get("/mailboxes")
def list_mailboxes(
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> list[dict]:
    """Every operator mailbox connected anywhere in the system - Gmail, Zoho, whichever
    provider - across EVERY tenant, since this screen is system-wide (Super Admin only), not
    scoped to one tenant the way the rest of the admin UI is. Each row is exactly what
    _operator_mailboxes (app/core/email_puller.py) would poll if not individually paused -
    same filters (active, has mail credentials), same mail_paused switch shown here for
    toggling. The tenant's own shared inbox (configured in .env, not a User row) has no
    per-row identity to list or pause here.
    """
    from app.models.tenant import Tenant
    from app.models.user import OPERATOR, User

    rows = (
        db.query(User, Tenant.name)
        .outerjoin(Tenant, Tenant.id == User.tenant_id)
        .filter(User.role == OPERATOR, User.mail_email.isnot(None))
        .order_by(Tenant.name, User.full_name)
        .all()
    )
    return [
        {
            "user_id": u.id,
            "full_name": u.full_name,
            "tenant_id": u.tenant_id,
            "tenant_name": tenant_name,
            "mail_provider": u.mail_provider,
            "mail_email": u.mail_email,
            "is_active": u.is_active,
            "mail_paused": u.mail_paused,
        }
        for u, tenant_name in rows
    ]


@router.post("/mailboxes/{user_id}/pause")
def set_mailbox_paused(
    user_id: str,
    payload: PauseFlag,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    """Stop (or resume) polling ONE operator's mailbox, independent of every other mailbox
    and of the system-wide email_pull_paused switch above. Applies on the very next poll
    cycle - nothing further to clear, the same as extraction's own pause."""
    from app.models.user import User

    user = db.get(User, user_id)
    if user is None or not user.mail_email:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such connected mailbox.")
    user.mail_paused = payload.paused
    db.commit()
    return {"user_id": user.id, "mail_paused": user.mail_paused}


@router.post("/openai-admin-key")
def set_openai_admin_key_endpoint(
    payload: OpenAIKeyIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    """A SEPARATE key from /openai-key above: OpenAI's own "Admin API key" (Organization >
    Admin keys on platform.openai.com), the only key type OpenAI permits to read
    organization-level cost/usage data. Verified live (a real, free call to the costs
    endpoint) before saving, same principle as the regular key. Never applied as the calling
    key - this one is for reading spend only.
    """
    try:
        set_openai_admin_key(db, payload.api_key)
    except InvalidOpenAIAdminKey as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"OpenAI rejected this Admin key: {exc}")
    return {"openai_admin_key_set": has_openai_admin_key(db)}


@router.delete("/openai-admin-key")
def delete_openai_admin_key_endpoint(
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    clear_openai_admin_key(db)
    return {"openai_admin_key_set": False}


@router.post("/openai-sit-admin-key")
def set_openai_sit_admin_key_endpoint(
    payload: OpenAIKeyIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    """The Admin key of the TEST server's own OpenAI account. Only reads what it spent, which becomes the expense
    "R&D AI Cost"; the last months are read at once."""
    from app.core import sit_ai_cost
    from app.core.system_settings import set_openai_sit_admin_key

    try:
        set_openai_sit_admin_key(db, payload.api_key)
    except InvalidOpenAIAdminKey as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Not saved: {exc}")
    try:
        sit_ai_cost.refresh(db)
    except Exception:  # noqa: BLE001 - the key is saved; the next API cost run reads it again
        logging.getLogger(__name__).exception("SIT AI cost could not be read right after its key was saved")
        db.rollback()
    return {"openai_sit_admin_key_set": True}


@router.delete("/openai-sit-admin-key")
def delete_openai_sit_admin_key_endpoint(
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    from app.core.system_settings import clear_openai_sit_admin_key

    clear_openai_sit_admin_key(db)
    return {"openai_sit_admin_key_set": False}


class OpenAICostDay(BaseModel):
    date: str
    usd: float
    input_tokens: int
    output_tokens: int


class OpenAICostsOut(BaseModel):
    connected: bool
    start: str
    end: str
    total_usd: float
    total_input_tokens: int
    total_output_tokens: int
    days: list[OpenAICostDay]


@router.get("/openai-costs", response_model=OpenAICostsOut)
def openai_costs(
    start: str | None = None,
    end: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN, SAAS_FINANCE)),
) -> OpenAICostsOut:
    """The REAL dollar figure and real token counts, straight from OpenAI's own organization
    Admin API - not the estimate spend-analytics below computes from this app's own data.
    connected=False (never an error) when no Admin key has been saved yet - the Spend
    Analytics page falls back to showing only its own local counts in that case.
    """
    try:
        end_inclusive = date.fromisoformat(end) if end else datetime.now(timezone.utc).date()
        start_date = date.fromisoformat(start) if start else end_inclusive - timedelta(days=29)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="start/end must be YYYY-MM-DD dates")
    if start_date > end_inclusive:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="start must not be after end")

    admin_key = get_openai_admin_key(db)
    if not admin_key:
        return OpenAICostsOut(
            connected=False, start=start_date.isoformat(), end=end_inclusive.isoformat(),
            total_usd=0.0, total_input_tokens=0, total_output_tokens=0, days=[],
        )

    try:
        costs = fetch_daily_costs(admin_key, start_date, end_inclusive)
        tokens = fetch_daily_token_usage(admin_key, start_date, end_inclusive)
    except OpenAIAdminAPIError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY,
                            detail=f"Could not reach OpenAI: {exc}")

    all_days = sorted(set(costs) | set(tokens))
    days = [
        OpenAICostDay(
            date=d, usd=round(costs.get(d, 0.0), 4),
            input_tokens=tokens.get(d, {}).get("input_tokens", 0),
            output_tokens=tokens.get(d, {}).get("output_tokens", 0),
        )
        for d in all_days
    ]
    return OpenAICostsOut(
        connected=True, start=start_date.isoformat(), end=end_inclusive.isoformat(),
        total_usd=round(sum(d.usd for d in days), 4),
        total_input_tokens=sum(d.input_tokens for d in days),
        total_output_tokens=sum(d.output_tokens for d in days),
        days=days,
    )


class OpenAICostByProject(BaseModel):
    project_id: str
    project_name: str
    usd: float


class OpenAICostsByProjectOut(BaseModel):
    connected: bool
    start: str
    end: str
    total_usd: float
    projects: list[OpenAICostByProject]


@router.get("/openai-costs-by-project", response_model=OpenAICostsByProjectOut)
def openai_costs_by_project(
    start: str | None = None,
    end: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN, SAAS_FINANCE)),
) -> OpenAICostsByProjectOut:
    """The same real org-wide spend /openai-costs reports, broken out per OpenAI project -
    this server runs several apps under what may be one shared OpenAI organization, so the
    combined total above can silently include spend that has nothing to do with this app.
    This tells the pieces apart by the project each API key actually belongs to."""
    try:
        end_inclusive = date.fromisoformat(end) if end else datetime.now(timezone.utc).date()
        start_date = date.fromisoformat(start) if start else end_inclusive - timedelta(days=29)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="start/end must be YYYY-MM-DD dates")
    if start_date > end_inclusive:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="start must not be after end")

    admin_key = get_openai_admin_key(db)
    if not admin_key:
        return OpenAICostsByProjectOut(
            connected=False, start=start_date.isoformat(), end=end_inclusive.isoformat(),
            total_usd=0.0, projects=[],
        )

    try:
        by_project = fetch_daily_costs_by_project(admin_key, start_date, end_inclusive)
        names = fetch_projects(admin_key)
    except OpenAIAdminAPIError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY,
                            detail=f"Could not reach OpenAI: {exc}")

    projects = [
        OpenAICostByProject(
            project_id=pid, project_name=names.get(pid, pid),
            usd=round(sum(day_totals.values()), 4),
        )
        for pid, day_totals in by_project.items()
    ]
    projects.sort(key=lambda p: p.usd, reverse=True)
    return OpenAICostsByProjectOut(
        connected=True, start=start_date.isoformat(), end=end_inclusive.isoformat(),
        total_usd=round(sum(p.usd for p in projects), 4),
        projects=projects,
    )


@router.post("/openai-key")
def set_openai_key(
    payload: OpenAIKeyIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    """Verified live against OpenAI itself (listing models costs nothing and needs no
    credits) before it is saved - a typo must never silently replace a working key with a
    dead one. Applied to THIS process immediately on success: the very next AI call
    anywhere in the app - email classification, extraction, everything - uses the new key,
    no restart. Encrypted at rest; the plaintext is never returned by this or any other
    endpoint again, same rule as an operator's own mailbox app password.
    """
    try:
        set_openai_api_key(db, payload.api_key)
    except InvalidOpenAIKey as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"OpenAI rejected this key: {exc}")
    return {"openai_api_key_set": has_custom_openai_key(db)}


def _pool_key_out(k) -> dict:
    return {"id": k.id, "label": k.label, "is_active": k.is_active, "sort_order": k.sort_order}


@router.get("/openai-key-pool")
def list_openai_key_pool(
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> list[dict]:
    """Every pooled key, by label only - never the key itself, same write-only rule as the
    single key above. See app/core/openai_pool.py for how these are actually used (round-
    robinned, each ideally from a SEPARATE OpenAI Project so the ceiling one project's rate
    limit hits is not the whole app's own ceiling)."""
    return [_pool_key_out(k) for k in list_api_keys(db)]


@router.post("/openai-key-pool", status_code=status.HTTP_201_CREATED)
def add_openai_key_pool_key(
    payload: OpenAIPoolKeyIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    """Verified live against OpenAI itself before saving, same as the single key. Takes
    effect immediately - the very next call anywhere in the app may land on this key."""
    try:
        row = add_api_key(db, payload.label, payload.api_key)
    except InvalidOpenAIKey as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"OpenAI rejected this key: {exc}")
    return _pool_key_out(row)


@router.patch("/openai-key-pool/{key_id}")
def set_openai_key_pool_key_active(
    key_id: str,
    payload: OpenAIPoolKeyActiveIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    """Takes a key out of rotation (hit its billing limit, being retired) without losing its
    label the way deleting it would - flip is_active back on to bring it back."""
    row = set_api_key_active(db, key_id, payload.is_active)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such key")
    return _pool_key_out(row)


@router.delete("/openai-key-pool/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_openai_key_pool_key(
    key_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> None:
    if not delete_api_key(db, key_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such key")


class SpendAnalyticsDay(BaseModel):
    date: str
    jobs: int
    documents: int
    pages: int
    characters: int
    estimated_tokens: int
    # Jobs that reached "extracted" but every field came back empty — an OpenAI/OCR call was
    # made and paid for, with nothing usable to show for it.
    zero_result_jobs: int


class SpendAnalyticsTotals(BaseModel):
    jobs: int
    documents: int
    pages: int
    characters: int
    estimated_tokens: int
    zero_result_jobs: int
    # From the billing ledger (billable_page_events) - every page the AI read in the range,
    # the same count the invoice bills: pages later left unattached / removed, pages of jobs
    # deleted since, and re-runs included. `pages` above only counts pages still attached to
    # a surviving job's documents, so it is lower (24 Nov 2026 on production: 120 vs 168).
    billed_pages: int = 0
    billed_rerun_pages: int = 0


class SpendAnalyticsOut(BaseModel):
    start: str
    end: str
    totals: SpendAnalyticsTotals
    days: list[SpendAnalyticsDay]


@router.get("/spend-analytics", response_model=SpendAnalyticsOut)
def spend_analytics(
    start: str | None = None,
    end: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN, SAAS_FINANCE)),
) -> SpendAnalyticsOut:
    """How many jobs, documents, and pages this platform processed, and roughly how many
    OpenAI tokens that cost — platform-wide across every tenant, since this is one shared
    OpenAI account's spend, not a per-tenant figure.

    No endpoint or column anywhere in this system records the actual token count OpenAI
    billed for a call, so "estimated_tokens" is exactly that: the real OCR text this system
    read for each document (job_documents.extracted_json, the same text a run actually sends
    into every AI call) divided by 4, OpenAI's own published rule of thumb for English text.
    It is the closest defensible estimate this database can produce, not the real bill —
    that lives only on platform.openai.com/usage, under whichever account holds the
    configured key.

    `start`/`end` are inclusive calendar dates (YYYY-MM-DD); both default to a 30-day window
    ending today (server UTC).
    """
    try:
        end_inclusive = date.fromisoformat(end) if end else datetime.now(timezone.utc).date()
        start_date = date.fromisoformat(start) if start else end_inclusive - timedelta(days=29)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="start/end must be YYYY-MM-DD dates")
    if start_date > end_inclusive:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="start must not be after end")

    start_dt = datetime.combine(start_date, datetime.min.time())
    end_dt = datetime.combine(end_inclusive + timedelta(days=1), datetime.min.time())

    jobs = (
        db.query(Job.id, Job.created_at)
        .filter(Job.created_at >= start_dt, Job.created_at < end_dt)
        .all()
    )
    job_day = {j.id: j.created_at.date() for j in jobs}

    def _new_bucket() -> dict[str, int]:
        return {"jobs": 0, "documents": 0, "pages": 0, "characters": 0, "zero_result_jobs": 0}

    buckets: dict[date, dict[str, int]] = {}
    for day in job_day.values():
        buckets.setdefault(day, _new_bucket())["jobs"] += 1

    if job_day:
        docs = (
            db.query(JobDocument)
            .filter(JobDocument.job_id.in_(list(job_day.keys())), JobDocument.file_path.isnot(None))
            .all()
        )
        for d in docs:
            day = job_day.get(d.job_id)
            if day is None:
                continue
            b = buckets.setdefault(day, _new_bucket())
            b["documents"] += 1
            b["pages"] += d.page_count or 0
            text_val = d.extracted_json.get("text") if isinstance(d.extracted_json, dict) else None
            b["characters"] += len(text_val) if text_val else 0

        # A job "has data" if ANY field value came back non-empty; everything else in the
        # window paid for an extraction and got nothing usable — the number a manager
        # conversation about wasted spend actually needs.
        jobs_with_data = {
            row[0] for row in db.query(JobFieldValue.job_id)
            .filter(JobFieldValue.job_id.in_(list(job_day.keys())),
                    JobFieldValue.extracted_value.isnot(None), JobFieldValue.extracted_value != "")
            .distinct().all()
        }
        for job_id, day in job_day.items():
            if job_id not in jobs_with_data:
                buckets.setdefault(day, _new_bucket())["zero_result_jobs"] += 1

    days = [
        SpendAnalyticsDay(
            date=day.isoformat(), jobs=v["jobs"], documents=v["documents"], pages=v["pages"],
            characters=v["characters"], estimated_tokens=round(v["characters"] / 4),
            zero_result_jobs=v["zero_result_jobs"],
        )
        for day, v in sorted(buckets.items())
    ]
    totals = SpendAnalyticsTotals(
        jobs=sum(d.jobs for d in days),
        documents=sum(d.documents for d in days),
        pages=sum(d.pages for d in days),
        characters=sum(d.characters for d in days),
        estimated_tokens=sum(d.estimated_tokens for d in days),
        zero_result_jobs=sum(d.zero_result_jobs for d in days),
    )
    # Billed pages: the billing ledger itself, by when each page was read - the same window and
    # the same source the invoice uses, so Cost per page is OpenAI's spend over what was billed.
    from sqlalchemy import func

    from app.models.billable_page_event import BillablePageEvent

    billed, billed_rerun = db.query(
        func.coalesce(func.sum(BillablePageEvent.page_count), 0),
        func.coalesce(func.sum(BillablePageEvent.page_count)
                      .filter(BillablePageEvent.is_rerun.is_(True)), 0),
    ).filter(BillablePageEvent.created_at >= start_dt, BillablePageEvent.created_at < end_dt).one()
    totals.billed_pages = int(billed or 0)
    totals.billed_rerun_pages = int(billed_rerun or 0)
    return SpendAnalyticsOut(
        start=start_date.isoformat(), end=end_inclusive.isoformat(), totals=totals, days=days,
    )


class LargeJobSettingsIn(BaseModel):
    parallel_calls: int | None = None
    practice_ai_mode: str | None = None          # off | record | replay


@router.post("/large-job")
def set_large_job_settings(
    payload: LargeJobSettingsIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    """Parallel calls per large job, and practice AI (off / record / replay). Practice AI can
    only be switched on where the server's .env allows it (SIT) - never in production."""
    from app.core import ai_practice

    row = get_system_settings(db)
    if payload.parallel_calls is not None:
        if not 1 <= payload.parallel_calls <= 12:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail="Parallel calls must be between 1 and 12.")
        row.large_job_parallel_calls = payload.parallel_calls
    if payload.practice_ai_mode is not None:
        if payload.practice_ai_mode not in ai_practice.MODES:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail="Practice AI must be off, record or replay.")
        if payload.practice_ai_mode != "off" and not ai_practice.allowed():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail="Practice AI is not available on this server.")
        row.practice_ai_mode = payload.practice_ai_mode
    db.commit()
    ai_practice.forget_cached_mode()
    return {"large_job_parallel_calls": row.large_job_parallel_calls,
            "practice_ai_mode": row.practice_ai_mode if ai_practice.allowed() else "off"}


@router.get("/large-job-lane")
def large_job_lane_status(_: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """What the large-job lane is doing now and what waits - readable from any worker process."""
    from app.core.large_job_lane import read_status

    return read_status()


class PipelinePingIn(BaseModel):
    count: int = 5
    sleep: float = 0.0
    fail: bool = False


@router.get("/pipeline")
def pipeline_status(_: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """Phase 2 pipeline: on/off, Redis, every stage's waiting / running / dead counts."""
    from app.pipeline import runner

    return runner.status()


@router.post("/pipeline/ping")
def pipeline_ping(payload: PipelinePingIn, _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """Queue a batch of do-nothing "ping" items - proves on SIT that items flow, survive a
    restart and are counted, before any real work is routed to the pipeline."""
    from app.pipeline import runner

    if not runner.enabled():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="The pipeline is off here (PIPELINE_V2) or Redis is not reachable.")
    count = max(1, min(int(payload.count), 500))
    batch = runner.send_pings(count, sleep=max(0.0, min(payload.sleep, 30.0)), fail=payload.fail)
    return {"batch": batch, "count": count}


@router.get("/pipeline/ping/{batch}")
def pipeline_ping_progress(batch: str, _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    from app.pipeline import queues

    return queues.progress(batch)


@router.post("/workers")
def set_workers(
    payload: WorkerCountIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    """How many mailboxes the email poller reads at once. Capped at this server's own CPU
    count (see max_email_poll_workers) - a number this machine cannot sustain is refused,
    never silently clamped, so the admin knows exactly what limit they hit."""
    try:
        set_email_poll_workers(db, payload.count)
    except InvalidWorkerCount as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return {"email_poll_workers": get_system_settings(db).email_poll_workers}


@router.post("/erp-workers")
def set_erp_workers(
    payload: WorkerCountIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    """How many real ERP submissions (browser automation) run at once across the whole app -
    see app/core/erp_queue.py. Capped at this server's own CPU count (see
    max_erp_script_workers) - a number this machine cannot sustain is refused, never silently
    clamped. Takes effect on the very next submission, no restart needed - the shared pool
    resizes itself in place."""
    try:
        set_erp_script_workers(db, payload.count)
    except InvalidWorkerCount as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return {"erp_script_workers": get_system_settings(db).erp_script_workers}


@router.post("/erp-workers/auto")
def set_erp_workers_auto(
    payload: AutoIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    """Switch Auto on or off. On: every queued ERP run sizes the pool from this server's free
    memory, CPU cores and load (never above one per core). Off: the saved number again."""
    set_erp_script_workers_auto(db, payload.on)
    return {"erp_script_workers_auto": payload.on, "erp_script_workers": get_erp_script_workers(db)}


@router.get("/erp-queue")
def get_erp_queue_status(
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    """What the ERP submission queue is doing right now.

    `backend` says which one is actually in use: "redis" once REDIS_URL points at a reachable
    server, "memory" otherwise - and "memory" is not a fault, it is the original behaviour,
    just without a backlog that survives a restart. `waiting`/`running` are null there,
    because an in-process pool has no way to report them.
    """
    from app.core.erp_redis_queue import queue_depth

    depth = queue_depth()
    depth["workers"] = get_erp_script_workers(db)
    depth["max_workers"] = max_erp_script_workers()
    return depth


@router.get("/queues")
def get_queues_status(_: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    """Every queue (mail, large mail, extraction, ERP): waiting, running, how long the oldest
    item has waited - and which servers are working them (their heartbeats). Read-only.
    See app/core/queue_status.py."""
    from app.core.queue_status import snapshot

    return snapshot()


@router.post("/extraction-engine")
def set_extraction_engine_endpoint(
    payload: ExtractionEngineIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    """Which engine production document classification and field extraction use -
    "document_text" (the document's own text) or "page_images" (the page
    image, read directly by gpt-5-mini). Takes effect on the very next job, no restart.
    Never affects the Template Wizard's own training flow, which always stays on OCR text +
    gpt-4o-mini - see app/models/system_setting.py's extraction_engine column docstring.
    An unrecognized value is refused outright, never silently coerced to a known one, so a
    typo cannot leave the system on a setting nobody chose.
    """
    try:
        set_extraction_engine(db, payload.engine)
    except InvalidExtractionEngine as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return {
        "extraction_engine": get_system_settings(db).extraction_engine,
        "valid_extraction_engines": list(VALID_EXTRACTION_ENGINES),
    }


@router.get("/openai-balance")
def get_openai_balance_endpoint(
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN, SAAS_FINANCE)),
) -> dict:
    """The manually entered OpenAI balance alone - for AI Cost > Overview, so the Finance role can see it
    without reading every system setting (22 Dec 2026)."""
    row = get_system_settings(db)
    return {
        "openai_balance_usd": row.openai_balance_usd,
        "openai_balance_expiry": row.openai_balance_expiry.isoformat() if row.openai_balance_expiry else None,
    }


@router.post("/openai-balance")
def set_openai_balance_endpoint(
    payload: OpenAIBalanceIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN, SAAS_FINANCE)),
) -> dict:
    """Manually entered - see app/core/system_settings.set_openai_balance's docstring for why
    this can never be read from OpenAI's own API. Send balance_usd=null to clear it."""
    try:
        set_openai_balance(db, payload.balance_usd, payload.expiry_date)
    except InvalidOpenAIBalance as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    row = get_system_settings(db)
    return {
        "openai_balance_usd": row.openai_balance_usd,
        "openai_balance_expiry": row.openai_balance_expiry.isoformat() if row.openai_balance_expiry else None,
    }


class UsdInrRateOut(BaseModel):
    rate: float
    as_of: str


@router.get("/usd-inr-rate", response_model=UsdInrRateOut)
def read_usd_inr_rate(
    _: User = Depends(require_role(SUPER_ADMIN, SAAS_FINANCE)),
) -> UsdInrRateOut:
    """Live 1 USD -> INR rate (see app/core/currency.py) - used by the frontend to show the
    real OpenAI spend and the manually-entered account balance in INR alongside USD."""
    try:
        rate, as_of = fetch_usd_to_inr_rate()
    except CurrencyRateError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))
    return UsdInrRateOut(rate=rate, as_of=as_of)
