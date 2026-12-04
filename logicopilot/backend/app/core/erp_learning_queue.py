"""The learning queue (L2, 2026-12-04): each job a learning run downloads from the ERP is one item
on Redis, the same way mail, extraction and ERP submission queue their work (mail_queue.py,
extract_queue.py, erp_redis_queue.py). Only with ERP_LEARNING_ENGINE=queue; "classic" (the
default) leaves learning exactly as it was.

    plan()            ->  LPUSH  learn:queue:<lane>          (one item per job, oldest taken first)
    reserve()         <-  RPOPLPUSH -> learn:processing:<lane>   (reserved, not lost)
    finish() / retry()    LREM it off; a failed job waits in learn:later and goes again (3 tries)
    requeue_orphans()     at startup: items left in processing go back to the FRONT

A LANE is one ERP login (customer + ERP user + branch); a lane's windows take only its own list,
so the "one login per ERP user" rule holds. L2 has one lane, "default" - the spare read-only user
in .env (LIVEIMPEX_EXPLORER_*); lanes as settings come with per-customer learning (L4).

Learning can wait, so there is no in-process fallback: with Redis not reachable a run is skipped
and says so. Results stay in the database as before (pull runs, FINAL snapshots, corrections);
Redis only decides the order and keeps the run going across a restart.
"""
from __future__ import annotations

import json
import logging
import threading
import time

logger = logging.getLogger(__name__)

DEFAULT_LANE = "default"
QUEUE_KEY = "learn:queue:{lane}"
PROCESSING_KEY = "learn:processing:{lane}"
LATER_KEY = "learn:later"                    # sorted set: item -> when it may go again
KEYS_HASH = "learn:keys"                     # job_id -> run_id: never queued twice at once
RUN_KEY = "learn:run:{run}"                  # hash: total / done / failed
RESULTS_KEY = "learn:run:{run}:results"      # list: one JSON per finished job
PLAN_KEY = "learn:run:{run}:plan"            # the run's planned jobs (to resume after a restart)
KEEP_SECONDS = 7 * 24 * 3600                 # run keys kept this long after the run ends
MAX_TRIES = 3
RETRY_AFTER = (30, 120)                      # seconds before the 2nd and 3rd try
LOGIN_MAX_JOBS = 50                          # a fresh login after this many jobs in one session
LATER_WAIT_MAX = 150                         # the longest a lane waits for a retry that is due soon
LOGIN_KEY = "learn:lane:{lane}:login"        # {"run", "at"}: this lane is (or was) logged in; gone after logout
TAKEOVER_S = 300                             # a session our run used this recently is our own dead browser
OWN_LANES = {DEFAULT_LANE}                   # lanes on our own spare ERP user; a borrowed lane never ends a session


def lanes() -> list[dict]:
    """The lanes - one ERP login each (L4: one, our own spare read-only user from .env). A later
    lane may be "borrowed" (another person's login, inside its quiet hours only); its login stays in
    the server's .env, never in the database or on a screen."""
    from app.core.config import get_settings

    st = get_settings()
    return [{"id": DEFAULT_LANE, "kind": "own", "label": "Spare read-only ERP user",
             "branch": (st.liveimpex_explorer_branch or "").strip(),
             "login_set": bool(st.liveimpex_explorer_url and st.liveimpex_explorer_user and st.liveimpex_explorer_password),
             "hours": "the learning hours"}]


def enabled() -> bool:
    from app.core.config import get_settings

    return (getattr(get_settings(), "erp_learning_engine", "classic") or "classic").strip().lower() == "queue"


def _client():
    from app.core.erp_redis_queue import _redis

    return _redis()


def available() -> bool:
    return _client() is not None


def _item_json(item: dict) -> str:
    return json.dumps({k: v for k, v in item.items() if not k.startswith("_")}, sort_keys=True, default=str)


def plan(r, run_id: str, cands: list[dict], *, lane: str = DEFAULT_LANE) -> dict:
    """Queue one item per job of the run. A job already waiting or running in another run is left
    out. Returns {"queued": n, "skipped": n}."""
    queued = skipped = 0
    now = time.time()
    for c in cands:
        if not r.hsetnx(KEYS_HASH, c["job_id"], run_id):
            skipped += 1
            continue
        item = {"run_id": run_id, "lane": lane, "job_id": c["job_id"], "job_no": c["job_no"],
                "mode": c.get("mode") or "Air", "age_days": c.get("age_days"), "stream": c.get("stream", ""),
                "tenant_id": c.get("tenant_id"), "attempt": 1, "queued_at": now}
        r.lpush(QUEUE_KEY.format(lane=lane), _item_json(item))
        queued += 1
    r.hset(RUN_KEY.format(run=run_id), "total", queued)
    r.set(PLAN_KEY.format(run=run_id), json.dumps(cands, default=str))
    return {"queued": queued, "skipped": skipped}


