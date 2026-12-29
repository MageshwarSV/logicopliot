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
REST_KEY = "learn:rest"                      # sorted set: job_id -> until when it is left out of new runs
REST_SECONDS = 24 * 3600                     # a job that finally failed rests a day, so other jobs get their turn
NOT_FOUND = "not in the list"                # the ERP's job list does not show it: trying again in this run cannot help
COMPARE_KEY = "learn:compare"                # L6: job ids handed out for download, waiting for the learn stage


def _lane_config(db=None) -> list[dict]:
    """Every lane WITH its login (never sent to a screen): our own spare user (spare_login; no db = .env), then the
    borrowed ones from ERP_LEARNING_LANES. A broken entry is left out with a warning."""
    from app.core.config import get_settings
    from app.core.spare_login import spare_settings

    st = spare_settings(db) if db is not None else get_settings()
    out = [{"id": DEFAULT_LANE, "kind": "own", "label": "Spare read-only ERP user",
            "branch": (st.liveimpex_explorer_branch or "").strip().upper(),
            "url": st.liveimpex_explorer_url, "user": st.liveimpex_explorer_user,
            "password": st.liveimpex_explorer_password, "hours": "", "weekdays": []}]
    try:
        extra = json.loads(st.erp_learning_lanes or "[]")
    except ValueError:
        logger.warning("ERP_LEARNING_LANES is not valid JSON - no borrowed lane")
        extra = []
    seen = {DEFAULT_LANE}
    for e in extra if isinstance(extra, list) else []:
        try:
            lid = str(e["id"]).strip().lower()
            a, b = (int(x) for x in str(e["hours"]).split("-"))
            if not lid or lid in seen or not e.get("user") or not e.get("password") or not (0 <= a <= 23 and 0 <= b <= 23) or a == b:
                raise ValueError(lid)
            out.append({"id": lid, "kind": "borrowed", "label": str(e.get("label") or lid)[:60],
                        "branch": str(e.get("branch") or "").strip().upper(), "url": e.get("url") or st.liveimpex_explorer_url,
                        "user": str(e["user"]), "password": str(e["password"]), "hours": f"{a}-{b}",
                        "weekdays": sorted({int(d) for d in e.get("weekdays") or [] if 0 <= int(d) <= 6})})
            seen.add(lid)
        except (KeyError, TypeError, ValueError):
            logger.warning("ERP_LEARNING_LANES: an entry is incomplete (id, user, password, hours a-b) - left out")
    return out


# Step 4: a branch login's branch name -> the code at the start of its ERP job numbers
# (Skill Studio's schedule can add or change them: branch_codes)
BRANCH_CODES = {"BANGALORE": "BLR", "BENGALURU": "BLR", "CHENNAI": "MAA", "MUMBAI": "MUM"}


def item_branch(item: dict) -> str:
    """A queued job's branch code: its own, else the start of its job number (a job queued before
    6 Dec 2026 - a resumed run - carries none)."""
    b = (item.get("branch") or "").strip().upper()
    if b:
        return b
    no = str(item.get("job_no") or "")
    return no.split("/", 1)[0].strip().upper() if "/" in no else ""


def branch_name(code: str, db=None) -> str:
    """The branch to choose at login for jobs whose number starts with `code` (MAA -> Chennai): in
    Live IMPEX the branch belongs to the login, and its job list shows only that branch's jobs
    (found 6 Dec 2026: the spare login stayed in its default branch and never found a Chennai job)."""
    codes = dict(BRANCH_CODES)
    if db is not None:
        try:
            from app.core.erp_learning import schedule

            codes.update({str(k).strip().upper(): str(v).strip().upper()
                          for k, v in (schedule(db).get("branch_codes") or {}).items() if str(v).strip()})
        except Exception:  # noqa: BLE001
            pass
    names = {}
    for name, c in codes.items():
        names.setdefault(c, name.title())      # first name wins (BANGALORE before BENGALURU)
    return names.get((code or "").strip().upper(), "")


