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
          ("address", "ERP Branch Address"), ("q_name", "Erp Entry Name"), ("q_branch", "branch_name"),
          ("q_address", "quotation_address"))


def _template(db, tenant, name):
    group = TemplateGroup(tenant_id=tenant.id, name=name, status="approved", mode=name)
    db.add(group)
    db.commit()
    fields = {}
    for key, label in LABELS:
        cf = CustomField(tenant_id=tenant.id, group_id=group.id, label_name=label, kind="hardcoded")
        db.add(cf)
        db.commit()
        fields[key] = cf.id
    return group.id, fields


def _xlsx(*rows, roles=False):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Country", "ERP Importer Name", "Branch", "GSTIN", "Branch Address"] + (["Roles"] if roles else []))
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


def _upload(client, gid, *rows, roles=False):
    r = client.post(f"/api/v1/master-data/importer-directory/{gid}/upload",
                    files={"file": ("x.xlsx", _xlsx(*rows, roles=roles), "application/octet-stream")})
    assert r.status_code == 200, r.text
    return r.json()


def test_roles_import_templates_see_importers_export_templates_see_exporters(client, db_session):
    tenant, (air_id, air), _ = _setup(client, db_session, "tenant")
    exp_id, exp = _template(db_session, tenant, "Air Export")
    _upload(client, air_id,
            ["India", "IMPORT ONLY LTD", "1 - CHENNAI", None, "Chennai", "Importer"],
            ["India", "BOTH WAYS LTD", "2 - MUMBAI", None, "Mumbai", "Importer, Exporter, Customer"],
            ["India", "EXPORT ONLY LTD", "3 - DELHI", None, "Delhi", "Exporter"], roles=True)
    # the name and branch rows carry the address row's roles (cascade)
    names = {r.resolved_value: r.party_roles for r in db_session.query(Ref).filter(
        Ref.owner_tenant_id == tenant.id, Ref.party_kind == "name")}
    assert names == {"IMPORT ONLY LTD": ",importer,", "BOTH WAYS LTD": ",importer,exporter,customer,",
                     "EXPORT ONLY LTD": ",exporter,"}

    def branch(fields, name, br):
        return lookup_reference(db_session, fields["branch"], [name, br])

    assert branch(air, "IMPORT ONLY LTD", "1 - CHENNAI") == "1 - CHENNAI"
    assert branch(exp, "IMPORT ONLY LTD", "1 - CHENNAI") is None          # not an exporter
    assert branch(exp, "EXPORT ONLY LTD", "3 - DELHI") == "3 - DELHI"
    assert branch(air, "EXPORT ONLY LTD", "3 - DELHI") is None            # not an importer
    assert branch(air, "BOTH WAYS LTD", "2 - MUMBAI") == branch(exp, "BOTH WAYS LTD", "2 - MUMBAI") == "2 - MUMBAI"

    # The screen lists every record with its roles; editing roles cascades to the pickers.
    listed = client.get(f"/api/v1/master-data/importer-directory/{air_id}/rows",
                        params={"country": "India", "gstin_only": "false"}).json()
    by = {r["name"]: r for r in listed["rows"]}
    assert by["BOTH WAYS LTD"]["roles"] == ["importer", "exporter", "customer"]
    r = client.patch(f"/api/v1/master-data/importer-directory/{air_id}/rows/{by['IMPORT ONLY LTD']['id']}",
                     json={"roles": ["importer", "exporter"]})
    assert r.status_code == 200 and r.json()["roles"] == ["importer", "exporter"]
    db_session.expire_all()
    assert branch(exp, "IMPORT ONLY LTD", "1 - CHENNAI") == "1 - CHENNAI"
    assert client.patch(f"/api/v1/master-data/importer-directory/{air_id}/rows/{by['IMPORT ONLY LTD']['id']}",
                        json={"roles": []}).status_code == 422

    # A name learned on an Export job for a company that is only an importer: it becomes an exporter too.
    remember_reference(db_session, exp["name"], ["IMPORT ONLY", "INDIA"], "IMPORT ONLY LTD")
    db_session.commit()
    assert lookup_reference(db_session, exp["name"], ["IMPORT ONLY", "INDIA"]) == "IMPORT ONLY LTD"


