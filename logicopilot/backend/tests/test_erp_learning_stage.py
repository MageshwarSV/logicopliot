"""L6 (2026-12-04): the learn stage. Comparing and suggesting run after the ERP logins are closed,
and pick up every job whose FINAL file was saved but never compared - also one an interrupted run
left behind (Redis learn:compare, marked before the download)."""
from app.core import erp_learning as el
from app.core import erp_learning_queue as lq
from app.models.erp_learning import ErpJobSnapshot
from tests.test_erp_learning import _due_job
from tests.test_erp_learning_queue import FakeRedis


def _final(db, job):
    db.add(ErpJobSnapshot(tenant_id=job.tenant_id, job_id=job.id, kind="final", erp_name="x", fields={}))
    db.commit()


def test_a_job_is_marked_when_handed_out_and_compared_in_the_learn_stage(db_session, monkeypatch):
    job = _due_job(db_session, days_ago=3, ref="BLR/AI/6001/26-27")
    r = FakeRedis()
    lq.plan(r, "run1", [{"job_id": job.id, "job_no": "BLR/AI/6001/26-27", "mode": "Air", "age_days": 3}])
    seen = {}

    def pull(db, **kw):
        it = kw["next_job"]()
        seen["marked"] = lq.pending_compare(r)                  # marked before the download
        _final(db_session, job)
        kw["on_job_done"](it, {"job_no": it["job_no"], "error": "", "download": {"saved": "f"}, "final": {}})
        assert kw["next_job"]() is None
        return {"run_id": "p", "error": "", "jobs": []}
    lq.run_lane(None, r, "run1", pull=pull, sleep=lambda s: None)
    assert seen["marked"] == [job.id]
    compared = []
    monkeypatch.setattr(el, "_compare_and_suggest", lambda db, ids, tell: compared.append(ids) or {"compared": {}})
    out = el.learn_stage(db_session, r, [job.id])
    assert compared == [[job.id]] and lq.pending_compare(r) == []
    assert out["learn_stage"] == {"compared": 1, "from_earlier_runs": 0}


def test_an_interrupted_runs_download_is_compared_by_the_next_run(db_session, monkeypatch):
    left = _due_job(db_session, days_ago=3, ref="BLR/AI/6002/26-27")      # saved, then the process died
    lost = _due_job(db_session, days_ago=3, ref="BLR/AI/6003/26-27")      # died before its file came
    going = _due_job(db_session, days_ago=3, ref="BLR/AI/6004/26-27")     # still queued (a retry)
    _final(db_session, left)
    r = FakeRedis()
    for j in (left, lost, going):
        lq.mark_compare(r, j.id)
    r.hsetnx(lq.KEYS_HASH, going.id, "run9")
    compared = []
    monkeypatch.setattr(el, "_compare_and_suggest", lambda db, ids, tell: compared.append(ids) or {"compared": {}})
    out = el.learn_stage(db_session, r, [])
    assert set(compared[0]) == {left.id, lost.id, going.id}              # compare_jobs skips one without FINAL
    assert out["learn_stage"] == {"compared": 1, "from_earlier_runs": 1}
    assert lq.pending_compare(r) == [going.id]                            # the queued one waits for its file


def test_a_run_with_nothing_new_still_compares_what_was_left(db_session, monkeypatch):
    from app.core.system_settings import get_system_settings

    left = _due_job(db_session, days_ago=3, ref="BLR/AI/6005/26-27")
    _final(db_session, left)
    r = FakeRedis()
    lq.mark_compare(r, left.id)
    monkeypatch.setattr(el, "due_customers", lambda db, now=None, manual=False: [left.tenant_id])
    monkeypatch.setattr(el, "shadow_candidates", lambda db, **kw: [])
    compared = []
    monkeypatch.setattr(el, "_compare_and_suggest", lambda db, ids, tell: compared.append(ids) or {"compared": {"jobs": 1}})
    get_system_settings(db_session).erp_learning_schedule = None
    db_session.commit()
    out = el.run_shadow(db_session, any_time=True, even_if_off=True, run_id="run2", queue_client=r)
    assert compared == [[left.id]] and out["learn_stage"]["from_earlier_runs"] == 1
    assert lq.pending_compare(r) == []


def test_the_final_file_is_kept_by_the_planned_job_even_if_its_reference_differs(db_session, tmp_path):
    """Production, 4 Dec: 3 of 10 jobs had the ERP number only in the captured ERP data, not as the
    job's reference - their downloaded file was read but not kept. The planned job id finds them."""
    from openpyxl import Workbook

    from app.core.erp_final_pull import record_final
    from tests.test_erp_learning import _sent_setup

    job = _sent_setup(db_session)
    job.reference = "4S-AIR-0099"                                         # not the ERP number
    db_session.commit()
    wb = Workbook()
    ws = wb.active
    ws.title = "GENERAL"
    ws.append(["Invoice No", "BE Type"])
    ws.append(["INV-78", "H"])
    path = tmp_path / "final.xlsx"
    wb.save(path)
    assert record_final(db_session, str(path), "BLR/AI/4136/26-27")["read"] is False      # by reference: not found
    out = record_final(db_session, str(path), "BLR/AI/4136/26-27", job_id=job.id)
    assert out["read"] is True
    assert db_session.query(ErpJobSnapshot).filter(ErpJobSnapshot.job_id == job.id, ErpJobSnapshot.kind == "final").count() == 1
