"""ERP job register robot: the India times it reads at (06:00 yesterday, 13:30 and 20:00 today)."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.core import erp_register_pull as pull
from app.core.erp_learning import REGISTER_TIMES, clean_times, schedule
from app.core.system_settings import get_system_settings
from app.models.erp_learning import ErpLearningRun
from tests.conftest import make_tenant


def _ist(h: int, m: int) -> datetime:
    return datetime(2026, 12, 8, h, m, tzinfo=ZoneInfo("Asia/Kolkata"))


def _switch_on(db, tid: str, times=None) -> None:
    row = get_system_settings(db)
    sch = {"register_on": True, "register_tenants": [tid]}
    if times is not None:
        sch["register_times"] = times
    row.erp_learning_schedule = sch
    db.commit()


def test_clean_times():
    assert clean_times(["20:00", "6:00", "13:30", "13:30", "25:00", "x", "07:61"]) == ["06:00", "13:30", "20:00"]


def test_default_times(db_session):
    assert schedule(db_session)["register_times"] == list(REGISTER_TIMES) == ["06:00", "13:30", "20:00"]


def test_due_at_each_time(db_session):
    tid = str(make_tenant(db_session).id)
    _switch_on(db_session, tid)
    db_session.add(ErpLearningRun(kind=pull.KIND, tenant_id=tid, status="done", counts={}, report={}))  # not the very first run
    db_session.commit()

    morning = pull.due_scheduled(db_session, _ist(6, 5))
    assert morning and morning[0]["to"] == date(2026, 12, 7) and morning[0]["slot"] == "2026-12-08T0600"
    # OOC (16 Dec 2026): the morning reads the last 30 days again every day - a job made 10 days ago that
    # gets its BE today is not missed; those days are read even if read before ("reread")
    assert morning[0]["from"] == date(2026, 12, 8) - timedelta(days=30) and morning[0]["reread"] is True

    assert pull.due_scheduled(db_session, _ist(13, 0)) == []              # the old 13:00 is gone
    mid = pull.due_scheduled(db_session, _ist(13, 31))
    assert mid and mid[0]["from"] == mid[0]["to"] == date(2026, 12, 8) and mid[0]["slot"] == "2026-12-08T1330"
    assert pull.due_scheduled(db_session, _ist(14, 31)) == []             # an hour after its time: missed, not run late

    night = pull.due_scheduled(db_session, _ist(20, 10))
    assert night and night[0]["from"] == night[0]["to"] == date(2026, 12, 8) and night[0]["slot"] == "2026-12-08T2000"


def test_one_run_per_time(db_session):
    tid = str(make_tenant(db_session).id)
    _switch_on(db_session, tid)
    db_session.add(ErpLearningRun(kind=pull.KIND, tenant_id=tid, status="done", counts={},
                                  report={"slot": "2026-12-08T1330"}))
    db_session.commit()
    assert pull.due_scheduled(db_session, _ist(13, 45)) == []


def test_saved_times_win(db_session):
    _switch_on(db_session, str(make_tenant(db_session).id), ["07:15", "18:00"])
    assert pull.due_scheduled(db_session, _ist(6, 5)) == []
    assert pull.due_scheduled(db_session, _ist(7, 20))[0]["slot"] == "2026-12-08T0715"