def test_rows_without_roles_are_offered_everywhere(client, db_session):
    tenant, (air_id, air), _ = _setup(client, db_session, "tenant")
    exp_id, exp = _template(db_session, tenant, "Sea Export")
    _upload(client, air_id, ["India", "OLD CO", "1 - CHENNAI", None, "Chennai"])
    db_session.query(Ref).filter(Ref.owner_tenant_id == tenant.id).update({"party_roles": None})
    db_session.commit()
    db_session.info.clear()
    assert lookup_reference(db_session, exp["branch"], ["OLD CO", "1 - CHENNAI"]) == "1 - CHENNAI"
    assert lookup_reference(db_session, air["branch"], ["OLD CO", "1 - CHENNAI"]) == "1 - CHENNAI"


def test_quotation_master_shared_by_all_templates(client, db_session):
    tenant, (air_id, air), (sea_id, sea) = _setup(client, db_session, "tenant")
    r = client.post(f"/api/v1/master-data/quotation-directory/{air_id}/rows",
                    json={"name": "TVS ELECTRONICS", "branch": "CHENNAI", "address": "Adyar, Chennai"})
    assert r.status_code == 201, r.text
    rows = db_session.query(Ref).filter(Ref.owner_tenant_id == tenant.id, Ref.party_kind.like("q_%")).all()
    assert sorted(x.party_kind for x in rows) == ["q_address", "q_branch", "q_name"]
    assert all(x.custom_field_id is None and x.party_roles is None for x in rows)
    listed = client.get(f"/api/v1/master-data/quotation-directory/{sea_id}/rows").json()
    assert listed["total"] == 1 and listed["rows"][0]["address"] == "Adyar, Chennai"
    [entry] = client.get("/api/v1/master-data/quotation-directory").json()["templates"]
    assert entry["name"] == "All templates (shared list)"
    from app.core.ooc_copies import quotation_master
    assert quotation_master(db_session, tenant.id) == [{"quotation": "TVS ELECTRONICS", "branch": "CHENNAI"}]


def test_template_scope_tenant_sees_no_roles_and_same_files(client, db_session):
    tenant, (air_id, air), (sea_id, sea) = _setup(client, db_session, "template")
    body = _upload(client, air_id, ["India", "ACME LTD", "CHENNAI", None, "1 Anna Salai", "Exporter"], roles=True)
    assert body["rows_added"] == 1 and body["roles_added"] == 0
    row = db_session.query(Ref).filter(Ref.custom_field_id == air["address"]).one()
    assert row.party_roles is None and row.owner_tenant_id is None
    tpls = client.get("/api/v1/master-data/importer-directory").json()["templates"]
    assert all(t["shared"] is False and t["roles"] == [] for t in tpls)
    wb = openpyxl.load_workbook(io.BytesIO(client.get(f"/api/v1/master-data/importer-directory/{air_id}/template").content))
    assert [c.value for c in wb.active[1]] == ["Country", "ERP Importer Name", "Branch", "GSTIN", "Branch Address"]
    # quotation stays per template
    client.post(f"/api/v1/master-data/quotation-directory/{air_id}/rows",
                json={"name": "Q CO", "branch": "CHENNAI", "address": "Chennai"})
    assert client.get(f"/api/v1/master-data/quotation-directory/{sea_id}/rows").json()["total"] == 0
    assert db_session.query(Ref).filter(Ref.owner_tenant_id == tenant.id).count() == 0


def test_shared_list_holds_several_quotation_branches(client, db_session):
    """ERP Quotation Branch is a list: a second branch of the same quotation name is added (the
    old one-answer-per-key index refused it with an error), and the job reads both."""
    tenant, (air_id, air), (sea_id, sea) = _setup(client, db_session, "tenant")
    for branch, addr in (("CHENNAI", "1 Anna Salai"), ("BANGALORE", "2 MG Road")):
        r = client.post(f"/api/v1/master-data/quotation-directory/{air_id}/rows",
                        json={"name": "AIT WORLDWIDE LOGISTICS", "branch": branch, "address": addr})
        assert r.status_code == 201, r.text
    branches = sorted(v for (v,) in db_session.query(Ref.resolved_value).filter(
        Ref.owner_tenant_id == tenant.id, Ref.party_kind == "q_branch"))
    assert branches == ["BANGALORE", "CHENNAI"]
    # The same branch twice is still refused.
    r = client.post(f"/api/v1/master-data/quotation-directory/{sea_id}/rows",
                    json={"name": "AIT WORLDWIDE LOGISTICS", "branch": "chennai", "address": "x"})
    assert r.status_code == 409
    # A job correction adds a branch to the list, never overwrites one.
    remember_reference(db_session, sea["q_branch"], ["AIT WORLDWIDE LOGISTICS"], "MUMBAI")
    db_session.commit()
    assert db_session.query(Ref).filter(Ref.owner_tenant_id == tenant.id, Ref.party_kind == "q_branch").count() == 3


