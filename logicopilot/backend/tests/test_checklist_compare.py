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


# ---- step 3: compare what Cargora sent with the latest checklist (app/core/checklist_read.py) ----

CATALOG = {"job": [{"field": "Invoice Number", "label": "Invoice No", "column": "INV_NO"},
                   {"field": "Incoterms", "label": "Incoterms", "column": "TOI"},
                   {"field": "Port Code", "label": "Port", "column": "PORT"},
                   {"field": "Gross Weight", "label": "Gross Weight", "column": "GW"},
                   {"field": "Marks", "label": "Marks", "column": "MARKS"}],
           "lines": {"ITEMS": {"scope": "item", "fields": [{"field": "CTH", "label": "CTH", "column": "CTH"},
                                                          {"field": "Description", "label": "Description", "column": "DESC"}]}}}
SENT = {"job": {"Invoice Number": "P347612", "Incoterms": "FOB", "Port Code": "BLR", "Gross Weight": "8.37", "Marks": "NOMAWB"},
        "lines": {"ITEMS": [{"#row": "1", "CTH": "85238020", "Description": "SOFTWARE KIT"},
                            {"#row": "2", "CTH": "90189099", "Description": "SENSOR"}]}}


def test_differences_only_where_the_checklist_shows_another_value():
    from app.core import checklist_read as cr

    read = cr.clean_read({"job": {"Invoice Number": "P347612", "Incoterms": "CIF", "Port Code": "INBLR4",
                                  "Gross Weight": "8.370", "Marks": None},
                          "lines": {"ITEMS": [{"CTH": "85238020", "Description": "software kit"},
                                              {"CTH": "90189090", "Description": "SENSOR"}]}}, CATALOG)
    items = cr.differences(SENT, read, CATALOG)
    got = {(i["field"], i["line"]): i["nature"] for i in items}
    # same value written differently (8.37 = 8.370, case) and a field the checklist does not show: no difference
    assert got == {("Incoterms", None): "changed", ("Port Code", None): "format", ("CTH", 2): "changed"}
    assert cr.counts(items) == {"changed": 2, "format": 1, "added": 0, "missing": 0}
    assert next(i for i in items if i["field"] == "Incoterms")["label"] == "Incoterms"


def test_compare_reads_the_latest_checklist_and_lists_changes_by_field(client, db_session, world, session_factory, monkeypatch):
    import app.db.session as dbs
    from app.core import checklist_read as cr
    from app.core import erp_learning as el
    from app.models.erp_learning import ErpJobSnapshot

    t, g, jobs = world
    make_user(db_session, role=TENANT_ADMIN, email="ta@4s.example.com", tenant=t)
    make_user(db_session, role=OPERATOR, email="op@4s.example.com", tenant=t)
    assert login(client, "op@4s.example.com").status_code == 200

    def fake_sent(db, job_id, **_kw):          # what Cargora sent (the Excel build is tested in test_erp_learning)
        snap = ErpJobSnapshot(tenant_id=t.id, job_id=job_id, kind="sent", source="rebuilt", fields=SENT)
        db.add(snap)
        db.commit()
        return {"snapshot_id": snap.id, "source": "rebuilt"}

    seen = {}

    def fake_read(path, catalog, tenant_id=None):
        seen["catalog"] = catalog
        return cr.clean_read({"job": {"Incoterms": "CIF", "Port Code": "BLR"}, "lines": {}}, catalog)

    monkeypatch.setattr(el, "record_sent", fake_sent)
    monkeypatch.setattr(cr, "read_checklist", fake_read)
    monkeypatch.setattr(dbs, "SessionLocal", session_factory)

    b = client.post("/api/v1/checklist-compare/batches", json={"stream": "Air Import", "job_ids": [jobs[0].id, jobs[1].id]}).json()
    # nothing ready yet: refused
    assert client.post(f"/api/v1/checklist-compare/batches/{b['id']}/compare", json={}).status_code == 400
    files = [("files", ("l1.pdf", _pdf("Job No: MAA/AI/37528/26-27"), "application/pdf")),
             ("files", ("l2.pdf", _pdf("Job No: MAA/AI/37515/26-27"), "application/pdf"))]
    client.post(f"/api/v1/checklist-compare/batches/{b['id']}/uploads", files=files)
    r = client.post(f"/api/v1/checklist-compare/batches/{b['id']}/compare", json={})
    assert r.status_code == 200
    # the AI never sees what was sent - only the field names, labels and ERP columns
    assert "FOB" not in str(seen["catalog"]) and {e["field"] for e in seen["catalog"]["job"]} == set(SENT["job"])
    batch = client.get(f"/api/v1/checklist-compare/batches/{b['id']}").json()
    assert batch["compared"] == 2 and batch["comparing"] == 0 and batch["status"] == "compared"
    row = batch["job_rows"][0]["compare"]
    assert row["state"] == "done" and row["counts"]["changed"] == 1
    assert [i["field"] for i in row["items"]] == ["Incoterms"]
    top = batch["by_field"][0]
    assert (top["field"], top["jobs"], top["kind"]) == ("Incoterms", 2, "change") and top["examples"][0]["checklist"] == "CIF"


