"""L2 learning queue: one Redis item per job, oldest first, never queued twice, a failed job goes
again (3 tries), a restart puts reserved jobs back first and the run resumes, Redis down = learning
waits, and with the classic engine nothing changes. The ERP visit is a fake: no browser here."""
import fnmatch
import json

import pytest

from app.core import erp_learning as el
from app.core import erp_learning_queue as lq
from app.core.config import get_settings
from app.models.erp_learning import ErpJobSnapshot
from tests.test_erp_learning import _due_job, _learning_on


class FakeRedis:
    def __init__(self):
        self.lists, self.hashes, self.zsets, self.strings, self.sets = {}, {}, {}, {}, {}

    # lists
    def lpush(self, k, v):
        self.lists.setdefault(k, []).insert(0, v)

    def rpush(self, k, v):
        self.lists.setdefault(k, []).append(v)

    def rpop(self, k):
        items = self.lists.get(k) or []
        return items.pop() if items else None

    def rpoplpush(self, src, dst):
        v = self.rpop(src)
        if v is not None:
            self.lpush(dst, v)
        return v

    def lrem(self, k, n, v):
        if v in self.lists.get(k, []):
            self.lists[k].remove(v)

    def llen(self, k):
        return len(self.lists.get(k, []))

    def lrange(self, k, a, b):
        items = self.lists.get(k, [])
        return list(items[a:] if b == -1 else items[a:b + 1])

    # hashes
    def hsetnx(self, h, k, v):
        d = self.hashes.setdefault(h, {})
        if k in d:
            return 0
        d[k] = str(v)
        return 1

    def hset(self, h, k, v):
        self.hashes.setdefault(h, {})[k] = str(v)

    def hget(self, h, k):
        return self.hashes.get(h, {}).get(k)

    # sets
    def sadd(self, k, *vs):
        st = self.sets.setdefault(k, set())
        n = len(st)
        st.update(vs)
        return len(st) - n

    def srem(self, k, *vs):
        st = self.sets.get(k, set())
        n = len(st)
        st.difference_update(vs)
        return n - len(st)

    def smembers(self, k):
        return set(self.sets.get(k, set()))

    def hgetall(self, h):
        return dict(self.hashes.get(h, {}))

    def hdel(self, h, k):
        self.hashes.get(h, {}).pop(k, None)

    def hincrby(self, h, k, n):
        d = self.hashes.setdefault(h, {})
        d[k] = str(int(d.get(k) or 0) + n)

    # sorted set
    def zadd(self, k, mapping):
        self.zsets.setdefault(k, {}).update(mapping)

    def zrem(self, k, v):
        return 1 if self.zsets.get(k, {}).pop(v, None) is not None else 0

    def zcard(self, k):
        return len(self.zsets.get(k, {}))

    def zrangebyscore(self, k, lo, hi, withscores=False):
        hi = float("inf") if hi == "+inf" else hi
        out = sorted(((v, s) for v, s in self.zsets.get(k, {}).items() if lo <= s <= hi), key=lambda x: x[1])
        return out if withscores else [v for v, _ in out]

    # strings / keys
    def set(self, k, v, ex=None):
        self.strings[k] = v

    def delete(self, *ks):
        n = 0
        for k in ks:
            for store in (self.strings, self.lists, self.hashes, self.zsets, self.sets):
                n += store.pop(k, None) is not None
        return n

    def get(self, k):
        return self.strings.get(k)

    def expire(self, k, s):
        return True

    def scan_iter(self, match="*", count=None):
        keys = [k for k, v in self.lists.items() if v]
        return [k for k in keys if fnmatch.fnmatch(k, match)]


def _cands(*nos):
    return [{"job_id": f"j-{n}", "job_no": n, "mode": "Air", "age_days": 5, "stream": "Air Import"} for n in nos]