def planned(r, run_id: str) -> list[dict] | None:
    """The jobs a run planned, or None when it has not planned yet (a resumed run skips planning)."""
    raw = r.get(PLAN_KEY.format(run=run_id))
    return json.loads(raw) if raw else None


def _move_due(r, now: float) -> None:
    """Retries whose time has come go to the FRONT of their lane's list (taken next)."""
    for raw in r.zrangebyscore(LATER_KEY, 0, now):
        if r.zrem(LATER_KEY, raw):
            lane = json.loads(raw).get("lane") or DEFAULT_LANE
            r.rpush(QUEUE_KEY.format(lane=lane), raw)


def reserve(r, lane: str = DEFAULT_LANE) -> dict | None:
    """Take the next item for this lane (oldest first), reserved on the processing list."""
    _move_due(r, time.time())
    raw = r.rpoplpush(QUEUE_KEY.format(lane=lane), PROCESSING_KEY.format(lane=lane))
    if raw is None:
        return None
    item = json.loads(raw)
    item["_raw"] = raw
    return item


def unreserve(r, item: dict) -> None:
    """Put a reserved item back at the front, untouched (a session that ended before it ran)."""
    lane = item.get("lane") or DEFAULT_LANE
    r.lrem(PROCESSING_KEY.format(lane=lane), 1, item["_raw"])
    r.rpush(QUEUE_KEY.format(lane=lane), item["_raw"])


def _done(r, item: dict, outcome: dict, field: str) -> None:
    lane = item.get("lane") or DEFAULT_LANE
    r.lrem(PROCESSING_KEY.format(lane=lane), 1, item["_raw"])
    r.hdel(KEYS_HASH, item["job_id"])
    r.rpush(RESULTS_KEY.format(run=item["run_id"]), json.dumps({**{k: item.get(k) for k in ("job_id", "job_no", "attempt")},
                                                                **outcome}, default=str))
    r.hincrby(RUN_KEY.format(run=item["run_id"]), field, 1)


def finish(r, item: dict, outcome: dict) -> None:
    """The job is downloaded and saved."""
    _done(r, item, outcome, "done")


def retry(r, item: dict, outcome: dict) -> bool:
    """The job failed: wait and go again, or - after MAX_TRIES - count it as failed. True = it goes again."""
    attempt = int(item.get("attempt") or 1)
    if attempt >= MAX_TRIES:
        _done(r, item, outcome, "failed")
        return False
    lane = item.get("lane") or DEFAULT_LANE
    r.lrem(PROCESSING_KEY.format(lane=lane), 1, item["_raw"])
    again = {k: v for k, v in item.items() if not k.startswith("_")}
    again.update(attempt=attempt + 1, last_error=str(outcome.get("error") or "")[:200])
    r.zadd(LATER_KEY, {_item_json(again): time.time() + RETRY_AFTER[min(attempt - 1, len(RETRY_AFTER) - 1)]})
    return True


def next_retry_at(r, run_id: str) -> float | None:
    """When this run's earliest waiting retry may go, or None when it has none."""
    for raw, score in r.zrangebyscore(LATER_KEY, 0, "+inf", withscores=True):
        if json.loads(raw).get("run_id") == run_id:
            return float(score)
    return None


def requeue_orphans(r=None) -> int:
    """At startup: whatever a killed process had reserved goes back to the FRONT of its list,
    without counting as a try."""
    r = r or _client()
    if r is None:
        return 0
    n = 0
    for key in r.scan_iter(match=PROCESSING_KEY.format(lane="*")):
        lane = key.split(":", 2)[2]
        while True:
            raw = r.rpop(key)
            if raw is None:
                break
            r.rpush(QUEUE_KEY.format(lane=lane), raw)
            n += 1
    if n:
        logger.info("learning queue: %s interrupted job(s) put back", n)
    return n


def counts(r, run_id: str) -> dict:
    h = r.hgetall(RUN_KEY.format(run=run_id)) or {}
    return {k: int(h.get(k) or 0) for k in ("total", "done", "failed")}


