"""What starts the self-learning run: Skill Studio's Run now (even with learning off) and the night
schedule (only while learning is on, inside the hours, once per interval). The ERP visit itself is
replaced by a fake: these tests never start a browser."""
from datetime import datetime, timedelta, timezone

from app.core import erp_learning_scheduler as sched
from app.models.erp_learning import ErpLearningRun
from tests.conftest import login, make_user

NIGHT = datetime(2026, 12, 4, 17, 0, tzinfo=timezone.utc)     # 22:30 India time - inside 20-8
DAY = datetime(2026, 12, 4, 6, 0, tzinfo=timezone.utc)        # 11:30 India time


def _clear(db):
    db.query(ErpLearningRun).filter(ErpLearningRun.kind == sched.KIND).delete()
    db.commit()


def _learning(db, on):
    from app.core.system_settings import get_system_settings
    from app.models.tenant import Tenant

    get_system_settings(db).erp_learning_on = on
    if not db.query(Tenant).filter(Tenant.is_active.is_(True)).first():   # L4: a night learns for customers
        db.add(Tenant(name="Night Co", is_active=True))
    db.commit()


class Fake:
    def __init__(self):
        self.calls = []

    def __call__(self, run_id, *, manual, limit, stream=""):
        self.calls.append((manual, limit))


def test_run_now_is_started_even_with_learning_off_and_in_the_day(db_session):
    _clear(db_session)
    _learning(db_session, False)
    assert sched.request_run(db_session, limit=2, by="Senthil")["run"]["status"] == "requested"
    assert "error" in sched.request_run(db_session, limit=1, by="Senthil")         # one at a time
    fake = Fake()
    assert sched.tick(db_session, now=DAY, execute=fake) == "manual"
    assert fake.calls == [(True, 2)]
    run = db_session.query(ErpLearningRun).filter_by(kind=sched.KIND).one()
    assert run.status == "running" and run.started_at is not None
    assert sched.tick(db_session, now=DAY, execute=fake) == "busy"                 # never two at once


def test_night_schedule_only_when_on_inside_hours_and_once_per_interval(db_session):
    _clear(db_session)
    fake = Fake()
    _learning(db_session, False)
    assert sched.tick(db_session, now=NIGHT, execute=fake) == "idle"               # switched off
    _learning(db_session, True)
    assert sched.tick(db_session, now=DAY, execute=fake) == "idle"                 # daytime
    assert sched.tick(db_session, now=NIGHT, execute=fake) == "night"
    assert fake.calls == [(False, None)]
    run = db_session.query(ErpLearningRun).filter_by(kind=sched.KIND).one()
    run.status = "done"
    db_session.commit()
    assert sched.tick(db_session, now=NIGHT + timedelta(minutes=30), execute=fake) == "idle"
    assert sched.tick(db_session, now=NIGHT + timedelta(minutes=61), execute=fake) == "night"
    _learning(db_session, False)


def test_result_is_read_from_the_cli_output():
    out = 'some log line {not json}\n{\n  "due": [\n    {\n      "job_no": "BLR/AI/1"\n    }\n  ],\n  "pulls": []\n}'
    assert sched._last_json(out) == {"due": [{"job_no": "BLR/AI/1"}], "pulls": []}
    assert sched._last_json("no json here") is None
    assert sched._counts({"due": [1, 2], "pulls": [{"jobs": [{"snapshot": "s"}, {"snapshot": ""}]}],
                          "compared": {"jobs": 1}, "suggested": {"created": 0}}) == \
        {"due": 2, "pulled": 1, "compared": 1, "suggested": 0}


def test_run_now_api(client, db_session):
    from app.models.user import SUPER_ADMIN

    _clear(db_session)
    make_user(db_session, role=SUPER_ADMIN, email="sa-runnow@x.com")
    login(client, "sa-runnow@x.com")
    assert client.post("/api/v1/skills/learning/run-now", json={"limit": 501}).status_code == 400
    assert client.post("/api/v1/skills/learning/run-now", json={"limit": 5, "stream": "Air Export"}).status_code == 400
    r = client.post("/api/v1/skills/learning/run-now", json={"limit": 1})
    assert r.status_code == 200 and r.json()["status"] == "requested" and r.json()["trigger"] == "manual"
    assert client.post("/api/v1/skills/learning/run-now", json={"limit": 1}).status_code == 409
    learning = client.get("/api/v1/skills/apply").json()["learning"]
    assert learning["current"]["status"] == "requested" and learning["every_minutes"] == 60
    assert client.get("/api/v1/skills/learning/runs").json()["runs"][0]["id"] == r.json()["id"]
    el = client.get("/api/v1/skills/learning/eligible").json()
    assert "total" in el and isinstance(el["streams"], list)
    _clear(db_session)


def _schedule(db, value):
    from app.core.system_settings import get_system_settings

    get_system_settings(db).erp_learning_schedule = value
    db.commit()