def test_plan_queues_each_job_once_oldest_first():
    r = FakeRedis()
    assert lq.plan(r, "run1", _cands("A", "B")) == {"queued": 2, "skipped": 0}
    assert lq.plan(r, "run2", _cands("B", "C")) == {"queued": 1, "skipped": 1}   # B is already waiting
    first = lq.reserve(r)
    assert first["job_no"] == "A" and r.llen("learn:processing:default") == 1
    lq.finish(r, first, {"ok": True})
    assert lq.counts(r, "run1") == {"total": 2, "done": 1, "failed": 0}
    assert "j-A" not in r.hashes[lq.KEYS_HASH] and lq.results(r, "run1")[0]["job_no"] == "A"
    assert r.llen("learn:processing:default") == 0


def test_a_failed_job_goes_again_then_counts_as_failed(monkeypatch):
    monkeypatch.setattr(lq, "RETRY_AFTER", (0, 0))
    r = FakeRedis()
    lq.plan(r, "run1", _cands("A"))
    it = lq.reserve(r)
    assert lq.retry(r, it, {"error": "timeout"}) is True
    assert lq.next_retry_at(r, "run1") is not None
    again = lq.reserve(r)                                                     # due at once: taken next
    assert again["job_no"] == "A" and again["attempt"] == 2 and again["last_error"] == "timeout"
    assert lq.retry(r, again, {"error": "x"}) is True
    third = lq.reserve(r)
    assert lq.retry(r, third, {"error": "x"}) is False                       # MAX_TRIES
    assert lq.counts(r, "run1")["failed"] == 1 and lq.reserve(r) is None


def test_a_restart_puts_reserved_jobs_back_first():
    r = FakeRedis()
    lq.plan(r, "run1", _cands("A", "B", "C"))
    lq.reserve(r)                                                             # A was being downloaded
    assert lq.requeue_orphans(r) == 1
    assert [lq.reserve(r)["job_no"] for _ in range(3)] == ["A", "B", "C"]     # A first, not counted as a try


def test_the_end_of_a_run_drops_what_is_left():
    r = FakeRedis()
    lq.plan(r, "run1", _cands("A", "B"))
    lq.plan(r, "run2", _cands("C"))
    assert lq.clear_run(r, "run1") == 2
    assert lq.reserve(r)["job_no"] == "C" and "j-A" not in r.hashes[lq.KEYS_HASH]


def _fake_pull(results_by_job, calls):
    """An ERP visit: takes jobs from next_job until it says no more, reports each one."""
    def pull(db, *, mode, discover, accept_portal_prompt, next_job, on_job_done, windows=1, end_other_session=False, module="Customs - IMP", branch=""):
        calls.append(mode)
        out = []
        while (job := next_job()) is not None:
            ok = results_by_job[job["job_no"]].pop(0)
            jr = {"job_no": job["job_no"], "error": "" if ok else "Timeout 30000ms exceeded",
                  "download": {"saved": "f.xlsx"} if ok else {}, "final": {"snapshot_id": "s"} if ok else {},
                  "timing": {"total": 12.0}}
            out.append(jr)
            on_job_done(job, jr)
        return {"run_id": "p", "error": "", "jobs": out}
    return pull


def test_a_lane_downloads_in_one_login_and_tries_a_failed_job_again(monkeypatch):
    monkeypatch.setattr(lq, "RETRY_AFTER", (0, 0))
    r = FakeRedis()
    lq.plan(r, "run1", _cands("A", "B"))
    calls, told = [], []
    pull = _fake_pull({"A": [True], "B": [False, True]}, calls)
    sessions = lq.run_lane(None, r, "run1", pull=pull, tell=told.append, sleep=lambda s: None)
    assert calls == ["Air"]                                                   # B's retry was in the same login
    assert lq.counts(r, "run1") == {"total": 2, "done": 2, "failed": 0}
    assert [j["job_no"] for j in sessions[0]["jobs"]] == ["A", "B", "B"]
    lasts = [t["last"] for t in told if t.get("last")]
    assert lasts[1]["ok"] is False and "try again" in lasts[1]["error"] and lasts[2]["ok"] is True


