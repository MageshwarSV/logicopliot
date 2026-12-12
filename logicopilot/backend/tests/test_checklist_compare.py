"""Acquire skills from checklist comparison - part A: pick jobs, upload checklists, match them."""
from pathlib import Path

import pytest

from app.core import checklist_compare as core
from app.core.config import get_settings
from app.models.checklist_compare import ChecklistBatchJob
from app.models.job import Job, JobFieldValue
from app.models.template_group import TemplateGroup
from app.models.user import OPERATOR, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user


def _pdf(text: str) -> bytes:
    import fitz

    doc = fitz.open()
    doc.new_page().insert_text((50, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def test_job_number_matched_without_punctuation_and_longest_first():
    nos = {"a": "MAA/AI/3751/26-27", "b": "MAA/AI/37515/26-27"}
    assert core.match_job_no("Job No : MAA / AI / 37515 / 26-27  Importer ...", "x.pdf", nos) == "b"
    assert core.match_job_no("nothing here", "CheckList_MAA_AI_3751_26-27.pdf", nos) == "a"
    assert core.match_job_no("nothing", "checklist.pdf", nos) is None


@pytest.fixture()
def world(db_session, monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "uploads_dir", str(tmp_path))
    t = make_tenant(db_session, name="4S", checklist_skills_enabled=True)
    g = TemplateGroup(tenant_id=t.id, name="4S - Air Import", status="approved", mode="Air Import")
    db_session.add(g)
    db_session.flush()
    jobs = []
    for i, (no, client, saved) in enumerate((("MAA/AI/37515/26-27", "FLEXTRONICS TECHNOLOGIES (INDIA) PRIVATELIMITED", True),
                                             ("MAA/AI/37528/26-27", "NOKIA SOLUTIONS AND NETWORKS INDIA PVT LTD", False),
                                             ("", "FLEXTRONICS TECHNOLOGIES (INDIA) PVT LTD", False))):
        cap = {"ERP_Job_No": {"value": no}} if no else {"note": {"value": "not in the ERP"}}
        if saved:
            cap["checklist"] = {"file": "checklist/ERP_Checklist.pdf"}
        j = Job(tenant_id=t.id, group_id=g.id, reference=f"JOB-{i}", status="completed", erp_captured=cap)
        db_session.add(j)
        db_session.flush()
        db_session.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="ERP Consignee Name", extracted_value=client))
        jobs.append(j)
        if saved:
            p = core.captured_path(j, "checklist/ERP_Checklist.pdf")
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(_pdf("checklist at submission"))
    db_session.commit()
    return t, g, jobs


def test_pick_jobs_upload_and_match(client, db_session, world):
    t, g, jobs = world
    make_user(db_session, role=TENANT_ADMIN, email="ta@4s.example.com", tenant=t)   # a company needs its admin before anyone logs in
    make_user(db_session, role=OPERATOR, email="op@4s.example.com", tenant=t)
    assert login(client, "op@4s.example.com").status_code == 200
    opts = client.get("/api/v1/checklist-compare/options", params={"stream": "Air Import"}).json()
    assert opts["streams"] == ["Air Import"] and len(opts["clients"]) == 2
    got = client.get("/api/v1/checklist-compare/jobs", params={"stream": "Air Import"}).json()
    assert {x["erp_job_no"] for x in got} == {"MAA/AI/37515/26-27", "MAA/AI/37528/26-27"}   # not in the ERP: left out
    # client spelt another way still matches (PRIVATELIMITED / PVT LTD)
    got = client.get("/api/v1/checklist-compare/jobs", params={"stream": "Air Import",
                                                              "client": "Flextronics Technologies (India) Pvt Ltd"}).json()
    assert [x["erp_job_no"] for x in got] == ["MAA/AI/37515/26-27"] and got[0]["has_checklist"] is True

    b = client.post("/api/v1/checklist-compare/batches", json={"stream": "Air Import",
                                                              "job_ids": [jobs[0].id, jobs[1].id, jobs[2].id]}).json()
    rows = {r["erp_job_no"]: r for r in b["job_rows"]}
    assert set(rows) == {"MAA/AI/37515/26-27", "MAA/AI/37528/26-27"}
    assert rows["MAA/AI/37515/26-27"]["before_source"] == "checklist" and rows["MAA/AI/37528/26-27"]["before_source"] == "sent"
    assert client.get(f"/api/v1/checklist-compare/batches/{b['id']}/jobs/{rows['MAA/AI/37515/26-27']['id']}/before").status_code == 200

    files = [("files", ("latest1.pdf", _pdf("IMPORT CHECKLIST  Job No: MAA/AI/37528/26-27"), "application/pdf")),
             ("files", ("scan.pdf", _pdf("no number on this one"), "application/pdf")),
             ("files", ("notes.txt", b"hello", "text/plain"))]
    r = client.post(f"/api/v1/checklist-compare/batches/{b['id']}/uploads", files=files).json()
    assert [f.get("matched") for f in r["files"][:2]] == ["MAA/AI/37528/26-27", None] and "error" in r["files"][2]
    batch = r["batch"]
    assert batch["uploaded"] == 1 and len(batch["waiting"]) == 1
    # the unmatched one is matched by hand
    waiting = batch["waiting"][0]["id"]
    batch = client.put(f"/api/v1/checklist-compare/batches/{b['id']}/uploads/{waiting}",
                       json={"batch_job_id": rows["MAA/AI/37515/26-27"]["id"]}).json()
    assert batch["uploaded"] == 2 and batch["waiting"] == []
    assert client.get(f"/api/v1/checklist-compare/batches/{b['id']}/uploads/{waiting}/file").status_code == 200
    # deleting the comparison removes its uploads
    assert client.delete(f"/api/v1/checklist-compare/batches/{b['id']}").json() == {"deleted": True}
    assert db_session.query(ChecklistBatchJob).count() == 0
    assert not any(Path(get_settings().uploads_dir, "checklist_compare").rglob("*.pdf"))


