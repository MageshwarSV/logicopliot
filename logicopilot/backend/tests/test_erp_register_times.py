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
    # OOC (16 Dec 2026): the morning reads the last 7 days (Pending Jobs only) again every day - a job made days ago that
    # gets its BE today is not missed; those days are read even if read before ("reread")
    assert morning[0]["from"] == date(2026, 12, 8) - timedelta(days=7) and morning[0]["reread"] is True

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


def test_morning_reread_reads_pending_only(db_session, tmp_path, monkeypatch):
    """The morning re-read (16 Dec 2026) asks the robot for Pending Jobs only; later reads ask for both."""
    from app.core.config import get_settings
    from app.core.erp_learning_scheduler import register_tick

    monkeypatch.setattr(get_settings(), "uploads_dir", str(tmp_path))
    tid = str(make_tenant(db_session).id)
    _switch_on(db_session, tid)
    db_session.add(ErpLearningRun(kind=pull.KIND, tenant_id=tid, status="done", counts={}, report={}))
    db_session.commit()
    ran = []
    assert register_tick(db_session, now=_ist(6, 5), execute=ran.append) == "register"
    run = db_session.get(ErpLearningRun, ran[0])
    assert run.report["kinds"] == ["pending"]

    asked = {}
    def reader(a, b, *, folder, kinds=None, **kw):
        asked["kinds"] = kinds
        return {"pending": [], "completed": [], "report": {}}
    pull.run_register_pull(db_session, tid, date(2026, 12, 1), date(2026, 12, 1), read=reader, kinds=["pending"])
    assert asked["kinds"] == ["pending"]
    pull.run_register_pull(db_session, tid, date(2026, 12, 1), date(2026, 12, 1), read=reader)
    assert asked["kinds"] is None


def _job(db, tid: str, no: str, day: date, number: str = "") -> None:
    from app.models.erp_job_register import ErpJobRegister

    db.add(ErpJobRegister(tenant_id=tid, erp_job_no=no, job_date=day, be_sb_no=number,
                          first_seen_at=_ist(1, 0), last_seen_at=_ist(1, 0)))
    db.commit()


def test_older_days_with_a_job_without_its_number_are_read_again(db_session, tmp_path, monkeypatch):
    """30 Dec 2026: a Shipping Bill filed 11 days after its job was made was never read."""
    from app.core.erp_learning_scheduler import register_tick

    tid, other = str(make_tenant(db_session).id), str(make_tenant(db_session, name="Other").id)
    _switch_on(db_session, tid)
    _job(db_session, tid, "MAA/SE/1", date(2026, 11, 27))                  # 11 days old, no number: read again
    _job(db_session, tid, "MAA/SE/2", date(2026, 11, 28), "9963804")       # has its number: not read
    _job(db_session, tid, "MAA/SE/3", date(2026, 11, 10))                  # older than 21 days: not read
    _job(db_session, other, "MAA/SE/4", date(2026, 11, 20))                # another customer's
    due = pull.due_scheduled(db_session, _ist(6, 5))[0]
    assert due["from"] == date(2026, 11, 27) and due["to"] == date(2026, 12, 7)
    assert due["skip"] == ["2026-11-28", "2026-11-29", "2026-11-30"]       # the last 7 days are all read

    ran = []
    assert register_tick(db_session, now=_ist(6, 5), execute=ran.append) == "register"
    rep = db_session.get(ErpLearningRun, ran[0]).report
    assert rep["from"] == "2026-11-27" and rep["skip"] == due["skip"] and rep["kinds"] == ["pending"]


def test_number_days_can_be_changed_or_off(db_session):
    tid = str(make_tenant(db_session).id)
    _switch_on(db_session, tid)
    _job(db_session, tid, "MAA/SE/1", date(2026, 11, 27))
    row = get_system_settings(db_session)
    row.erp_learning_schedule = {**row.erp_learning_schedule, "register_number_days": 0}
    db_session.commit()
    due = pull.due_scheduled(db_session, _ist(6, 5))[0]
    assert due["from"] == date(2026, 12, 1) and due["skip"] == []
    assert pull.due_scheduled(db_session, _ist(13, 31))[0]["skip"] == []


def test_old_days_with_an_open_job_are_read_in_turn(db_session):
    """30 Dec 2026: the managers' app counts open jobs of every month - an old one must not keep its old stage."""
    from app.models.erp_job_register import ErpJobRegister as R

    tid = str(make_tenant(db_session).id)
    _switch_on(db_session, tid)
    for no, day, word in (("MAA/SI/1", date(2026, 10, 20), "Delivery"), ("MAA/SI/2", date(2026, 10, 22), ""), ("MAA/SI/3", date(2026, 11, 27), "BE Filed")):
        _job(db_session, tid, no, day, "" if word == "BE Filed" else "99")
        db_session.query(R).filter(R.erp_job_no == no).update({"pending_for": word, "stream": "Sea Import"})
    db_session.commit()
    assert pull.due_scheduled(db_session, _ist(6, 5))[0]["from"] == date(2026, 11, 27)      # off: as before
    row = get_system_settings(db_session)
    row.erp_learning_schedule = {**row.erp_learning_schedule, "register_open_days": 5}
    db_session.commit()
    due = pull.due_scheduled(db_session, _ist(6, 5))[0]
    days = {due["from"] + timedelta(days=n) for n in range((due["to"] - due["from"]).days + 1)} - {date.fromisoformat(d) for d in due["skip"]}
    assert days == {date(2026, 10, 20), date(2026, 11, 27)} | {date(2026, 12, d) for d in range(1, 8)}
    assert pull.due_scheduled(db_session, _ist(13, 31))[0]["skip"] == []