def test_compare_failure_is_kept_per_job(db_session, world, monkeypatch):
    from app.core import checklist_read as cr
    from app.models.checklist_compare import ChecklistBatch

    t, g, jobs = world
    b = ChecklistBatch(tenant_id=t.id, name="x", stream="Air Import")
    db_session.add(b)
    db_session.flush()
    row = ChecklistBatchJob(batch_id=b.id, job_id=jobs[1].id, erp_job_no="MAA/AI/37528/26-27")
    db_session.add(row)
    db_session.commit()
    cr.compare_row(db_session, row)
    assert row.diff["state"] == "failed" and "No latest checklist" in row.compare_error


# ---- step 4: suggested skills (app/core/checklist_suggest.py) ----

def _compared(db_session, t, g, specs, *, client="", days_apart=5):
    """A comparison whose jobs are compared: specs = [(job_no, sent {field: v}, checklist {field: v})]."""
    from datetime import datetime, timedelta, timezone

    from app.core import checklist_read as cr
    from app.models.checklist_compare import ChecklistBatch

    b = ChecklistBatch(tenant_id=t.id, name="Air Import · Juniper", stream="Air Import", client=client, status="compared")
    db_session.add(b)
    db_session.flush()
    cat = {"job": [{"field": f, "label": f, "column": ""} for f in specs[0][1]], "lines": {}}
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    for i, (no, sent, seen) in enumerate(specs):
        j = Job(tenant_id=t.id, group_id=g.id, reference=no, status="completed", erp_captured={"ERP_Job_No": {"value": no}},
                erp_submitted_at=start + timedelta(days=i * days_apart))
        db_session.add(j)
        db_session.flush()
        db_session.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="ERP Consignee Name",
                                     extracted_value="JUNIPER NETWORKS SOLUTION INDIA PRIVATE LIMITED"))
        read = cr.clean_read({"job": seen}, cat)
        items = cr.differences({"job": sent}, read, cat)
        db_session.add(ChecklistBatchJob(batch_id=b.id, job_id=j.id, erp_job_no=no, before_data={"job": sent}, after_data=read,
                                         diff={"state": "done", "items": items, "counts": cr.counts(items)}))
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
    assert s["suggested"][0]["party"] == "JUNIPER NETWORKS SOLUTION INDIA PRIVATE LIMITED"   # every job is one client
    assert [x["field"] for x in s["never"]] == ["BE Date"]                                  # a date: never a skill
    assert [x["field"] for x in s["by_hand"]] == ["Exchange Rate"]                          # a different value each job
    assert s["held"] == []