def test_refused_until_skills_are_on_and_other_company_hidden(client, db_session, world):
    t, g, jobs = world
    other = make_tenant(db_session, name="Other")
    make_user(db_session, role=TENANT_ADMIN, email="ta@other.example.com", tenant=other)
    assert login(client, "ta@other.example.com").status_code == 200
    assert client.get("/api/v1/checklist-compare/options").status_code == 403
    other.checklist_skills_enabled = True
    db_session.commit()
    assert client.get("/api/v1/checklist-compare/jobs", params={"stream": "Air Import"}).json() == []
    r = client.post("/api/v1/checklist-compare/batches", json={"stream": "Air Import", "job_ids": [jobs[0].id]})
    assert r.status_code == 400


def test_checklist_menu_needs_its_own_saas_admin_switch(client, db_session):
    """Skills switched on is not enough: only the SaaS Admin's checklist switch opens the menu."""
    t = make_tenant(db_session, name="Switch Co", skills_customer_access=True)
    make_user(db_session, role=TENANT_ADMIN, email="ta@switch.example.com", tenant=t)
    assert login(client, "ta@switch.example.com").status_code == 200
    assert client.get("/api/v1/checklist-compare/batches").status_code == 403
    assert client.get("/api/v1/my-skills/allowed").json()["checklist"] is False
    t.checklist_skills_enabled = True
    db_session.commit()
    assert client.get("/api/v1/checklist-compare/batches").status_code == 200
    assert client.get("/api/v1/my-skills/allowed").json()["checklist"] is True


# ------------------------------------------------------------------------------------------------------------------
# Step 2 (2026-12-12): the robot downloads the latest checklists - its own queue, on the branch login while idle.

class _NoClose:
    """SessionLocal stand-in for the worker: the test's own session, never closed by the worker."""

    def __init__(self, s):
        self._s = s

    def __getattr__(self, name):
        return getattr(self._s, name)

    def close(self):
        pass