def test_a_failed_login_leaves_the_job_and_stops_after_two_tries():
    r = FakeRedis()
    lq.plan(r, "run1", _cands("A"))
    calls = []

    def pull(db, **kw):
        calls.append(1)
        return {"run_id": "p", "error": "Login failed: wrong password", "jobs": []}
    lq.run_lane(None, r, "run1", pull=pull, sleep=lambda s: None)
    assert len(calls) == 2 and r.llen("learn:queue:default") == 1             # A waits, never lost
    assert r.llen("learn:processing:default") == 0


def test_our_own_lane_always_ends_its_dead_session_at_login():
    """The spare user is ours alone: "kill the other session?" is always OK on our lane (2026-12-04)."""
    r = FakeRedis()
    lq.plan(r, "run1", _cands("A"))
    seen = []

    def pull(db, **kw):
        seen.append(kw["end_other_session"])
        while (job := kw["next_job"]()) is not None:
            kw["on_job_done"](job, {"job_no": job["job_no"], "error": "", "download": {"saved": "f"}, "final": {}})
        return {"run_id": "p", "error": "", "jobs": [], "session_ended": "kill the other session?"}
    out = lq.run_lane(None, r, "run1", pull=pull, sleep=lambda s: None)            # a fresh run too
    assert seen == [True] and out[0]["ended_other_session"] is True


def _setup_run(db, tmp_path, monkeypatch, session_factory):
    _learning_on(db)
    monkeypatch.setattr(get_settings(), "uploads_dir", str(tmp_path))
    job = _due_job(db, days_ago=3)
    real = el.record_sent
    monkeypatch.setattr(el, "record_sent", lambda d, jid, **kw: real(d, jid, session_factory=session_factory, **kw))
    return job


def _queue_pull(job):
    def pull(db, *, mode, discover, accept_portal_prompt, next_job, on_job_done, windows=1, end_other_session=False, module="Customs - IMP", branch=""):
        out = []
        while (j := next_job()) is not None:
            snap = ErpJobSnapshot(tenant_id=job.tenant_id, job_id=job.id, kind="final", erp_name="Live IMPEX Pro",
                                  fields={"job": {"Invoice Number": "INV-78"}, "lines": {}, "erp_only": {}})
            db.add(snap)
            db.commit()
            jr = {"job_no": j["job_no"], "error": "", "download": {"saved": "f.xlsx"},
                  "final": {"snapshot_id": snap.id}, "timing": {"total": 14.0}}
            out.append(jr)
            on_job_done(j, jr)
        return {"run_id": "p", "error": "", "jobs": out}
    return pull


def test_a_queue_run_downloads_compares_and_keeps_the_report_shape(db_session, session_factory, tmp_path, monkeypatch):
    job = _setup_run(db_session, tmp_path, monkeypatch, session_factory)
    r = FakeRedis()
    out = el.run_shadow(db_session, any_time=True, run_id="run-q1", queue_client=r, pull=_queue_pull(job))
    assert out["engine"] == "queue" and out["queue"]["done"] == 1 and not out["queue"]["resumed"]
    assert out["pulls"][0]["jobs"][0]["timing"]["total"] == 14.0
    assert out["compared"]["jobs"] == 1 and len(out["due"]) == 1
    assert r.llen("learn:queue:default") == 0 and not r.hashes.get(lq.KEYS_HASH)


def test_a_resumed_run_goes_on_from_its_plan(db_session, session_factory, tmp_path, monkeypatch):
    job = _setup_run(db_session, tmp_path, monkeypatch, session_factory)
    r = FakeRedis()
    cands = el.shadow_candidates(db_session, limit=5)
    el.record_sent(db_session, cands[0]["job_id"])                            # done before queueing, as a run does
    lq.plan(r, "run-q2", cands)
    lq.reserve(r)                                                             # the restart cut it off here
    lq.requeue_orphans(r)
    out = el.run_shadow(db_session, any_time=True, run_id="run-q2", queue_client=r, pull=_queue_pull(job))
    assert out["queue"]["resumed"] is True and out["queue"]["done"] == 1 and out["compared"]["jobs"] == 1


