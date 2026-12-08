"""The tracking worker: schedules due containers into the site queues and works the queues.

One process (pm2 <prefix>-tracking). Each real container is checked ONCE for every customer that
tracks it (tracked_containers); only containers of a customer with tracking switched on are checked.
Sites are polite: one check per site at a time with a gap (queue.GAP_MS), and a failed check is retried
with backoff (rules.RETRY).
"""
from __future__ import annotations

import logging
import os
import socket
import time
from datetime import timedelta

from sqlalchemy.orm import Session

from tracking.engine import queue, rules
from tracking.engine.apply import apply_result
from tracking.models import Event, Shipment, ShipmentContainer, TenantSettings, TrackedContainer
from tracking.readers.base import ReaderResult

log = logging.getLogger("tracking.worker")
SITES = ["icegate", "ldb", "dpw", "citpl", "adani_kattupalli", "adani_ennore"]
LEASE = timedelta(hours=1)          # a queued container is not queued again within this time


def _enabled_ids(s: Session):
    on = s.query(TenantSettings.tenant_id).filter(TenantSettings.enabled.is_(True))
    return (s.query(ShipmentContainer.tracked_container_id)
            .filter(ShipmentContainer.tenant_id.in_(on)).distinct())


def sites_now(s: Session, tc: TrackedContainer, at) -> list[str]:
    """The sites this container needs now (its stage + the port fallback / ICEGATE while the IGM is missing)."""
    igm_missing = not s.query(Event.id).filter(Event.tracked_container_id == tc.id, Event.event_type == "IGM").first()
    has_container = bool(tc.container_no)
    return rules.sites_for(tc.stage, has_container=has_container, terminal_site=tc.terminal_site,
                           port_fallback=igm_missing and rules.port_fallback_due(
                               tc.stage, has_container=has_container, eta=tc.eta, created_at=tc.created_at, at=at),
                           igm_missing=igm_missing, has_bl=bool(tc.mbl_no or tc.bl_no))


def tick(s: Session, r, *, at=None, limit: int = 200) -> int:
    """Queue every due container (of customers with tracking on) to the sites its stage needs.
    Returns how many site checks were queued."""
    at = at or rules.now()
    due = (s.query(TrackedContainer)
           .filter(TrackedContainer.active.is_(True), TrackedContainer.next_check_at <= at,
                   TrackedContainer.id.in_(_enabled_ids(s)))
           .order_by(TrackedContainer.next_check_at).limit(limit).all())
    queued = 0
    for tc in due:
        if tc.stage in ("WAIT_IGM", "NEW"):
            wait = rules.igm_not_due(at=at, created_at=tc.created_at, eta=tc.eta)
            if wait:                    # before ETA - 5 days, or 45 days without an IGM
                tc.next_check_at, tc.stage = wait
                tc.active = tc.stage != "STOPPED"
                continue
        has_bl = bool(tc.mbl_no or tc.bl_no)
        if tc.stage in ("WAIT_IGM", "NEW", "WAIT_INWARD") and not has_bl and tc.container_no:
            tc.stage, tc.stage_since = "WAIT_PORT_IN", at       # a box with no BL: ICEGATE cannot be asked
        sites = sites_now(s, tc, at)
        if not sites:
            tc.next_check_at = None        # nothing to check until a container no. / BL is added (intake, T4)
            continue
        for site in sites:
            queued += queue.enqueue(r, site, tc.id, mark="" if site == "icegate" else f"c:{tc.container_no}")
        tc.next_check_at = at + LEASE
    s.commit()
    return queued


def reader_kwargs(s: Session, tc: TrackedContainer) -> dict:
    """What a reader needs, from the container and its shipments."""
    sh = (s.query(Shipment).join(ShipmentContainer, ShipmentContainer.shipment_id == Shipment.id)
          .filter(ShipmentContainer.tracked_container_id == tc.id).all())
    mbl = tc.mbl_no or next((x.mbl_no for x in sh if x.mbl_no), "") or tc.bl_no
    hbl = tc.bl_no if tc.bl_no and tc.bl_no != mbl else next((x.bl_no for x in sh if x.bl_no and x.bl_no != mbl), "")
    pod = tc.pod_code or next((x.pod_code for x in sh if x.pod_code), "")
    return {"mbl": mbl, "hbl": hbl or None, "container_no": tc.container_no, "pod": pod or None}


def _needs(s: Session, tc: TrackedContainer, site: str) -> bool:
    return tc.active and site in sites_now(s, tc, rules.now())


