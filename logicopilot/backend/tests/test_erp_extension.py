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


def test_side_panel_shows_the_open_job_its_checks_and_files(client, db_session, tmp_path):
    from app.models.custom_field import CustomField
    from app.models.job import JobDocument
    from app.models.template_document import TemplateDocument

    t, g, op = _setup(client, db_session)
    ex.set_enabled(db_session, t.id, True)
    _d, tok = ex.new_device(db_session, op, "Chrome", "1.3.0")
    h = {"X-Cargora-Ext-Token": tok}
    no = "MAA/AI/36484/26-27"
    job = Job(tenant_id=t.id, group_id=g.id, reference="JOB-1", status="completed", erp_status="ok",
              erp_captured={"ERP_Job_No": {"value": f" {no} "}, "erp_success_screenshot": {"file": "x.png"}})
    td = TemplateDocument(tenant_id=t.id, group_id=g.id, name="Invoice")
    db_session.add_all([job, td, TemplateDocument(tenant_id=t.id, group_id=g.id, name="Packing List"),
                        TemplateDocument(tenant_id=t.id, group_id=g.id, name="Insurance", is_required=False), CustomField(tenant_id=t.id, group_id=g.id, label_name="Port", display_label="Port of Entry")])
    db_session.commit()
    pdf = tmp_path / "inv.pdf"
    pdf.write_bytes(b"%PDF-1.4 test")
    docs = [JobDocument(tenant_id=t.id, job_id=job.id, template_document_id=td.id, file_path=str(pdf), file_index=i,
                        original_name="INV 1.pdf") for i in range(2)]
    vals = [JobFieldValue(tenant_id=t.id, job_id=job.id, label_name="Invoice Number", extracted_value=v)
            for v in ("INV-1", "INV-2", "INV-1")]
    port = JobFieldValue(tenant_id=t.id, job_id=job.id, label_name="Port", extracted_value="CHENNAI")
    fixed = JobFieldValue(tenant_id=t.id, job_id=job.id, label_name="Terms", extracted_value="CIF", corrected_value="FOB")
    db_session.add_all([*docs, *vals, port, fixed])
    db_session.commit()

    def item(label, status, fv=None):
        return {"key": label, "kind": "field", "label": label, "value": "v", "how": "why", "where": "",
                "status": status, "fv_ids": [fv.id] if fv else []}
    job.auto_erp_items = {"items": [item("Port", "default", port), item("Terms", "default", fixed),
                                    item("Packing List", "confirm"), item("CTH", "suggested"), item("Branch", "matched")]}
    db_session.commit()

    j = client.get("/api/v1/ext/job", params={"erp_job_no": no}, headers=h).json()
    assert j["linked"] and j["job_id"] == job.id and j["invoices"] == ["INV-1", "INV-2"]
    # a corrected value is done, an exact match needs nobody
    assert {x["label"]: x["value"] for x in j["to_check"]} == {"Packing List": "v", "Port of Entry": "CHENNAI"}
    assert [x["label"] for x in j["filled"]] == ["CTH"]
    # one file filling two documents shows once; screenshots of the robot never show
    assert [(f["title"], f["name"], f["group"]) for f in j["files"]] == [("Invoice", "INV 1.pdf", "documents")]
    assert j["missing"] == ["Packing List"]                       # required and did not come; optional ones are not told
    got = client.get("/api/v1/ext/job/file", params={"erp_job_no": no, "key": j["files"][0]["key"]}, headers=h)
    assert got.status_code == 200 and got.content == b"%PDF-1.4 test" and "pdf" in got.headers["content-type"]
    for bad in ("erp:x/../../etc/passwd", "mail:../meta.json", "nope", "doc:other"):
        assert client.get("/api/v1/ext/job/file", params={"erp_job_no": no, "key": bad}, headers=h).status_code == 404

    # not linked / another operator's job / another company / no sign-in
    assert client.get("/api/v1/ext/job", params={"erp_job_no": "MAA/AI/1111/26-27"}, headers=h).json()["reason"] == "not_linked"
    other = make_user(db_session, role=OPERATOR, tenant=t, email=f"o-{uuid.uuid4().hex[:6]}@x.com")
    job.assigned_operator_id = other.id
    db_session.commit()
    seen = client.get("/api/v1/ext/job", params={"erp_job_no": no}, headers=h).json()
    assert seen == {"erp_job_no": no, "linked": False, "reason": "no_access"}
    assert client.get("/api/v1/ext/job/file", params={"erp_job_no": no, "key": j["files"][0]["key"]}, headers=h).status_code == 404
    t2, _g2, op2 = _setup(client, db_session)
    ex.set_enabled(db_session, t2.id, True)
    _d2, tok2 = ex.new_device(db_session, op2, "Chrome", "1.3.0")
    assert client.get("/api/v1/ext/job", params={"erp_job_no": no}, headers={"X-Cargora-Ext-Token": tok2}).json()["linked"] is False
    assert client.get("/api/v1/ext/job", params={"erp_job_no": no}).status_code == 401
    assert client.get("/api/v1/ext/job", params={"erp_job_no": "junk"}, headers=h).status_code == 400