def test_a_resumed_run_respects_the_learning_switch(db_session, session_factory, tmp_path, monkeypatch):
    _setup_run(db_session, tmp_path, monkeypatch, session_factory)
    r = FakeRedis()
    lq.plan(r, "run-q3", el.shadow_candidates(db_session, limit=5))
    _learning_on(db_session, False)
    out = el.run_shadow(db_session, any_time=True, run_id="run-q3", queue_client=r, pull=lambda *a, **k: 1 / 0)
    assert out["skipped"].startswith("learning is switched off") and r.llen("learn:queue:default") == 0


def test_redis_down_means_learning_waits(db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "erp_learning_engine", "queue")
    monkeypatch.setattr(lq, "_client", lambda: None)
    out = el.run_shadow(db_session, any_time=True, even_if_off=True, run_id="run-q4", pull=lambda *a, **k: 1 / 0)
    assert "not reachable" in out["skipped"]


def test_classic_engine_is_unchanged(db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "erp_learning_engine", "classic")
    monkeypatch.setattr(lq, "_client", lambda: pytest.fail("classic must not touch Redis"))
    assert not lq.enabled()
    _learning_on(db_session)
    _due_job(db_session, days_ago=3)
    out = el.run_shadow(db_session, any_time=True, dry_run=True, run_id="run-c1")
    assert out["dry_run"] and "engine" not in out


def test_a_restart_resumes_a_queue_run_and_closes_a_stuck_pull(db_session, monkeypatch):
    from app.core import erp_learning_scheduler as sched
    from app.models.erp_learning import ErpLearningRun

    db_session.query(ErpLearningRun).filter(ErpLearningRun.kind.in_(("shadow", "pull"))).delete()
    q = ErpLearningRun(kind="shadow", status="running", counts={}, report={"trigger": "night", "engine": "queue"})
    c = ErpLearningRun(kind="shadow", status="running", counts={}, report={"trigger": "manual", "engine": "classic"})
    p = ErpLearningRun(kind="pull", status="running", counts={}, report={})
    db_session.add_all([q, c, p])
    db_session.commit()
    monkeypatch.setattr(lq, "requeue_orphans", lambda r=None: 0)
    sched._fail_interrupted(db_session)
    db_session.refresh(q), db_session.refresh(c), db_session.refresh(p)
    assert q.status == "requested" and q.report["resumed"] == 1
    assert c.status == "failed" and p.status == "failed"
    calls = []
    assert sched.tick(db_session, execute=lambda rid, **kw: calls.append(kw)) == "resumed"
    assert calls == [{"manual": False, "limit": None, "stream": ""}]          # a night run stays a night run
    db_session.query(ErpLearningRun).filter(ErpLearningRun.id.in_([q.id, c.id, p.id])).delete()
    db_session.commit()


def test_platform_settings_shows_the_learning_queue(monkeypatch):
    from app.core import queue_status

    r = FakeRedis()
    lq.plan(r, "run1", _cands("A"))
    r.llen = lambda k: len(r.lists.get(k, []))
    r.lindex = lambda k, i: (r.lists.get(k) or [None])[i]
    monkeypatch.setattr(queue_status, "_client", lambda: r)
    snap = queue_status.snapshot()
    learn = next(q for q in snap["queues"] if q["name"] == "learn")
    assert learn["label"] == "Learning (ERP)" and learn["waiting"] == 1 and learn["stale"] is False
    assert not any("Learning" in w for w in snap["warnings"])
    json.dumps(snap)


def _sched(db, value):
    from app.core.system_settings import get_system_settings

    get_system_settings(db).erp_learning_schedule = value
    db.commit()


def test_how_many_windows(db_session, monkeypatch):
    from datetime import datetime, timezone

    from app.core import erp_redis_queue

    night = datetime(2026, 12, 4, 17, 0, tzinfo=timezone.utc)                # 22:30 India time
    day = datetime(2026, 12, 4, 6, 0, tzinfo=timezone.utc)                   # 11:30
    monkeypatch.setattr(erp_redis_queue, "queue_depth", lambda: {"waiting": 0})
    _sched(db_session, None)
    assert lq.lane_windows(db_session, night) == (3, "the setting")          # default 3
    assert lq.lane_windows(db_session, day) == (2, "daytime")
    _sched(db_session, {"windows": 9})
    assert lq.lane_windows(db_session, night)[0] == 4                        # the server's cap
    monkeypatch.setattr(erp_redis_queue, "queue_depth", lambda: {"waiting": 2})
    assert lq.lane_windows(db_session, night) == (1, "ERP submissions are waiting")
    _sched(db_session, None)