def test_quotation_name_own_answer_per_template(client, db_session):
    """A document forwarder can mean a different customer per Shipment Type: a job correction of
    Erp Entry Name becomes that template's own answer; the other template keeps the shared one."""
    from app.core.reference_cache import reference_map_for

    tenant, (air_id, air), (sea_id, sea) = _setup(client, db_session, "tenant")
    remember_reference(db_session, sea["q_name"], ["EXPEDITORS HONG KONG LIMITED"], "EXPEDITORS INTERNATIONAL (INDIA)")
    db_session.commit()
    assert lookup_reference(db_session, air["q_name"], ["EXPEDITORS HONG KONG LIMITED"]) \
        == "EXPEDITORS INTERNATIONAL (INDIA)"     # shared: Air reads it too until it says otherwise

    remember_reference(db_session, air["q_name"], ["EXPEDITORS HONG KONG LIMITED"], "FLEXTRONICS TECHNOLOGIES")
    db_session.commit()
    rows = db_session.query(Ref).filter(Ref.owner_tenant_id == tenant.id, Ref.party_kind == "q_name").all()
    assert sorted((r.scope_group_id or "", r.resolved_value) for r in rows) == sorted(
        [("", "EXPEDITORS INTERNATIONAL (INDIA)"), (air_id, "FLEXTRONICS TECHNOLOGIES")])
    assert lookup_reference(db_session, air["q_name"], ["EXPEDITORS HONG KONG LIMITED"]) == "FLEXTRONICS TECHNOLOGIES"
    assert lookup_reference(db_session, sea["q_name"], ["EXPEDITORS HONG KONG LIMITED"]) \
        == "EXPEDITORS INTERNATIONAL (INDIA)"
    assert reference_map_for(db_session, air["q_name"])[("EXPEDITORS HONG KONG LIMITED", "", "", "")] \
        == "FLEXTRONICS TECHNOLOGIES"
    assert reference_map_for(db_session, sea["q_name"])[("EXPEDITORS HONG KONG LIMITED", "", "", "")] \
        == "EXPEDITORS INTERNATIONAL (INDIA)"

    # A second correction on Air changes Air's own answer only.
    remember_reference(db_session, air["q_name"], ["EXPEDITORS HONG KONG LIMITED"], "FLEXTRONICS (I) P.LTD.")
    db_session.commit()
    assert db_session.query(Ref).filter(Ref.owner_tenant_id == tenant.id, Ref.party_kind == "q_name").count() == 2
    assert lookup_reference(db_session, air["q_name"], ["EXPEDITORS HONG KONG LIMITED"]) == "FLEXTRONICS (I) P.LTD."
    assert lookup_reference(db_session, sea["q_name"], ["EXPEDITORS HONG KONG LIMITED"]) \
        == "EXPEDITORS INTERNATIONAL (INDIA)"

    # The party name is not such a kind: a correction still changes the one shared answer.
    remember_reference(db_session, air["name"], ["ACME", "INDIA"], "ACME LTD")
    db_session.commit()
    remember_reference(db_session, sea["name"], ["ACME", "INDIA"], "ACME LIMITED")
    db_session.commit()
    assert lookup_reference(db_session, air["name"], ["ACME", "INDIA"]) == "ACME LIMITED"


