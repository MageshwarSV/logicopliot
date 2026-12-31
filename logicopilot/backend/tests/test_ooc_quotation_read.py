"""OOC quotation read robot (app/core/ooc_quotation_read.py): which jobs it reads and in what order, what it
keeps, when it runs - without Live IMPEX (the ERP visit is replaced)."""
from datetime import date, datetime, timedelta, timezone

from app.core import erp_learning_scheduler as sched
from app.core import ooc_quotation_read as oq
from app.models.erp_job_register import ErpJobRegister
from app.models.erp_learning import ErpLearningRun
from app.models.ooc_copies import OocCopy
from tests.conftest import make_tenant

NOW = datetime(2026, 12, 16, 6, 0, tzinfo=timezone.utc)          # 11:30 India time: daytime
NIGHT = datetime(2026, 12, 16, 17, 0, tzinfo=timezone.utc)        # 22:30 India time


def _job(db, tid, no, **kw):
    base = dict(tenant_id=tid, erp_job_no=no, job_type="Import", be_sb_no="5000001", job_date=date(2026, 12, 10),
                report="pending", pending_for="Duty Paid")
    db.add(ErpJobRegister(**{**base, **kw}))


def _world(db):
    t = make_tenant(db, name="4S")
    _job(db, t.id, "MAA/AI/00001/26-27")                                           # before OOC
    _job(db, t.id, "MAA/AI/00002/26-27", report="completed", pending_for="")       # past OOC ...
    _job(db, t.id, "MAA/AI/00003/26-27", report="completed", pending_for="")       # ... but an OOC copy waits
    _job(db, t.id, "MAA/AE/00004/26-27", job_type="Export")                         # an SB number: never
    _job(db, t.id, "MAA/AI/00005/26-27", be_sb_no="")                               # no BE yet: wait
    _job(db, t.id, "MAA/AI/00006/26-27", quotation="X", quotation_branch="Y")       # read already
    _job(db, t.id, "MAA/SI/00007/26-27", report="", pending_for="")                 # other: night only
    _job(db, t.id, "MAA/AI/00008/26-27", job_date=date(2026, 10, 1))                # older than 30 days
    db.add(OocCopy(tenant_id=t.id, mailbox_id="m", message_id="<1>", erp_job_no="MAA/AI/00003/26-27",
                   status="no_quotation", created_at=NOW - timedelta(hours=1)))
    db.commit()
    return t


def test_queue_import_with_be_most_urgent_first(db_session):
    t = _world(db_session)
    day = [r.erp_job_no for r in oq.queue(db_session, t.id, NOW)]
    assert day == ["MAA/AI/00003/26-27", "MAA/AI/00001/26-27"]
    night = [r.erp_job_no for r in oq.queue(db_session, t.id, NIGHT)]
    assert night == ["MAA/AI/00003/26-27", "MAA/AI/00001/26-27", "MAA/SI/00007/26-27"]
    c = oq.counts(db_session, t.id, NOW)
    assert (c["ooc_waiting"], c["before_ooc"], c["other"], c["skipped_past_ooc"], c["read"]) == (1, 1, 1, 1, 1)


def test_a_try_without_both_waits_then_daily_then_gives_up(db_session):
    t = _world(db_session)
    row = db_session.query(ErpJobRegister).filter_by(erp_job_no="MAA/AI/00001/26-27").one()
    assert oq.save_result(db_session, row, {"name": "NOKIA", "branch": "", "quotation_no": "RFQ/1"}, now=NOW) is False
    assert row.quotation == "" and row.quotation_no == "RFQ/1" and row.quotation_next_at == NOW + timedelta(hours=2)
    assert "branch" in row.quotation_error
    db_session.commit()
    assert "MAA/AI/00001/26-27" not in [r.erp_job_no for r in oq.queue(db_session, t.id, NOW + timedelta(hours=1))]
    row.quotation_tries = 2
    oq.save_result(db_session, row, {}, "TimeoutError", now=NOW)
    assert row.quotation_next_at == NOW + timedelta(days=1)
    assert oq.save_result(db_session, row, {"name": "NOKIA", "branch": "ORAGADAM", "branch_sno": "8"}, now=NOW)
    assert (row.quotation, row.quotation_branch, row.quotation_branch_sno, row.quotation_error) == ("NOKIA", "ORAGADAM", "8", "")
    row.quotation, row.quotation_tries = "", oq.MAX_TRIES
    db_session.commit()
    assert "MAA/AI/00001/26-27" not in [r.erp_job_no for r in oq.queue(db_session, t.id, NIGHT)]