@pytest.fixture()
def robot(db_session, monkeypatch, world):
    """The latest checklist script set up, and the branch login / browser replaced by stand-ins."""
    from app.core import branch_sessions, checklist_latest
    from app.models.erp_script import ErpScript

    t, g, jobs = world
    sc = ErpScript(tenant_id=t.id, name="Latest checklist", url="https://erp.example", status="ready",
                   branch_field="Branch", steps=[])
    db_session.add(sc)
    db_session.flush()
    t.checklist_latest_script_id = sc.id
    db_session.commit()
    monkeypatch.setattr("app.db.session.SessionLocal", lambda: _NoClose(db_session))
    monkeypatch.setattr(checklist_latest, "_values", lambda db, job: ({"ERP_Job_No": core.erp_job_no(job)}, []))
    monkeypatch.setattr(branch_sessions, "branch_for_job", lambda db, script, values: {"id": "bs1", "branch": "MAA", "max_tabs": 1})
    state = {"idle": True, "print": None}
    monkeypatch.setattr(branch_sessions, "try_idle_slot", lambda bs_id, n: "slot" if state["idle"] else None)
    monkeypatch.setattr(branch_sessions, "drop_slot", lambda got: None)
    monkeypatch.setattr(branch_sessions, "run_when_live", lambda bs, run: run({"state": {}, "url": ""}))

    def fake_play(url, login, steps, values, *, downloads_dir, **kw):
        assert login is None                                    # never a login of its own
        no = state["print"] or values["ERP_Job_No"]
        Path(downloads_dir, "CheckList.pdf").write_bytes(_pdf(f"IMPORT CHECKLIST  Job No : {no}"))
        return {"status": "ok", "captured": {}}

    monkeypatch.setattr("app.core.browser.play_steps", fake_play)
    make_user(db_session, role=TENANT_ADMIN, email="ta@4s.example.com", tenant=t)
    return t, jobs, state


def _new_batch(client, jobs):
    return client.post("/api/v1/checklist-compare/batches", json={"stream": "Air Import", "job_ids": [jobs[0].id, jobs[1].id]}).json()


def test_robot_downloads_latest_beside_the_at_entry_checklist(client, db_session, robot):
    from app.core import checklist_latest

    t, jobs, state = robot
    assert login(client, "ta@4s.example.com").status_code == 200
    b = _new_batch(client, jobs)
    assert b["download"] == {"script_ready": True, "queue": 0}
    b = client.post(f"/api/v1/checklist-compare/batches/{b['id']}/download", json={}).json()
    assert b["download_waiting"] == 2 and sorted(r["latest"]["position"] for r in b["job_rows"]) == [1, 2]
    # pressing again queues nothing twice
    b = client.post(f"/api/v1/checklist-compare/batches/{b['id']}/download", json={}).json()
    assert b["download_waiting"] == 2 and b["download"]["queue"] == 2

    assert checklist_latest.tick() is True
    assert checklist_latest.tick() is True
    assert checklist_latest.tick() is False                      # nothing left
    b = client.get(f"/api/v1/checklist-compare/batches/{b['id']}").json()
    assert b["downloaded"] == 2 and b["ready"] == 2
    rows = {r["erp_job_no"]: r for r in b["job_rows"]}
    first = rows["MAA/AI/37515/26-27"]
    assert first["latest"]["status"] == "done" and first["latest"]["file"].startswith("latest_checklist/")
    assert client.get(f"/api/v1/checklist-compare/batches/{b['id']}/jobs/{first['id']}/latest").status_code == 200
    # the job keeps both: the at-entry checklist untouched, the latest listed beside it
    db_session.refresh(jobs[0])
    assert core.saved_checklist(jobs[0]) == "checklist/ERP_Checklist.pdf"
    assert "checklist at submission" in core.pdf_text(core.captured_path(jobs[0], "checklist/ERP_Checklist.pdf"))
    latest = [v for k, v in jobs[0].erp_captured.items() if k.startswith("Latest checklist")]
    assert len(latest) == 1 and latest[0]["label"] == "Checklist (latest)"


def test_wrong_checklist_refused_retried_once_then_failed(client, db_session, robot):
    from app.core import checklist_latest

    t, jobs, state = robot
    state["print"] = "MAA/AI/99999/26-27"                        # Live IMPEX printed another job
    assert login(client, "ta@4s.example.com").status_code == 200
    b = _new_batch(client, jobs)
    row = b["job_rows"][0]
    b = client.post(f"/api/v1/checklist-compare/batches/{b['id']}/download", json={"batch_job_ids": [row["id"]]}).json()
    checklist_latest.tick()
    r = db_session.get(ChecklistBatchJob, row["id"])
    db_session.refresh(r)
    assert r.latest_status == "waiting" and "does not carry" in r.latest_reason          # the automatic retry
    checklist_latest.tick()
    db_session.refresh(r)
    assert r.latest_status == "failed" and r.latest_file is None
    assert not list(Path(get_settings().uploads_dir).rglob("latest_checklist/*/*.pdf"))  # a wrong file is never kept
    # Retry by hand queues it again
    b = client.post(f"/api/v1/checklist-compare/batches/{b['id']}/download", json={"batch_job_ids": [row["id"]]}).json()
    db_session.refresh(r)
    assert r.latest_status == "waiting" and r.latest_tries == 0


