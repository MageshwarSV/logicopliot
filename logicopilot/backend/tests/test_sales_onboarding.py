"""2026-12-25: Sales > Onboarding - one login only, the ERP password never comes back, the check counts what is there."""
import pytest

from app.core.config import get_settings
from app.models.custom_field import CustomField
from app.models.custom_field_reference import CustomFieldReferenceValue as Ref
from app.models.product_master import Product
from app.models.sales_onboarding import SalesOnboarding
from app.models.template_group import TemplateGroup
from app.models.user import SUPER_ADMIN, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user
from tests.test_sales import _as, _sales

URL = "/api/v1/sales/onboarding"
OWNER = "owner@axiora-sales.com"


@pytest.fixture(autouse=True)
def _set_owner(monkeypatch):
    monkeypatch.setattr(get_settings(), "sales_onboarding_owner", OWNER)


def _start(client, db):
    _sales(client, db, email=OWNER, name="Owner")
    lead = client.post("/api/v1/sales/leads", json={"company": "New CHA", "phone": "9840000071", "erp": "Live IMPEX"}).json()
    r = client.post(URL, json={"lead_id": lead["id"]})
    assert r.status_code == 200, r.text
    return r.json()


def _step(o, key):
    return next(s for s in o["steps"] if s["key"] == key)


def test_only_the_owner(client, db_session, monkeypatch):
    o = _start(client, db_session)
    assert client.get(f"{URL}/access").json() == {"allowed": True}
    _sales(client, db_session, email="visha@axiora-sales.com", level="admin")
    make_user(db_session, role=SUPER_ADMIN, email="sa@example.com")
    calls = [("get", URL, None), ("post", URL, {"lead_id": o["lead_id"]}), ("patch", f"{URL}/{o['id']}", {}), ("post", f"{URL}/{o['id']}/check", None),
             ("put", f"{URL}/{o['id']}/login", {"url": "https://erp.example", "username": "u", "password": "p"}),
             ("delete", f"{URL}/{o['id']}/login", None), ("get", f"{URL}/{o['id']}/setup", None), ("post", f"{URL}/{o['id']}/setup", {"name": "X"}), ("put", f"{URL}/{o['id']}/confirm/test", {"done": True})]
    for who in ("visha@axiora-sales.com", "sa@example.com"):
        _as(client, who)
        assert client.get(f"{URL}/access").json() == {"allowed": False}
        for verb, url, body in calls:
            assert client.request(verb, url, json=body).status_code == 404, (who, verb, url)
    t = make_tenant(db_session)
    make_user(db_session, role=TENANT_ADMIN, tenant=t, email="ta@example.com")
    _as(client, "ta@example.com")
    assert client.get(URL).status_code == 403
    _as(client, OWNER)
    monkeypatch.setattr(get_settings(), "sales_onboarding_owner", "")
    assert client.get(URL).status_code == 404 and client.get(f"{URL}/access").json() == {"allowed": False}


def test_login_needs_nda_and_password_never_returned(client, db_session):
    o = _start(client, db_session)
    body = {"url": "https://erp.example", "username": "cargora", "password": "S3cret-xyz"}
    assert client.put(f"{URL}/{o['id']}/login", json=body).status_code == 400
    client.patch(f"{URL}/{o['id']}", json={"nda_signed_on": "2026-12-25"})
    assert client.put(f"{URL}/{o['id']}/login", json={**body, "url": "http://erp.example"}).status_code == 400
    r = client.put(f"{URL}/{o['id']}/login", json=body)
    assert r.json()["has_password"] and _step(r.json(), "erp_login")["status"] == "ready"
    for text in (r.text, client.get(URL).text, client.post(f"{URL}/{o['id']}/check").text):
        assert "S3cret" not in text and "encrypted" not in text
    saved = db_session.get(SalesOnboarding, o["id"]).erp_password_encrypted
    assert saved and "S3cret" not in saved
    client.put(f"{URL}/{o['id']}/login", json={**body, "password": ""})
    db_session.expire_all()
    assert db_session.get(SalesOnboarding, o["id"]).erp_password_encrypted == saved
    assert client.patch(f"{URL}/{o['id']}", json={"nda_signed_on": None}).status_code == 400
    assert client.delete(f"{URL}/{o['id']}/login").json()["has_password"] is False