def _branch_lane_config(db) -> list[dict]:
    """Step 4 (6 Dec 2026): the branch logins kept on for ERP submissions, as learning lanes - used
    from their keeper's saved session (no login, no logout), only while no submission uses that
    login, and never one with a single tab. Empty unless the schedule's branch_lanes is on."""
    if db is None:
        return []
    from app.core.erp_learning import schedule

    sch = schedule(db)
    if not sch.get("branch_lanes"):
        return []
    codes = {**BRANCH_CODES, **{str(k).strip().upper(): str(v).strip().upper()
                                for k, v in (sch.get("branch_codes") or {}).items() if str(v).strip()}}
    try:
        from app.models.erp_branch_session import ErpBranchSession

        rows = db.query(ErpBranchSession).filter(ErpBranchSession.enabled.is_(True)).all()
    except Exception:  # noqa: BLE001 - no branch lanes then
        return []
    out = []
    for bs in rows:
        code = codes.get((bs.branch or "").strip().upper(), "")
        tabs = int(bs.max_tabs or 1)
        why = ("" if code else f"no job-number code for branch {bs.branch}") or \
              ("only one tab - kept for ERP submissions" if tabs < 2 else "")
        out.append({"id": f"branch-{bs.id[:8]}", "kind": "branch", "label": f"Branch login {bs.branch}", "branch": code,
                    "bs_id": bs.id, "bs_branch": bs.branch, "max_tabs": tabs, "hours": "", "weekdays": [], "why_not": why})
    return out


def _branch_slot(bs_id: str, n: int):
    """Take one of the branch's tab slots - only when EVERY slot is free (no ERP submission is using
    the login) and no submission waits for it first. Returns (lock, index) or None. The slot files
    are the same ones ERP submissions take (branch_sessions.tab_slot)."""
    from app.core import branch_sessions as bsm
    from app.core.erp_session import _drop, _take

    if n < 2 or bsm._priority_waiting(bs_id):
        return None
    got = []
    for k in range(n):
        g = _take(str(bsm._dir() / f"branch_{bs_id}.tab{k}.lock"), wait_seconds=0)
        if g is not None:
            got.append((g, k))
    if len(got) < n:                               # a submission is running on this login
        for g, _k in got:
            _drop(g)
        return None
    for g, _k in got[1:]:
        _drop(g)
    return got[0]


def _branch_quiet(bs_id: str, n: int, mine: int) -> bool:
    """No ERP submission is waiting, none wants this branch first, and no other tab of the login is taken."""
    from app.core import branch_sessions as bsm
    from app.core import erp_redis_queue
    from app.core.erp_session import _drop, _take

    try:
        if (erp_redis_queue.queue_depth().get("waiting") or 0) > 0:
            return False
    except Exception:  # noqa: BLE001
        pass
    if bsm._priority_waiting(bs_id):
        return False
    for k in range(n):
        if k == mine:
            continue
        g = _take(str(bsm._dir() / f"branch_{bs_id}.tab{k}.lock"), wait_seconds=0)
        if g is None:
            return False
        _drop(g)
    return True


def _keeper_users(db) -> set[str]:
    """ERP users kept logged in by the branch logins (ERP submissions) - never borrowed: a second
    login would throw the submissions' session out. Read only."""
    if db is None:
        return set()
    try:
        from app.models.erp_branch_session import ErpBranchSession

        return {u.strip().lower() for (u,) in db.query(ErpBranchSession.username)
                .filter(ErpBranchSession.enabled.is_(True)).all() if u}
    except Exception:  # noqa: BLE001 - unknown = treat every borrowed lane as blocked below
        return {"*"}


def lane_open(lane: dict, now=None) -> bool:
    """May this lane work now? Our own lane: yes (the run checks the learning hours). A borrowed lane:
    only inside its own hours, on its nights (a night counts by its evening, India time)."""
    if lane["kind"] == "own":
        return True
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo

    from app.core.erp_learning import night_of

    now = now or datetime.now(timezone.utc)
    a, b = (int(x) for x in lane["hours"].split("-"))
    h = now.astimezone(ZoneInfo("Asia/Kolkata")).hour
    inside = (a <= h or h < b) if a > b else (a <= h < b)
    if not inside:
        return False
    return not lane["weekdays"] or night_of(now, {"from_hour": a, "to_hour": b}).weekday() in lane["weekdays"]


def _blocked(lane: dict, keepers: set[str]) -> str:
    if lane["kind"] != "borrowed":
        return ""
    if "*" in keepers or lane["user"].strip().lower() in keepers:
        return "this ERP user is a branch login kept on for ERP submissions - never borrowed"
    return ""


