"""Fixed value skills: the most specific live skill sets a job's field (client + branch > client >
branch > Shipment Type), a person's value wins, a stopped skill gives the reading back, Excel-only
columns are set in the workbook, approval by a Tenant Admin / Manager is live at once and the SaaS
Admin confirms after, and the Excel upload creates / changes skills."""
import io
from datetime import datetime, timezone

from app.core import fixed_value_skills as fvs
from app.models.custom_field import CustomField
from app.models.fixed_value_skill import FixedValueSkill, FixedValueSkillChange
from app.models.job import Job, JobFieldValue
from app.models.template_group import TemplateGroup
from app.models.user import MANAGER, SUPER_ADMIN, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user

INS = "insurance_percentage"


def _world(db):
    tenant = make_tenant(db)
    group = TemplateGroup(tenant_id=tenant.id, name="Air import", status="approved", mode="Air Import",
                          entry_mode="excel",
                          excel_config={"sheets": [{"sheet": "GENERAL", "scope": "job", "columns": [
                              {"header": "InsPer", "field": INS},
                              {"header": "IGST_LevyNotn", "value": ""},
                              {"header": "Mode", "field": "mode_field", "value": "AIR"}]}]})
    db.add(group)
    db.commit()
    db.add(CustomField(tenant_id=tenant.id, group_id=group.id, label_name=INS, kind="hardcoded",
                       hardcoded_value="1.125", display_label="Insurance Rate (%)"))
    db.commit()
    return tenant, group


def _job(db, tenant, group, ref, client, branch, ins="1.125"):
    job = Job(tenant_id=tenant.id, group_id=group.id, reference=ref, status="extracted",
              erp_captured={"ERP_Job_No": f"{branch}/AI/1"})
    db.add(job)
    db.commit()
    db.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name=INS, extracted_value=ins))
    db.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name="Consignee", extracted_value=client))
    db.commit()
    return job


def _skill(db, tenant, group=None, value="0", live=True, **kw):
    s = FixedValueSkill(tenant_id=tenant.id if tenant else None, group_id=group.id if group else None,
                        field=kw.pop("field", INS), value=value, status="live" if live else "draft",
                        approved_at=datetime.now(timezone.utc), **kw)
    db.add(s)
    db.commit()
    return s


def _ins(db, job):
    return db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.label_name == INS).one()


def test_the_most_specific_live_skill_sets_the_field(db_session):
    db = db_session
    tenant, group = _world(db)
    _skill(db, tenant, group, "0.5")                                                        # whole Shipment Type
    _skill(db, tenant, group, "0.03", client="NOKIA SOLUTIONS", client_key=fvs_key("NOKIA SOLUTIONS"))
    _skill(db, tenant, group, "0.02", client="Nokia Solutions", client_key=fvs_key("NOKIA SOLUTIONS"), branch="BLR")
    _skill(db, tenant, group, "9", branch="MAA", live=False)                                 # a draft never applies
    blr = _job(db, tenant, group, "J1", "Nokia Solutions Pvt Ltd", "BLR")
    maa = _job(db, tenant, group, "J2", "NOKIA SOLUTIONS PRIVATE LIMITED", "MAA")
    other = _job(db, tenant, group, "J3", "Juniper", "MAA")
    for j in (blr, maa, other):
        fvs.apply_to_job(db, j)
    db.commit()
    assert [_ins(db, j).value for j in (blr, maa, other)] == ["0.02", "0.03", "0.5"]
    fv = _ins(db, blr)
    assert fv.value_source == "skill" and "Fixed value skill" in fv.source_note


def fvs_key(name):
    from app.core.skill_party import client_key

    return client_key(name)