def test_check_counts_only_this_customer(client, db_session):
    o = _start(client, db_session)
    assert client.post(URL, json={"lead_id": o["lead_id"]}).status_code == 409
    assert (o["ready"], o["total"], _step(o, "parties")["detail"]) == (0, 13, "Needs the Cargora account first")
    other, mine = make_tenant(db_session, "Other"), make_tenant(db_session, "New CHA")
    for t in (other, mine):
        db_session.add(Product(tenant_id=t.id, part_code="A", part_key="a", cth="85177990"))
    db_session.add_all([Product(tenant_id=other.id, part_code="B", part_key="b"),
                        Ref(owner_tenant_id=other.id, party_kind="address", match_value_1="X", resolved_value="Y")])
    g = TemplateGroup(tenant_id=mine.id, name="Air", mode="Air Import", status="approved")
    db_session.add(g)
    db_session.flush()
    port = CustomField(tenant_id=mine.id, group_id=g.id, label_name="Shipment Port Code", kind="lookup")
    db_session.add_all([port, CustomField(tenant_id=mine.id, group_id=g.id, label_name="Destination", kind="hardcoded", hardcoded_value="Chennai")])
    db_session.flush()
    db_session.add(Ref(custom_field_id=port.id, match_value_1="Chennai", resolved_value="INMAA4"))
    db_session.commit()
    o = client.patch(f"{URL}/{o['id']}", json={"tenant_id": mine.id, "streams": ["Air Import", "Sea Import"]}).json()
    assert _step(o, "templates")["detail"] == "No template for Sea Import"
    o = client.patch(f"{URL}/{o['id']}", json={"streams": ["Air Import"]}).json()
    assert _step(o, "templates")["status"] == "ready"
    assert _step(o, "parties")["status"] == "missing"
    assert _step(o, "products")["detail"] == "1 product"
    assert _step(o, "codes")["detail"] == "Empty: customs house codes in Air"
    assert _step(o, "robot")["detail"] == "No ready script for Air"
    assert (_step(o, "fixed_values")["status"], _step(o, "fixed_values")["detail"]) == ("confirm", "1 of 1 fixed values filled")
    o = client.put(f"{URL}/{o['id']}/confirm/fixed_values", json={"done": True}).json()
    assert _step(o, "fixed_values")["status"] == "ready"
    assert client.put(f"{URL}/{o['id']}/confirm/products", json={"done": True}).status_code == 400
    o = client.patch(f"{URL}/{o['id']}", json={"tenant_id": other.id}).json()
    assert _step(o, "fixed_values")["confirmed"] is None                      # another account: confirm again
    o = client.patch(f"{URL}/{o['id']}", json={"erp": "eRoyal Impex"}).json()
    assert _step(o, "quotations")["status"] == "not_needed" and o["total"] == 12
    db_session.add(TemplateGroup(tenant_id=mine.id, name="Air out", mode="Air Export", status="approved"))
    db_session.commit()
    o = client.patch(f"{URL}/{o['id']}", json={"tenant_id": mine.id, "streams": ["Air Export"]}).json()
    assert _step(o, "codes")["status"] == "not_needed"                         # export templates have no code lists


def test_nda_signed_button(client, db_session):
    o = _start(client, db_session)
    url = f"{URL}/{o['id']}"
    assert client.put(f"{url}/confirm/nda", json={"done": True}).status_code == 400                        # the date is always asked
    assert client.put(f"{url}/confirm/nda", json={"done": True, "signed_on": "2099-01-01"}).status_code == 400
    assert client.patch(url, json={"nda_signed_on": "2099-01-01"}).status_code == 400
    o = client.put(f"{url}/confirm/nda", json={"done": True, "signed_on": "2026-12-18"}).json()
    assert o["nda_signed_on"] == "2026-12-18" and _step(o, "nda")["status"] == "ready" and _step(o, "nda")["confirmed"]["by"] == "Owner"
    assert client.patch(url, json={"nda_signed_on": "2026-12-20"}).json()["nda_signed_on"] == "2026-12-20"      # and can be corrected
    client.put(f"{url}/login", json={"url": "https://erp.example", "username": "u", "password": "p"})
    assert client.put(f"{url}/confirm/nda", json={"done": False}).status_code == 400
    client.delete(f"{url}/login")
    o = client.put(f"{url}/confirm/nda", json={"done": False}).json()
    assert o["nda_signed_on"] is None and _step(o, "nda")["status"] == "missing"