def test_never_more_windows_than_jobs():
    r = FakeRedis()
    lq.plan(r, "run1", _cands("A", "B"))
    seen = []

    def pull(db, *, mode, discover, accept_portal_prompt, next_job, on_job_done, windows=1, end_other_session=False, module="Customs - IMP", branch=""):
        seen.append(windows)
        while (j := next_job()) is not None:
            on_job_done(j, {"job_no": j["job_no"], "error": "", "download": {"saved": "f"}, "final": {}, "timing": {}})
        return {"run_id": "p", "error": "", "jobs": []}
    lq.run_lane(None, r, "run1", pull=pull, windows=3, sleep=lambda s: None)
    assert seen == [2]


def test_the_download_must_be_the_windows_own_job():
    from app.core.erp_final_pull import same_job

    assert same_job("BLR/AI/3798/26-27", "blr/ai/3798/26-27 ")
    assert same_job("3798", "BLR/AI/3798/26-27")
    assert not same_job("BLR/AI/3818/26-27", "BLR/AI/3798/26-27")
    assert not same_job("", "BLR/AI/3798/26-27") and not same_job("37", "BLR/AI/3798/26-27")


def test_windows_and_daytime_switch_in_the_schedule(client, db_session, monkeypatch):
    from app.core import erp_learning
    from app.models.user import SUPER_ADMIN
    from tests.conftest import login, make_user

    _sched(db_session, None)
    make_user(db_session, role=SUPER_ADMIN, email="sa-windows@x.com")
    login(client, "sa-windows@x.com")
    body = {"from_hour": 20, "to_hour": 8, "every_minutes": 60, "batch": 5, "streams": {"Air Import": 2}}
    assert client.put("/api/v1/skills/learning/schedule", json={**body, "windows": 5}).status_code == 400
    out = client.put("/api/v1/skills/learning/schedule", json={**body, "windows": 2, "daytime_run_now": False}).json()
    assert out["windows"] == 2 and out["daytime_run_now"] is False
    monkeypatch.setattr(erp_learning, "in_erp_visiting_hours", lambda now=None, db=None: False)
    r = client.post("/api/v1/skills/learning/run-now", json={"limit": 1})
    assert r.status_code == 409 and "switched off" in r.json()["detail"]
    _sched(db_session, None)


def test_a_job_not_in_the_erp_list_fails_at_once_and_rests():
    """Found live 5 Dec 2026: Sea Import jobs the ERP list did not show were tried again every run."""
    r = FakeRedis()
    lq.plan(r, "run1", _cands("A", "B"))
    it = lq.reserve(r)
    assert lq.retry(r, it, {"error": "LookupError: the job is not in the list"}) is False   # no second try
    assert lq.counts(r, "run1")["failed"] == 1
    assert lq.resting(r) == {it["job_id"]}
    assert lq.resting(r, now=lq.time.time() + lq.REST_SECONDS + 1) == set()                # a day later it may go again


def test_a_job_that_failed_three_times_rests_too(monkeypatch):
    monkeypatch.setattr(lq, "RETRY_AFTER", (0, 0))
    r = FakeRedis()
    lq.plan(r, "run1", _cands("A"))
    for _ in range(3):
        it = lq.reserve(r)
        lq.retry(r, it, {"error": "timeout"})
    assert lq.resting(r) == {it["job_id"]}