def test_a_person_wins_only_if_empty_keeps_the_document_and_a_stopped_skill_gives_the_reading_back(db_session):
    db = db_session
    tenant, group = _world(db)
    s = _skill(db, tenant, group, "0.03")
    typed = _job(db, tenant, group, "J1", "A", "BLR")
    _ins(db, typed).corrected_value = "0.07"
    plain = _job(db, tenant, group, "J2", "A", "BLR")
    db.commit()
    fvs.apply_to_job(db, typed)
    fvs.apply_to_job(db, plain)
    db.commit()
    assert _ins(db, typed).value == "0.07" and _ins(db, plain).value == "0.03"

    s.status = "stopped"
    db.commit()
    assert fvs.refresh_open_jobs(db, s) == 1
    db.commit()
    fv = _ins(db, plain)
    assert fv.value == "1.125" and fv.value_source is None                  # the reading it replaced

    s2 = _skill(db, tenant, group, "0.09", mode="if_empty")
    fvs.apply_to_job(db, plain)
    db.commit()
    assert _ins(db, plain).value == "1.125"                                 # the document gave a value
    empty = _job(db, tenant, group, "J3", "A", "BLR", ins="")
    fvs.apply_to_job(db, empty)
    db.commit()
    assert _ins(db, empty).value == "0.09" and s2.id


def test_a_sent_job_is_left_alone_unless_its_excel_is_being_built(db_session):
    db = db_session
    tenant, group = _world(db)
    _skill(db, tenant, group, "0.03")
    job = _job(db, tenant, group, "J1", "A", "BLR")
    job.erp_submitted_at = datetime.now(timezone.utc)
    db.commit()
    assert fvs.apply_to_job(db, job) == []
    assert fvs.apply_to_job(db, job, force=True)


def test_excel_columns_are_set_in_the_workbook_config(db_session):
    db = db_session
    tenant, group = _world(db)
    _skill(db, tenant, group, "56/2018", target="excel", excel_sheet="GENERAL", excel_column="IGST_LevyNotn", field="")
    _skill(db, tenant, group, "SEA", target="excel", excel_sheet="general", excel_column="mode", field="", mode="if_empty")
    job = _job(db, tenant, group, "J1", "A", "BLR")
    cfg, done = fvs.apply_to_config(db, job, group.excel_config)
    cols = {c["header"]: c for c in cfg["sheets"][0]["columns"]}
    assert cols["IGST_LevyNotn"]["value"] == "56/2018"
    assert cols["Mode"] == {"header": "Mode", "field": "mode_field", "value": "SEA"}   # the field first, then this
    assert group.excel_config["sheets"][0]["columns"][1]["value"] == ""                # the template is untouched
    assert len(done) == 2


def test_the_workbook_build_carries_the_skill_values(db_session, monkeypatch):
    db = db_session
    tenant, group = _world(db)
    _skill(db, tenant, group, "0.03")
    _skill(db, tenant, group, "56/2018", target="excel", excel_sheet="GENERAL", excel_column="IGST_LevyNotn", field="")
    job = _job(db, tenant, group, "J1", "A", "BLR")
    seen = {}

    def fake_build(cfg, values, rows, target_dir, tpl, name_as=None):
        seen.update(cfg=cfg, values=dict(values))
        return target_dir / "x.xlsx"

    monkeypatch.setattr("app.core.excel_entry.build_for_job", fake_build)
    from app.api.v1.jobs import _build_job_excel

    _build_job_excel(db, job, out_dir="/tmp/fvs-test-excel")
    assert seen["values"][INS] == "0.03"
    assert seen["cfg"]["sheets"][0]["columns"][1]["value"] == "56/2018"


