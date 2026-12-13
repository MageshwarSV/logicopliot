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
                                             ("MAA/AI/37528/26-27", "NOKIA SOLUTIONS AND NETWORKS INDIA PVT LTD", True),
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
    assert rows["MAA/AI/37515/26-27"]["before_source"] == "checklist" and rows["MAA/AI/37528/26-27"]["before_source"] == "checklist"
    assert rows["MAA/AI/37515/26-27"]["before_at"]                      # when the checklist at entry was saved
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


# ---- step 3: the checklist at entry against the latest checklist, PDF against PDF (app/core/checklist_read.py) ----

CATALOG = {"job": [{"field": "Invoice Number", "label": "Invoice No", "column": "INV_NO"},
                   {"field": "Incoterms", "label": "Incoterms", "column": "TOI"},
                   {"field": "Port Code", "label": "Port", "column": "PORT"},
                   {"field": "Gross Weight", "label": "Gross Weight", "column": "GW"},
                   {"field": "Marks", "label": "Marks", "column": "MARKS"}],
           "lines": {"ITEMS": {"scope": "item", "fields": [{"field": "CTH", "label": "CTH", "column": "CTH"},
                                                          {"field": "Description", "label": "Description", "column": "DESC"}]}}}
ENTRY = {"job": {"Invoice Number": "P347612", "Incoterms": "FOB", "Port Code": "BLR", "Gross Weight": "8.37", "Marks": None},
         "lines": {"ITEMS": [{"CTH": "85238020", "Description": "SOFTWARE KIT"}, {"CTH": "90189099", "Description": "SENSOR"}]}}


def test_differences_between_the_entry_and_the_latest_checklist():
    from app.core import checklist_read as cr

    latest = cr.clean_read({"job": {"Invoice Number": "P347612", "Incoterms": "CIF", "Port Code": "INBLR4",
                                    "Gross Weight": "8.370", "Marks": "93279205722"},
                            "lines": {"ITEMS": [{"CTH": "85238020", "Description": "software kit"},
                                                {"CTH": "90189090", "Description": "SENSOR"}]}}, CATALOG)
    entry = cr.clean_read(ENTRY, CATALOG)
    items = cr.differences(entry, latest, CATALOG)
    got = {(i["field"], i["line"]): i["nature"] for i in items}
    # 8.37 = 8.370 and case are no difference; a value only the latest shows is "added"
    assert got == {("Incoterms", None): "changed", ("Port Code", None): "format", ("Marks", None): "added", ("CTH", 2): "changed"}


def _job_with_checklists(db_session, t, g, no, entry_text, latest_text, *, entry=True):
    """A job in the ERP with its checklist at entry (and a latest one downloaded by the robot)."""
    from app.core.checklist_latest import latest_path

    j = Job(tenant_id=t.id, group_id=g.id, reference=no, status="completed",
            erp_captured={"ERP_Job_No": {"value": no}, **({"ERP Checklist": {"file": "checklist/ERP_Checklist.pdf"}} if entry else {})})
    db_session.add(j)
    db_session.flush()
    if entry:
        p = core.captured_path(j, "checklist/ERP_Checklist.pdf")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(_pdf(entry_text))
    lp = latest_path(j.id, "latest_checklist/1/ERP_Checklist.pdf")
    lp.parent.mkdir(parents=True, exist_ok=True)
    lp.write_bytes(_pdf(latest_text))
    db_session.commit()
    return j