def _source(db, tmp_path, monkeypatch):
    """Another customer's live template with everything that must not travel."""
    import openpyxl
    from app.api.v1.template_documents import document_dir
    from app.api.v1.template_groups import _excel_dir
    from app.models.field_mark import FieldMark
    from app.models.template_document import TemplateDocument

    monkeypatch.setattr(get_settings(), "uploads_dir", str(tmp_path))
    other = make_tenant(db, "Other CHA")
    g = TemplateGroup(tenant_id=other.id, name="Other - Air Import", mode="Air Import", status="approved", entry_mode="excel",
                      excel_config={"source": "template", "sheets": [{"sheet": "GENERAL", "header_row": 2, "columns": [{"column": "A", "header": "Importer", "field": "imp"}]}]})
    db.add(g)
    db.flush()
    doc = TemplateDocument(tenant_id=other.id, group_id=g.id, name="Invoice", page_count=1)
    db.add(doc)
    db.flush()
    document_dir(doc.id).mkdir(parents=True)
    pdf = document_dir(doc.id) / "original.pdf"
    pdf.write_text("SECRET PAPER")
    doc.file_path = str(pdf)
    db.add_all([FieldMark(tenant_id=other.id, document_id=doc.id, label_name="imp", x=0, y=0, width=1, height=1, example_value="SECRET IMPORTER", extraction_prompt="read it"),
                CustomField(tenant_id=other.id, group_id=g.id, label_name="Branch", kind="hardcoded", hardcoded_value="SECRET 8", example_value="SECRET 9")])
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "GENERAL"
    for r in (["Title"], ["Importer"], ["SECRET LTD"]):
        ws.append(r)
    ws = wb.create_sheet("E-SANCHIT")
    for r in (["Doc_IRN"], ["SECRET IRN"]):
        ws.append(r)
    _excel_dir(g.id).mkdir(parents=True)
    wb.save(_excel_dir(g.id) / "template.xlsx")
    db.commit()
    return g, doc


def test_create_account_and_copy_leaves_nothing_of_the_other_customer(client, db_session, tmp_path, monkeypatch):
    import openpyxl
    from app.api.v1.template_documents import document_dir
    from app.api.v1.template_groups import _excel_dir
    from app.models.tenant import Tenant

    src, src_doc = _source(db_session, tmp_path, monkeypatch)
    o = _start(client, db_session)
    url = f"{URL}/{o['id']}"
    assert client.post(f"{url}/setup", json={"name": "New CHA"}).status_code == 400                     # no shipment type yet
    client.patch(url, json={"streams": ["Air Import"]})
    assert client.post(f"{url}/setup", json={"name": "New CHA"}).status_code == 400                     # no template picked
    assert client.post(f"{url}/setup", json={"name": "other cha", "templates": {"Air Import": src.id}}).status_code == 409
    assert db_session.query(Tenant).count() == 1                                                        # refusals make nothing
    assert client.get(f"{url}/setup").json()["sources"]["Air Import"][0]["id"] == src.id
    r = client.post(f"{url}/setup", json={"name": " New  CHA ", "templates": {"Air Import": src.id}})
    assert r.status_code == 200, r.text
    o = r.json()
    db_session.expire_all()
    t = db_session.query(Tenant).filter(Tenant.name == "New CHA").one()
    g = db_session.query(TemplateGroup).filter(TemplateGroup.tenant_id == t.id).one()
    assert (o["tenant_id"], g.name, g.status) == (t.id, "New CHA - Air Import", "draft")
    assert _step(o, "templates")["detail"] == "Copied, not live yet: New CHA - Air Import"
    assert _step(o, "fixed_values")["detail"] == "0 of 1 fixed values filled"
    doc = g.documents[0]
    assert (doc.file_path, doc.page_count, document_dir(doc.id).exists()) == (None, 0, False)
    assert (doc.marks[0].example_value, doc.marks[0].extraction_prompt) == (None, "read it")
    cf = db_session.query(CustomField).filter(CustomField.group_id == g.id).one()
    assert (cf.hardcoded_value, cf.example_value) == (None, None)
    cells = lambda gid: [[c for c in row if c] for ws in openpyxl.load_workbook(_excel_dir(gid) / "template.xlsx") for row in ws.iter_rows(values_only=True)]
    assert cells(g.id) == [["Title"], ["Importer"], ["Doc_IRN"]]
    # the other customer's own template is untouched
    assert ["SECRET LTD"] in cells(src.id) and document_dir(src_doc.id).exists()
    s = db_session.get(TemplateGroup, src.id)
    assert (s.status, s.documents[0].marks[0].example_value) == ("approved", "SECRET IMPORTER")
    # pressed again: nothing is made twice
    assert client.post(f"{url}/setup", json={"name": "New CHA"}).status_code == 200
    assert db_session.query(TemplateGroup).filter(TemplateGroup.tenant_id == t.id).count() == 1