def test_manager_approves_live_at_once_saas_admin_confirms_after_and_history_is_kept(client, db_session):
    db = db_session
    tenant, group = _world(db)
    job = _job(db, tenant, group, "J1", "Nokia", "BLR")
    make_user(db, role=TENANT_ADMIN, tenant=tenant, email="ta@example.com")       # a Manager needs one to log in
    make_user(db, role=MANAGER, tenant=tenant, email="m@example.com", full_name="Manager M")
    login(client, "m@example.com")
    r = client.post("/api/v1/fixed-value-skills", json={
        "group_id": group.id, "client": "Nokia", "field": INS, "field_display": "Insurance Rate (%)",
        "value": "0.03", "approve": True})
    assert r.status_code == 200, r.text
    assert r.json()["jobs_updated"] == 1
    sid = r.json()["id"]
    db.expire_all()
    s = db.get(FixedValueSkill, sid)
    assert (s.status, s.review, s.approved_by_name) == ("live", "pending", "Manager M")
    assert _ins(db, job).value == "0.03"

    r = client.put(f"/api/v1/fixed-value-skills/{sid}", json={
        "group_id": group.id, "client": "Nokia", "field": INS, "value": "0.04"})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert _ins(db, job).value == "0.04"
    assert client.post(f"/api/v1/fixed-value-skills/{sid}/confirm").status_code == 403   # not the Manager's

    make_user(db, role=SUPER_ADMIN, email="sa@example.com", full_name="Cargora")
    client.cookies.clear()
    login(client, "sa@example.com")
    assert [x["id"] for x in client.get("/api/v1/fixed-value-skills?review=pending").json()["skills"]] == [sid]
    assert client.post(f"/api/v1/fixed-value-skills/{sid}/confirm").status_code == 200
    db.expire_all()
    assert db.get(FixedValueSkill, sid).review == "confirmed"
    actions = [c.action for c in db.query(FixedValueSkillChange).filter(FixedValueSkillChange.skill_id == sid)
               .order_by(FixedValueSkillChange.created_at)]
    assert actions == ["created", "approved", "edited", "confirmed"]


def test_a_customer_cannot_make_a_trade_skill_or_touch_another_customers(client, db_session):
    db = db_session
    tenant, group = _world(db)
    other = make_tenant(db, name="Other")
    theirs = _skill(db, other, None, "1")
    make_user(db, role=TENANT_ADMIN, tenant=tenant, email="ta@example.com")
    login(client, "ta@example.com")
    assert client.post(f"/api/v1/fixed-value-skills/{theirs.id}/stop").status_code == 404
    r = client.post("/api/v1/fixed-value-skills", json={"tenant_id": other.id, "field": INS, "value": "1"})
    assert r.status_code == 200
    db.expire_all()
    assert db.get(FixedValueSkill, r.json()["id"]).tenant_id == tenant.id         # always their own


def test_excel_upload_creates_changes_and_reports_bad_rows(client, db_session):
    from openpyxl import Workbook

    db = db_session
    tenant, group = _world(db)
    old = _skill(db, tenant, group, "0.5", client="Nokia", client_key=fvs_key("Nokia"))
    make_user(db, role=TENANT_ADMIN, tenant=tenant, email="ta@example.com")
    login(client, "ta@example.com")
    from app.api.v1.fixed_value_skills import HEADERS

    wb = Workbook()
    ws = wb.active
    ws.append(HEADERS)
    ws.append(["Air import", "", "", "Nokia", "Cargora field", "Insurance Rate (%)", "", "", "0.03", "Always", "", ""])
    ws.append(["Air import", "", "BLR", "Terex", "Cargora field", INS, "", "", "0.0005", "Only if empty", "", ""])
    ws.append(["Air import", "", "", "", "Excel column", "", "GENERAL", "IGST_LevyNotn", "56/2018", "Always", "", ""])
    ws.append(["Sea import", "", "", "", "Cargora field", INS, "", "", "1", "Always", "", ""])
    ws.append(["Air import", "", "", "", "Cargora field", "No Such Field", "", "", "1", "Always", "", ""])
    buf = io.BytesIO()
    wb.save(buf)
    r = client.post("/api/v1/fixed-value-skills/import", files={"file": ("s.xlsx", buf.getvalue())},
                    data={"approve": "true"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["created"], out["changed"]) == (2, 1)
    assert [e["row"] for e in out["errors"]] == [5, 6]
    db.expire_all()
    assert db.get(FixedValueSkill, old.id).value == "0.03"
    terex = db.query(FixedValueSkill).filter(FixedValueSkill.client == "Terex").one()
    assert (terex.branch, terex.mode, terex.status) == ("BLR", "if_empty", "live")
    got = client.get("/api/v1/fixed-value-skills/export")
    assert got.status_code == 200 and got.content[:2] == b"PK"
