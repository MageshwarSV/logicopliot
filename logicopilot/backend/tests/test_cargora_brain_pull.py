"""Cargora Brain's nightly download (app/core/cargora_brain_pull.py) - without Live IMPEX."""
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone

import pytest

from app.core import branch_reads as br, cargora_brain as brain, cargora_brain_pull as pull, erp_final_pull as fp
from app.models.cargora_brain import BrainSetting
from app.models.erp_job_register import ErpJobRegister
from app.models.erp_learning import ErpLearningRun
from app.models.job import Job
from app.models.template_group import TemplateGroup
from app.models.user import SUPPORT
from tests.conftest import login, make_tenant, make_user

NIGHT = datetime(2026, 12, 26, 19, 10, tzinfo=timezone.utc)          # 27 Dec, 00:40 India time
END = datetime(2026, 12, 26, 20, 0, tzinfo=timezone.utc)


def world(db, tmp_path, monkeypatch, *jobs):
    """jobs = (erp no, stream, branch, BE number, extra Job fields)."""
    t = make_tenant(db, name="Night Customer")
    g = TemplateGroup(tenant_id=t.id, name="G", mode="Sea Import")
    db.add(g)
    db.flush()
    for i, (no, stream, branch, be, extra) in enumerate(jobs):
        j = Job(**{**dict(tenant_id=t.id, group_id=g.id, reference=f"JOB-{i}", gk2_status="submitted",
                          erp_submitted_at=NIGHT - timedelta(days=2, hours=i)), **extra})
        db.add(j)
        db.flush()
        db.add(ErpJobRegister(tenant_id=t.id, erp_job_no=no, job_type="Import", stream=stream, branch=branch, be_sb_no=be,
                              job_date=date(2026, 12, 24), report="pending", cargora_job_id=j.id))
    db.commit()
    (tmp_path / "202612").mkdir(exist_ok=True)
    monkeypatch.setattr(fp, "final_folder", lambda: tmp_path / "202612")
    return t


def test_waiting_is_only_what_cargora_entered_with_a_be_number_and_no_file(db_session, tmp_path, monkeypatch):
    t = world(db_session, tmp_path, monkeypatch, ("MAA/SI/1/26-27", "Sea Import", "MAA", "9", {}), ("MAA/SI/2/26-27", "Sea Import", "MAA", "", {}),
              ("MAA/SE/3/26-27", "Sea Export", "MAA", "", {}), ("MAA/AI/4/26-27", "Air Import", "MAA", "9", {"archived_at": NIGHT}),
              ("MAA/AI/5/26-27", "Air Import", "MAA", "9", {}), ("BLR/AI/6/26-27", "Air Import", "BLR", "9", {}))
    (tmp_path / "202612" / "MAA_AI_5_26-27_20261225-200025-MAA.xlsx").write_bytes(b"x")
    got = pull.waiting(db_session, t.id, today=date(2026, 12, 27))
    assert [(j["job_no"], j["age_days"]) for j in got] == [("MAA/SI/1/26-27", 3), ("BLR/AI/6/26-27", 3)]
    assert [j["job_no"] for j in pull.waiting(db_session, t.id, "BLR", date(2026, 12, 27))] == ["BLR/AI/6/26-27"]
    assert pull.waiting(db_session, t.id, today=date(2027, 3, 1)) == []


def test_runs_once_a_night_inside_its_hours_and_again_only_after_a_failure(db_session):
    t = make_tenant(db_session, name="Night Customer")
    s = BrainSetting(tenant_id=t.id, erp_own={}, nightly={})
    db_session.add(s)
    db_session.commit()
    assert pull.due(db_session, NIGHT) == []                              # off until someone switches it on
    s.nightly = {"on": True}
    db_session.commit()
    assert [d["end"].astimezone(timezone.utc) for d in pull.due(db_session, NIGHT)] == [END]
    assert not pull.due(db_session, NIGHT - timedelta(minutes=11)) and not pull.due(db_session, END)
    ran = []
    assert pull.tick(db_session, NIGHT, execute=lambda i, sec: ran.append((i, sec))) == 1 and ran[0][1] == 50 * 60
    assert pull.tick(db_session, NIGHT, execute=ran.append) == 0          # running
    pull.close_interrupted(db_session)                                    # a deploy at 00:45
    assert pull.tick(db_session, NIGHT, execute=lambda i, sec: ran.append(i)) == 1
    row = db_session.get(ErpLearningRun, ran[-1])
    row.status, row.counts = "done", {"saved": 7, "left": 2}
    db_session.commit()
    assert pull.tick(db_session, NIGHT, execute=ran.append) == 0
    assert (pull.last_run(db_session, t.id)["saved"], pull.last_run(db_session, t.id)["left"]) == (7, 2)
    assert len(pull.due(db_session, NIGHT + timedelta(days=1))) == 1


