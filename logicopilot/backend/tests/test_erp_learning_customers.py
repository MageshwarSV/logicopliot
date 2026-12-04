"""L4 (2026-12-04): learning per customer - every night, once a week on its own night, or off - and
"since the last run": each customer looks back to its newest FINAL data (14 to 45 days)."""
from datetime import datetime, timedelta, timezone

from app.core import erp_learning as el
from app.core import erp_learning_queue as lq
from app.models.erp_learning import ErpJobSnapshot
from app.models.tenant import Tenant
from tests.test_erp_learning import _due_job

SUN_NIGHT = datetime(2026, 12, 6, 16, 0, tzinfo=timezone.utc)      # Sunday 21:30 India time
MON_EARLY = datetime(2026, 12, 6, 22, 0, tzinfo=timezone.utc)      # Monday 03:30 India time - still Sunday's night
TUE_NIGHT = datetime(2026, 12, 8, 16, 0, tzinfo=timezone.utc)      # Tuesday 21:30 India time


def _sched(db, value):
    from app.core.system_settings import get_system_settings

    get_system_settings(db).erp_learning_schedule = value
    db.commit()


def _only(db, keep):
    """Only these customers are active (the shared test database may hold others)."""
    for t in db.query(Tenant).all():
        t.is_active = t.id in keep
    db.commit()


def test_the_night_belongs_to_its_evening():
    sch = el.schedule()
    assert el.night_of(SUN_NIGHT, sch).weekday() == 6
    assert el.night_of(MON_EARLY, sch).weekday() == 6                 # 03:30 Monday = Sunday's night
    assert el.night_of(TUE_NIGHT, sch).weekday() == 1


def test_daily_weekly_and_off_customers(db_session):
    a = _due_job(db_session, days_ago=3, ref="BLR/AI/5001/26-27")
    b = _due_job(db_session, days_ago=3, ref="BLR/AI/5002/26-27")
    c = _due_job(db_session, days_ago=3, ref="BLR/AI/5003/26-27")
    _only(db_session, {a.tenant_id, b.tenant_id, c.tenant_id})
    try:
        _sched(db_session, None)                                       # never saved: every customer daily
        assert set(el.due_customers(db_session, TUE_NIGHT)) == {a.tenant_id, b.tenant_id, c.tenant_id}
        _sched(db_session, {"customers": {a.tenant_id: {"cadence": "daily"},
                                          b.tenant_id: {"cadence": "weekly", "weekday": 6}}})   # c left out = off
        assert el.due_customers(db_session, TUE_NIGHT) == [a.tenant_id]
        assert set(el.due_customers(db_session, SUN_NIGHT)) == {a.tenant_id, b.tenant_id}
        assert set(el.due_customers(db_session, MON_EARLY)) == {a.tenant_id, b.tenant_id}
        assert set(el.due_customers(db_session, TUE_NIGHT, manual=True)) == {a.tenant_id, b.tenant_id}
        # the jobs follow: an off customer's job is never learned
        nos = {x["job_no"] for x in el.shadow_candidates(db_session, limit=10)}
        assert {"BLR/AI/5001/26-27", "BLR/AI/5002/26-27"} <= nos and "BLR/AI/5003/26-27" not in nos
        tue = el.shadow_candidates(db_session, limit=10, tenants=el.due_customers(db_session, TUE_NIGHT))
        assert [x["job_no"] for x in tue] == ["BLR/AI/5001/26-27"] and tue[0]["tenant_id"] == a.tenant_id
    finally:
        _sched(db_session, None)
        for t in db_session.query(Tenant).all():
            t.is_active = True
        db_session.commit()