def test_the_plan_groups_jobs_by_shipment_type_so_one_login_serves_each():
    """Step 2: a mixed queue logged in again at every change of type."""
    r = FakeRedis()
    cands = [{"job_id": "1", "job_no": "SI-1", "mode": "Sea", "module": "Customs - IMP", "age_days": 9},
             {"job_id": "2", "job_no": "AI-1", "mode": "Air", "module": "Customs - IMP", "age_days": 8},
             {"job_id": "3", "job_no": "SE-1", "mode": "Sea", "module": "Customs - EXP", "age_days": 7},
             {"job_id": "4", "job_no": "SI-2", "mode": "Sea", "module": "Customs - IMP", "age_days": 6},
             {"job_id": "5", "job_no": "AI-2", "mode": "Air", "module": "Customs - IMP", "age_days": 5}]
    lq.plan(r, "run1", cands)
    order = []
    while (it := lq.reserve(r)) is not None:
        order.append(it["job_no"])
    assert order == ["SE-1", "AI-1", "AI-2", "SI-1", "SI-2"]        # each type together, oldest first inside


def test_a_night_run_stops_taking_jobs_when_the_hours_end():
    r = FakeRedis()
    lq.plan(r, "run1", _cands("A", "B"))
    calls = []
    sessions = lq.run_lane(None, r, "run1", pull=_fake_pull({"A": [True], "B": [True]}, calls),
                           sleep=lambda s: None, stop_at=lq.time.time() - 1)
    assert sessions == [] and calls == []                           # past the end: nothing taken


def _branch_lane(bs_id="bs1", tabs=3):
    return {"id": "branch-bs1", "kind": "branch", "label": "Branch login Chennai", "branch": "MAA",
            "bs_id": bs_id, "max_tabs": tabs, "hours": "", "weekdays": [], "why_not": ""}


def test_a_branch_lane_uses_the_saved_session_never_logs_in_and_gives_the_tab_back(monkeypatch, tmp_path):
    """Step 4: a branch login kept on for ERP submissions downloads from its saved session."""
    from app.core import branch_sessions as bsm

    monkeypatch.setattr(bsm, "_dir", lambda: tmp_path)
    monkeypatch.setattr(bsm, "live_state", lambda bs_id, branch=None: ({"cookies": []}, "https://erp/home"))
    monkeypatch.setattr(lq, "_branch_quiet", lambda *a: True)
    r = FakeRedis()
    lq.plan(r, "run1", [{**c, "lane": "branch-bs1"} for c in _cands("MAA/AI/1/26-27")])
    seen = {}

    def pull(db, **kw):
        seen.update(kw)
        it = kw["next_job"]()
        kw["on_job_done"](it, {"job_no": it["job_no"], "error": "", "download": {"saved": True}, "final": {}})
        return {"run_id": "p", "error": "", "jobs": [{"job_no": it["job_no"], "error": ""}]}
    lq.run_lane(None, r, "run1", lane="branch-bs1", lane_cfg=_branch_lane(), pull=pull, sleep=lambda s: None)
    assert seen["branch_session"]["state"] == {"cookies": []} and "user" not in seen
    assert seen["accept_portal_prompt"] is False and seen["end_other_session"] is False and seen["windows"] == 1
    assert lq.counts(r, "run1")["done"] == 1
    assert lq._branch_slot("bs1", 3) is not None                          # the tab was given back


def test_a_branch_lane_waits_while_a_submission_uses_the_login(monkeypatch, tmp_path):
    from app.core import branch_sessions as bsm
    from app.core.erp_session import _drop, _take

    monkeypatch.setattr(bsm, "_dir", lambda: tmp_path)
    monkeypatch.setattr(bsm, "live_state", lambda bs_id, branch=None: ({"cookies": []}, "https://erp/home"))
    busy = _take(str(tmp_path / "branch_bs1.tab1.lock"), wait_seconds=0)     # a submission holds a tab
    r = FakeRedis()
    lq.plan(r, "run1", [{**c, "lane": "branch-bs1"} for c in _cands("MAA/AI/1/26-27")])
    calls = []
    lq.run_lane(None, r, "run1", lane="branch-bs1", lane_cfg=_branch_lane(), pull=lambda db, **kw: calls.append(kw),
                sleep=lambda s: None)
    assert calls == []                                                     # nothing ran on the busy login
    assert lq.reserve(r, "branch-bs1") is not None                          # the job is still waiting
    _drop(busy)
    assert lq._branch_slot("bs1", 1) is None                               # one tab only: never used


