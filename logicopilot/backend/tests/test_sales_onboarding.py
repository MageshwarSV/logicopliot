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
    assert (o["ready"], o["total"], _step(o, "parties")["detail"]) == (0, 14, "Needs the Cargora account first")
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
    assert (_step(o, "fixed_values")["status"], _step(o, "fixed_values")["detail"]) == ("ready", "No compulsory value is empty")
    o = client.put(f"{URL}/{o['id']}/confirm/test", json={"done": True}).json()
    assert _step(o, "test")["status"] == "ready"
    assert client.put(f"{URL}/{o['id']}/confirm/products", json={"done": True}).status_code == 400
    o = client.patch(f"{URL}/{o['id']}", json={"tenant_id": other.id}).json()
    assert _step(o, "test")["confirmed"] is None                      # another account: confirm again
    o = client.patch(f"{URL}/{o['id']}", json={"erp": "eRoyal Impex"}).json()
    assert _step(o, "quotations")["status"] == "not_needed" and o["total"] == 13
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
    assert _step(o, "fixed_values")["detail"] == "No compulsory value is empty. 1 other fixed value can be learnt after going live"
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


# ---------------------------------------------------------------- stage 1: branches, parties, quotations, products, codes

from app.core import sales_onboarding_erp as erp_read          # noqa: E402
from app.models.common_list import CommonListItem              # noqa: E402


def _xlsx(*rows):
    import io
    import openpyxl

    wb = openpyxl.Workbook()
    for r in rows:
        wb.active.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return {"file": ("list.xlsx", buf.getvalue())}


PARTY = ("ERP Consignee Name", "ERP Importer Address / Branch Code", "ERP Branch Address", "Erp Entry Name", "branch_name")


def _new_customer(client, db, scope="template", streams=("Air Import",), status="draft"):
    o = _start(client, db)
    t = make_tenant(db, "New CHA Account")
    t.party_master_scope = scope
    groups = {}
    for s in streams:
        g = groups[s] = TemplateGroup(tenant_id=t.id, name=f"T {s}", mode=s, status=status)
        db.add(g)
        db.flush()
        db.add_all([CustomField(tenant_id=t.id, group_id=g.id, label_name=n, kind="hardcoded") for n in (*PARTY, "Shipment Port Code", "CustomsHouseCode")])
        db.add(CustomField(tenant_id=t.id, group_id=g.id, label_name="Destination", display_label="ERP Branch", kind="hardcoded", fixed_options=["OTHER BRANCH"]))
    db.commit()
    url = f"{URL}/{o['id']}"
    client.patch(url, json={"tenant_id": t.id, "streams": list(streams), "nda_signed_on": "2026-12-20"})
    return url, t, groups


def _table(db, g, label):
    db.expire_all()
    return (db.query(Ref).join(CustomField, CustomField.id == Ref.custom_field_id)
            .filter(CustomField.group_id == g.id, CustomField.label_name == label).order_by(Ref.id).all())


def _branch_box(db, g):
    db.expire_all()
    return db.query(CustomField).filter(CustomField.group_id == g.id, CustomField.label_name == "Destination").one().fixed_options


def test_branches_read_from_the_erp(client, db_session):
    url, _t, groups = _new_customer(client, db_session)
    g = groups["Air Import"]
    assert client.post(f"{url}/branches/read").status_code == 400                       # no login yet
    client.put(f"{url}/login", json={"url": "https://erp.example", "username": "u", "password": "S3cret"})
    assert client.post(f"{url}/branches/read").json()["branch_read"]["status"] == "requested"
    seen = []

    def read(*login):
        seen.append(login)
        return ["Chennai", "Bangalore"]

    assert erp_read.tick(db_session, read) == 1 and erp_read.tick(db_session, read) == 0
    assert seen == [("https://erp.example", "u", "S3cret")]
    r = client.get(url)
    assert "S3cret" not in r.text
    assert (r.json()["erp_branches"], r.json()["branch_read"]["status"], _step(r.json(), "branches")["detail"]) == (["Chennai", "Bangalore"], "done", "2 branches: Chennai, Bangalore")
    assert _branch_box(db_session, g) == ["Chennai", "Bangalore"]
    client.post(f"{url}/branches/read")

    def fail(*_a):
        raise RuntimeError("The ERP says this user is already logged in.")

    erp_read.tick(db_session, fail)
    o = client.get(url).json()
    assert (o["branch_read"]["status"], o["erp_branches"]) == ("failed", ["Chennai", "Bangalore"])      # a failed read loses nothing
    o = client.put(f"{url}/branches", json={"branches": ["Kochi", " kochi ", "-- Select --", ""]}).json()
    assert o["erp_branches"] == ["Kochi"] and _branch_box(db_session, g) == ["Kochi"]
    g.status = "approved"
    db_session.commit()
    client.put(f"{url}/branches", json={"branches": ["Delhi"]})
    assert _branch_box(db_session, g) == ["Kochi"]                                       # a live template is never touched