def test_compare_reads_both_checklists_never_the_excel(client, db_session, world, session_factory, monkeypatch):
    import app.db.session as dbs
    from app.core import checklist_read as cr
    from app.core import erp_learning as el

    t, g, _ = world
    make_user(db_session, role=TENANT_ADMIN, email="ta@4s.example.com", tenant=t)
    make_user(db_session, role=OPERATOR, email="op@4s.example.com", tenant=t)
    a = _job_with_checklists(db_session, t, g, "BLR/AI/4323/26-27", "Job No BLR/AI/4323/26-27 TOI FOB", "Job No BLR/AI/4323/26-27 TOI CIF")
    same = _job_with_checklists(db_session, t, g, "BLR/AI/4324/26-27", "Job No BLR/AI/4324/26-27 TOI FOB", "Job No BLR/AI/4324/26-27 TOI FOB")
    none = _job_with_checklists(db_session, t, g, "BLR/AI/4325/26-27", "", "Job No BLR/AI/4325/26-27", entry=False)
    assert login(client, "op@4s.example.com").status_code == 200
    calls = []

    def fake_pair(entry, latest, catalog, tenant_id=None):
        calls.append((entry.name, latest.name))
        return (cr.clean_read({"job": {"Incoterms": "FOB"}}, catalog), cr.clean_read({"job": {"Incoterms": "CIF"}}, catalog))

    monkeypatch.setattr(cr, "read_pair", fake_pair)
    monkeypatch.setattr(cr, "field_catalog", lambda db, job: {"job": [{"field": "Incoterms", "label": "Incoterms", "column": "TOI"}], "lines": {}})
    monkeypatch.setattr(el, "record_sent", lambda *a, **k: (_ for _ in ()).throw(AssertionError("the Excel is never rebuilt")))
    monkeypatch.setattr(dbs, "SessionLocal", session_factory)

    # a job without a checklist at entry cannot be picked
    b = client.post("/api/v1/checklist-compare/batches", json={"stream": "Air Import", "job_ids": [a.id, same.id, none.id]}).json()
    assert {r["erp_job_no"] for r in b["job_rows"]} == {"BLR/AI/4323/26-27", "BLR/AI/4324/26-27"}
    for r in db_session.query(ChecklistBatchJob).filter(ChecklistBatchJob.batch_id == b["id"]).all():
        r.latest_status, r.latest_file = "done", "latest_checklist/1/ERP_Checklist.pdf"
    db_session.commit()
    assert client.post(f"/api/v1/checklist-compare/batches/{b['id']}/compare", json={}).status_code == 200
    batch = client.get(f"/api/v1/checklist-compare/batches/{b['id']}").json()
    assert batch["compared"] == 2 and batch["status"] == "compared"
    rows = {r["erp_job_no"]: r["compare"] for r in batch["job_rows"]}
    # the same text on both checklists: no AI call, no difference
    assert rows["BLR/AI/4324/26-27"]["same"] is True and rows["BLR/AI/4324/26-27"]["items"] == []
    assert calls == [("ERP_Checklist.pdf", "ERP_Checklist.pdf")]
    c = rows["BLR/AI/4323/26-27"]
    assert [(i["field"], i["sent"], i["checklist"]) for i in c["items"]] == [("Incoterms", "FOB", "CIF")] and c["entry_at"]
    assert batch["by_field"][0]["field"] == "Incoterms"


def test_compare_needs_the_checklist_at_entry(db_session, world):
    from app.core import checklist_read as cr
    from app.models.checklist_compare import ChecklistBatch

    t, g, _ = world
    j = _job_with_checklists(db_session, t, g, "BLR/AI/4325/26-27", "", "Job No BLR/AI/4325/26-27", entry=False)
    b = ChecklistBatch(tenant_id=t.id, name="x", stream="Air Import")
    db_session.add(b)
    db_session.flush()
    row = ChecklistBatchJob(batch_id=b.id, job_id=j.id, erp_job_no="BLR/AI/4325/26-27", latest_status="done",
                            latest_file="latest_checklist/1/ERP_Checklist.pdf")
    db_session.add(row)
    db_session.commit()
    cr.compare_row(db_session, row)
    assert row.diff["state"] == "failed" and "No checklist was saved when this job was created" in row.compare_error


def test_an_older_excel_result_counts_as_not_compared(db_session, world):
    from app.core import checklist_read as cr

    row = ChecklistBatchJob(batch_id="b", job_id="j", erp_job_no="x", diff={"state": "done", "items": []},
                            before_data={"job": {}, "source": "rebuilt"})
    assert cr.current(row) is False
    row.before_data = {"job": {}, "source": cr.SOURCE}
    assert cr.current(row) is True