def test_a_template_own_branch_spelling_is_kept_and_corrected_on_its_own(client, db_session):
    """The one-list move keeps a template's different spelling as its own answer ("NEW DELHI,"
    on Sea Import). A correction there changes that own answer; the shared row stays."""
    tenant, (air_id, air), (sea_id, sea) = _setup(client, db_session, "tenant")
    key = dict(owner_tenant_id=tenant.id, party_kind="branch", match_value_1="BEE LOGISTICS",
               match_value_2="NEW DELHI", match_value_3="", match_value_4="", party_roles=",importer,")
    db_session.add(Ref(**key, resolved_value="NEW DELHI"))
    db_session.add(Ref(**key, resolved_value="NEW DELHI,", scope_group_id=sea_id))
    db_session.commit()
    assert lookup_reference(db_session, sea["branch"], ["BEE LOGISTICS", "NEW DELHI"]) == "NEW DELHI,"
    assert lookup_reference(db_session, air["branch"], ["BEE LOGISTICS", "NEW DELHI"]) == "NEW DELHI"

    remember_reference(db_session, sea["branch"], ["BEE LOGISTICS", "NEW DELHI"], "NEW DELHI - 2")
    db_session.commit()
    assert lookup_reference(db_session, sea["branch"], ["BEE LOGISTICS", "NEW DELHI"]) == "NEW DELHI - 2"
    assert lookup_reference(db_session, air["branch"], ["BEE LOGISTICS", "NEW DELHI"]) == "NEW DELHI"
    assert db_session.query(Ref).filter(Ref.owner_tenant_id == tenant.id).count() == 2


def test_renamed_importer_is_found_by_its_former_name(client, db_session):
    """RD-0049: 4S's list said PURE STORAGE INDIA PRIVATE LIMITED, the ERP had renamed it EVERPURE INDIA PRIVATE
    LIMITED. Once renamed here too, papers printing the old name must lead to the new one - not to the old
    name (the row filed without a country kept offering it), nor to the nearest other company."""
    from app.api.v1.jobs import _reference_options_payload
    from app.core.auto_erp_match import match_name

    tenant, (air_id, air), (sea_id, sea) = _setup(client, db_session, "tenant")
    old, new = "PURE STORAGE INDIA PRIVATE LIMITED", "EVERPURE INDIA PRIVATE LIMITED"
    _upload(client, air_id, ["India", old, "3", "29AAJCP7805L1ZS", "Prestige Dynasty, Bengaluru"],
            ["India", old, "BANGALORE", "29AAJCP7805L1ZS", "1 Sobha, Bangalore"],
            ["India", "PURE TRUHERB PRIVATE LIMITED", "WHITEFIELD", "29AAJCP7805L1ZT", "Whitefield"])
    # The ERP's names-only list: the same name filed without a country.
    db_session.add(Ref(owner_tenant_id=tenant.id, party_kind="name", match_value_1=old, match_value_2="",
                       match_value_3="", match_value_4="", resolved_value=old, is_active=True))
    db_session.commit()

    def rename(branch, name):
        rows = client.get(f"/api/v1/master-data/importer-directory/{air_id}/rows",
                          params={"country": "India"}).json()["rows"]
        [row] = [r for r in rows if r["branch"] == branch]
        r = client.patch(f"/api/v1/master-data/importer-directory/{air_id}/rows/{row['id']}", json={"name": name})
        assert r.status_code == 200, r.text
        db_session.expire_all()

    def pick(doc_name, fields=air):
        options = _reference_options_payload(db_session, fields["name"], country="INDIA")["options"]
        return match_name(doc_name, options, "INDIA")[0], {o["value"] for o in options}

    rename("3", new)
    assert old in pick(old)[1] and pick(old)[0] == old          # BANGALORE is still under the old name
    rename("BANGALORE", new)
    for fields in (air, sea):
        for doc_name in (old, "Pure Storage India Pvt. Ltd.", new, "Everpure India Pvt Ltd"):
            value, offered = pick(doc_name, fields)
            assert value == new, doc_name
            assert old not in offered
    assert pick("Pure Truherb Pvt Ltd")[0] == "PURE TRUHERB PRIVATE LIMITED"

    # Renamed back: the first name is the one offered again, and the other leads to it.
    rename("3", old)
    rename("BANGALORE", old)
    assert pick(new)[0] == old and new not in pick(new)[1]


def test_a_customers_filed_name_is_not_used_for_the_quotation():
    """Only the importer list: a quotation row's key is whatever was once typed for it, not a former name."""
    from app.core.auto_erp_match import match_name

    options = [{"value": "KUEHNE+NAGEL PVT LTD", "match_values": ["CEVA", "", "", ""]}]
    assert match_name("CEVA", options)[0] == "KUEHNE+NAGEL PVT LTD"
    assert match_name("CEVA", options, question="Which customer is {doc_name}?")[0] is None