def active_lanes(db, now=None) -> list[dict]:
    """The lanes a run uses now (with logins): our own, plus the borrowed ones when Skill Studio
    allows borrowing, that are not a branch login, inside their hours."""
    from app.core.erp_learning import schedule

    cfg = _lane_config(db)
    use_borrowed = bool(schedule(db).get("borrowed_lanes")) if db is not None else False
    keepers = _keeper_users(db) if use_borrowed else set()
    return [ln for ln in cfg if ln["kind"] == "own"
            or (use_borrowed and not _blocked(ln, keepers) and lane_open(ln, now))] + \
        [ln for ln in _branch_lane_config(db) if not ln["why_not"]]


def lanes(db=None, now=None) -> list[dict]:
    """The lanes for the screen - no user name or password: id, kind (own / borrowed), branch,
    hours, whether its login is set, whether it is used now and why not."""
    from app.core.erp_learning import schedule

    from app.core.process_role import runs

    use_borrowed = bool(schedule(db).get("borrowed_lanes")) if db is not None else False
    keepers = _keeper_users(db)
    here = runs("learning")                  # the logins are in the .env of the server that learns only
    out = []
    for ln in _lane_config(db):
        why = _blocked(ln, keepers)
        if not why and ln["kind"] == "borrowed":
            why = ("borrowing is off" if not use_borrowed else "" if lane_open(ln, now) else "outside its hours")
        out.append({"id": ln["id"], "kind": ln["kind"], "label": ln["label"], "branch": ln["branch"],
                    # None = not known on this server (the website; the logins live on the ERP server)
                    "login_set": bool(ln["url"] and ln["user"] and ln["password"]) if here else None,
                    "hours": ln["hours"] or "the learning hours", "weekdays": ln["weekdays"],
                    "used_now": not why, "why_not": why})
    for ln in _branch_lane_config(db):
        out.append({"id": ln["id"], "kind": "branch", "label": ln["label"], "branch": ln["branch"], "login_set": True,
                    "hours": "the learning hours, while no submission uses it", "weekdays": [],
                    "used_now": not ln["why_not"], "why_not": ln["why_not"]})
    return out


def route(cands: list[dict], use: list[dict]) -> tuple[list[dict], list[str]]:
    """Each job to a lane that can open it: the branch belongs to the login (a lane with no branch
    takes any). Several lanes for a branch share its jobs in turn. Returns (routed, job numbers no
    lane can open)."""
    from app.core.erp_learning import branch_of

    turn: dict[str, int] = {}
    routed, none = [], []
    for c in cands:
        br = branch_of(c["job_no"])
        fits = [ln["id"] for ln in use if not ln["branch"] or ln["branch"] == br]
        if not fits:
            none.append(c["job_no"])
            continue
        i = turn.get(br, 0)
        turn[br] = i + 1
        routed.append({**c, "lane": fits[i % len(fits)]})
    return routed, none


