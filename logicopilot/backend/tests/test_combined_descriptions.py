"""Settings > Combined Descriptions: every saved format in one list (with who saved it last);
delete only by the Tenant Admin or Manager; another company's formats are never seen."""
from app.models.composite_consignee_default import CompositeFieldConsigneeDefault
from app.models.template_group import TemplateGroup
from app.models.user import MANAGER, OPERATOR, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user


def _save(client, group_id, party, branch=""):
    r = client.put(f"/api/v1/template-groups/{group_id}/composite-field-config", json={
        "consignee": party, "branch": branch, "label_name": "Combined Description",
        "pieces": ["product_description", {"fixed": "-"}, "Customer Part code"], "separators": ["", " ", " "]})
    assert r.status_code == 200, r.text


def test_list_shows_every_format_and_only_tenant_admin_or_manager_deletes(client, db_session):
    tenant = make_tenant(db_session)
    other = make_tenant(db_session, name="Other")
    group = TemplateGroup(tenant_id=tenant.id, name="4S - Air Import", mode="Air Import", status="approved")
    og = TemplateGroup(tenant_id=other.id, name="X - Sea Import", mode="Sea Import", status="approved")
    db_session.add_all([group, og]); db_session.commit()
    # A company's users log in only while it has a Tenant Admin.
    make_user(db_session, role=TENANT_ADMIN, tenant=other, email="ta-other@example.com")
    make_user(db_session, role=TENANT_ADMIN, tenant=tenant, email="ta-cd@example.com")

    make_user(db_session, role=OPERATOR, tenant=other, email="op-other@example.com")
    login(client, "op-other@example.com")
    _save(client, og.id, "SOMEONE ELSE")

    make_user(db_session, role=OPERATOR, tenant=tenant, email="op-cd@example.com", full_name="Divya")
    login(client, "op-cd@example.com")
    _save(client, group.id, "ACME CORP")
    _save(client, group.id, "ACME CORP", branch="BLR")

    r = client.get("/api/v1/combined-descriptions")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["can_delete"] is False
    assert [(f["party"], f["branch"]) for f in body["formats"]] == [("ACME CORP", ""), ("ACME CORP", "BLR")]
    f = body["formats"][0]
    assert f["shipment_type"] == "Air Import" and f["field"] == "Combined Description" and f["updated_by"] == "Divya"
    assert f["pieces"] == ["product_description", {"fixed": "-"}, "Customer Part code"]
    assert [t["name"] for t in body["templates"]] == ["4S - Air Import"]

    # An operator cannot delete.
    assert client.delete(f"/api/v1/combined-descriptions/{f['id']}").status_code == 403

    from app.models.user_template import UserTemplateAssignment
    mgr = make_user(db_session, role=MANAGER, tenant=tenant, email="mgr-cd@example.com")
    db_session.add(UserTemplateAssignment(tenant_id=tenant.id, user_id=mgr.id, group_id=group.id)); db_session.commit()
    login(client, "mgr-cd@example.com")
    assert client.get("/api/v1/combined-descriptions").json()["can_delete"] is True
    branch_id = body["formats"][1]["id"]
    assert client.delete(f"/api/v1/combined-descriptions/{branch_id}").status_code == 200
    assert db_session.get(CompositeFieldConsigneeDefault, branch_id) is None

    # Another company's format: not found.
    theirs = db_session.query(CompositeFieldConsigneeDefault).filter_by(tenant_id=other.id).one()
    login(client, "ta-cd@example.com")
    assert client.delete(f"/api/v1/combined-descriptions/{theirs.id}").status_code == 404
    assert len(client.get("/api/v1/combined-descriptions").json()["formats"]) == 1


def test_each_person_sees_only_the_shipment_types_they_work_on(client, db_session):
    from app.models.user_template import UserTemplateAssignment

    tenant = make_tenant(db_session)
    air = TemplateGroup(tenant_id=tenant.id, name="4S - Air Import", mode="Air Import", status="approved")
    sea = TemplateGroup(tenant_id=tenant.id, name="4S - Sea Import", mode="Sea Import", status="approved")
    db_session.add_all([air, sea]); db_session.commit()
    make_user(db_session, role=TENANT_ADMIN, tenant=tenant, email="ta-acc@example.com")
    login(client, "ta-acc@example.com")
    _save(client, air.id, "ACME")
    _save(client, sea.id, "NOKIA")
    assert len(client.get("/api/v1/combined-descriptions").json()["formats"]) == 2

    sea_op = make_user(db_session, role=OPERATOR, tenant=tenant, email="op-sea@example.com")
    sea_op.assigned_modes = ["Sea Import"]; db_session.commit()
    login(client, "op-sea@example.com")
    body = client.get("/api/v1/combined-descriptions").json()
    assert [f["party"] for f in body["formats"]] == ["NOKIA"]
    assert [t["shipment_type"] for t in body["templates"]] == ["Sea Import"]

    mgr = make_user(db_session, role=MANAGER, tenant=tenant, email="mgr-acc@example.com")
    db_session.add(UserTemplateAssignment(tenant_id=tenant.id, user_id=mgr.id, group_id=air.id)); db_session.commit()
    login(client, "mgr-acc@example.com")
    body = client.get("/api/v1/combined-descriptions").json()
    assert [f["party"] for f in body["formats"]] == ["ACME"]
    sea_format = db_session.query(CompositeFieldConsigneeDefault).filter_by(consignee_key="NOKIA").one()
    assert client.delete(f"/api/v1/combined-descriptions/{sea_format.id}").status_code == 404


def test_each_format_shows_an_example_from_the_partys_latest_line(client, db_session):
    from app.models.job import Job, JobFieldValue

    tenant = make_tenant(db_session)
    group = TemplateGroup(tenant_id=tenant.id, name="4S - Sea Import", mode="Sea Import", status="approved")
    db_session.add(group); db_session.commit()
    make_user(db_session, role=TENANT_ADMIN, tenant=tenant, email="ta-sample@example.com")
    login(client, "ta-sample@example.com")
    _save(client, group.id, "ACME CORP")
    _save(client, group.id, "NOBODY YET")
    job = Job(tenant_id=tenant.id, group_id=group.id, reference="J-1", status="extracted")
    db_session.add(job); db_session.commit()
    db_session.add_all([
        JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name="ERP Consignee Name", extracted_value="ACME CORP"),
        JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name="product_description", extracted_value="BOLT", row_index=1),
        JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name="Customer Part code", extracted_value="P-9", row_index=1),
    ]); db_session.commit()
    got = {f["party"]: f["sample"] for f in client.get("/api/v1/combined-descriptions").json()["formats"]}
    assert got == {"ACME CORP": "BOLT - P-9", "NOBODY YET": ""}
