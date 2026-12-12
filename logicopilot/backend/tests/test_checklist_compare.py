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
