"""Product Master phase 7: the shadow comparison against past jobs. Each past job's sent ERP Excel (and the
team's later checklist changes) is set beside what the Product Master would have put in each mapped column.
Read only: nothing on the job or its files changes."""
from datetime import datetime, timezone

import openpyxl
import pytest

from app.core import erp_rules
from app.core import fixed_value_skills as fvs
from app.core import product_lookup as pl
from app.core import product_shadow as ps
from app.core import skill_party
from app.models.checklist_compare import ChecklistBatch, ChecklistBatchJob
from app.models.job import Job
from app.models.product_master import Product, ProductDutyTreatment
from app.models.template_group import TemplateGroup
from app.models.user import SUPER_ADMIN
from tests.conftest import login, make_tenant, make_user

BASE = "/api/v1/product-master"
HEAD = ["Part No", "Item Description", "RITC", "BCDNotn", "BCD Sr No", "Qty"]
CONFIG = {"sheets": [
    {"sheet": "Header", "scope": "job", "columns": [{"header": "BE Type", "field": "be_type"}]},
    {"sheet": "Items", "scope": "line", "header_row": 1, "columns": [
        {"header": "Part No", "field": "item_material_code"}, {"header": "Item Description", "field": "product_description"},
        {"header": "RITC", "field": "cth"}, {"header": "BCDNotn"}, {"header": "BCD Sr No"}, {"header": "Qty", "field": "quantity"}]}]}


def _excel(path, rows):
    wb = openpyxl.Workbook()
    wb.active.title = "Header"
    wb.active.append(["BE Type"]); wb.active.append(["H"])
    ws = wb.create_sheet("Items")
    for r in [HEAD] + rows:
        ws.append(r)
    wb.save(path)


@pytest.fixture()
def shadow(client, db_session, monkeypatch, tmp_path):
    ps.BACKGROUND = False
    pl.clear_cache()
    tenant = make_tenant(db_session)
    g = TemplateGroup(tenant_id=tenant.id, name="4S - Air Import", mode="Air Import", status="approved")
    db_session.add(g); db_session.commit()
    monkeypatch.setattr(erp_rules, "effective_config", lambda grp: CONFIG)
    monkeypatch.setattr(fvs, "excel_columns", lambda db, gid: [
        {"sheet": "Items", "column": c["header"], "field": c.get("field", ""), "on_screen": False, "now": ""}
        for c in CONFIG["sheets"][1]["columns"]])
    monkeypatch.setattr(skill_party, "job_party", lambda db, job, stream: "Acme Corp")
    files: dict[str, object] = {}
    monkeypatch.setattr(ps, "excel_file", lambda job: files.get(job.id))
    # The Product Master: P1 company-wide with a BCD value; P2's CTH differs from what was sent.
    p1 = Product(tenant_id=tenant.id, part_code="P1", part_key="P1", description="ONE", description_key="ONE",
                 cth="85177990", importer="", importer_key="", extra={}, sources=["manual"], source="manual")
    p2 = Product(tenant_id=tenant.id, part_code="P2", part_key="P2", description="TWO", description_key="TWO",
                 cth="84713010", importer="", importer_key="", extra={}, sources=["manual"], source="manual")
    db_session.add_all([p1, p2]); db_session.flush()
    db_session.add(ProductDutyTreatment(tenant_id=tenant.id, product_id=p1.id, duty_type="BCD", notification="50/2017",
                                        notification_key="50/2017", serial="368", status="active"))
    db_session.commit()
    make_user(db_session, role=SUPER_ADMIN, email="sa-sh@example.com", full_name="Cargora")
    login(client, "sa-sh@example.com")
    yield {"tenant": tenant, "group": g, "files": files, "tmp": tmp_path}
    ps.BACKGROUND = True
    pl.clear_cache()


def _job(db_session, s, ref, rows, sent=True):
    j = Job(tenant_id=s["tenant"].id, group_id=s["group"].id, reference=ref, status="completed",
            erp_submitted_at=datetime.now(timezone.utc) if sent else None)
    db_session.add(j); db_session.commit()
    path = s["tmp"] / f"{ref}.xlsx"
    _excel(path, rows)
    s["files"][j.id] = path
    return j