def test_live_customer_takes_no_load(client, db_session):
    from app.models.job import Job
    from datetime import datetime, timedelta, timezone

    url, t, _g = _new_customer(client, db_session)
    db_session.add(Job(tenant_id=t.id, group_id=_g["Air Import"].id, reference="J-1"))
    t.created_at = datetime.now(timezone.utc) - timedelta(days=90)
    db_session.commit()
    f = _xlsx(["Country"])
    for path, kw in (("branches/read", {}), ("parties", {"files": f}), ("job-report", {"files": f}), ("products", {"files": f}), ("codes", {})):
        assert client.post(f"{url}/{path}", **kw).status_code == 409, path
    assert client.put(f"{url}/branches", json={"branches": ["X"]}).status_code == 409


HEAD = ["Country", "ERP Importer Name", "Branch", "GSTIN", "Branch Address"]


def test_parties_and_job_report(client, db_session):
    url, _t, groups = _new_customer(client, db_session)
    g = groups["Air Import"]
    assert client.post(f"{url}/parties", files=_xlsx(["A", "B"], ["x", "y"])).status_code == 422
    f = _xlsx(["Party report"], HEAD, ["India", "Acme Ltd", "Chennai (1)", "33aaaca1234a1z5", "1 Anna Salai"], ["India", "Acme Ltd", "Pune", None, "2 MG Road"], ["India", "No Address", "X", None, None])
    r = client.post(f"{url}/parties", files=f)
    assert r.json()["result"] == {"added": 2, "already_there": 0, "skipped": 1}, r.text
    assert _step(r.json()["onboarding"], "parties")["detail"] == "2 branches"
    assert client.post(f"{url}/parties", files=f).json()["result"] == {"added": 0, "already_there": 2, "skipped": 1}
    a = _table(db_session, g, "ERP Branch Address")[0]
    assert (a.match_value_1, a.match_value_2, a.match_value_3, a.resolved_value, a.gstin) == ("ACME LTD", "CHENNAI (1", "INDIA", "1 Anna Salai", "33AAACA1234A1Z5")
    assert len(_table(db_session, g, "ERP Consignee Name")) == 1
    report = _xlsx(["Job No", "Job Date", "Type", "Mode", "Party Name", "Party Branch Name", "Customer", "Customer Branch"],
                   ["MAA/AI/1/26-27", "01-Dec-2026", "Import", "Air", "Beta Ltd", "Main", "Forwarder A", "Chennai"],
                   ["MAA/AI/2/26-27", "01-Dec-2026", "Import", "Air", "Acme Ltd", "Pune", "Forwarder A", "Mumbai"])
    r = client.post(f"{url}/job-report", files=report).json()
    assert r["result"] == {"added": 1, "already_there": 0, "parties": 1, "jobs": 2}
    assert _step(r["onboarding"], "quotations")["detail"] == "1 quotation name"
    assert [x.resolved_value for x in _table(db_session, g, "branch_name")] == ["Chennai", "Mumbai"]
    assert client.post(f"{url}/job-report", files=report).json()["result"]["added"] == 0
    assert len(_table(db_session, g, "branch_name")) == 2 and len(_table(db_session, g, "ERP Consignee Name")) == 2
    assert client.post(f"{url}/job-report", files=f).status_code == 422
    client.patch(url, json={"nda_signed_on": None})
    assert client.post(f"{url}/parties", files=f).status_code == 400                     # nothing of the customer's without an NDA


def test_parties_on_one_shared_list(client, db_session):
    url, t, _groups = _new_customer(client, db_session, "tenant", ("Air Import", "Air Export"))
    f = _xlsx([*HEAD, "Roles"], ["India", "Acme Ltd", "Pune", None, "2 MG Road", "Importer"], ["India", "Beta Ltd", "Main", None, "3 Road", ""])
    assert client.post(f"{url}/parties", files=f).json()["result"]["added"] == 2
    report = _xlsx(["Job No", "Type", "Mode", "Party Name", "Party Branch Name", "Customer", "Customer Branch"],
                   ["MAA/AE/1/26-27", "Export", "Air", "Acme Ltd", "Pune", "Forwarder A", "Chennai"])
    assert client.post(f"{url}/job-report", files=report).status_code == 200
    db_session.expire_all()
    rows = {(r.party_kind, r.match_value_1): r for r in db_session.query(Ref).filter(Ref.owner_tenant_id == t.id)}
    assert rows["name", "ACME LTD"].party_roles == ",importer,exporter," and rows["name", "BETA LTD"].party_roles is None
    assert rows["q_name", "FORWARDER A"].resolved_value == "Forwarder A"
    assert client.get(url).json() and db_session.query(Ref).filter(Ref.custom_field_id.isnot(None)).count() == 0