def test_the_scheduler_waits_for_a_night_with_a_customer(db_session):
    from app.core import erp_learning_scheduler as sched
    from app.core.system_settings import get_system_settings
    from app.models.erp_learning import ErpLearningRun

    a = _due_job(db_session, days_ago=3, ref="BLR/AI/5011/26-27")
    _only(db_session, {a.tenant_id})
    db_session.query(ErpLearningRun).filter(ErpLearningRun.kind == sched.KIND).delete()
    get_system_settings(db_session).erp_learning_on = True
    db_session.commit()
    calls = []
    try:
        _sched(db_session, {"customers": {a.tenant_id: {"cadence": "weekly", "weekday": 6}}})
        assert sched.tick(db_session, now=TUE_NIGHT, execute=lambda *a, **k: calls.append(1)) == "idle"
        assert sched.tick(db_session, now=SUN_NIGHT, execute=lambda *a, **k: calls.append(1)) == "night"
        run = db_session.query(ErpLearningRun).filter(ErpLearningRun.kind == sched.KIND).first()
        assert run.report["customers"] == [a.tenant_id] and calls == [1]
    finally:
        db_session.query(ErpLearningRun).filter(ErpLearningRun.kind == sched.KIND).delete()
        get_system_settings(db_session).erp_learning_on = False
        _sched(db_session, None)
        for t in db_session.query(Tenant).all():
            t.is_active = True
        db_session.commit()


def test_since_the_last_run(db_session):
    job = _due_job(db_session, days_ago=3, ref="BLR/AI/5021/26-27")
    tid = job.tenant_id
    now = datetime.now(timezone.utc)
    assert el.since_last_run_days(db_session, tid, now) == el.LOOKBACK_MIN          # never learned: 14
    snap = ErpJobSnapshot(tenant_id=tid, job_id=job.id, kind="final", erp_name="x", fields={})
    db_session.add(snap)
    db_session.commit()
    wait = max(el.wait_days(db_session).values() or [0])
    snap.created_at = now - timedelta(days=20)
    db_session.commit()
    assert el.since_last_run_days(db_session, tid, now) == 20 + wait + 2               # a missed week is caught up
    snap.created_at = now - timedelta(days=100)
    db_session.commit()
    assert el.since_last_run_days(db_session, tid, now) == el.LOOKBACK_MAX            # a long break: 45, no flood
    db_session.delete(snap)
    db_session.commit()


def test_customers_and_lanes_on_the_schedule_screen(client, db_session):
    from app.models.user import SUPER_ADMIN
    from tests.conftest import login, make_user

    a = _due_job(db_session, days_ago=3, ref="BLR/AI/5031/26-27")
    _sched(db_session, None)
    make_user(db_session, role=SUPER_ADMIN, email="sa-customers@x.com")
    login(client, "sa-customers@x.com")
    body = {"from_hour": 20, "to_hour": 8, "every_minutes": 60, "batch": 5, "streams": {"Air Import": 2}}
    try:
        bad = {**body, "customers": {a.tenant_id: {"cadence": "monthly", "weekday": 6}}}
        assert client.put("/api/v1/skills/learning/schedule", json=bad).status_code == 400
        bad = {**body, "customers": {"no-such-customer": {"cadence": "daily", "weekday": 6}}}
        assert client.put("/api/v1/skills/learning/schedule", json=bad).status_code == 400
        out = client.put("/api/v1/skills/learning/schedule",
                         json={**body, "customers": {a.tenant_id: {"cadence": "weekly", "weekday": 6}}}).json()
        row = next(c for c in out["available_customers"] if c["id"] == a.tenant_id)
        assert row["cadence"] == "weekly" and row["weekday"] == 6 and row["since_days"] == el.LOOKBACK_MIN
        others = [c for c in out["available_customers"] if c["id"] != a.tenant_id]
        assert all(c["cadence"] == "off" for c in others)                        # saved: left out = off
        assert out["lanes"] == lq.lanes() and out["lanes"][0]["kind"] == "own"
        assert "user" not in out["lanes"][0] and "password" not in str(out["lanes"]).lower()
        # a save without customers keeps them
        out = client.put("/api/v1/skills/learning/schedule", json={**body, "batch": 6}).json()
        assert next(c for c in out["available_customers"] if c["id"] == a.tenant_id)["cadence"] == "weekly"
    finally:
        _sched(db_session, None)