def test_a_run_reads_by_branch_and_mode_and_keeps_what_it_read(db_session):
    t = _world(db_session)
    _job(db_session, t.id, "FTWZ/AI/00009/26-27")
    db_session.commit()
    seen = []

    def reader(db, branch, mode, rows, on_done, today):
        seen.append((branch, mode, [r.erp_job_no for r in rows]))
        for r in rows:
            on_done(r, {"show_me": {"name": "NOKIA SOLUTIONS", "branch": "ORAGADAM", "branch_sno": "8"}})

    out = oq.run(db_session, t.id, now=NIGHT, reader=reader)
    assert seen == [("Chennai", "Air", ["MAA/AI/00003/26-27", "MAA/AI/00001/26-27"]),
                    ("Chennai", "Sea", ["MAA/SI/00007/26-27"])]
    assert (out["found"], out["no_branch_login"]) == (3, 1)
    ftwz = db_session.query(ErpJobRegister).filter_by(erp_job_no="FTWZ/AI/00009/26-27").one()
    assert "no Live IMPEX branch" in ftwz.quotation_error
    assert db_session.query(ErpJobRegister).filter_by(erp_job_no="MAA/AI/00003/26-27").one().quotation_branch == "ORAGADAM"


def _switch_on(db, tid):
    from app.core.system_settings import get_system_settings

    ss = get_system_settings(db)
    ss.erp_learning_schedule = {**(ss.erp_learning_schedule or {}), "quotation_tenants": [tid]}
    db.commit()


def test_when_it_runs_and_never_beside_a_register_read(db_session):
    t = _world(db_session)
    assert oq.due(db_session, NOW) == []                                   # switched off: never
    _switch_on(db_session, t.id)
    assert oq.due(db_session, NOW) == [{"tenant_id": t.id, "why": "ooc"}]   # an OOC copy waits: at once
    db_session.add(ErpLearningRun(kind="register", tenant_id=t.id, status="running", counts={}, report={},
                                  started_at=NOW))
    db_session.commit()
    ran = []
    assert sched.quotation_tick(db_session, now=NOW, execute=ran.append) == "busy" and ran == []
    reg = db_session.query(ErpLearningRun).filter_by(kind="register").one()
    reg.status, reg.finished_at = "done", NOW
    db_session.commit()
    assert sched.quotation_tick(db_session, now=NOW, execute=ran.append) == "quotation" and len(ran) == 1
    run = db_session.get(ErpLearningRun, ran[0])
    assert (run.kind, run.report["trigger"]) == ("quotation", "ooc")
    run.status, run.created_at = "done", NOW
    db_session.commit()
    later = NOW + timedelta(minutes=5)
    assert oq.due(db_session, later) == []                                  # not twice within 10 minutes
    reg.finished_at = later
    db_session.commit()
    assert oq.due(db_session, later + timedelta(minutes=1)) == [{"tenant_id": t.id, "why": "after_register"}]


def test_no_new_run_just_before_a_register_read(db_session):
    t = _world(db_session)
    _switch_on(db_session, t.id)
    sch = {"register_on": True, "register_times": ["06:00", "13:30", "20:00"]}
    before_six = datetime(2026, 12, 16, 0, 0, tzinfo=timezone.utc)      # 05:30 India time
    assert oq.near_register_time(sch, before_six) and not oq.near_register_time(sch, NOW)
    assert not oq.near_register_time({"register_on": False, "register_times": ["06:00"]}, before_six)


def test_robot_calls_the_queue_pull_not_the_explorer(monkeypatch):
    """16 Dec 2026 (prod): the queue went in with discover left at True and every job failed
    "a batch downloads, and needs at least one job" - the robot must ask for the queue pull."""
    from datetime import date as _date
    from types import SimpleNamespace

    from app.core import erp_final_pull, ooc_quotation_read as q

    seen = {}

    def fake(db, **kw):
        seen.update(kw)
        item = kw["next_job"]()
        kw["on_job_done"](item, {"show_me": {"name": "N"}})
        assert kw["next_job"]() is None
        return {"jobs": [1]}

    monkeypatch.setattr(erp_final_pull, "run_final_pull", fake)
    row = SimpleNamespace(erp_job_no="MAA/SI/1/26-27", job_date=_date(2026, 12, 1))
    done = []
    q._read_from_erp(None, "Chennai", "Sea", [row], lambda r, jr: done.append(r), _date(2026, 12, 16))
    assert seen["discover"] is False and seen["accept_portal_prompt"] is True and seen["end_other_session"] is True
    assert done == [row]


def test_a_quotation_run_cut_off_by_a_restart_goes_on(db_session):
    """16 Dec 2026 (prod): a deploy killed the run, its row stayed "running" and blocked every robot run.
    31 Dec 2026: it is asked for again, so the jobs still in the queue are read."""
    from datetime import datetime, timezone

    from app.core import erp_learning_scheduler as sched
    from app.models.erp_learning import ErpLearningRun

    r = ErpLearningRun(kind="quotation", status="running", counts={}, report={}, started_at=datetime.now(timezone.utc))
    db_session.add(r)
    db_session.commit()
    sched._fail_interrupted(db_session)
    db_session.refresh(r)
    assert r.status == "requested" and r.report["resumed"] == 1
