"""Tenant-level importer master (tenants.party_master_scope = "tenant"): one list shared by every
template of the tenant. A "template" tenant (the default) keeps its per-template rows exactly as
before, and never sees another tenant's rows."""
import io
import uuid

import openpyxl

from app.core.reference_cache import lookup_reference, remember_reference
from app.models.custom_field import CustomField
from app.models.custom_field_reference import CustomFieldReferenceValue as Ref
from app.models.template_group import TemplateGroup
from app.models.user import SUPER_ADMIN, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user

LABELS = (("name", "ERP Consignee Name"), ("branch", "ERP Importer Address / Branch Code"),
          ("address", "ERP Branch Address"))


def _template(db, tenant, name):
    group = TemplateGroup(tenant_id=tenant.id, name=name, status="approved")
    db.add(group)
    db.commit()
    fields = {}
    for key, label in LABELS:
        cf = CustomField(tenant_id=tenant.id, group_id=group.id, label_name=label, kind="hardcoded")
        db.add(cf)
        db.commit()
        fields[key] = cf.id
    return group.id, fields


def _xlsx(*rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Country", "ERP Importer Name", "Branch", "GSTIN", "Branch Address"])
    for r in rows:
        ws.append(list(r))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _setup(client, db_session, scope):
    tenant = make_tenant(db_session, name=f"T-{uuid.uuid4().hex[:6]}", party_master_scope=scope)
    user = make_user(db_session, role=TENANT_ADMIN, tenant=tenant, email=f"ta-{uuid.uuid4().hex}@example.com")
    assert login(client, user.email).status_code == 200
    air = _template(db_session, tenant, "Air Import")
    sea = _template(db_session, tenant, "Sea Import")
    return tenant, air, sea


def test_tenant_scope_one_list_for_every_template(client, db_session):
    tenant, (air_id, air), (sea_id, sea) = _setup(client, db_session, "tenant")
    r = client.post(f"/api/v1/master-data/importer-directory/{air_id}/upload",
                    files={"file": ("x.xlsx", _xlsx(["India", "TVS ELECTRONICS LIMITED", "15 - TUMKUR",
                                                     "29AAACI0886K1Z7", "Pandithanhalli, Tumkur, 572168"]),
                                    "application/octet-stream")})
    assert r.status_code == 200, r.text
    assert r.json()["rows_added"] == 1

    # Stored once, owned by the tenant - no template owns a copy.
    rows = db_session.query(Ref).filter(Ref.owner_tenant_id == tenant.id).all()
    assert sorted(r.party_kind for r in rows) == ["address", "branch", "name"]
    assert all(r.custom_field_id is None and r.mark_id is None for r in rows)
    assert db_session.query(Ref).filter(Ref.custom_field_id.in_(list(air.values()) + list(sea.values()))).count() == 0

    # The Sea Import template reads the same list.
    listed = client.get(f"/api/v1/master-data/importer-directory/{sea_id}/rows", params={"country": "India"}).json()
    assert listed["total"] == 1 and listed["rows"][0]["gstin"] == "29AAACI0886K1Z7"
    assert lookup_reference(db_session, sea["branch"], ["TVS ELECTRONICS LIMITED", "15 - TUMKUR"]) == "15 - TUMKUR"
    assert lookup_reference(db_session, sea["address"], ["TVS ELECTRONICS LIMITED", "15 - TUMKUR", "India"]) \
        == "Pandithanhalli, Tumkur, 572168"

    # The screen shows a single shared entry, not one per template.
    [entry] = client.get("/api/v1/master-data/importer-directory").json()["templates"]
    assert entry["name"] == "All templates (shared list)"

    # A correction learned on a Sea Import job lands in the shared list too.
    remember_reference(db_session, sea["name"], ["TVS ELEC LTD", "INDIA"], "TVS ELECTRONICS LIMITED")
    db_session.commit()
    assert lookup_reference(db_session, air["name"], ["TVS ELEC LTD", "INDIA"]) == "TVS ELECTRONICS LIMITED"


def test_template_scope_unchanged_and_separate(client, db_session):
    # A tenant on the shared list first ...
    shared, (s_air_id, _), _ = _setup(client, db_session, "tenant")
    client.post(f"/api/v1/master-data/importer-directory/{s_air_id}/upload",
                files={"file": ("x.xlsx", _xlsx(["India", "SHARED CO", "1 - CHENNAI", None, "Chennai"]),
                                "application/octet-stream")})
    # ... then a tenant on the default per-template lists (like every existing tenant).
    tenant, (air_id, air), (sea_id, sea) = _setup(client, db_session, "template")
    r = client.post(f"/api/v1/master-data/importer-directory/{air_id}/upload",
                    files={"file": ("x.xlsx", _xlsx(["India", "ACME LTD", "CHENNAI", None, "1 Anna Salai"]),
                                    "application/octet-stream")})
    assert r.json()["rows_added"] == 1
    assert db_session.query(Ref).filter(Ref.custom_field_id == air["address"]).count() == 1
    assert db_session.query(Ref).filter(Ref.owner_tenant_id == tenant.id).count() == 0
    # Per template, as before: the Sea Import template has its own (empty) list.
    assert client.get(f"/api/v1/master-data/importer-directory/{sea_id}/rows",
                      params={"country": "India"}).json()["total"] == 0
    assert len(client.get("/api/v1/master-data/importer-directory").json()["templates"]) == 2
    # And never the other tenant's shared rows.
    assert lookup_reference(db_session, air["branch"], ["SHARED CO", "1 - CHENNAI"]) is None


def test_only_saas_admin_sets_the_scope(client, db_session):
    tenant = make_tenant(db_session, name=f"T-{uuid.uuid4().hex[:6]}")
    ta = make_user(db_session, role=TENANT_ADMIN, tenant=tenant, email=f"ta-{uuid.uuid4().hex}@example.com")
    assert login(client, ta.email).status_code == 200
    assert client.patch(f"/api/v1/tenants/{tenant.id}", json={"party_master_scope": "tenant"}).status_code == 403
    sa = make_user(db_session, role=SUPER_ADMIN, email=f"sa-{uuid.uuid4().hex}@example.com")
    assert login(client, sa.email).status_code == 200
    r = client.patch(f"/api/v1/tenants/{tenant.id}", json={"party_master_scope": "tenant"})
    assert r.status_code == 200 and r.json()["party_master_scope"] == "tenant"
    assert client.patch(f"/api/v1/tenants/{tenant.id}", json={"party_master_scope": "other"}).status_code == 422