def _map(client, s):
    r = client.put(f"{BASE}/outputs", json={"tenant_id": s["tenant"].id, "group_id": s["group"].id, "mapping": {
        "CTH.code": {"sheet": "Items", "column": "RITC"}, "BCD.notification": {"sheet": "Items", "column": "BCDNotn"},
        "BCD.serial": {"sheet": "Items", "column": "BCD Sr No"}}})
    assert r.status_code == 200, r.text


def test_needs_columns_first(client, shadow):
    r = client.post(f"{BASE}/lookup/job-checks", json={"tenant_id": shadow["tenant"].id, "group_id": shadow["group"].id})
    assert r.status_code == 400 and "columns" in r.json()["detail"]


def test_past_jobs_compared_column_by_column(client, db_session, shadow):
    s = shadow
    _map(client, s)
    a = _job(db_session, s, "JOB-A", [["P1", "ONE", "85177990", "050/2017-Customs", "0368", 5],   # all the same
                                      ["P2", "TWO", "84713090", "", "", 1],                       # CTH differs
                                      ["P9", "NINE", "39231090", "", "", 1]])                     # no product
    _job(db_session, s, "JOB-B", [["P1", "ONE", "85177990", "", "", 2]])                          # BCD only in the PM
    _job(db_session, s, "JOB-C", [["P1", "ONE", "85177990", "", "", 2]], sent=False)              # never sent: left out
    # After entry the team changed line 2's CTH to the Product Master's answer (checklist comparison).
    batch = ChecklistBatch(tenant_id=s["tenant"].id, name="Dec")
    db_session.add(batch); db_session.flush()
    db_session.add(ChecklistBatchJob(batch_id=batch.id, job_id=a.id, compared_at=datetime.now(timezone.utc), diff={
        "state": "done", "items": [{"field": "cth", "sheet": "Items", "line": 2, "sent": "84713090",
                                    "checklist": "84713010", "nature": "changed"}]}))
    db_session.commit()
    before = s["files"][a.id].read_bytes()

    r = client.post(f"{BASE}/lookup/job-checks", json={"tenant_id": s["tenant"].id, "group_id": s["group"].id})
    assert r.status_code == 200, r.text
    c = r.json()
    assert c["status"] == "done", c
    n = c["counts"]
    assert (n["jobs"], n["lines"]) == (2, 4)
    # JOB-A line 1: CTH, BCD notn (050/2017-Customs = 50/2017), serial (0368 = 368) all same; line 2 CTH: the
    # team's final 84713010 = PM -> same, and a team change the PM had; line 3: pm_blank. JOB-B: CTH same,
    # BCD notn + serial only in the PM.
    assert n["slots"]["CTH.code"] == {"same": 3, "different": 0, "pm_blank": 1, "pm_only": 0}
    assert n["slots"]["BCD.notification"] == {"same": 1, "different": 0, "pm_blank": 0, "pm_only": 1}
    assert (n["team_changed"], n["pm_had_it"]) == (1, 1)
    assert c["samples"]["team_changed"][0]["final"] == "84713010" and c["samples"]["pm_blank"][0]["part_code"] == "P9"
    assert s["files"][a.id].read_bytes() == before                                    # the job's Excel untouched
    listed = client.get(f"{BASE}/lookup/checks", params={"tenant_id": s["tenant"].id, "kind": "jobs"}).json()
    assert [x["id"] for x in listed] == [c["id"]] and listed[0]["kind"] == "jobs"
    assert client.get(f"{BASE}/lookup/checks", params={"tenant_id": s["tenant"].id}).json() == []   # dump list


def test_norm():
    assert ps.norm("CTH.code", "8517.79.90") == "85177990"
    assert ps.norm("BCD.notification", "050/2017-Customs") == "50/2017"
    assert ps.norm("BCD.serial", "0368") == "368" and ps.norm("IGST_LEVY.flag", " y ") == "Y"
