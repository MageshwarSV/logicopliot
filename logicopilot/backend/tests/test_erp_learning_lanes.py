"""L5 (2026-12-04): several lanes (one ERP login each) at once, jobs routed by branch, customers
taking turns; a BORROWED lane (another person's login, ERP_LEARNING_LANES) works only when Skill
Studio allows borrowing, inside its own hours, never as a branch login, and never ends a session."""
import json
from datetime import datetime, timezone

from app.core import erp_learning as el
from app.core import erp_learning_queue as lq
from app.core.config import get_settings
from tests.test_erp_learning_queue import FakeRedis

SUN_2230 = datetime(2026, 12, 6, 17, 0, tzinfo=timezone.utc)       # Sunday 22:30 India time
MON_0300 = datetime(2026, 12, 6, 21, 30, tzinfo=timezone.utc)      # Monday 03:00 = Sunday's night
TUE_2230 = datetime(2026, 12, 8, 17, 0, tzinfo=timezone.utc)
NOON = datetime(2026, 12, 6, 6, 30, tzinfo=timezone.utc)

MAA = {"id": "MAA-night", "label": "Chennai night", "branch": "maa", "user": "someone", "password": "pw",
       "hours": "21-7", "weekdays": [6]}


def _lanes(monkeypatch, *extra, branch="BLR"):
    st = get_settings()
    monkeypatch.setattr(st, "erp_learning_lanes", json.dumps(list(extra)))
    monkeypatch.setattr(st, "liveimpex_explorer_branch", branch)
    for k in ("liveimpex_explorer_url", "liveimpex_explorer_user", "liveimpex_explorer_password"):
        monkeypatch.setattr(st, k, "set")


def _sched(db, value):
    from app.core.system_settings import get_system_settings

    get_system_settings(db).erp_learning_schedule = value
    db.commit()


def test_lanes_come_from_env_and_a_broken_entry_is_left_out(monkeypatch):
    _lanes(monkeypatch, MAA, {"id": "no-password", "user": "x", "hours": "21-7"},
           {**MAA, "label": "same id again"}, {**MAA, "id": "bad-hours", "hours": "7-7"})
    cfg = lq._lane_config()
    assert [c["id"] for c in cfg] == ["default", "maa-night"]
    assert cfg[1]["kind"] == "borrowed" and cfg[1]["branch"] == "MAA" and cfg[1]["weekdays"] == [6]
    monkeypatch.setattr(get_settings(), "erp_learning_lanes", "not json")
    assert [c["id"] for c in lq._lane_config()] == ["default"]


def test_a_borrowed_lane_only_in_its_hours_and_on_its_nights(monkeypatch):
    _lanes(monkeypatch, MAA)
    maa = lq._lane_config()[1]
    assert lq.lane_open(maa, SUN_2230) and lq.lane_open(maa, MON_0300)     # Sunday's night, both sides of midnight
    assert not lq.lane_open(maa, TUE_2230)                                  # not its night
    assert not lq.lane_open(maa, NOON)                                      # not its hours
    assert lq.lane_open(lq._lane_config()[0], NOON)                         # our own lane: the run decides


def test_borrowing_needs_the_switch_and_never_takes_a_branch_login(db_session, monkeypatch):
    _lanes(monkeypatch, MAA)
    monkeypatch.setattr(lq, "_keeper_users", lambda db: set())
    try:
        _sched(db_session, None)
        assert [x["id"] for x in lq.active_lanes(db_session, SUN_2230)] == ["default"]     # off by default
        screen = {x["id"]: x for x in lq.lanes(db_session, SUN_2230)}
        assert screen["maa-night"]["why_not"] == "borrowing is off"
        assert "someone" not in json.dumps(screen) and "pw" not in json.dumps(screen)    # no login on a screen
        _sched(db_session, {"borrowed_lanes": True})
        assert [x["id"] for x in lq.active_lanes(db_session, SUN_2230)] == ["default", "maa-night"]
        assert [x["id"] for x in lq.active_lanes(db_session, TUE_2230)] == ["default"]
        monkeypatch.setattr(lq, "_keeper_users", lambda db: {"someone"})                # a branch login's user
        assert [x["id"] for x in lq.active_lanes(db_session, SUN_2230)] == ["default"]
        assert "branch login" in {x["id"]: x for x in lq.lanes(db_session, SUN_2230)}["maa-night"]["why_not"]
    finally:
        _sched(db_session, None)


