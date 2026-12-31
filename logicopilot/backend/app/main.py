import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

import app.db.base  # noqa: F401  (registers all models with the ORM mapper before first query)
from app.api.v1 import api_router
from app.core.config import get_settings

MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
# Server-to-server webhooks: no cookie, authenticated by their own signature (see the middleware).
SIGNED_WEBHOOK_PATHS = {"/api/v1/payments/razorpay/webhook", "/api/v1/whatsapp/cloud/webhook"}


def _configure_logging(level_name: str) -> None:
    """Give this application's own loggers somewhere to go.

    Nothing configured logging before, so the root logger sat at its default WARNING with no
    handler - which means every logger.info() in the codebase was thrown away. Not a cosmetic
    problem: "which slot did the analyser pick for this attachment", "the email poller created
    N jobs", "attached this file to that control" were all being written and all being
    discarded, so a document that went unrouted left no trace to diagnose it by. uvicorn
    configures its own loggers and leaves the root alone, which is why only warnings ever
    reached pm2.
    """
    level = getattr(logging, (level_name or "INFO").upper(), logging.INFO)
    root = logging.getLogger()
    root.setLevel(level)
    if not any(isinstance(h, logging.StreamHandler) for h in root.handlers):
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S"))
        root.addHandler(handler)
    # These two are chatty enough to bury everything else at INFO, and neither says anything
    # this application needs.
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
    logging.getLogger("multipart").setLevel(logging.WARNING)