def test_every_page_is_read_split_by_invoice():
    from app.core import checklist_read as cr

    long_ = ["Invoice 1 / 3 ITEM DETAILS", "ITEM DETAILS more items", "Invoice 2 / 3 ITEM DETAILS", "Invoice 3 / 3 ITEM DETAILS",
             "ITEM DETAILS", "ITEM DETAILS", "GSTIN Details DUTY Details", "GENERAL DETAILS (continued)",
             "SUPPORTING DOCUMENTS", "Decl Code Declaration Text"]
    plan = cr.page_plan(long_)
    assert plan == {"invoices": [[0, 1], [2], [3, 4, 5]], "shared": [6, 7], "skipped": [8, 9]}
    parts, split = cr.plan_parts(long_, long_ + ["SUPPORTING DOCUMENTS"])
    assert split == "invoice" and [(p["invoice"], p["a"], p["first"]) for p in parts] == [
        (1, [0, 1, 6, 7], True), (2, [2, 6, 7], False), (3, [3, 4, 5, 6, 7], False)]
    # a short checklist is one part; the supporting documents and declarations are never read
    short = ["Invoice 1 / 1 ITEM DETAILS", "GSTIN Details GENERAL DETAILS", "SUPPORTING DOCUMENTS DECLARATIONS DETAILS", "Decl Code"]
    parts, split = cr.plan_parts(short, short)
    assert split == "" and parts[0]["a"] == [0, 1]
    # the team added an invoice: page windows instead, still every page
    parts, split = cr.plan_parts(long_, long_[:3] + long_[2:])
    assert split == "pages" and sorted(sum((p["a"] for p in parts), [])) == [0, 1, 2, 3, 4, 5, 6, 7]


def _pdf_pages(texts: list[str]) -> bytes:
    import fitz

    doc = fitz.open()
    for t in texts:
        doc.new_page().insert_text((50, 72), t)
    data = doc.tobytes()
    doc.close()
    return data


def test_read_pair_reads_each_invoice_and_keeps_only_printed_other_changes(tmp_path, monkeypatch):
    import json
    import re
    from types import SimpleNamespace

    import app.core.llm as llm
    from app.core import checklist_read as cr

    monkeypatch.setattr(cr, "MAX_PAGES", 2)
    a_pages = ["Invoice 1 / 2 ITEM DETAILS 009/2025 I1", "Invoice 2 / 2 ITEM DETAILS", "DUTY Details BCD 20%"]
    b_pages = ["Invoice 1 / 2 ITEM DETAILS 009/2025 II490 057/2017 20", "Invoice 2 / 2 ITEM DETAILS", "DUTY Details BCD 10%"]
    entry, latest = tmp_path / "a.pdf", tmp_path / "b.pdf"
    entry.write_bytes(_pdf_pages(a_pages))
    latest.write_bytes(_pdf_pages(b_pages))
    cat = {"job": [{"field": "Incoterms", "label": "TOI", "column": ""}],
           "lines": {"ITEMS": {"scope": "line", "fields": [{"field": "IGST_LevyNotn", "label": "IGST Notn", "column": ""}]}}}
    asked = []

    def fake(**kw):
        text = kw["messages"][0]["content"][0]["text"]
        k = int(re.search(r"INVOICE (\d) of", text).group(1))
        asked.append((k, '"Incoterms"' in text, len(kw["messages"][0]["content"]) - 1))
        other = [{"section": "Item", "label": "Cus. Notn", "line": "Invoice 1, item 1", "entry": "", "latest": "057/2017 20"},
                 {"section": "Duty", "label": "BCD rate", "line": "", "entry": "20%", "latest": "10%"},
                 {"section": "Item", "label": "Invented", "line": "", "entry": "", "latest": "999/2099"}]
        ans = {"entry": {"job": {"Incoterms": "FOB"}, "lines": {"ITEMS": [{"IGST_LevyNotn": "009/2025 I1" if k == 1 else "009/2025"}]}},
               "latest": {"job": {"Incoterms": "CIF"}, "lines": {"ITEMS": [{"IGST_LevyNotn": "009/2025 II490" if k == 1 else "009/2025"}]}},
               "other": other}
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(ans)))])

    monkeypatch.setattr(llm, "create_chat_completion_with_retry", fake)
    first, last = cr.read_pair(entry, latest, cat)
    # one call per invoice, each with its invoice page + the shared duty page of both checklists; job fields once
    assert sorted(asked) == [(1, True, 4), (2, False, 4)]
    assert last["pages"] == {"entry": 3, "latest": 3, "parts": 2, "split": "invoice", "skipped": 0}
    assert [r["_part"] for r in last["lines"]["ITEMS"]] == [1, 2] and last["job"] == {"Incoterms": "CIF"}
    # an invented value is dropped; the same other change read in both parts is kept once
    assert [(o["label"], o["entry"], o["latest"]) for o in last["other"]] == [("Cus. Notn", "", "057/2017 20"), ("BCD rate", "20%", "10%")]
    items = cr.differences(first, last, cat, by_invoice=True)
    # lines pair within their invoice: invoice 1's notification changed, invoice 2's did not
    assert [(i["field"], i["line"], i.get("invoice"), i.get("pos"), i["nature"]) for i in items] == [
        ("Incoterms", None, None, None, "changed"), ("IGST_LevyNotn", 1, 1, 1, "changed")]
    other = cr.other_items(last["other"])
    assert cr.counts(items, other)["other"] == 2


