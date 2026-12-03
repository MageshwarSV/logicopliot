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

    get_system_settings(db).erp_learning_on = on
    db.commit()


class Fake:
    def __init__(self):
        self.calls = []

    def __call__(self, run_id, *, manual, limit):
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
    assert client.post("/api/v1/skills/learning/run-now", json={"limit": 9}).status_code == 400
    r = client.post("/api/v1/skills/learning/run-now", json={"limit": 1})
    assert r.status_code == 200 and r.json()["status"] == "requested" and r.json()["trigger"] == "manual"
    assert client.post("/api/v1/skills/learning/run-now", json={"limit": 1}).status_code == 409
    learning = client.get("/api/v1/skills/apply").json()["learning"]
    assert learning["current"]["status"] == "requested" and learning["every_minutes"] == 60
    assert client.get("/api/v1/skills/learning/runs").json()["runs"][0]["id"] == r.json()["id"]
    _clear(db_session)
