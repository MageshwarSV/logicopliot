"""Cargora ERP extension X0 + X1: off by default, device login, the field map from the ERP scripts,
capture on Save -> evidence + one "seen" snapshot for a Cargora job, read by quotation learning."""
import uuid

from app.core import erp_extension as ex
from app.core import party_learning as pl
from app.models.erp_extension import ErpObservation
from app.models.erp_learning import ErpJobSnapshot
from app.models.erp_script import ErpScript
from app.models.job import Job, JobFieldValue
from app.models.template_group import TemplateGroup
from app.models.user import OPERATOR, SUPER_ADMIN
from tests.conftest import login, make_tenant, make_user

STEPS = [
    {"action": "get_text", "selector": "#txtJobNo", "capture_as": "ERP_Job_No"},
    {"action": "select", "selector": "#puOrgAddress_ddlCodeTop", "frames": ["#ifrmInfo"],
     "field_label": "ERP Importer Address / Branch Code"},
    {"action": "fill", "selector": "#txtName", "field_label": "Erp Entry Name", "disabled": True},
    {"action": "click", "selector": "#TaskButtons1_dvSave", "description": "Save"},
    {"action": "click", "selector": "#btnOther", "description": "Close"},
]


def _setup(client, db):
    t = make_tenant(db, name=f"E-{uuid.uuid4().hex[:5]}")
    g = TemplateGroup(tenant_id=t.id, name="Air import", status="approved")
    db.add(g)
    db.commit()
    db.add(ErpScript(tenant_id=t.id, name="SOFTLINK", url="https://4slogistics.liveimpex.pro", status="ready", steps=STEPS))
    op = make_user(db, role=OPERATOR, tenant=t, email=f"op-{uuid.uuid4().hex[:6]}@x.com", full_name="Malar")
    db.commit()
    return t, g, op


def test_off_by_default_then_login_and_config(client, db_session):
    t, _g, op = _setup(client, db_session)
    body = {"email": op.email, "password": "TestPass123", "label": "Chrome", "version": "1.0.0"}
    r = client.post("/api/v1/ext/login", json=body)
    assert r.status_code == 403 and "not switched on" in r.json()["detail"]
    sa = make_user(db_session, role=SUPER_ADMIN, email=f"sa-{uuid.uuid4().hex[:6]}@x.com")
    assert login(client, sa.email).status_code == 200
    assert client.put("/api/v1/ext-admin/enabled", json={"tenant_id": t.id, "enabled": True}).json()["enabled"] is True
    client.cookies.clear()
    assert client.post("/api/v1/ext/login", json={**body, "password": "wrong"}).status_code == 401
    token = client.post("/api/v1/ext/login", json=body).json()["token"]
    h = {"X-Cargora-Ext-Token": token}
    cfg = client.get("/api/v1/ext/config", headers=h).json()
    assert "TaskButtons1_dvSave" in cfg["save_ids"] and "txtJobNo" in cfg["job_no_ids"] and "btnOther" not in cfg["save_ids"]
    assert client.get("/api/v1/ext/config", headers={"X-Cargora-Ext-Token": "nope"}).status_code == 401
    # switching off stops every device at once
    ex.set_enabled(db_session, t.id, False)
    assert client.get("/api/v1/ext/config", headers=h).status_code == 401