def test_schedule_set_on_screen_wins_over_the_env(db_session):
    from app.core import erp_learning as el

    _schedule(db_session, None)
    sch = el.schedule(db_session)
    assert (sch["from_hour"], sch["to_hour"], sch["every_minutes"], sch["saved"]) == (20, 8, 60, False)
    _schedule(db_session, {"from_hour": 22, "to_hour": 6, "every_minutes": 30, "batch": 3, "streams": {"Air Import": 3, "Sea Import": 4}})
    sch = el.schedule(db_session)
    assert (sch["from_hour"], sch["to_hour"], sch["every_minutes"], sch["batch"]) == (22, 6, 30, 3)
    assert el.wait_days(db_session) == {"Air Import": 3, "Sea Import": 4}
    at_21 = datetime(2026, 12, 4, 15, 30, tzinfo=timezone.utc)                # 21:00 India time
    assert el.in_erp_visiting_hours(at_21) and not el.in_erp_visiting_hours(at_21, db_session)

    _clear(db_session)
    _learning(db_session, True)
    fake = Fake()
    assert sched.tick(db_session, now=NIGHT, execute=fake) == "night"          # 22:30, inside 22-6
    db_session.query(ErpLearningRun).filter_by(kind=sched.KIND).update({"status": "done"})
    db_session.commit()
    assert sched.tick(db_session, now=NIGHT + timedelta(minutes=31), execute=fake) == "night"   # every 30
    _learning(db_session, False)
    _schedule(db_session, None)
    _clear(db_session)


def test_schedule_api(client, db_session):
    from app.models.user import SUPER_ADMIN

    _schedule(db_session, None)
    make_user(db_session, role=SUPER_ADMIN, email="sa-sched@x.com")
    login(client, "sa-sched@x.com")
    body = {"from_hour": 21, "to_hour": 7, "every_minutes": 90, "batch": 4, "streams": {"Air Import": 2}}
    assert client.put("/api/v1/skills/learning/schedule", json={**body, "to_hour": 21}).status_code == 400
    assert client.put("/api/v1/skills/learning/schedule", json={**body, "streams": {"Air Import": 31}}).status_code == 400
    out = client.put("/api/v1/skills/learning/schedule", json=body).json()
    assert out["every_minutes"] == 90 and out["saved"] is True
    learning = client.get("/api/v1/skills/apply").json()["learning"]
    assert learning["hours"] == "21-7" and learning["batch"] == 4
    air = next(x for x in learning["schedule"]["available_streams"] if x["stream"] == "Air Import")
    assert air["on"] and air["supported"] and air["wait_days"] == 2
    _schedule(db_session, None)


def test_only_the_ticked_branches_are_learned(db_session):
    from app.core import erp_learning as el

    assert el.branch_of("BLR/AI/3911/26-27") == "BLR" and el.branch_of("JOB-1") == ""
    _schedule(db_session, {"streams": {"Air Import": 2}, "branches": ["blr", " "]})
    assert el.schedule(db_session)["branches"] == ["BLR"]
    _schedule(db_session, None)
    assert el.schedule(db_session)["branches"] == []


def test_jobs_sent_window_from_the_schedule():
    from app.core import erp_learning as el

    now = datetime(2026, 12, 4, 0, 0, tzinfo=timezone.utc)
    lo, hi = el.sent_window({"sent_from": "", "sent_to": ""}, now)
    assert lo == now - timedelta(days=14) and hi is None
    lo, hi = el.sent_window({"sent_from": "2026-11-01", "sent_to": "2026-11-30"}, now)
    assert lo == datetime(2026, 10, 31, 18, 30, tzinfo=timezone.utc)          # 1 Nov 00:00 India time
    assert hi == datetime(2026, 11, 30, 18, 30, tzinfo=timezone.utc)          # end of 30 Nov, India time


def test_tonight_counts_downloaded_and_failed_jobs(db_session):
    """The schedule screen shows tonight's result beside "up to N jobs a night"."""
    from datetime import datetime, timezone

    from app.api.v1.skills import _learning_tonight
    from app.models.erp_learning import ErpJobSnapshot, ErpLearningRun

    _schedule(db_session, {"from_hour": 22, "to_hour": 6, "streams": {"Air Import": 2}})
    now = datetime(2026, 12, 5, 19, 0, tzinfo=timezone.utc)                  # 00:30 India time
    db_session.add(ErpJobSnapshot(tenant_id="t", job_id="j1", kind="final", erp_job_ref="MAA/AI/1/26-27",
                                  created_at=datetime(2026, 12, 5, 18, 0, tzinfo=timezone.utc)))
    db_session.add(ErpLearningRun(kind="pull", status="done", created_at=datetime(2026, 12, 5, 18, 0, tzinfo=timezone.utc),
                                  report={"jobs": [{"job_no": "MAA/SI/9/26-27", "error": "the job is not in the list"},
                                                   {"job_no": "MAA/AI/1/26-27", "error": "timeout"}]}))
    db_session.commit()
    out = _learning_tonight(db_session, now)
    assert out["downloaded"] == 1 and out["failed"] == 1                     # AI/1 failed once, then came down
    _schedule(db_session, None)