def create_app() -> FastAPI:
    settings = get_settings()
    _configure_logging(getattr(settings, "log_level", "INFO"))
    app = FastAPI(title="Cargora API")

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def require_custom_header_on_mutations(request: Request, call_next):
        """Cheap CSRF mitigation alongside SameSite=Lax cookies: a cross-site form POST
        cannot set custom headers, so a same-origin XHR/fetch header is required here."""
        # The one exception: Razorpay's server-to-server webhook cannot send the header. It
        # uses no cookie and is authenticated by its signature instead (app/api/v1/payments.py).
        # Meta's WhatsApp webhook is the same: signed with the app secret (app/api/v1/wa_cloud.py).
        if (request.method in MUTATING_METHODS and "x-requested-with" not in request.headers
                and request.url.path not in SIGNED_WEBHOOK_PATHS):
            return JSONResponse(status_code=403, content={"detail": "Missing required header"})
        return await call_next(request)

    # Rows read from the database per screen, per hour (app/core/db_load.py; deploy/db-load.py).
    from app.core import db_load

    db_load.install(app)

    app.include_router(api_router)
    # Container Tracking: a self-contained module in logicopilot/tracking, mounted through its adapter.
    from app.integrations.tracking_host import mount as _mount_tracking

    _mount_tracking(app)

    @app.on_event("startup")
    async def _raise_request_thread_ceiling() -> None:
        """Every plain `def` endpoint (almost all of them here) runs on a shared pool of
        worker threads AnyIO manages for the whole process, capped at 40 by default. That cap
        is unrelated to the database pool - it is how many requests, of ANY kind, this one
        process can be in the middle of handling at once.

        Found live on 2026-11-03: a handful of slow Smart-Upload/email classifications (see
        extraction_queue.py) was enough, on its own, to fill that default 40-thread ceiling,
        and a plain `GET /jobs/{id}` - doing nothing slow itself - queued behind them for a
        free thread until nginx gave up at 60s. The database was fine; there was simply
        nowhere left to even START running a fast request. This backend runs as a single
        process (see deploy notes), so there is no second worker for a fast request to fall
        back to the way there would be with --workers > 1.

        Raised well above what classification+extraction's own cap (six at a time, shared,
        see extraction_queue.py) could ever occupy, so a fast, cheap request always has a free
        thread to start on regardless of how many slow ones are already queued or running.
        """
        import anyio.to_thread

        anyio.to_thread.current_default_thread_limiter().total_tokens = 200

    @app.on_event("startup")
    def _release_stranded_runs() -> None:
        """Free any job left saying `processing` or `extracting` by the previous process.

        An ERP entry, and now extraction too, run in a thread of THIS process, so nothing that
        was running when the server stopped is running now - a deploy, a pm2 restart or a
        crash kills it mid-run. The job's status was set before the work began and is only
        rewritten when it ends, so those jobs said Running (or AI Processing) for ever: they
        could not be re-run, could not be completed, and no screen ever admitted they were
        dead. One had been stuck for nearly six hours before anybody could say why.

        An ERP run in that state (the direct Submit Entry path, which ran inside the operator's
        own request) is marked failed, which is the truth and is re-runnable, with the reason
        spelled out so nobody mistakes it for the ERP rejecting the entry. Only where ERP
        entries actually run (PROCESS_ROLE all or erp): restarting a split WEB server must not
        fail entries the ERP server is still in the middle of.

        A stranded extraction is NOT touched here any more: it stays `extracting` and is read
        again, oldest first, by app/core/restart_resume.py (started below, in the process that
        owns background work) - `draft` only looked recoverable; nothing ever picked it back up.
        """
        from app.core.process_role import runs, startup_report

        startup_report()
        if not runs("erp"):
            return
        from app.db.session import SessionLocal
        from app.models.job import Job

        db = SessionLocal()
        try:
            stuck =db.query(Job).filter(Job.status == "processing").all()
            for job in stuck:
                job.status = "failed"
                job.erp_status = "stopped"
                job.erp_reason = ("The server restarted while this entry was in progress, so "
                                  "the run was lost. Nothing was submitted by it - check the "
                                  "ERP before re-running.")
            if stuck:
                db.commit()
                logging.getLogger(__name__).warning(
                    "released %s job(s) left mid-entry by the previous process: %s",
                    len(stuck), ", ".join(j.reference for j in stuck))
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).exception("could not release stranded job runs")
            db.rollback()
        finally:
            db.close()

    @app.on_event("startup")
    def _apply_openai_key_override() -> None:
        """A Super Admin's own OpenAI key, set from Settings, survives a restart - put it
        into effect before anything else on startup tries to make an AI call."""
        from app.core.system_settings import apply_openai_api_key_override
        from app.db.session import SessionLocal

        db = SessionLocal()
        try:
            apply_openai_api_key_override(db)
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).exception("could not apply the stored OpenAI key override")
        finally:
            db.close()

    @app.on_event("startup")
    def _load_openai_key_pool() -> None:
        """The pooled keys (if any) a Super Admin has added from Settings - loaded into this
        process's own memory once up front, the same reason the single key above is applied
        at startup rather than read fresh per call. See app/core/openai_pool.py."""
        from app.core.openai_pool import refresh_pool, refresh_tenant_modes
        from app.db.session import SessionLocal

        db = SessionLocal()
        try:
            refresh_pool(db)
            refresh_tenant_modes(db)
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).exception("could not load the OpenAI key pool")
        finally:
            db.close()
        # Split servers: a key saved on another server is picked up here too (settings_sync.py).
        from app.core.process_role import is_split

        if is_split():
            from app.core import settings_sync

            settings_sync.start()

    @app.on_event("startup")
    def _start_email_poller() -> None:
        # Automatic inbox polling (no-op unless EMAIL_POLL_MINUTES > 0 and creds set).
        # Uvicorn's --workers forks several of this whole process; without the singleton
        # lock every worker would poll the same mailboxes on its own schedule, multiplying
        # both the IMAP traffic and the risk of two workers racing on the same message.
        from app.core.process_role import runs
        from app.core.worker_lock import am_i_the_singleton_worker

        if not runs("mail") or not am_i_the_singleton_worker():
            return
        from app.core.email_puller import release_interrupted_claims, start_scheduler

        # Before the first poll: mails the previous process was in the middle of reading are
        # handed back, so they are fetched and read again - whatever day they arrived.
        # Only where mail is actually polled (SIT and production) - never in tests or local dev.
        _db = None
        try:
            from app.core.config import get_settings as _gs0

            if _gs0().email_poll_minutes <= 0:
                raise LookupError("mail polling is off here")
            from app.db.session import SessionLocal as _SessionLocal

            _db = _SessionLocal()
            released = release_interrupted_claims(_db)
            if released:
                logging.getLogger(__name__).warning(
                    "restart: %d mail(s) interrupted mid-read will be read again: %s",
                    len(released), "; ".join(released))
        except LookupError:
            pass
        except Exception:  # noqa: BLE001 - must never stop mail polling from starting
            logging.getLogger(__name__).exception("could not release interrupted mail claims")
            if _db is not None:
                _db.rollback()
        finally:
            if _db is not None:
                _db.close()

        # MAIL_QUEUE on: the workers that read queued mail - before the first poll queues any,
        # and after the interrupted claims are released (a mail put back by the queue's own
        # restart recovery then claims again cleanly). No-op when off or without Redis.
        try:
            from app.core import mail_queue
            from app.core.system_settings import get_email_poll_workers
            from app.db.session import SessionLocal as _SL

            if mail_queue.enabled():
                _wdb = _SL()
                try:
                    mail_queue.start(get_email_poll_workers(_wdb))
                finally:
                    _wdb.close()
        except Exception:  # noqa: BLE001 - must never stop mail polling from starting
            logging.getLogger(__name__).exception("could not start the mail queue workers")

        start_scheduler()
        # The large-job lane (app/core/large_job_lane.py) - also picks up extractions queued on
        # it before a restart. Only where mail is polled at all: that is the only thing that
        # ever puts work on it.
        from app.core.config import get_settings as _gs

        if _gs().email_poll_minutes > 0:
            from app.core.large_job_lane import start as start_large_job_lane

            start_large_job_lane()

    @app.on_event("startup")
    def _start_mail_intake() -> None:
        """Mail intake / auto-forward (app/core/mail_intake.py): check the customers' source mailboxes
        every MAIL_INTAKE_MINUTES. Only the process owning the "mail_intake" part and holding the
        singleton worker lock - two processes must never copy the same mail. Off (0) in tests and dev."""
        from app.core.process_role import runs
        from app.core.worker_lock import am_i_the_singleton_worker

        if not runs("mail_intake") or not am_i_the_singleton_worker():
            return
        try:
            from app.core.mail_intake import start_scheduler as start_mail_intake

            start_mail_intake()
        except Exception:  # noqa: BLE001 - never stop the app from starting
            logging.getLogger(__name__).exception("could not start mail intake")
        try:
            # Portal intake: pre-alerts a customer puts on its own web portal (app/core/portal_intake.py).
            from app.core.portal_intake import start_scheduler as start_portal_intake

            start_portal_intake()
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).exception("could not start portal intake")
        try:
            # OOC Copy Automation reads the ICEGATE mailboxes in the same process (app/core/ooc_copies.py).
            from app.core.ooc_copies import start_scheduler as start_ooc_copies

            start_ooc_copies()
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).exception("could not start OOC copy automation")
        try:
            # The DSR mails go out from the same mailboxes (app/core/dsr_mail.py); off per DSR until switched on.
            from app.core.dsr_mail import start_scheduler as start_dsr_mail

            start_dsr_mail()
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).exception("could not start the DSR mails")
        try:
            # CFS / direct port delivery of the DSRs' containers, from the LDB site (app/core/container_places.py).
            from app.core.container_places import start_scheduler as start_container_places

            start_container_places()
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).exception("could not start the container places")

    @app.on_event("startup")
    def _resume_parked_sessions() -> None:
        """Bring back any browser that should be parked at a script's checkpoint.

        This is what makes the feature survive a pm2 restart, a deploy or a reboot: the
        Super Admin sets "stay open" once and the session re-establishes itself, rather than
        someone having to notice it is gone. No-op unless a script has both a checkpoint and
        stay_open, so a normal install starts nothing.

        Gated the same way as the email poller: with multiple uvicorn workers, only the
        single lock-holding process may drive these browsers - two workers resuming the same
        parked script would mean two browsers replaying the same ERP entry.
        """
        from app.core.process_role import runs
        from app.core.worker_lock import am_i_the_singleton_worker

        if not runs("erp") or not am_i_the_singleton_worker():
            return
        import threading

        def _go() -> None:
            from app.core.parked import resume_all
            from app.db.session import SessionLocal

            resume_all(SessionLocal)

        # Off the startup path: launching Chromium must never delay the app accepting traffic.
        threading.Thread(target=_go, name="park-resume", daemon=True).start()

    @app.on_event("startup")
    def _start_erp_queue_workers() -> None:
        """Pick up ERP submissions left queued by the process that went away, and start the
        workers that drain them (app/core/erp_redis_queue.py).

        No-op without a configured, reachable Redis - the in-process pool then handles
        everything exactly as it did before, backlog and all.

        Gated like the email poller and the parked sessions: with several uvicorn workers
        only the lock-holding process runs these, so the number of ERP runs actually in
        flight stays the configured worker count rather than that many PER process.

        Split servers (PROCESS_ROLE): the ERP server starts the queue and branch logins and
        resumes ERP runs; the worker server resumes interrupted extractions and then reads the
        ones the website hands it (app/core/extraction_dispatch.py).
        """
        from app.core.process_role import is_split, runs
        from app.core.worker_lock import am_i_the_singleton_worker

        kinds = tuple(k for k, part in (("extraction", "extraction"), ("ERP", "erp"))
                      if runs(part))
        if not kinds or not am_i_the_singleton_worker():
            return
        from app.core import extract_queue

        # The extraction queue, when on, replaces the split doorbell (one mechanism everywhere).
        use_xq = "extraction" in kinds and extract_queue.enabled()
        doorbell = is_split() and "extraction" in kinds and not use_xq
        import threading

        def _go() -> None:
            from app.core.restart_resume import resume_interrupted_work

            if doorbell:
                from app.core import extraction_dispatch

                # Everything waiting is `extracting` in the database: the resume below reads it.
                extraction_dispatch.clear_queue()
            if use_xq:
                # Interrupted runs back first, BEFORE the resume below - which then finds them
                # already queued and does not queue them twice.
                extract_queue.start()

            if "ERP" in kinds:
                from app.core.erp_redis_queue import start
                from app.core.system_settings import get_erp_script_workers
                from app.db.session import SessionLocal

                db = SessionLocal()
                try:
                    start(get_erp_script_workers(db))
                except Exception:  # noqa: BLE001
                    logging.getLogger(__name__).exception("could not start the ERP queue")
                finally:
                    db.close()
                # The always-on branch logins (app/core/branch_sessions.py) - before the backlog
                # comes back, so branch jobs find their login coming up rather than missing.
                try:
                    from app.core import branch_sessions

                    branch_sessions.start()
                except Exception:  # noqa: BLE001
                    logging.getLogger(__name__).exception("could not start the branch logins")
                # Mail table → ERP (Ex-Bond) groups: their own queue and workers, after the
                # branch logins so a group finds its branch's login coming up.
                try:
                    from app.core import mail_table_runs

                    mail_table_runs.start()
                except Exception:  # noqa: BLE001
                    logging.getLogger(__name__).exception("could not start the mail table queue")
                # Job actions ("Get checklist" on a finished job): their own small queue.
                try:
                    from app.core import job_actions

                    job_actions.start()
                except Exception:  # noqa: BLE001
                    logging.getLogger(__name__).exception("could not start the job action queue")
                # Skills from Checklists: latest checklist downloads, on the branch logins while idle.
                try:
                    from app.core import checklist_latest

                    checklist_latest.start()
                except Exception:  # noqa: BLE001
                    logging.getLogger(__name__).exception("could not start the checklist download queue")
            # Then everything the previous process was in the middle of - extractions and ERP
            # runs - back in its queue, oldest first. After start(), so Redis has already put
            # back its own reserved items and nothing is queued twice.
            resume_interrupted_work(kinds)
            # Self-healing level 1: from now on, a job left stuck between restarts is found too.
            try:
                from app.core import stuck_watchdog

                stuck_watchdog.start(kinds)
            except Exception:  # noqa: BLE001
                logging.getLogger(__name__).exception("could not start the stuck-job watchdog")
            if doorbell:
                extraction_dispatch.start()

        # Off the startup path: a Redis that is slow to answer must not hold up the app.
        threading.Thread(target=_go, name="erp-queue-start", daemon=True).start()

    @app.on_event("startup")
    def _start_pipeline() -> None:
        """Phase 2 pipeline workers (app/pipeline/). Off unless PIPELINE_V2 is set AND Redis
        answers - then nothing starts and the app is exactly as before. Same singleton gate as
        the mail cycle and the ERP queue, so items are worked by one process only."""
        from app.core.process_role import runs
        from app.core.worker_lock import am_i_the_singleton_worker

        if not runs("pipeline") or not am_i_the_singleton_worker():
            return
        import threading

        def _go() -> None:
            try:
                from app.core.config import get_settings as _gs
                from app.pipeline import runner

                if runner.enabled():
                    runner.start(_gs().pipeline_threads_per_stage)
            except Exception:  # noqa: BLE001 - must never stop the app starting
                logging.getLogger(__name__).exception("could not start the pipeline")

        threading.Thread(target=_go, name="pipeline-start", daemon=True).start()

    @app.on_event("startup")
    def _start_auto_print() -> None:
        """Automatic printing (app/core/auto_print.py) - worker process only, singleton. It only
        reads the stamps extraction and the ERP leave; does nothing for a company that has not
        switched automatic printing on."""
        from app.core.process_role import runs
        from app.core.worker_lock import am_i_the_singleton_worker

        if not runs("printing") or not am_i_the_singleton_worker():
            return
        try:
            from app.core.auto_print import start

            start()
        except Exception:  # noqa: BLE001 - must never stop the app starting
            logging.getLogger(__name__).exception("could not start automatic printing")

    @app.on_event("startup")
    def _start_whatsapp_bi_events() -> None:
        """WhatsApp BI Snapshots (app/core/bi_queue.py): the worker's events -> the database.
        Worker process only (or the single server), singleton. Does nothing unless the WhatsApp
        worker is set up on this server (REDIS_URL + WHATSAPP_WORKER_SECRET)."""
        from app.core.process_role import runs
        from app.core.worker_lock import am_i_the_singleton_worker

        if not runs("whatsapp") or not am_i_the_singleton_worker():
            return
        try:
            from app.core.bi_queue import start

            start()
        except Exception:  # noqa: BLE001 - must never stop the app starting
            logging.getLogger(__name__).exception("could not start WhatsApp BI events")

    @app.on_event("startup")
    def _start_support_inbox() -> None:
        """Support WhatsApp inbox (app/core/support_inbox.py): group messages -> tickets. Worker
        process only (or the single server), singleton. Does nothing without SUPPORT_WHATSAPP_OWNER."""
        from app.core.process_role import runs
        from app.core.worker_lock import am_i_the_singleton_worker

        if not runs("whatsapp") or not am_i_the_singleton_worker():
            return
        try:
            from app.core.support_inbox import start

            start()
        except Exception:  # noqa: BLE001 - must never stop the app starting
            logging.getLogger(__name__).exception("could not start the support WhatsApp inbox")

    @app.on_event("startup")
    def _start_erp_learning_scheduler() -> None:
        """Self-learning ERP runs (app/core/erp_learning_scheduler.py) - ERP process only (or the
        single server), singleton. Does nothing unless learning is switched on in Skill Studio, or
        a Super Admin presses Run now."""
        from app.core.process_role import runs
        from app.core.worker_lock import am_i_the_singleton_worker

        if not runs("learning") or not am_i_the_singleton_worker():
            return
        try:
            from app.core.erp_learning_scheduler import start

            start()
        except Exception:  # noqa: BLE001 - must never stop the app starting
            logging.getLogger(__name__).exception("could not start the ERP learning scheduler")
        try:
            from app.core.cargora_brain_pull import start as start_brain_night

            start_brain_night()
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).exception("could not start the Cargora Brain night download")

    @app.on_event("startup")
    def _start_onboarding_erp() -> None:
        """Sales > Onboarding: reads a new customer's branch list from its own ERP when the page asks
        (app/core/sales_onboarding_erp.py). ERP process only (it has Chromium), singleton."""
        from app.core.config import get_settings as _gs
        from app.core.process_role import runs
        from app.core.worker_lock import am_i_the_singleton_worker

        if not _gs().sales_onboarding_owner or not runs("learning") or not am_i_the_singleton_worker():
            return
        try:
            from app.core.sales_onboarding_erp import start

            start()
        except Exception:  # noqa: BLE001 - must never stop the app starting
            logging.getLogger(__name__).exception("could not start the onboarding ERP reader")

    @app.on_event("startup")
    def _start_spare_login_check() -> None:
        """SaaS Admin > ERP Script Management > Spare login: tries the saved login when the page asks
        (app/core/spare_login.py). ERP process only (it has Chromium), singleton."""
        from app.core.process_role import runs
        from app.core.worker_lock import am_i_the_singleton_worker

        if not runs("learning") or not am_i_the_singleton_worker():
            return
        try:
            from app.core.spare_login import start

            start()
        except Exception:  # noqa: BLE001 - must never stop the app starting
            logging.getLogger(__name__).exception("could not start the spare login check")

    @app.on_event("startup")
    def _start_tracking_intake() -> None:
        """Container Tracking intake (app/integrations/tracking_host.py): jobs, ERP register rows and
        extension saves of customers with tracking on -> the tracking module, every 10 min. Worker
        process only, singleton; nothing where the tracking database is not set up."""
        from app.core.config import get_settings as _gs
        from app.core.process_role import runs
        from app.core.worker_lock import am_i_the_singleton_worker

        if not _gs().tracking_database_url or not runs("mail") or not am_i_the_singleton_worker():
            return
        try:
            from app.integrations.tracking_host import start_sync

            start_sync()
        except Exception:  # noqa: BLE001 - must never stop the app starting
            logging.getLogger(__name__).exception("could not start tracking intake")

    @app.on_event("startup")
    def _start_operator_alerts() -> None:
        """Container Tracking phone alerts (app/core/operator_app.py): each new alert to the job's
        operator's phone, the managers' daily summary, quiet 10 PM - 7 AM. Worker process only,
        singleton; nothing where the tracking database is not set up."""
        from app.core.config import get_settings as _gs
        from app.core.process_role import runs
        from app.core.worker_lock import am_i_the_singleton_worker

        if not _gs().tracking_database_url or not runs("mail") or not am_i_the_singleton_worker():
            return
        try:
            from app.core.operator_app import start_loop

            start_loop()
        except Exception:  # noqa: BLE001 - must never stop the app starting
            logging.getLogger(__name__).exception("could not start operator alerts")

    @app.on_event("startup")
    def _start_operator_todo() -> None:
        """The operator phone's To do pushes (app/core/operator_todo.py): new jobs in the ERP and stopped
        jobs, grouped every 5 minutes; 2 PM / 6 PM reminders. Worker process only, singleton."""
        from app.core.process_role import runs
        from app.core.worker_lock import am_i_the_singleton_worker

        if not runs("mail") or not am_i_the_singleton_worker():
            return
        try:
            from app.core.operator_todo import start_loop

            start_loop()
        except Exception:  # noqa: BLE001 - must never stop the app starting
            logging.getLogger(__name__).exception("could not start operator To do pushes")

    @app.on_event("startup")
    def _start_tracking_be_reader() -> None:
        """Container Tracking T12 (app/integrations/tracking_be_reader.py): BE status from the ERP's list
        screens at 9, 11 ... 21 o'clock - where the learning run runs (same spare login, same lock), singleton,
        and only with TRACKING_BE_READER=1 on this server."""
        from app.core.config import get_settings as _gs
        from app.core.process_role import runs
        from app.core.worker_lock import am_i_the_singleton_worker

        st = _gs()
        if not (st.tracking_database_url and st.tracking_be_reader) or not runs("learning") \
                or not am_i_the_singleton_worker():
            return
        try:
            from app.integrations.tracking_be_reader import start_loop

            start_loop()
        except Exception:  # noqa: BLE001 - must never stop the app starting
            logging.getLogger(__name__).exception("could not start the tracking BE reader")

    @app.on_event("startup")
    def _start_api_cost_scheduler() -> None:
        """Nightly OpenAI cost collection (app/core/api_cost.py) - worker process only, singleton,
        and only where API_COST_RECORDING is on."""
        from app.core.config import get_settings as _gs
        from app.core.process_role import runs
        from app.core.worker_lock import am_i_the_singleton_worker

        if not _gs().api_cost_recording or not runs("mail") or not am_i_the_singleton_worker():
            return
        try:
            from app.core.api_cost import start_scheduler

            start_scheduler()
        except Exception:  # noqa: BLE001 - must never stop the app starting
            logging.getLogger(__name__).exception("could not start the API cost scheduler")

    @app.on_event("startup")
    def _start_queue_heartbeat() -> None:
        """Each process tells Platform Settings' queue panel which server it is and how many
        workers it runs (app/core/queue_status.py). No-op without Redis."""
        try:
            from app.core.queue_status import start_heartbeat

            start_heartbeat()
        except Exception:  # noqa: BLE001 - visibility must never stop the app starting
            logging.getLogger(__name__).exception("could not start the queue heartbeat")

    @app.on_event("startup")
    def _start_support_alerts() -> None:
        """Production Support alerts (app/core/support_alerts.py) - website processes only,
        one of them sends. Never stops the app starting."""
        try:
            from app.core.support_alerts import start_alert_loop

            start_alert_loop()
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).exception("could not start support alerts")

    @app.on_event("startup")
    def _start_invoice_auto() -> None:
        """Invoices at the month's end and payment receipts by email (app/core/invoice_auto.py) -
        website processes only, one of them sends; idle until switched on in Invoice Settings."""
        try:
            from app.core.invoice_auto import start_loop

            start_loop()
        except Exception:  # noqa: BLE001 - must never stop the app starting
            logging.getLogger(__name__).exception("could not start automatic invoice mails")

    @app.on_event("startup")
    def _start_sales_push() -> None:
        """Sales portal phone notifications (app/core/sales_push.py) - website processes only,
        one of them sends; idle until the VAPID keys are in the .env. Never stops the app starting."""
        try:
            from app.core.sales_push import start_loop

            start_loop()
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).exception("could not start sales push")

    @app.on_event("shutdown")
    def _stop_parked_sessions() -> None:
        """Close parked browsers on the way down, so a restart cannot leak a Chromium."""
        from app.core.erp_redis_queue import stop as stop_erp_queue
        from app.core.parked import MANAGER

        stop_erp_queue()
        from app.core import mail_queue

        mail_queue.stop()
        from app.core import extract_queue

        extract_queue.stop()
        MANAGER.unpark_all()

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()


if __name__ == "__main__":
    # Lets you run this file directly (`uv run python -m app.main`) instead of typing out
    # the full `uvicorn app.main:app --reload --port 8000` command every time.
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=30299, reload=True)