def run_lanes(db, r, run_id: str, use: list[dict], *, pull=None, tell=lambda _p: None, windows: int = 1,
              resumed: bool = False, sleep=time.sleep, stop_at: float | None = None) -> list[dict]:
    """All the run's lanes at once (L5): one thread and one login per lane, the server's windows
    shared between them. One lane runs right here, as before."""
    if len(use) <= 1:
        return run_lane(db, r, run_id, lane=use[0]["id"] if use else DEFAULT_LANE, lane_cfg=use[0] if use else None,
                        pull=pull, tell=tell, windows=windows, resumed=resumed, sleep=sleep, stop_at=stop_at)
    from sqlalchemy.orm import Session

    told = threading.Lock()

    def safe_tell(p: dict) -> None:            # the progress row is read and written: one at a time
        with told:
            tell(p)
    per = max(1, windows // max(1, sum(1 for ln in use if ln.get("kind") != "branch")))   # a branch lane: 1 window of its own
    out: dict[str, list] = {}

    def one(ln: dict) -> None:
        own_db = Session(bind=db.get_bind())
        try:
            out[ln["id"]] = run_lane(own_db, r, run_id, lane=ln["id"], lane_cfg=ln, pull=pull, tell=safe_tell,
                                     windows=per, resumed=resumed, sleep=sleep, stop_at=stop_at)
        except Exception as exc:  # noqa: BLE001 - one lane failing never stops the others
            out[ln["id"]] = [{"lane": ln["id"], "error": f"{type(exc).__name__}: {str(exc)[:300]}", "jobs": []}]
        finally:
            own_db.close()
    threads = [threading.Thread(target=one, args=(ln,), daemon=True, name=f"learn-lane-{ln['id']}") for ln in use]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return [s for ln in use for s in out.get(ln["id"], [])]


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
    # one shipment type after another (oldest first within each): a login serves one job list, so a
    # mixed queue logged in again at every change of type (Step 2, 6 Dec 2026)
    cands = sorted(cands, key=lambda c: (c.get("branch") or "", c.get("module") or "Customs - IMP", c.get("mode") or "Air"))
    for c in cands:
        if not r.hsetnx(KEYS_HASH, c["job_id"], run_id):
            skipped += 1
            continue
        ln = c.get("lane") or lane                # L5: the planner routed the job to a lane
        item = {"run_id": run_id, "lane": ln, "job_id": c["job_id"], "job_no": c["job_no"],
                "mode": c.get("mode") or "Air", "module": c.get("module") or "Customs - IMP",
                "branch": c.get("branch") or "", "age_days": c.get("age_days"), "stream": c.get("stream", ""),
                "tenant_id": c.get("tenant_id"), "attempt": 1, "queued_at": now}
        r.lpush(QUEUE_KEY.format(lane=ln), _item_json(item))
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


def rest(r, job_id: str, seconds: int = REST_SECONDS, now: float | None = None) -> None:
    """Leave this job out of new runs for a while (found live 5 Dec 2026: 20 Sea Import jobs the
    ERP list did not show were picked again every 15 minutes all night, and no other job got a turn)."""
    r.zadd(REST_KEY, {job_id: (now or time.time()) + seconds})


def resting(r, now: float | None = None) -> set[str]:
    """The jobs resting now (their rest has not ended)."""
    return set(r.zrangebyscore(REST_KEY, now or time.time(), "+inf"))


def retry(r, item: dict, outcome: dict) -> bool:
    """The job failed: wait and go again, or - after MAX_TRIES - count it as failed. True = it goes again.
    A job the ERP's list does not show fails at once. A job that finally failed rests (REST_SECONDS)."""
    attempt = int(item.get("attempt") or 1)
    if attempt >= MAX_TRIES or NOT_FOUND in str(outcome.get("error") or ""):
        _done(r, item, outcome, "failed")
        rest(r, item["job_id"])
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


def mark_compare(r, job_id: str) -> None:
    """L6: this job goes to the learn stage once its FINAL file is saved - marked BEFORE the download,
    so a crash between saving the file and comparing it never loses the job."""
    r.sadd(COMPARE_KEY, job_id)


def pending_compare(r) -> list[str]:
    return sorted(r.smembers(COMPARE_KEY) or [])


def compare_done(r, job_ids: list[str]) -> None:
    if job_ids:
        r.srem(COMPARE_KEY, *job_ids)


def still_queued(r, job_id: str) -> bool:
    """Is the job waiting / running / retrying in some run (its download may still come)?"""
    return r.hget(KEYS_HASH, job_id) is not None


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


def run_lane(db, r, run_id: str, *, lane: str = DEFAULT_LANE, pull=None, tell=lambda _p: None,
             sleep=time.sleep, windows: int = 1, resumed: bool = False, lane_cfg: dict | None = None,
             stop_at: float | None = None) -> list[dict]:
    """Download this lane's items: one login per session, `windows` browser windows on it (L3).
    Ends when the lane's list is empty and no retry of this run is due soon, or the ERP visit has to
    stop. Returns one entry per login session, in the shape the run report always used ("pulls").
    Our OWN lane (the spare user, used by nobody else) always answers "logged in from another web
    portal - kill the other session?" with OK at login: that session is our own dead browser (user
    decision 2026-12-04 - a dead session stayed alive for hours and blocked every login).
    lane_cfg (L5): the lane with its login; a BORROWED lane logs in with its own user, NEVER answers
    that question with OK, and stops taking jobs when its hours end.
    stop_at (epoch seconds): a night run stops taking jobs then (the end of the learning hours); the
    jobs left wait for the next night."""
    borrowed = bool(lane_cfg) and lane_cfg.get("kind") == "borrowed"
    branch_lane = bool(lane_cfg) and lane_cfg.get("kind") == "branch"
    held_slot: list = []                           # a branch lane's tab slot while a session runs
    if branch_lane:
        windows = 1                                # one tab on a login that ERP submissions share
    login = ({"url": lane_cfg["url"], "user": lane_cfg["user"], "password": lane_cfg["password"],
              "branch": lane_cfg["branch"], "lock_key": lane} if borrowed else {})

    def still_open() -> bool:
        if stop_at is not None and time.time() >= stop_at:
            return False
        if branch_lane:                            # submissions always come first
            return not held_slot or _branch_quiet(lane_cfg["bs_id"], lane_cfg["max_tabs"], held_slot[0][1])
        return not borrowed or lane_open(lane_cfg)
    if pull is None:
        from app.core.erp_final_pull import run_final_pull as pull
    sessions: list[dict] = []
    login_failures = 0
    lock = threading.Lock()                        # the windows call next_job / on_job_done at once
    while True:
        if not still_open():
            break                                  # a borrowed lane's hours are over: its jobs wait for the next run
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
        module = first.get("module") or "Customs - IMP"          # import or export job list
        jbranch = item_branch(first)                              # the login's branch (its list shows only that branch)
        held = [first]
        served = [0]
        handed: list[dict] = []

        def next_job(mode=mode, held=held, served=served, handed=handed):
            with lock:
                return _next(mode, held, served, handed)

        def _next(mode, held, served, handed, module=module, jbranch=jbranch):
            if held:
                it = held.pop()
            else:
                if served[0] >= LOGIN_MAX_JOBS or not still_open():
                    return None
                it = reserve(r, lane)
                if it is None:
                    return None
                if ((it.get("mode") or "Air") != mode or (it.get("module") or "Customs - IMP") != module
                        or item_branch(it) != jbranch):
                    # another mode, job list (import / export) or branch logs in on its own
                    unreserve(r, it)
                    return None
            served[0] += 1
            handed.append(it)
            mark_compare(r, it["job_id"])
            c = counts(r, run_id)
            tell({"step": "download", "job": it["job_no"], "done": c["done"] + c["failed"], "total": c["total"]})
            return {"job_no": it["job_no"], "age_days": it.get("age_days"), "_item": it}

        def on_job_done(job: dict, jr: dict) -> None:
            with lock:
                _done_one(job, jr)

        def _done_one(job: dict, jr: dict) -> None:
            it = job["_item"]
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
        extra: dict = {}
        name = branch_name(jbranch, db) if jbranch and not branch_lane else ""
        if borrowed:
            login = {**login, "branch": lane_cfg.get("branch") or name}
        elif name:
            extra = {"branch": name}               # log in to the jobs' own branch
        if branch_lane:
            from app.core import branch_sessions as bsm
            from app.core.erp_session import _drop

            slot = _branch_slot(lane_cfg["bs_id"], lane_cfg["max_tabs"])
            state, burl = bsm.live_state(lane_cfg["bs_id"], lane_cfg.get("bs_branch")) if slot else (None, None)
            if slot is None or state is None:
                if slot is not None:
                    _drop(slot[0])
                unreserve(r, first)                # the login is busy or not live: its jobs wait
                break
            held_slot.append(slot)
            extra = {"branch_session": {"state": state, "url": burl}}
        tell({"step": "login", "windows": n, **{k: v for k, v in counts(r, run_id).items() if k == "total"}})
        try:
            rep = pull(db, mode=mode, module=module, discover=False, accept_portal_prompt=not (borrowed or branch_lane),
                       next_job=next_job, on_job_done=on_job_done, windows=n,
                       end_other_session=not (borrowed or branch_lane), **login, **extra)
        except Exception as exc:  # noqa: BLE001 - e.g. no login set: the run reports it
            rep = {"error": f"{type(exc).__name__}: {str(exc)[:300]}", "jobs": []}
        finally:
            if held_slot:
                from app.core.erp_session import _drop

                _drop(held_slot.pop()[0])
        if branch_lane and "SESSION_LOST" in (rep.get("error") or ""):
            from app.core import branch_sessions as bsm

            bsm.report_lost(lane_cfg["bs_id"])     # the keeper logs in again; learning leaves this login
        for it in held:                            # the session ended before its first job ran
            unreserve(r, it)
        sessions.append({"lane": lane, "mode": mode, "run_id": rep.get("run_id"), "error": rep.get("error", ""), "windows": n,
                         **({"ended_other_session": True} if rep.get("session_ended") else {}),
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