# ---- step 4: suggested skills (app/core/checklist_suggest.py) ----

def _compared(db_session, t, g, specs, *, client="", days_apart=5):
    """A comparison whose jobs are compared: specs = [(job_no, at entry {field: v}, latest {field: v})]."""
    from datetime import datetime, timedelta, timezone

    from app.core import checklist_read as cr
    from app.models.checklist_compare import ChecklistBatch

    b = ChecklistBatch(tenant_id=t.id, name="Air Import · Juniper", stream="Air Import", client=client, status="compared")
    db_session.add(b)
    db_session.flush()
    cat = {"job": [{"field": f, "label": f, "column": ""} for f in specs[0][1]], "lines": {}}
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    for i, (no, first, seen) in enumerate(specs):
        j = Job(tenant_id=t.id, group_id=g.id, reference=no, status="completed", erp_captured={"ERP_Job_No": {"value": no}},
                erp_submitted_at=start + timedelta(days=i * days_apart))
        db_session.add(j)
        db_session.flush()
        db_session.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="ERP Consignee Name",
                                     extracted_value="JUNIPER NETWORKS SOLUTION INDIA PRIVATE LIMITED"))
        entry, read = cr.clean_read({"job": first}, cat), cr.clean_read({"job": seen}, cat)
        items = cr.differences(entry, read, cat)
        db_session.add(ChecklistBatchJob(batch_id=b.id, job_id=j.id, erp_job_no=no, before_data={**entry, "source": cr.SOURCE},
                                         after_data=read, diff={"state": "done", "items": items, "counts": cr.counts(items)}))
    db_session.commit()
    return b


SPECS = [(f"BLR/AI/42{n}/26-27",
          {"Incoterms": "FOB", "Exchange Rate": "93.70", "BE Date": "10-Dec-2026", "Port Code": "INBLR4"},
          {"Incoterms": "CIF", "Exchange Rate": rate, "BE Date": "11-Dec-2026", "Port Code": "INBLR4"})
         for n, rate in (("29", "93.80"), ("30", "94.10"), ("31", "92.55"))]


def test_suggests_one_value_the_team_set_and_explains_the_rest(db_session, world):
    from app.core import checklist_suggest as cs

    t, g, _ = world
    s = cs.suggestions(db_session, _compared(db_session, t, g, SPECS))
    assert [(x["field"], x["value"], x["jobs_agree"], x["jobs_shown"]) for x in s["suggested"]] == [("Incoterms", "CIF", 3, 3)]
    assert s["suggested"][0]["party"] == "JUNIPER NETWORKS SOLUTION INDIA PRIVATE LIMITED"
    assert [x["field"] for x in s["never"]] == ["BE Date"]
    assert [x["field"] for x in s["by_hand"]] == ["Exchange Rate"]
    assert s["held"] == []


def test_other_changes_are_listed_apart_and_never_become_skills(db_session, world):
    from app.core import checklist_read as cr
    from app.core import checklist_suggest as cs

    t, g, _ = world
    b = _compared(db_session, t, g, SPECS)
    rows = db_session.query(ChecklistBatchJob).filter(ChecklistBatchJob.batch_id == b.id).all()
    for r in rows:
        r.diff = {**r.diff, "other": cr.other_items([
            {"section": "Item", "label": "Cus. Notn", "line": "Invoice 1, item 1", "entry": "", "latest": "057/2017 20", "amount": False},
            {"section": "Duty", "label": "BCD Amt", "line": "", "entry": "933877.65", "latest": "461787.50", "amount": True}])}
    db_session.commit()
    summary = cr.by_field(rows)
    assert [(f["label"], f["kind"], f["jobs"]) for f in summary if f["kind"] == "other"] == [("Cus. Notn", "other", 3)]
    s = cs.suggestions(db_session, b)
    assert [(x["label"], x["jobs"]) for x in s["not_in_template"]] == [("Cus. Notn", 3)]
    assert [x["field"] for x in s["suggested"]] == ["Incoterms"]          # calculated amounts and other values: never a skill