def test_open_in_cargora_signs_in_once_and_never_replaces_a_login(client, db_session):
    from datetime import datetime, timedelta, timezone

    import jwt

    from app.core.config import get_settings
    from app.models.refresh_token import RefreshToken

    t, g, op = _setup(client, db_session)
    ex.set_enabled(db_session, t.id, True)
    make_user(db_session, role="tenant_admin", tenant=t, email=f"ta-{uuid.uuid4().hex[:6]}@x.com")
    _d, tok = ex.new_device(db_session, op, "Chrome", "1.3.2")
    h, no = {"X-Cargora-Ext-Token": tok}, "MAA/AI/36999/26-27"
    job = Job(tenant_id=t.id, group_id=g.id, reference=no, status="completed", assigned_operator_id=op.id)
    db_session.add(job)
    db_session.commit()
    link = lambda: client.post("/api/v1/ext/open-link", json={"erp_job_no": no}, headers=h).json()["path"]
    go = lambda path: client.get(path, follow_redirects=False)
    me = lambda: client.get("/api/v1/auth/me")

    client.cookies.clear()
    path = link()
    r = go(path)
    assert r.status_code == 303 and r.headers["location"] == f"/jobs/{job.id}" and me().json()["email"] == op.email
    window = client.post("/api/v1/ext/open-link", json={"erp_job_no": no, "window": True}, headers=h).json()["path"]
    assert go(window).headers["location"] == f"/fix/{job.id}"       # Quick Fix: a window without the menu
    # the same link a second time lets nobody in, and it is no login token of any other kind
    client.cookies.clear()
    assert go(path).status_code == 303 and me().status_code == 401
    raw = link().split("t=")[1]
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {raw}"}).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": raw}).status_code == 401
    # expired, or made up
    s = get_settings()
    old = jwt.encode({**jwt.decode(raw, options={"verify_signature": False}), "exp": datetime.now(timezone.utc) - timedelta(seconds=1)},
                     s.jwt_secret_key, algorithm=s.jwt_algorithm)
    for bad in (old, "junk", ""):
        assert go(f"/api/v1/auth/open-job?t={bad}").headers["location"] == "/login" and me().status_code == 401
    # somebody already signed in to this browser stays signed in
    sa = make_user(db_session, role=SUPER_ADMIN, email=f"sa-{uuid.uuid4().hex[:6]}@x.com")
    login(client, sa.email)
    go(link())
    assert me().json()["email"] == sa.email
    client.cookies.delete("access_token")          # only the longer cookie left: still signed in
    if client.cookies:
        go(link())
        assert client.post("/api/v1/auth/refresh").json()["user"]["email"] == sa.email
    # switched off between the click and the page: no way in
    client.cookies.clear()
    path = link()
    op.is_active = False
    db_session.commit()
    go(path)
    assert me().status_code == 401
    assert client.post("/api/v1/ext/open-link", json={"erp_job_no": no}, headers=h).status_code == 401
    op.is_active = True
    # a job this person may not open, and no sign-in
    other = make_user(db_session, role=OPERATOR, tenant=t, email=f"o-{uuid.uuid4().hex[:6]}@x.com")
    job.assigned_operator_id = other.id
    db_session.commit()
    assert client.post("/api/v1/ext/open-link", json={"erp_job_no": no}, headers=h).status_code == 404
    assert client.post("/api/v1/ext/open-link", json={"erp_job_no": no}).status_code == 401
    assert db_session.query(RefreshToken).filter(RefreshToken.user_id == op.id).count() >= 3