def test_jobs_go_to_the_lane_of_their_branch(monkeypatch):
    _lanes(monkeypatch, MAA, {**MAA, "id": "maa-2"})
    use = lq._lane_config()
    cands = [{"job_id": n, "job_no": n} for n in ("BLR/AI/1/26-27", "MAA/AI/2/26-27", "MAA/AI/3/26-27", "CHN/AI/4/26-27")]
    routed, none = lq.route(cands, use)
    assert {c["job_no"]: c["lane"] for c in routed} == {"BLR/AI/1/26-27": "default", "MAA/AI/2/26-27": "maa-night",
                                                        "MAA/AI/3/26-27": "maa-2"}     # two MAA lanes take turns
    assert none == ["CHN/AI/4/26-27"]                                                 # no login for that branch
    _lanes(monkeypatch, branch="")                                                   # our lane with no branch: any
    assert lq.route(cands, lq._lane_config())[1] == []


def test_customers_take_turns():
    c = [{"job_no": f"{t}{i}", "tenant_id": t, "age_days": age} for t, i, age in
         (("A", 1, 9), ("A", 2, 8), ("A", 3, 7), ("B", 1, 5), ("C", 1, 6))]
    assert [x["job_no"] for x in el.fair_share(c)] == ["A1", "C1", "B1", "A2", "A3"]


def test_two_lanes_at_once_each_with_its_own_login(db_session, monkeypatch):
    _lanes(monkeypatch, MAA)
    monkeypatch.setattr(lq, "lane_open", lambda lane, now=None: True)                 # inside its hours
    r = FakeRedis()
    use = lq._lane_config()
    routed, _ = lq.route([{"job_id": "j1", "job_no": "BLR/AI/1/26-27", "mode": "Air", "age_days": 5},
                          {"job_id": "j2", "job_no": "MAA/AI/2/26-27", "mode": "Air", "age_days": 5}], use)
    lq.plan(r, "run1", routed)
    calls = {}

    def pull(db, **kw):
        job = kw["next_job"]()
        calls[job["job_no"]] = {k: kw.get(k) for k in ("user", "password", "lock_key", "accept_portal_prompt",
                                                       "end_other_session", "windows")}
        kw["on_job_done"](job, {"job_no": job["job_no"], "error": "", "download": {"saved": "f"}, "final": {}})
        assert kw["next_job"]() is None
        return {"run_id": "p", "error": "", "jobs": []}
    sessions = lq.run_lanes(db_session, r, "run1", use, pull=pull, windows=4, sleep=lambda s: None)
    assert sorted(s["lane"] for s in sessions) == ["default", "maa-night"]
    assert lq.counts(r, "run1")["done"] == 2
    own, borrowed = calls["BLR/AI/1/26-27"], calls["MAA/AI/2/26-27"]
    assert own["user"] is None and own["accept_portal_prompt"] is True and own["lock_key"] is None
    assert own["end_other_session"] is True                                          # our own spare user: always
    assert borrowed["user"] == "someone" and borrowed["lock_key"] == "maa-night"
    assert borrowed["accept_portal_prompt"] is False and borrowed["end_other_session"] is False   # never ends a session
    assert own["windows"] == borrowed["windows"] == 1                                 # the windows are shared


def test_a_borrowed_lane_stops_when_its_hours_end(monkeypatch):
    _lanes(monkeypatch, MAA)
    maa = lq._lane_config()[1]
    r = FakeRedis()
    lq.plan(r, "run1", [{"job_id": f"j{i}", "job_no": f"MAA/AI/{i}/26-27", "mode": "Air", "age_days": 5,
                         "lane": "maa-night"} for i in range(3)])
    clock = {"open": True}
    monkeypatch.setattr(lq, "lane_open", lambda lane, now=None: clock["open"])
    done = []

    def pull(db, **kw):
        while (job := kw["next_job"]()) is not None:
            done.append(job["job_no"])
            kw["on_job_done"](job, {"job_no": job["job_no"], "error": "", "download": {"saved": "f"}, "final": {}})
            clock["open"] = False                                                       # 07:00 - its hours are over
        return {"run_id": "p", "error": "", "jobs": []}
    lq.run_lane(None, r, "run1", lane="maa-night", lane_cfg=maa, pull=pull, sleep=lambda s: None)
    assert len(done) == 1 and r.llen("learn:queue:maa-night") == 2                    # the rest wait for the next run
    resumed = lq.run_lane(None, r, "run1", lane="maa-night", lane_cfg=maa, pull=pull, sleep=lambda s: None, resumed=True)
    assert resumed == []                                                              # closed: no login at all