def test_a_job_value_printed_on_each_invoice_is_suggested_like_a_job_field(db_session, world):
    """The insurance rate: one value per job in Cargora (a custom field), printed on every invoice of the checklist."""
    from datetime import datetime, timedelta, timezone

    from app.core import checklist_read as cr
    from app.core import checklist_suggest as cs
    from app.models.checklist_compare import ChecklistBatch
    from app.models.custom_field import CustomField

    t, g, _ = world
    db_session.add(CustomField(tenant_id=t.id, group_id=g.id, label_name="insurance_percentage", kind="hardcoded",
                               hardcoded_value="1.125"))
    b = ChecklistBatch(tenant_id=t.id, name="Air Import · Nokia", stream="Air Import", client="NOKIA", status="compared")
    db_session.add(b)
    db_session.flush()
    cat = {"job": [], "lines": {"INVOICES": {"scope": "invoice", "fields": [{"field": "insurance_percentage", "label": "Insurance Rate (%)", "column": ""}]}}}
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    for i, latest in enumerate((["0.03%", "0.03%"], ["0.03%"], ["0.03%"], ["0.03%", "0.5%"])):
        j = Job(tenant_id=t.id, group_id=g.id, reference=f"MAA/AI/3{i}", status="completed",
                erp_captured={"ERP_Job_No": {"value": f"MAA/AI/3{i}"}}, erp_submitted_at=start + timedelta(days=5 * i))
        db_session.add(j)
        db_session.flush()
        db_session.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="insurance_percentage", extracted_value="1.125"))
        entry = cr.clean_read({"lines": {"INVOICES": [{"insurance_percentage": "1.125%"} for _ in latest]}}, cat)
        read = cr.clean_read({"lines": {"INVOICES": [{"insurance_percentage": v} for v in latest]}}, cat)
        items = cr.differences(entry, read, cat)
        db_session.add(ChecklistBatchJob(batch_id=b.id, job_id=j.id, erp_job_no=j.reference, before_data={**entry, "source": cr.SOURCE},
                                         after_data=read, diff={"state": "done", "items": items, "counts": cr.counts(items)}))
    db_session.commit()
    s = cs.suggestions(db_session, b)
    # 3 jobs show 0.03% on every invoice (the 4th mixes two rates and is left out); Cargora keeps it without the % sign
    assert [(x["field"], x["value"], x["jobs_agree"], x["jobs_shown"]) for x in s["suggested"]] == [("insurance_percentage", "0.03", 3, 3)]
    assert not [x for x in s["by_hand"] if x["field"] == "insurance_percentage"]


def test_one_shipment_is_held_and_a_draft_is_made_once(client, db_session, world):
    """Make draft skill makes a FIXED VALUE SKILL draft (13 Dec 2026), once."""
    from app.models.fixed_value_skill import FixedValueSkill
    from app.models.skill import SkillRule

    t, g, jobs = world
    make_user(db_session, role=TENANT_ADMIN, email="ta@4s.example.com", tenant=t)
    make_user(db_session, role=OPERATOR, email="op@4s.example.com", tenant=t)
    db_session.commit()
    b = _compared(db_session, t, g, SPECS, days_apart=0)
    assert login(client, "op@4s.example.com").status_code == 200
    s = client.get(f"/api/v1/checklist-compare/batches/{b.id}/suggestions").json()
    assert s["suggested"] == [] and [x["field"] for x in s["held"]] == ["Incoterms"]
    sid = s["held"][0]["id"]
    r = client.post(f"/api/v1/checklist-compare/batches/{b.id}/suggestions/{sid}/draft").json()
    sk = db_session.get(FixedValueSkill, r["skill_id"])
    assert r["existing"] is False and r["kind"] == "fixed"
    assert (sk.status, sk.target, sk.field, sk.value, sk.group_id, sk.tenant_id) == ("draft", "field", "Incoterms", "CIF", g.id, t.id)
    assert "checklist at entry" in sk.note
    assert r["suggestions"]["held"][0]["skill"]["status"] == "draft"
    again = client.post(f"/api/v1/checklist-compare/batches/{b.id}/suggestions/{sid}/draft").json()
    assert again["skill_id"] == sk.id and again["existing"] is True
    assert db_session.query(FixedValueSkill).filter(FixedValueSkill.field == "Incoterms").count() == 1
    assert db_session.query(SkillRule).filter(SkillRule.job_field == "Incoterms").count() == 0       # no Skills draft
    assert client.post(f"/api/v1/checklist-compare/batches/{b.id}/suggestions/nope/draft").status_code == 400