def test_failed_jobs_follow_shipment_type_and_branch_and_open_in_the_fix_window(client, db_session):
    from datetime import datetime, timedelta, timezone

    t, air, op = _setup(client, db_session)
    ex.set_enabled(db_session, t.id, True)
    make_user(db_session, role="tenant_admin", tenant=t, email=f"ta-{uuid.uuid4().hex[:6]}@x.com")
    air.mode = "Air Import"
    sea = TemplateGroup(tenant_id=t.id, name="Sea export", status="approved", mode="Sea Export")
    db_session.add(sea)
    db_session.commit()
    script = db_session.query(ErpScript).filter(ErpScript.tenant_id == t.id).one()
    script.template_ids, script.branch_field = [air.id, sea.id], "Destination"
    other = make_user(db_session, role=OPERATOR, tenant=t, email=f"o-{uuid.uuid4().hex[:6]}@x.com")
    now = datetime.now(timezone.utc)

    def job(ref, group, branch="", st="failed", days=0, **kw):
        j = Job(tenant_id=t.id, group_id=group.id, reference=ref, status="extracted", gk2_status=st, gk2_skipped=True,
                assigned_operator_id=other.id, erp_status="failed", erp_submitted_at=now - timedelta(days=days), **kw)
        db_session.add(j)
        db_session.commit()
        if branch:
            db_session.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="Destination", extracted_value=branch))
            db_session.commit()
        return j

    first = job("SE-CHN", sea, "Chennai", erp_help={"items": [{"display": "Discharge Port"}, {"display": "CTH"}, {"display": "Unit"}]})
    job("SE-BLR", sea, "Bangalore", days=1, erp_reason="The ERP refused it")
    job("SE-NONE", sea, days=2)
    job("AI-CHN", air, "Chennai")
    job("SE-OK", sea, "Chennai", st="submitted")
    job("SE-HAND", sea, "Chennai", st="already_submitted")
    job("SE-OLD", sea, "Chennai", days=9)
    op.assigned_modes = ["Sea Export"]
    db_session.commit()
    _d, tok = ex.new_device(db_session, op, "Chrome", "1.4.0")
    h = {"X-Cargora-Ext-Token": tok}
    refs = lambda: [x["reference"] for x in client.get("/api/v1/ext/failed", headers=h).json()["jobs"]]

    # every Sea Export job, whoever it is assigned to; no other type, no job that is done, none too old
    got = client.get("/api/v1/ext/failed", headers=h).json()
    assert got["count"] == 3 and refs() == ["SE-CHN", "SE-BLR", "SE-NONE"]
    assert got["jobs"][0]["errors"] == ["Discharge port is wrong", "CTH is wrong", "Unit is wrong"] and got["jobs"][0]["branch"] == "Chennai"
    assert got["jobs"][1]["why"] == "The ERP refused it"
    # branches set: only those (Chennai = MAA), whatever clients are set; an unknown branch is never hidden
    op.job_owner_rule = {"branches": ["MAA"], "clients": ["SOMEBODY ELSE"], "streams": []}
    db_session.commit()
    assert refs() == ["SE-CHN", "SE-NONE"]
    assert client.get("/api/v1/ext/failed").status_code == 401

    # the link signs in once, onto the small window - never for a job of another Shipment Type
    client.cookies.clear()
    path = client.post("/api/v1/ext/fix-link", json={"job_id": first.id}, headers=h).json()["path"]
    r = client.get(path, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/fix/{first.id}"
    assert client.get("/api/v1/auth/me").json()["email"] == op.email
    ai = db_session.query(Job).filter(Job.reference == "AI-CHN").one()
    assert client.post("/api/v1/ext/fix-link", json={"job_id": ai.id}, headers=h).status_code == 404

    # "it is already in the ERP": off the list, never sent again; not for a job that did not fail or is not theirs
    assert client.post(f"/api/v1/jobs/{first.id}/already-in-erp").json()["gk2_status"] == "already_submitted"
    assert refs() == ["SE-NONE"]
    assert client.post(f"/api/v1/jobs/{first.id}/already-in-erp").status_code == 409
    assert client.post(f"/api/v1/jobs/{first.id}/gk2/approve").status_code in (403, 409)
    assert client.post(f"/api/v1/jobs/{ai.id}/already-in-erp").status_code == 404


def test_failed_job_reasons_are_a_few_words():
    from types import SimpleNamespace as N

    from app.core.erp_panel import _errors

    why = lambda text: _errors(N(erp_help=None, erp_reason=text, erp_diagnosis=None))
    assert why("The marked success check ('txtJobNo | MAA/SE/1/26-27') never came through - not trusted as a genuine success.") \
        == (["No job number came from the ERP"], True)
    assert why("The web-entry got stuck and couldn't finish. Nothing on screen said why") == (["The entry stopped halfway"], True)
    assert why("The ERP login for branch Hyderabad is not live (login stopped at step 6)") == (["The ERP login for Hyderabad was not working"], False)
    assert why("Something new") == (["Something new"], False)
    items = lambda *rows: _errors(N(erp_help={"items": [{"display": d, "sheet": s, "rules": r} for d, s, r in rows]}, erp_reason="x", erp_diagnosis=None))[0]
    assert items(("CTH", "ITEMS", ["This field is mandatory"]), ("Shipment Port Code", "GENERAL", ["Exactly 5 characters when Sea"]),
                 ("Party", "GENERAL", ["is not present in organization master"])) \
        == ["CTH is missing", "Shipment port code must have 5 characters", "Party is not in the ERP's list"]
    # read one column off (export jobs that failed before 28 Dec 2026)
    assert items(("Sheet", "Type", ["Field Description"]),
                 ("GENERAL", "Error", ["CustomHouseCode The selected custom house is not available", "Destination_Port_Code This field is mandatory"]),
                 ("ITEMS", "Error", ["RITC   Entry should be of 8 characters", "Origin_District_Code   Entry should be maximum of 4 characters"])) \
        == ["Custom house code is not available in the ERP", "Destination port code is missing", "RITC must have 8 characters",
            "Origin district code: at most 4 characters"]


def test_failed_jobs_entered_by_hand_are_left_out(db_session):
    from app.core.erp_panel import _entered_by_hand
    from app.models.erp_job_register import ErpJobRegister
    from tests.conftest import make_tenant

    t = make_tenant(db_session)
    for no, inv, party, kind in (("A/1", "INV-1001", "SAMPLE PHARMA LTD", "Export"), ("A/2", "INV-1002", "OTHER LTD", "Export"),
                                 ("A/3", "INV-1003", "SAMPLE PHARMA LTD", "Import"), ("A/4", "77", "SAMPLE PHARMA LTD", "Export")):
        db_session.add(ErpJobRegister(tenant_id=t.id, erp_job_no=no, invoice_no=inv, party_name=party, job_type=kind))
    db_session.commit()
    row = lambda i, inv: {"job_id": i, "invoice_no": inv, "customer": "Sample Pharma Limited", "shipment_type": "Sea Export"}
    rows = [row("same", "INV-1001"), row("party", "INV-1002"), row("direction", "INV-1003"), row("short", "77"), row("none", "")]
    assert _entered_by_hand(db_session, t.id, rows) == {"same"}


def test_a_job_window_opens_as_the_extensions_person_beside_another_login(client, db_session):
    """29 Dec 2026: Job Buddy a Tenant Admin, the website a Super Admin - the window came without Fix and Retry."""
    t, g, op = _setup(client, db_session)
    ex.set_enabled(db_session, t.id, True)
    make_user(db_session, role="tenant_admin", tenant=t, email=f"ta-{uuid.uuid4().hex[:6]}@x.com")
    _d, tok = ex.new_device(db_session, op, "Chrome", "1.4.5")
    job = Job(tenant_id=t.id, group_id=g.id, reference="MAA/AI/36998/26-27", status="completed", assigned_operator_id=op.id)
    db_session.add(job)
    db_session.commit()

    def link(window=True):
        client.cookies.clear()
        return client.post("/api/v1/ext/open-link", json={"erp_job_no": job.reference, "window": window},
                           headers={"X-Cargora-Ext-Token": tok}).json()["path"]

    me = lambda **h: client.get("/api/v1/auth/me", headers=h)
    sa = make_user(db_session, role=SUPER_ADMIN, email=f"sa-{uuid.uuid4().hex[:6]}@x.com")
    path = link()
    login(client, sa.email)
    where = client.get(path, follow_redirects=False).headers["location"]
    page, once = where.split("#w=")
    assert page == f"/fix/{job.id}"
    r = client.post("/api/v1/auth/window", json={"t": once})
    assert r.status_code == 200 and r.json()["user"]["email"] == op.email and "set-cookie" not in r.headers
    own = r.json()["tokens"]
    # the window is the extension's person, the browser stays who it was
    assert me(**{"X-Cargora-Window": own["access_token"]}).json()["email"] == op.email
    assert me().json()["email"] == sa.email
    # a window without its sign-in is refused, never run as the browser's person
    assert me(**{"X-Cargora-Window": "ended"}).status_code == 401
    # renewed for itself, without touching the cookie; the link is spent
    r = client.post("/api/v1/auth/refresh", json={"refresh_token": own["refresh_token"], "token_response": True, "window": True})
    assert r.json()["user"]["email"] == op.email and r.json()["tokens"] and "set-cookie" not in r.headers
    assert client.post("/api/v1/auth/refresh", json={"window": True}).status_code == 401
    assert me().json()["email"] == sa.email
    for bad in (once, "junk", link(window=False).split("t=")[1]):
        assert client.post("/api/v1/auth/window", json={"t": bad}).status_code == 401
    # the same person on both sides: as before, nothing handed over
    path = link()
    login(client, op.email)
    assert client.get(path, follow_redirects=False).headers["location"] == f"/fix/{job.id}"
    # switched off in between: refused
    path = link()
    login(client, sa.email)
    once = client.get(path, follow_redirects=False).headers["location"].split("#w=")[1]
    op.is_active = False
    db_session.commit()
    assert client.post("/api/v1/auth/window", json={"t": once}).status_code == 401
