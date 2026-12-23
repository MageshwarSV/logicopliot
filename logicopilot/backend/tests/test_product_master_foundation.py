"""Product Master phase 1: the foundation stands apart - the switch defaults to Off, cannot be set On
yet, only Cargora (Super Admin) sets it, and the keys match the dump lookup's own spelling."""
from app.core import material_master
from app.core import product_master as pm
from app.models.product_master import DutyType, ProductMasterChange
from app.models.template_group import TemplateGroup
from app.models.user import SUPER_ADMIN, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user


def test_keys_follow_the_dump_lookup():
    assert pm.part_key("  arec pa plate  a ") == material_master._norm("AREC PA PLATE A")
    assert pm.cth_code("8517 79 90") == "85177990"
    assert pm.importer_key(" acme   corp ") == "ACME CORP"
    assert pm.notification_key("050/2017-Customs") == "50/2017"
    assert pm.notification_key("09 / 2025") == "9/2025"


def test_duty_types_are_added_once_and_never_overwritten(db_session):
    rows = pm.ensure_duty_types(db_session)
    assert [d.code for d in rows] == ["BCD", "SWS", "IGST_LEVY", "IGST_EXEMPTION", "COMP_CESS", "AIDC"]
    igst = db_session.query(DutyType).filter_by(code="IGST_LEVY").one()
    assert igst.parts == ["notification", "serial", "flag"]
    igst.name = "IGST (renamed by Cargora)"
    db_session.commit()
    pm.ensure_duty_types(db_session)
    assert db_session.query(DutyType).count() == 6
    assert db_session.query(DutyType).filter_by(code="IGST_LEVY").one().name == "IGST (renamed by Cargora)"


def test_switch_is_off_by_default_and_cannot_be_set_on(client, db_session):
    tenant = make_tenant(db_session)
    other = make_tenant(db_session, name="Other")
    g = TemplateGroup(tenant_id=tenant.id, name="4S - Sea Import", mode="Sea Import", status="approved")
    og = TemplateGroup(tenant_id=other.id, name="X - Sea Import", mode="Sea Import", status="approved")
    db_session.add_all([g, og]); db_session.commit()
    assert pm.mode_for(db_session, tenant.id, g.id) == "off"

    make_user(db_session, role=TENANT_ADMIN, tenant=tenant, email="ta-pm@example.com")
    login(client, "ta-pm@example.com")
    assert client.get(f"/api/v1/product-master/switches?tenant_id={tenant.id}").status_code == 403
    assert client.put("/api/v1/product-master/switches",
                      json={"tenant_id": tenant.id, "group_id": g.id, "mode": "shadow"}).status_code == 403

    make_user(db_session, role=SUPER_ADMIN, email="sa-pm@example.com", full_name="Cargora")
    login(client, "sa-pm@example.com")
    body = client.get(f"/api/v1/product-master/switches?tenant_id={tenant.id}").json()
    assert body["settable_modes"] == ["off", "shadow", "on"]
    assert [(s["name"], s["mode"]) for s in body["switches"]] == [("4S - Sea Import", "off")]

    r = client.put("/api/v1/product-master/switches", json={"tenant_id": tenant.id, "group_id": g.id, "mode": "maybe"})
    assert r.status_code == 400
    assert pm.mode_for(db_session, tenant.id, g.id) == "off"
    # Another company's Shipment Type: not found.
    assert client.put("/api/v1/product-master/switches",
                      json={"tenant_id": tenant.id, "group_id": og.id, "mode": "shadow"}).status_code == 404

    r = client.put("/api/v1/product-master/switches", json={"tenant_id": tenant.id, "group_id": g.id, "mode": "shadow"})
    assert r.status_code == 200, r.text
    db_session.expire_all()
    assert pm.mode_for(db_session, tenant.id, g.id) == "shadow"
    change = db_session.query(ProductMasterChange).filter_by(entity="switch").one()
    assert (change.before["mode"], change.after["mode"], change.by_name) == ("off", "shadow", "Cargora")

    assert [d["code"] for d in client.get("/api/v1/product-master/duty-types").json()][:2] == ["BCD", "SWS"]