def test_a_copy_that_cannot_be_cleaned_is_removed(client, db_session, tmp_path, monkeypatch):
    from app.core import sales_onboarding_setup as setup

    src, _doc = _source(db_session, tmp_path, monkeypatch)
    o = _start(client, db_session)
    client.patch(f"{URL}/{o['id']}", json={"streams": ["Air Import"]})
    monkeypatch.setattr(setup, "_clean_workbook", lambda g: 1 / 0)
    assert client.post(f"{URL}/{o['id']}/setup", json={"name": "New CHA", "templates": {"Air Import": src.id}}).status_code == 500
    assert db_session.query(TemplateGroup).count() == 1
    assert len(list((tmp_path / "documents").iterdir())) == 1 and len(list((tmp_path / "excel_templates").iterdir())) == 1


def test_a_live_customer_is_read_only(client, db_session):
    """Senthil, 2026-12-25: picking 4S showed its ERP login and templates as missing; then: a live customer
    is for looking only - nothing may be created or changed from Onboarding."""
    from datetime import datetime

    from app.models.erp_script import ErpScript
    from app.models.job import Job
    from app.models.tenant import Tenant

    o = _start(client, db_session)
    url = f"{URL}/{o['id']}"
    t = make_tenant(db_session, "Working CHA")
    t.created_at = datetime(2026, 1, 1)
    g = TemplateGroup(tenant_id=t.id, name="W - Air Import", mode="Air Import", status="approved")
    src = TemplateGroup(tenant_id=make_tenant(db_session, "Src").id, name="S", mode="Sea Import", status="approved")
    db_session.add_all([g, src])
    db_session.flush()
    who = make_user(db_session, role=TENANT_ADMIN, tenant=t, email="w@example.com")
    db_session.add_all([ErpScript(tenant_id=t.id, name="S", url="https://e", status="ready", has_login=True, login_password="HIDDEN-pw", template_ids=[g.id]),
                        Job(tenant_id=t.id, group_id=g.id, reference="W-1", created_by_id=who.id)])
    db_session.commit()
    client.patch(url, json={"streams": ["Sea Import"]})
    r = client.patch(url, json={"tenant_id": t.id})
    o = r.json()
    assert o["read_only"] and o["streams"] == ["Air Import"] and _step(o, "templates")["status"] == "ready"
    assert (_step(o, "erp_login")["status"], _step(o, "erp_login")["detail"]) == ("ready", "In use by the ERP robot")
    assert "HIDDEN" not in r.text
    assert {x["name"]: x["live"] for x in client.get(URL).json()["tenants"]} == {"Src": False, "Working CHA": True}
    # every change is refused, whatever the page shows
    for method, path, body in (("patch", "", {"streams": ["Sea Import"]}), ("patch", "", {"erp": "X"}), ("patch", "", {"nda_signed_on": "2026-12-01"}),
                               ("patch", "", {"tenant_id": None, "erp": "X"}), ("put", "/login", {"url": "https://e", "username": "u", "password": "p"}),
                               ("delete", "/login", None), ("post", "/setup", {"templates": {"Sea Import": src.id}}), ("post", "/setup", {}),
                               ("put", "/confirm/nda", {"done": True, "signed_on": "2026-12-01"}), ("put", "/confirm/fixed_values", {"done": True})):
        assert client.request(method, url + path, json=body).status_code == 409, (method, path, body)
    assert db_session.query(TemplateGroup).filter(TemplateGroup.tenant_id == t.id).count() == 1
    # back to the new customer: its own choices are as they were
    o = client.patch(url, json={"tenant_id": None}).json()
    assert not o["read_only"] and o["streams"] == ["Sea Import"]
    # and the live customer cannot be created a second time under a longer name
    for name in ("Working CHA Pvt. Ltd.", "WORKING  CHA", "Working CHA India Private Limited", "Working CHA Chennai"):
        assert client.post(f"{url}/setup", json={"name": name, "templates": {"Sea Import": src.id}}).status_code == 409, name
    assert db_session.query(Tenant).count() == 2


def test_the_new_customers_own_account_stays_open(client, db_session, tmp_path, monkeypatch):
    from app.models.job import Job

    src, _doc = _source(db_session, tmp_path, monkeypatch)
    url = f"{URL}/{_start(client, db_session)['id']}"
    client.patch(url, json={"streams": ["Air Import"]})
    o = client.post(f"{url}/setup", json={"name": "New CHA", "templates": {"Air Import": src.id}}).json()
    g = db_session.query(TemplateGroup).filter(TemplateGroup.tenant_id == o["tenant_id"]).one()
    db_session.add(Job(tenant_id=o["tenant_id"], group_id=g.id, reference="T-1"))
    db_session.commit()
    assert not client.post(f"{url}/check").json()["read_only"]
    assert client.put(f"{url}/confirm/test", json={"done": True}).status_code == 200      # its test jobs do not lock its last step
    assert client.post(f"{url}/setup", json={}).status_code == 409                        # but nothing is copied into it any more