def test_step5_the_manager_approves_the_checklist_draft_and_it_is_live_at_once(client, db_session, world):
    """Step 5 is Fixed value skills: a Tenant Admin / Manager approves - live at once, no Cargora approval."""
    t, g, _ = world
    make_user(db_session, role=TENANT_ADMIN, email="ta@4s.example.com", tenant=t)
    db_session.commit()
    b = _compared(db_session, t, g, SPECS)
    assert login(client, "ta@4s.example.com").status_code == 200
    sid = client.get(f"/api/v1/checklist-compare/batches/{b.id}/suggestions").json()["suggested"][0]["id"]
    skill_id = client.post(f"/api/v1/checklist-compare/batches/{b.id}/suggestions/{sid}/draft").json()["skill_id"]
    assert skill_id in [x["id"] for x in client.get("/api/v1/fixed-value-skills").json()["skills"]]
    s = client.get(f"/api/v1/checklist-compare/batches/{b.id}/suggestions").json()
    assert s["suggested"][0]["skill"]["stage"] == "draft"
    assert client.post(f"/api/v1/fixed-value-skills/{skill_id}/approve").status_code == 200
    s = client.get(f"/api/v1/checklist-compare/batches/{b.id}/suggestions").json()
    assert s["suggested"][0]["skill"]["stage"] == "approved"


def test_an_old_skills_draft_from_a_checklist_moves_to_fixed_value_skills(client, db_session, world):
    """M5: a Skills draft made from a checklist before 13 Dec 2026 is listed and moved by a person, one by one."""
    from app.core import checklist_suggest as cs
    from app.models.fixed_value_skill import FixedValueSkill
    from app.core.erp_learning_suggest import _learned_skill
    from app.models.skill import SkillNote, SkillRule

    t, g, _ = world
    make_user(db_session, role=TENANT_ADMIN, email="ta@4s.example.com", tenant=t)
    b = _compared(db_session, t, g, SPECS)
    item = cs.suggestions(db_session, b)["suggested"][0]
    sk = _learned_skill(db_session)
    note = SkillNote(source=cs.SOURCE, transcript="Checklist comparison", english="x")
    db_session.add(note)
    db_session.flush()
    old = SkillRule(skill_id=sk.id, note_id=note.id, rule_type="default_value", title="Incoterms: CIF", plain="Incoterms should be CIF.",
                    when=[], then={"field": item["field"], "value": item["value"]}, scope_kind="customer", tenant_id=t.id,
                    applies_in="cargora", stream=item["stream"] or "", party_name=item["party"], job_field=item["field"],
                    job_field_display="Incoterms", template_id=item["template_id"], status="draft")
    db_session.add(old)
    db_session.commit()
    assert login(client, "ta@4s.example.com").status_code == 200
    card = client.get(f"/api/v1/checklist-compare/batches/{b.id}/suggestions").json()["suggested"][0]["skill"]
    assert (card["kind"], card["movable"]) == ("rule", True)
    drafts = client.get("/api/v1/fixed-value-skills/old-checklist-drafts").json()["drafts"]
    assert [d["id"] for d in drafts] == [old.id]
    r = client.post(f"/api/v1/fixed-value-skills/old-checklist-drafts/{old.id}/move")
    assert r.status_code == 200, r.text
    db_session.expire_all()
    new = db_session.get(FixedValueSkill, r.json()["id"])
    assert (new.status, new.field, new.value, new.client) == ("draft", item["field"], item["value"], item["party"])
    assert "Incoterms should be CIF." in new.note
    assert db_session.get(SkillRule, old.id).status == "retired"
    assert client.get("/api/v1/fixed-value-skills/old-checklist-drafts").json()["drafts"] == []
    card = client.get(f"/api/v1/checklist-compare/batches/{b.id}/suggestions").json()["suggested"][0]["skill"]
    assert (card["kind"], card["id"]) == ("fixed", new.id)
    assert client.post(f"/api/v1/fixed-value-skills/old-checklist-drafts/{old.id}/move").status_code == 404