def results(r, run_id: str) -> list[dict]:
    return [json.loads(x) for x in r.lrange(RESULTS_KEY.format(run=run_id), 0, -1)]


def clear_run(r, run_id: str) -> int:
    """The run is over: whatever of it still waits is dropped (the planner picks those jobs again,
    they have no FINAL yet) and its keys expire after KEEP_SECONDS. Returns how many were dropped."""
    dropped = 0
    for key in list(r.scan_iter(match=QUEUE_KEY.format(lane="*"))) + list(r.scan_iter(match=PROCESSING_KEY.format(lane="*"))):
        for raw in r.lrange(key, 0, -1):
            it = json.loads(raw)
            if it.get("run_id") == run_id:
                r.lrem(key, 1, raw)
                r.hdel(KEYS_HASH, it.get("job_id"))
                dropped += 1
    for raw in r.zrangebyscore(LATER_KEY, 0, "+inf"):
        it = json.loads(raw)
        if it.get("run_id") == run_id and r.zrem(LATER_KEY, raw):
            r.hdel(KEYS_HASH, it.get("job_id"))
            dropped += 1
    for key in (RUN_KEY, RESULTS_KEY, PLAN_KEY):
        r.expire(key.format(run=run_id), KEEP_SECONDS)
    return dropped


def depth(r=None) -> dict:
    """Waiting / running / retrying, every lane together (Platform Settings)."""
    r = r or _client()
    if r is None:
        return {}
    waiting = sum(r.llen(k) for k in r.scan_iter(match=QUEUE_KEY.format(lane="*")))
    running = sum(r.llen(k) for k in r.scan_iter(match=PROCESSING_KEY.format(lane="*")))
    return {"waiting": waiting, "running": running, "retrying": r.zcard(LATER_KEY)}


def lane_windows(db, now=None) -> tuple[int, str]:
    """How many browser windows the lane may use now (L3), and why: the schedule's setting (default
    3), at most DAYTIME_WINDOWS outside the learning hours, at most MAX_WINDOWS on the server, and
    ONE while ERP submission jobs wait - submissions always come first."""
    from app.core import erp_redis_queue
    from app.core.erp_learning import DAYTIME_WINDOWS, MAX_WINDOWS, in_erp_visiting_hours, schedule

    n, why = min(int(schedule(db)["windows"]), MAX_WINDOWS), "the setting"
    if not in_erp_visiting_hours(now, db) and n > DAYTIME_WINDOWS:
        n, why = DAYTIME_WINDOWS, "daytime"
    try:
        if (erp_redis_queue.queue_depth().get("waiting") or 0) > 0:
            n, why = 1, "ERP submissions are waiting"
    except Exception:  # noqa: BLE001
        pass
    return max(1, n), why


def _mark_login(r, lane: str, run_id: str) -> None:
    """The lane is logged in for this run, now (refreshed as jobs go): survives a restart in Redis."""
    try:
        r.set(LOGIN_KEY.format(lane=lane), json.dumps({"run": run_id, "at": time.time()}), ex=3600)
    except Exception:  # noqa: BLE001 - only the takeover check needs it
        pass


def _clear_login(r, lane: str) -> None:
    try:
        r.delete(LOGIN_KEY.format(lane=lane))
    except Exception:  # noqa: BLE001
        pass


def own_dead_session(r, lane: str, run_id: str, now: float | None = None) -> bool:
    """After a restart: was this lane logged in for THIS run within TAKEOVER_S, and never logged out?
    Then the ERP's "logged in from another web portal - kill it?" is our own dead browser, and the
    resumed run may answer OK - only on our own lane, never on a borrowed one (user decision 2026-12-04)."""
    if lane not in OWN_LANES:
        return False
    try:
        raw = r.get(LOGIN_KEY.format(lane=lane))
        info = json.loads(raw) if raw else None
    except Exception:  # noqa: BLE001
        return False
    if not info or info.get("run") != run_id:
        return False
    return (now if now is not None else time.time()) - float(info.get("at") or 0) <= TAKEOVER_S