def test_codes_go_to_empty_draft_tables_only(client, db_session):
    url, _t, groups = _new_customer(client, db_session, streams=("Air Import", "Sea Import"))
    air, sea = groups["Air Import"], groups["Sea Import"]
    assert client.post(f"{url}/codes").status_code == 409                                # Common Lists still empty
    assert _table(db_session, air, "Shipment Port Code") == []
    db_session.add_all([CommonListItem(list_key=k, code=c, name=n, extra=e) for k, c, n, e in (
        ("ports_air", "SIN", "Singapore", "Singapore"), ("ports_sea", "SGSIN", "Singapore", "Singapore"),
        ("customs_house", "INMAA4", "Chennai", "Air"), ("customs_house", "INMAA1", "Chennai", "Sea"))])
    own = db_session.query(CustomField).filter(CustomField.group_id == sea.id, CustomField.label_name == "CustomsHouseCode").one()
    db_session.add(Ref(custom_field_id=own.id, match_value_1="KOCHI", match_value_2="S", resolved_value="INCOK1"))
    db_session.commit()
    r = client.post(f"{url}/codes").json()
    assert r["result"] == {"tables": 3, "added": 4} and _step(r["onboarding"], "codes")["status"] == "ready"
    key = lambda g, label: [(x.match_value_1, x.match_value_2, x.resolved_value) for x in _table(db_session, g, label)]
    assert key(air, "Shipment Port Code") == [("SINGAPORE", "SINGAPORE", "SIN")] and key(sea, "Shipment Port Code") == [("SINGAPORE", "SINGAPORE", "SGSIN")]
    assert sorted(key(air, "CustomsHouseCode")) == [("CHENNAI", "A", "INMAA4"), ("CHENNAI", "S", "INMAA1")]
    assert key(sea, "CustomsHouseCode") == [("KOCHI", "S", "INCOK1")]
    assert client.post(f"{url}/codes").json()["result"] == {"tables": 0, "added": 0}


def test_item_report(client, db_session, tmp_path, monkeypatch):
    from app.core import product_import as pi

    monkeypatch.setattr(get_settings(), "uploads_dir", str(tmp_path))
    monkeypatch.setattr(pi, "BACKGROUND", False)
    url, t, _g = _new_customer(client, db_session)
    assert client.post(f"{url}/products", files=_xlsx(["A", "B"], ["x", "y"])).status_code == 400
    imp = client.post(f"{url}/products", files=_xlsx(["Part No", "Description", "CTH"], ["P1", "Router", "85176290"])).json()
    assert (imp["status"], imp["counts"]["add"]) == ("ready", 1)
    assert db_session.query(Product).filter(Product.tenant_id == t.id).count() == 0      # counted, not loaded
    assert client.post(f"{url}/products/{imp['id']}/apply").json()["status"] == "done"
    assert _step(client.post(f"{url}/check").json(), "products")["detail"] == "1 product"
    assert client.get(f"{url}/products/nope").status_code == 404


def test_compulsory_values(client, db_session):
    url, t, groups = _new_customer(client, db_session)
    g = groups["Air Import"]
    g.excel_config = {"sheets": [{"sheet": "INVOICES", "columns": [{"header": "TOI", "field": "Terms"}, {"header": "Brand", "field": "Brand"}]}]}
    terms = CustomField(tenant_id=t.id, group_id=g.id, label_name="Terms", kind="hardcoded")
    db_session.add_all([terms, CustomField(tenant_id=t.id, group_id=g.id, label_name="Brand", kind="hardcoded")])
    other = make_tenant(db_session, "Live CHA")
    db_session.add(TemplateGroup(tenant_id=other.id, name="L", mode="Air Import", status="approved", erp_column_rules={"_suggested": {"INVOICES|TOI": {"rule": {"required": True}}}}))
    db_session.commit()
    s = _step(client.post(f"{url}/check").json(), "fixed_values")
    assert (s["status"], s["detail"]) == ("missing", "Empty: Terms in T Air Import")
    terms.hardcoded_value = "CIF"
    db_session.commit()
    s = _step(client.post(f"{url}/check").json(), "fixed_values")
    assert (s["status"], s["detail"]) == ("ready", "No compulsory value is empty. 1 other fixed value can be learnt after going live")