def test_one_shipment_is_held_and_a_draft_is_made_once(client, db_session, world):
    from app.models.skill import SkillNote, SkillRule

    t, g, jobs = world
    t.skills_customer_access = True
    make_user(db_session, role=TENANT_ADMIN, email="ta@4s.example.com", tenant=t)
    make_user(db_session, role=OPERATOR, email="op@4s.example.com", tenant=t)
    db_session.commit()
    b = _compared(db_session, t, g, SPECS, days_apart=0)          # all sent the same day: most likely one flight
    assert login(client, "op@4s.example.com").status_code == 200
    s = client.get(f"/api/v1/checklist-compare/batches/{b.id}/suggestions").json()
    assert s["suggested"] == [] and [x["field"] for x in s["held"]] == ["Incoterms"] and s["skills_on"] is True
    sid = s["held"][0]["id"]
    r = client.post(f"/api/v1/checklist-compare/batches/{b.id}/suggestions/{sid}/draft").json()
    rule = db_session.get(SkillRule, r["rule_id"])
    assert r["existing"] is False and rule.status == "draft" and rule.then == {"field": "Incoterms", "value": "CIF"}
    assert rule.tenant_id == t.id and rule.template_id == g.id and rule.taught_by_name
    assert db_session.get(SkillNote, rule.note_id).source == "checklist"
    # the suggestion now shows its draft, and pressing again makes no second one
    assert r["suggestions"]["held"][0]["skill"]["status"] == "draft"
    again = client.post(f"/api/v1/checklist-compare/batches/{b.id}/suggestions/{sid}/draft").json()
    assert again == {**again, "rule_id": rule.id, "existing": True}
    assert db_session.query(SkillRule).filter(SkillRule.job_field == "Incoterms").count() == 1
    assert client.post(f"/api/v1/checklist-compare/batches/{b.id}/suggestions/nope/draft").status_code == 400


def test_step5_a_checklist_draft_goes_through_the_normal_skills_approval(client, db_session, world):
    """Step 5 is the Skills flow: the draft shows in Skills, is tested, the Tenant Admin sends it to Cargora."""
    from app.models.skill import SkillRequest

    t, g, _ = world
    t.skills_customer_access = True
    make_user(db_session, role=TENANT_ADMIN, email="ta@4s.example.com", tenant=t)
    db_session.commit()
    b = _compared(db_session, t, g, SPECS)
    assert login(client, "ta@4s.example.com").status_code == 200
    sid = client.get(f"/api/v1/checklist-compare/batches/{b.id}/suggestions").json()["suggested"][0]["id"]
    rule_id = client.post(f"/api/v1/checklist-compare/batches/{b.id}/suggestions/{sid}/draft").json()["rule_id"]
    mine = client.get("/api/v1/my-skills").json()
    assert rule_id in str(mine)                                          # listed in Skills
    assert client.post(f"/api/v1/my-skills/{rule_id}/test").status_code == 200
    r = client.post(f"/api/v1/my-skills/{rule_id}/submit", json={"note": "from the Juniper checklists"})
    assert r.status_code == 200, r.text
    req = db_session.query(SkillRequest).filter(SkillRequest.rule_id == rule_id, SkillRequest.status == "pending").one()
    assert req.kind == "approve" and req.stage == "cargora"              # waits for the Cargora team's final yes
    s = client.get(f"/api/v1/checklist-compare/batches/{b.id}/suggestions").json()
    assert s["suggested"][0]["skill"]["status"] == "draft"               # live only after Cargora approves
    assert s["suggested"][0]["skill"]["stage"] == "cargora"              # the page says: waiting for Cargora
    from app.models.skill import SkillRule

    db_session.get(SkillRule, rule_id).status = "approved"
    db_session.commit()
    s = client.get(f"/api/v1/checklist-compare/batches/{b.id}/suggestions").json()
    assert s["suggested"][0]["skill"]["stage"] == "approved"


def test_before_is_the_excel_uploaded_to_the_erp_not_a_rebuild(db_session, world, monkeypatch):
    """Cargora sent = the workbook the robot uploaded (jobs/_erp_captured/<job>/*.xlsx); rebuilt only without it."""
    import app.core.erp_learning as el
    import app.core.erp_learning_map as elm
    import app.core.erp_rules as er
    from app.core import checklist_read as cr

    t, g, jobs = world
    g.excel_config = {"sheets": []}
    db_session.commit()
    job = jobs[1]
    folder = Path(get_settings().uploads_dir) / "jobs" / "_erp_captured" / job.id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "JOB-134FC3.xlsx").write_bytes(b"workbook")
    read = []
    monkeypatch.setattr(er, "effective_config", lambda grp: grp.excel_config)
    monkeypatch.setattr(elm, "read_as_fields", lambda path, cfg: read.append(Path(path).name) or {"job": {"Incoterms": "FOB"}, "lines": {}})
    monkeypatch.setattr(el, "record_sent", lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not rebuild")))
    fields, source, name = cr.sent_fields(db_session, job)
    assert source == "uploaded" and name.startswith("JOB-134FC3.xlsx|") and read == ["JOB-134FC3.xlsx"]
    assert fields["job"] == {"Incoterms": "FOB"}