def run_lane(db, r, run_id: str, *, lane: str = DEFAULT_LANE, pull=None, tell=lambda _p: None,
             sleep=time.sleep, windows: int = 1, resumed: bool = False) -> list[dict]:
    """Download this lane's items: one login per session, `windows` browser windows on it (L3).
    Ends when the lane's list is empty and no retry of this run is due soon, or the ERP visit has to
    stop. Returns one entry per login session, in the shape the run report always used ("pulls").
    resumed: after a restart, the first login may end the run's own dead session (own_dead_session)."""
    take_over = resumed and own_dead_session(r, lane, run_id)
    if pull is None:
        from app.core.erp_final_pull import run_final_pull as pull
    sessions: list[dict] = []
    login_failures = 0
    lock = threading.Lock()                        # the windows call next_job / on_job_done at once
    while True:
        first = reserve(r, lane)
        if first is None:
            due = next_retry_at(r, run_id)
            if due is None:
                break
            wait = due - time.time()
            if wait > LATER_WAIT_MAX:
                break                              # too far off: the run ends; the job is planned again next run
            sleep(max(0.0, wait) + 0.5)
            continue
        mode = first.get("mode") or "Air"
        held = [first]
        served = [0]
        handed: list[dict] = []

        def next_job(mode=mode, held=held, served=served, handed=handed):
            with lock:
                return _next(mode, held, served, handed)

        def _next(mode, held, served, handed):
            if held:
                it = held.pop()
            else:
                if served[0] >= LOGIN_MAX_JOBS:
                    return None
                it = reserve(r, lane)
                if it is None:
                    return None
                if (it.get("mode") or "Air") != mode:        # another mode logs in on its own
                    unreserve(r, it)
                    return None
            served[0] += 1
            handed.append(it)
            _mark_login(r, lane, run_id)
            c = counts(r, run_id)
            tell({"step": "download", "job": it["job_no"], "done": c["done"] + c["failed"], "total": c["total"]})
            return {"job_no": it["job_no"], "age_days": it.get("age_days"), "_item": it}

        def on_job_done(job: dict, jr: dict) -> None:
            with lock:
                _done_one(job, jr)

        def _done_one(job: dict, jr: dict) -> None:
            it = job["_item"]
            _mark_login(r, lane, run_id)
            ok = bool((jr.get("download") or {}).get("saved")) and not jr.get("error")
            outcome = {"ok": ok, "error": (jr.get("error") or "")[:300],
                       "snapshot": (jr.get("final") or {}).get("snapshot_id", ""), "timing": jr.get("timing") or {}}
            again = False
            if ok:
                finish(r, it, outcome)
            else:
                again = retry(r, it, outcome)
            c = counts(r, run_id)
            tell({"step": "download", "job": it["job_no"], "done": c["done"] + c["failed"], "total": c["total"],
                  "last": {"job": it["job_no"], "ok": ok, "error": outcome["error"][:120] + (" - will try again" if again else ""),
                           "seconds": outcome["timing"].get("total")}})

        n = max(1, min(windows, r.llen(QUEUE_KEY.format(lane=lane)) + 1))   # never more windows than jobs
        tell({"step": "login", "windows": n, **{k: v for k, v in counts(r, run_id).items() if k == "total"}})
        _mark_login(r, lane, run_id)               # set before the login: a restart during it counts too
        end_own = take_over
        take_over = False                          # only the first login after the restart
        try:
            rep = pull(db, mode=mode, discover=False, accept_portal_prompt=True, next_job=next_job,
                       on_job_done=on_job_done, windows=n, end_other_session=end_own)
        except Exception as exc:  # noqa: BLE001 - e.g. no login set: the run reports it
            rep = {"error": f"{type(exc).__name__}: {str(exc)[:300]}", "jobs": []}
        _clear_login(r, lane)                      # logged out (or never got in)
        for it in held:                            # the session ended before its first job ran
            unreserve(r, it)
        sessions.append({"mode": mode, "run_id": rep.get("run_id"), "error": rep.get("error", ""), "windows": n,
                         **({"ended_own_dead_session": bool(rep.get("session_ended"))} if end_own else {}),
                         "window_errors": [w["error"] for w in rep.get("window_reports") or [] if w.get("error")],
                         "jobs": [{"job_no": j["job_no"], "error": j.get("error", ""),
                                   "snapshot": (j.get("final") or {}).get("snapshot_id", ""),
                                   "timing": j.get("timing") or {}} for j in rep.get("jobs", [])]})
        err = rep.get("error") or ""
        if "did not close properly" in err:
            break                                  # a job may still be locked: stop, as the batch always did
        if err and not handed:
            login_failures += 1                    # nothing ran: the login or the module failed
            if login_failures >= 2:
                break
    return sessions