def work_one(s: Session, r, job: dict, run_reader) -> str:
    """Check one container on one site. run_reader(site, kwargs) -> ReaderResult (never raises).
    A terminal / LDB answer is about the box, so it goes to every tracked line with that container no."""
    site, tc_id = job["site"], job["tc_id"]
    try:
        tc = s.get(TrackedContainer, tc_id)
        if tc is None or not tc.active:
            return "gone"
        if not _needs(s, tc, site):
            return "skipped"           # the stage moved on since it was queued (another site found it)
        lines = [tc]
        if site != "icegate" and tc.container_no:
            lines += [x for x in s.query(TrackedContainer).filter(TrackedContainer.container_no == tc.container_no,
                                                                  TrackedContainer.id != tc.id,
                                                                  TrackedContainer.active.is_(True)) if _needs(s, x, site)]
        started = time.time()
        try:
            res = run_reader(site, reader_kwargs(s, tc))
        except Exception as e:  # noqa: BLE001 - a reader must never stop the worker
            res = ReaderResult(site=site, status="error", error=str(e)[:500])
        took, at = int(time.time() - started), rules.now()
        for x in lines:
            apply_result(s, x, res, at=at, seconds=took)
        return res.status
    finally:
        queue.done(r, site, job.get("mark") or tc_id)


class Browser:
    """One Chromium for the worker's life; a fresh context per check (CITPL needs the desktop UA)."""

    def __init__(self):
        self._pw = self._browser = None

    def run(self, site: str, kwargs: dict) -> ReaderResult:
        from tracking.readers import READERS
        from tracking.readers.terminals import UA

        if self._browser is None or not self._browser.is_connected():
            from playwright.sync_api import sync_playwright

            self._pw = self._pw or sync_playwright().start()
            self._browser = self._pw.chromium.launch(headless=True, args=["--no-sandbox"])
        ctx = self._browser.new_context(user_agent=UA, ignore_https_errors=True, viewport={"width": 1366, "height": 900})
        try:
            return READERS[site](ctx, **kwargs)
        finally:
            ctx.close()

    def close(self):
        for x in (self._browser, self._pw):
            try:
                x and (x.close() if x is self._browser else x.stop())
            except Exception:  # noqa: BLE001
                pass


def _round(r, me: str, browser: "Browser", last_tick: float, last_prune: float, turn: int) -> tuple[float, float, int]:
    """One turn of the loop: schedule (once a minute, if this process leads), then one queued check."""
    from tracking import db, health

    if time.time() - last_tick >= 60:
        last_tick = time.time()
        if queue.lead(r, me):
            with db.session() as s:
                n = tick(s, r)
            if n:
                log.info("queued %d site checks", n)
            if time.time() - last_prune >= 86400:
                last_prune = time.time()
                with db.session() as s:
                    gone = health.prune(s)
                if gone:
                    log.info("removed %d site checks older than %d days", gone, health.KEEP_CHECKS_DAYS)
    turn = (turn + 1) % len(SITES)                 # rotate so no site starves the others
    job = queue.take(r, SITES[turn:] + SITES[:turn], timeout=5)
    if not job:
        return last_tick, last_prune, turn
    if not queue.may_run(r, job["site"]):
        queue.put_back(r, job)
        time.sleep(1)
        return last_tick, last_prune, turn
    with db.session() as s:
        status = work_one(s, r, job, browser.run)
    log.info("%s %s -> %s", job["site"], job["tc_id"], status)
    return last_tick, last_prune, turn


def main() -> None:
    import redis

    from tracking import config, db

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    config.configure(config.env_value("TRACKING_DATABASE_URL"))
    ok, why = db.ready()
    if not ok:
        log.error("not starting: %s", why)
        time.sleep(300)                 # pm2 restarts us; do not spin
        return
    # Its own read timeout, longer than the queue wait (take() waits up to 5 s): a host REDIS_URL may carry
    # a short socket_timeout, which made every quiet wait a crash (SIT, 7 Dec 2026).
    r = redis.Redis.from_url(config.env_value("REDIS_URL") or "redis://127.0.0.1:6379/0", decode_responses=True,
                             socket_timeout=30, socket_connect_timeout=10, health_check_interval=30)
    me = f"{socket.gethostname()}:{os.getpid()}"
    browser, last_tick, last_prune, turn = Browser(), 0.0, 0.0, 0
    log.info("tracking worker started (%s)", me)
    try:
        while True:
            try:
                last_tick, last_prune, turn = _round(r, me, browser, last_tick, last_prune, turn)
            except (redis.exceptions.ConnectionError, redis.exceptions.TimeoutError) as e:
                log.warning("redis: %s - trying again in 10 s", e)
                time.sleep(10)
            except Exception:  # noqa: BLE001 - one bad round must not stop tracking
                log.exception("tracking round failed - trying again in 30 s")
                time.sleep(30)
    finally:
        browser.close()