def test_waits_while_the_branch_is_busy_with_erp_entry(client, db_session, robot):
    from app.core import checklist_latest

    t, jobs, state = robot
    state["idle"] = False
    assert login(client, "ta@4s.example.com").status_code == 200
    b = _new_batch(client, jobs)
    client.post(f"/api/v1/checklist-compare/batches/{b['id']}/download", json={})
    assert checklist_latest.tick() is False
    assert db_session.query(ChecklistBatchJob).filter(ChecklistBatchJob.latest_status == "waiting").count() == 2


def test_download_needs_the_script_and_a_cut_off_run_goes_back(client, db_session, world):
    from datetime import datetime, timedelta, timezone

    from app.core import checklist_latest

    t, g, jobs = world
    make_user(db_session, role=TENANT_ADMIN, email="ta@4s.example.com", tenant=t)
    assert login(client, "ta@4s.example.com").status_code == 200
    b = _new_batch(client, jobs)
    r = client.post(f"/api/v1/checklist-compare/batches/{b['id']}/download", json={})
    assert r.status_code == 400 and "not set up" in r.json()["detail"]
    row = db_session.get(ChecklistBatchJob, b["job_rows"][0]["id"])
    row.latest_status, row.latest_tries = "running", 1
    row.latest_started_at = datetime.now(timezone.utc) - timedelta(minutes=30)
    db_session.commit()
    assert checklist_latest.recover_stale(db_session) == 1
    db_session.refresh(row)
    assert row.latest_status == "waiting" and row.latest_tries == 0


def test_idle_slot_only_when_no_entry_waits_and_a_tab_is_left(monkeypatch, tmp_path):
    from app.core import branch_sessions

    monkeypatch.setattr(branch_sessions, "_dir", lambda: tmp_path)
    depth = {"waiting": 1}
    monkeypatch.setattr("app.core.erp_redis_queue.queue_depth", lambda: depth)
    assert branch_sessions.try_idle_slot("b1", 1) is None          # an ERP entry is waiting
    depth["waiting"] = 0
    got = branch_sessions.try_idle_slot("b1", 1)
    assert got is not None
    assert branch_sessions.try_idle_slot("b1", 1) is None          # its only tab is taken
    branch_sessions.drop_slot(got)
    # two tabs: one in use by an entry -> nothing left over for a download
    from app.core.erp_session import _drop, _take

    entry = _take(str(tmp_path / "branch_b2.tab0.lock"), wait_seconds=0)
    assert branch_sessions.try_idle_slot("b2", 2) is None
    _drop(entry)
    got = branch_sessions.try_idle_slot("b2", 2)
    assert got is not None
    branch_sessions.drop_slot(got)


def test_saas_admin_sets_the_latest_checklist_script(client, db_session, world):
    from app.models.erp_script import ErpScript
    from app.models.user import SUPER_ADMIN

    t, g, jobs = world
    good = ErpScript(tenant_id=t.id, name="Latest checklist", url="https://erp", status="ready", branch_field="Branch")
    no_branch = ErpScript(tenant_id=t.id, name="Old", url="https://erp", status="ready")
    draft = ErpScript(tenant_id=t.id, name="Draft", url="https://erp", status="draft", branch_field="Branch")
    db_session.add_all([good, no_branch, draft])
    db_session.commit()
    make_user(db_session, role=SUPER_ADMIN, email="sa@example.com")
    assert login(client, "sa@example.com").status_code == 200
    me = next(c for c in client.get("/api/v1/skills/apply").json()["customers"] if c["id"] == t.id)
    assert {s["name"] for s in me["checklist_scripts"]} == {"Latest checklist", "Old"}      # ready ones only
    assert client.put(f"/api/v1/skills/checklist-script/{t.id}", json={"script_id": no_branch.id}).status_code == 400
    assert client.put(f"/api/v1/skills/checklist-script/{t.id}", json={"script_id": draft.id}).status_code == 400
    r = client.put(f"/api/v1/skills/checklist-script/{t.id}", json={"script_id": good.id})
    assert r.status_code == 200 and r.json()["checklist_script_id"] == good.id
    assert client.put(f"/api/v1/skills/checklist-script/{t.id}", json={"script_id": None}).json()["checklist_script_id"] is None