def test_save_becomes_evidence_and_a_seen_snapshot_for_learning(client, db_session):
    t, g, op = _setup(client, db_session)
    ex.set_enabled(db_session, t.id, True)
    d, _tok = ex.new_device(db_session, op, "Chrome", "1.0.0")
    job = Job(tenant_id=t.id, group_id=g.id, reference="JOB-1", status="completed",
              erp_captured={"ERP_Job_No": {"value": "MAA/AI/36484/26-27"}})
    db_session.add(job)
    db_session.commit()
    fields = {"top": {"txtJobNo": "MAA/AI/36484/26-27", "__VIEWSTATE": "x" * 9000, "h_winImportJob_top": "100"},
              "#ifrmInfo": {"puQuotationPopup_txtName": "1", "puQuotationPopup_hdnId": "1950", "puOrgAddress_ddlCodeTop": "CHENNAI NEW",
                            "puOrgName_txtName": "NOKIA SOLUTIONS AND NETWORKS INDIA PRIVATE LIMITED", "txtOther": "kept raw"}}
    out = ex.observe(db_session, d, event="save", erp_job_no=None, page="/Jobs/AirImport.aspx", fields=fields)
    assert out["erp_job_no"] == "MAA/AI/36484/26-27" and out["cargora_job"] is True and out["snapshot"]
    obs = db_session.query(ErpObservation).one()
    assert "__VIEWSTATE" not in obs.fields["top"] and "h_winImportJob_top" not in obs.fields["top"]
    assert obs.fields["#ifrmInfo"]["txtOther"] == "kept raw"
    snap = db_session.get(ErpJobSnapshot, out["snapshot"])
    # the Quotation box holds the quotation NUMBER - never taken as the quotation name
    assert snap.kind == "seen" and snap.fields["header"] == {"quotation_no": "1", "quotation_id": "1950"}
    assert snap.fields["job"]["ERP Importer Address / Branch Code"] == "CHENNAI NEW"
    assert snap.fields["job"]["ERP Consignee Name"] == "NOKIA SOLUTIONS AND NETWORKS INDIA PRIVATE LIMITED"
    # a second Save updates the same snapshot, never a new one; robot logic ("final") is untouched
    ex.observe(db_session, d, event="save", erp_job_no="MAA/AI/36484/26-27", page="", fields=fields)
    assert db_session.query(ErpJobSnapshot).filter(ErpJobSnapshot.kind == "seen").count() == 1
    assert db_session.query(ErpJobSnapshot).filter(ErpJobSnapshot.kind == "final").count() == 0
    # quotation learning reads it: two such jobs for one forwarder -> learned
    db_session.add(JobFieldValue(tenant_id=t.id, job_id=job.id, label_name="Quotation Name", extracted_value="Kuehne Nagel"))
    j2 = Job(tenant_id=t.id, group_id=g.id, reference="MAA/AI/36485/26-27", status="completed")
    db_session.add(j2)
    db_session.commit()
    db_session.add(JobFieldValue(tenant_id=t.id, job_id=j2.id, label_name="Quotation Name", extracted_value="Kuehne Nagel"))
    db_session.commit()
    ex.observe(db_session, d, event="save", erp_job_no="MAA/AI/36485/26-27", page="", fields=fields)
    pl._cache.clear()
    assert pl.learned_party(db_session, t.id, "Kuehne Nagel", pl.QUOTATION) is None        # a number is not a name
    # importer learning does learn from what was seen on Save (name + branch)
    db_session.add_all([JobFieldValue(tenant_id=t.id, job_id=jid, label_name="Consignee", extracted_value="Nokia Solutions & Networks India Pvt Ltd")
                        for jid in (job.id, j2.id)])
    db_session.commit()
    pl._cache.clear()
    assert pl.learned_party(db_session, t.id, "Nokia Solutions and Networks India Private Limited") == (
        "NOKIA SOLUTIONS AND NETWORKS INDIA PRIVATE LIMITED", "CHENNAI NEW", 2)


def test_manual_erp_job_is_kept_as_evidence_only(client, db_session):
    t, _g, op = _setup(client, db_session)
    ex.set_enabled(db_session, t.id, True)
    d, _tok = ex.new_device(db_session, op, "Chrome", "1.0.0")
    out = ex.observe(db_session, d, event="save", erp_job_no=None, page="",
                     fields={"top": {"txtJobNo": "BLR/SE/2111/26-27"}})
    assert out["cargora_job"] is False and out["snapshot"] is None
    assert db_session.query(ErpObservation).filter(ErpObservation.erp_job_no == "BLR/SE/2111/26-27").count() == 1


def test_branch_without_a_quotation_is_not_a_quotation_and_no_branch_is_empty():
    job, header = ex.map_fields({"#ifrmInfo": {"puOrgAddress_ddlCodeTop": "ORAGADAM (8)", "puQuotationPopup_txtName": ""}},
                                {"puOrgAddress_ddlCodeTop": ["ERP Importer Address / Branch Code"]})
    assert header == {} and job == {"ERP Importer Address / Branch Code": "ORAGADAM (8)"}
    job, _h = ex.map_fields({"#ifrmInfo": {"puOrgAddress_ddlCodeTop": "0 (0)"}},
                            {"puOrgAddress_ddlCodeTop": ["ERP Importer Address / Branch Code"]})
    assert job == {}