@pytest.fixture()
def erp(monkeypatch, db_session, tmp_path):
    """run() with a pretend Live IMPEX: every download writes the file, except the numbers in `bad`."""
    log = {"visits": [], "bad": set(), "turns": 0}

    class Turn:
        def __init__(self, bs, alone): assert alone
        def take(self, stop=None): log["turns"] += 1; return True
        again = take
        def release(self): log["released"] = True

    def visit(db, *, next_job, on_job_done, mode, module, save_final, branch_session, discover):
        assert save_final is False and discover is False
        got = []
        while (item := next_job()) is not None:
            got.append(item["job_no"])
            ok = item["job_no"] not in log["bad"]
            if ok:
                (tmp_path / "202612" / f"{item['job_no'].replace('/', '_')}_20261227-004100-MAA.xlsx").write_bytes(b"x")
            on_job_done(item, {"download": {"saved": "f"}, "error": ""} if ok else {"error": "TimeoutError"})
        log["visits"].append((branch_session["name"], mode, got))
        log.setdefault("modules", []).append(module)
        return {"error": ""}

    monkeypatch.setattr(br, "Turn", Turn)
    monkeypatch.setattr(br, "by_code", lambda db, t: {"MAA": {"id": "1", "code": "MAA"}, "BLR": {"id": "2", "code": "BLR"}})
    monkeypatch.setattr(br, "live", lambda bs: {"name": bs["code"]})
    monkeypatch.setattr(fp, "run_final_pull", visit)
    monkeypatch.setattr(brain, "refresh", lambda db: {"compared": 1})
    monkeypatch.setattr(pull, "_now", lambda: NIGHT)

    @contextmanager
    def session():
        yield db_session
    log["run"] = lambda t, clock=lambda: NIGHT: pull.run(t.id, END, new_session=session, sleep=lambda s: None, clock=clock)
    return log


JOBS = (("MAA/SI/1/26-27", "Sea Import", "MAA", "9", {}), ("MAA/AI/2/26-27", "Air Import", "MAA", "9", {}), ("BLR/AI/3/26-27", "Air Import", "BLR", "9", {}),
        ("HYD/AI/4/26-27", "Air Import", "HYD", "9", {}))


def test_each_branch_on_its_own_login_sea_and_air_apart(db_session, tmp_path, monkeypatch, erp):
    t = world(db_session, tmp_path, monkeypatch, *JOBS)
    out = erp["run"](t)
    assert erp["visits"] == [("MAA", "Sea", ["MAA/SI/1/26-27"]), ("MAA", "Air", ["MAA/AI/2/26-27"]), ("BLR", "Air", ["BLR/AI/3/26-27"])]
    assert (out["saved"], out["failed"], out["left"], out["compared"]) == (3, 0, 0, 3)       # Hyderabad has no login that is on


def test_exports_come_after_the_imports_from_their_own_module(db_session, tmp_path, monkeypatch, erp):
    t = world(db_session, tmp_path, monkeypatch, ("MAA/SE/5/26-27", "Sea Export", "MAA", "7", {}), ("BLR/AE/6/26-27", "Air Export", "BLR", "7", {}),
              ("MAA/SE/7/26-27", "Sea Export", "MAA", "", {}), *JOBS)
    out = erp["run"](t)
    assert erp["visits"] == [("MAA", "Sea", ["MAA/SI/1/26-27"]), ("MAA", "Air", ["MAA/AI/2/26-27"]), ("MAA", "Sea", ["MAA/SE/5/26-27"]),
                             ("BLR", "Air", ["BLR/AI/3/26-27"]), ("BLR", "Air", ["BLR/AE/6/26-27"])]
    assert erp["modules"] == ["Customs - IMP", "Customs - IMP", "Customs - EXP", "Customs - IMP", "Customs - EXP"]
    assert (out["saved"], out["failed"], out["left"]) == (5, 0, 0)


def test_a_job_that_fails_twice_waits_and_never_stops_the_others(db_session, tmp_path, monkeypatch, erp):
    t = world(db_session, tmp_path, monkeypatch, *JOBS)
    erp["bad"].add("MAA/SI/1/26-27")
    out = erp["run"](t)
    assert (out["saved"], out["failed"], out["left"]) == (2, 1, 1) and "MAA/SI/1" in out["notes"][0]


def test_nothing_starts_after_its_hours_or_while_another_read_runs(db_session, tmp_path, monkeypatch, erp):
    t = world(db_session, tmp_path, monkeypatch, *JOBS)
    assert erp["run"](t, clock=lambda: END)["left"] == 3 and not erp["visits"]
    db_session.add(ErpLearningRun(kind="quotation", status="running", counts={}, report={}))
    db_session.commit()
    ticks = iter(range(10 ** 6))
    out = erp["run"](t, clock=lambda: NIGHT + timedelta(minutes=next(ticks)))
    assert not erp["visits"] and out["saved"] == 0


def test_the_team_page_switches_it(client, db_session):
    t = make_tenant(db_session, name="Night Customer")
    make_user(db_session, email="desk@axiora-desk.com", role=SUPPORT)
    login(client, "desk@axiora-desk.com")
    url, body = "/api/v1/support/brain/nightly", {"tenant_id": t.id, "on": True, "start": "00:30", "end": "01:30"}
    assert client.put(url, json=body).json() == {"on": True, "from": "00:30", "to": "01:30"}
    assert client.put(url, json={**body, "end": "00:10"}).status_code == 422
    got = client.get("/api/v1/support/brain/team", params={"tenant_id": t.id, "date_from": "2026-12-01", "date_to": "2026-12-26"}).json()
    assert got["nightly"] == {"on": True, "from": "00:30", "to": "01:30", "last": None}