def test_branch_lanes_come_from_the_enabled_branch_logins_only_when_switched_on(db_session):
    from app.core.system_settings import get_system_settings
    from app.models.erp_branch_session import ErpBranchSession
    from tests.conftest import make_tenant

    from app.models.erp_script import ErpScript

    t = make_tenant(db_session)
    script = ErpScript(tenant_id=t.id, name="SOFTLINK", url="https://erp.example", status="ready")
    db_session.add(script)
    db_session.commit()
    base = {"tenant_id": t.id, "enabled": True, "login_script_id": script.id}
    rows = [ErpBranchSession(**base, branch="Chennai", max_tabs=3), ErpBranchSession(**base, branch="Cochin", max_tabs=3),
            ErpBranchSession(**base, branch="Bangalore", max_tabs=1)]
    db_session.add_all(rows)
    db_session.commit()
    assert lq._branch_lane_config(db_session) == []                         # off by default
    get_system_settings(db_session).erp_learning_schedule = {"branch_lanes": True, "branch_codes": {"Cochin": "COK"}}
    db_session.commit()
    lanes = {ln["label"]: ln for ln in lq._branch_lane_config(db_session)}
    assert lanes["Branch login Chennai"]["branch"] == "MAA" and not lanes["Branch login Chennai"]["why_not"]
    assert lanes["Branch login Cochin"]["branch"] == "COK"
    assert "one tab" in lanes["Branch login Bangalore"]["why_not"]
    get_system_settings(db_session).erp_learning_schedule = None
    db_session.commit()


def test_each_branch_logs_in_to_its_own_branch(monkeypatch):
    """6 Dec 2026: the spare login stayed in its default branch (Bangalore), so no Chennai job was ever found."""
    r = FakeRedis()
    cands = [{"job_id": "1", "job_no": "MAA/AI/1/26-27", "mode": "Air", "module": "Customs - IMP", "branch": "MAA", "age_days": 9},
             {"job_id": "2", "job_no": "BLR/AI/2/26-27", "mode": "Air", "module": "Customs - IMP", "branch": "BLR", "age_days": 8},
             {"job_id": "3", "job_no": "MAA/AI/3/26-27", "mode": "Air", "module": "Customs - IMP", "branch": "MAA", "age_days": 7}]
    lq.plan(r, "run1", cands)
    logins = []

    def pull(db, **kw):
        logins.append(kw.get("branch"))
        jobs = []
        while (it := kw["next_job"]()) is not None:
            kw["on_job_done"](it, {"job_no": it["job_no"], "error": "", "download": {"saved": True}, "final": {}})
            jobs.append({"job_no": it["job_no"], "error": ""})
        return {"run_id": "p", "error": "", "jobs": jobs}
    lq.run_lane(None, r, "run1", pull=pull, sleep=lambda s: None)
    assert logins == ["Bangalore", "Chennai"]                    # one login per branch, the jobs grouped
    assert lq.counts(r, "run1")["done"] == 3
    assert lq.branch_name("MAA") == "Chennai" and lq.branch_name("MUM") == "Mumbai" and lq.branch_name("XYZ") == ""


def test_a_job_queued_without_a_branch_takes_it_from_its_job_number():
    """A run resumed after a deploy kept its queue, planned before jobs carried their branch."""
    r = FakeRedis()
    lq.plan(r, "run1", [{"job_id": "1", "job_no": "MAA/AI/1/26-27", "mode": "Air", "age_days": 3}])
    logins = []

    def pull(db, **kw):
        logins.append(kw.get("branch"))
        it = kw["next_job"]()
        kw["on_job_done"](it, {"job_no": it["job_no"], "error": "", "download": {"saved": True}, "final": {}})
        return {"run_id": "p", "error": "", "jobs": [{"job_no": it["job_no"], "error": ""}]}
    lq.run_lane(None, r, "run1", pull=pull, sleep=lambda s: None)
    assert logins == ["Chennai"]
