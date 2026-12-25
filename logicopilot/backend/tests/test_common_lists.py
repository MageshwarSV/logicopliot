"""2026-12-25: common lists - built beside the templates; a template is only ever read."""
import io

import openpyxl

from app.core import common_lists as cl
from app.models.common_list import CommonListItem
from app.models.custom_field import CustomField
from app.models.custom_field_reference import CustomFieldReferenceValue as Ref
from app.models.template_group import TemplateGroup
from app.models.user import SUPER_ADMIN, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user

URL = "/api/v1/common-lists"


def _template(db, name, mode, tenant=None, options=None, lookups=None, excel=None):
    tenant = tenant or make_tenant(db, name=f"{name} co")
    g = TemplateGroup(tenant_id=tenant.id, name=name, mode=mode, status="approved", excel_config=excel)
    db.add(g)
    db.flush()
    for label, values in (options or {}).items():
        db.add(CustomField(tenant_id=tenant.id, group_id=g.id, label_name=label, kind="ai", fixed_options=values))
    for label, rows in (lookups or {}).items():
        f = CustomField(tenant_id=tenant.id, group_id=g.id, label_name=label, kind="lookup")
        db.add(f)
        db.flush()
        for a, b, c, code in rows:
            db.add(Ref(custom_field_id=f.id, match_value_1=a, match_value_2=b, match_value_3=c, resolved_value=code))
    db.commit()
    return g


def _file(headers, rows):
    wb = openpyxl.Workbook()
    wb.active.append(headers)
    for r in rows:
        wb.active.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_option_formats():
    assert cl._option("USD:USD - US Dollar") == cl._row("USD", "US Dollar")
    assert cl._option("00:00-FREE SHIPPING BILL") == cl._row("00", "FREE SHIPPING BILL")
    assert cl._option("DCA100:DCA100") == cl._row("DCA100")
    assert cl._option("AALBORG, DENMARK (DKAAL)") == cl._row("DKAAL", "AALBORG, DENMARK")
    assert cl._option("KGS") == cl._row("KGS")


def test_fill_adds_only_and_leaves_one_customers_own_rule_out(db_session):
    common = [("CHENNAI", "S", "", "INMAA1"), ("CHENNAI", "S", "ENNORE ALIAS", "INENR1")]
    _template(db_session, "A Sea", "Sea Import", lookups={"CustomsHouseCode": [*common, ("ENNORE CHENNAI", "S", "", "INMAA1")]})
    _template(db_session, "B Sea", "Sea Import", lookups={"CustomsHouseCode": common})
    before = db_session.query(Ref).count()
    spec = cl.spec_of("customs_house")
    inc = cl.from_templates(db_session, spec)
    assert len(inc.rows) == 2 and "ENNORE CHENNAI" in inc.skipped[0]["value"] and "A Sea" in inc.skipped[0]["reason"]
    assert cl.preview(db_session, spec, inc, False)["added"] == 2 and db_session.query(CommonListItem).count() == 0
    cl.apply(db_session, spec, inc, False, "templates", "a@x")
    assert cl.apply(db_session, spec, cl.from_templates(db_session, spec), False, "templates", "a@x")["added"] == 0
    got = {c["template"]: c for c in cl.compare(db_session, spec)}
    assert (got["A Sea"]["same"], got["A Sea"]["only_template"]) == (2, 1)
    assert (got["B Sea"]["same"], got["B Sea"]["only_template"], got["B Sea"]["only_common"]) == (2, 0, 0)
    assert db_session.query(Ref).count() == before


def test_two_codes_for_one_port_are_both_kept(db_session):
    _template(db_session, "A Sea", "Sea Import", lookups={"Shipment Port Code": [("ALGERIA", "GHAZAOUET", "", "DZGHA"), ("ALGERIA", "GHAZAOUET", "", "DZGHZ")]})
    _template(db_session, "A Air", "Air Import", lookups={"Shipment Port Code": [("INDIA", "CHENNAI", "", "MAA")]})
    rows = cl.from_templates(db_session, cl.spec_of("ports_sea")).rows.values()
    assert {(r["code"], r["name"], r["extra"]) for r in rows} == {("DZGHA", "GHAZAOUET", "ALGERIA"), ("DZGHZ", "GHAZAOUET", "ALGERIA")}


def test_built_in_and_template_units_join(db_session):
    _template(db_session, "A Sea", "Sea Import", options={"unit": ["KGS", "PKG"], "Freight_Currency_Code": ["USD:USD - US Dollar", "GBP:GBP - Pound Sterling"]})
    units = cl.from_templates(db_session, cl.spec_of("units")).rows
    assert units[("pkg",)]["source"] == "A Sea" and units[("kgs",)]["source"] == cl.BUILT_IN
    spec = cl.spec_of("currency")
    cl.apply(db_session, spec, cl.from_templates(db_session, spec), False, "templates", None)
    c = cl.compare(db_session, spec)[0]
    assert (c["same"], c["only_template"], c["name_differs"]) == (2, 0, 1)      # Pound Sterling / British Pound


def test_a_dropdown_code_only_one_customer_has_goes_in(db_session):
    _template(db_session, "A Sea", "Sea Import", options={"BETypeCode": ["H:H - Home", "I:I - In-Bond"]})
    _template(db_session, "B Sea", "Sea Import", options={"BETypeCode": ["H:H - Home"]})
    inc = cl.from_templates(db_session, cl.spec_of("be_type"))
    assert set(inc.rows) == {("h",), ("i",)} and not inc.skipped


def test_loading_ports_come_from_the_excel_setup(db_session):
    options = [{"label": "Chennai", "code": "INMAA1", "aliases": ["Madras"]}]
    excel = {"sheets": [{"sheet": "GENERAL", "scope": "job", "header_row": 1, "columns": [
        {"column": "A", "header": "Loading_Port", "field": "PORT OF LOADING", "ai_map": {"options": options}}]}]}
    _template(db_session, "A Sea", "Sea Export", excel=excel)
    assert list(cl.from_templates(db_session, cl.spec_of("loading_ports")).rows.values()) == [
        {"code": "INMAA1", "name": "Chennai", "extra": "Sea", "note": "Madras", "source": "A Sea"}]


def test_api_upload_download_and_roles(client, db_session):
    t = make_tenant(db_session)
    make_user(db_session, role=TENANT_ADMIN, tenant=t, email="ta@example.com")
    make_user(db_session, role=SUPER_ADMIN, email="sa@example.com")
    login(client, "ta@example.com")
    for verb, path in (("get", ""), ("get", "/units/rows"), ("get", "/units/compare"), ("get", "/units/download"), ("get", "/units/history"),
                       ("post", "/units/templates"), ("post", "/units/templates/preview")):
        assert client.request(verb, URL + path).status_code == 403, path
    login(client, "sa@example.com")
    assert client.get(f"{URL}/nope/rows").status_code == 404
    up = lambda rows, path="", head=("Code", "Name"): client.post(f"{URL}/district/upload{path}", files={"file": ("d.xlsx", _file(head, rows), "x")})
    assert up([["01", "ANANTNAG"]], head=("City", "x")).status_code == 422
    assert up([["01", "ANANTNAG"], ["02", "=BUDGAM"]], "/preview").json()["added"] == 2
    assert client.get(f"{URL}/district/rows").json()["total"] == 0
    assert up([["01", "ANANTNAG"], ["02", "BUDGAM"], ["02", "again"]]).json()["skipped"] == 1
    r = up([["01", "ANANTNAG NEW"]]).json()
    assert (r["changed"], r["deactivated"], r["large_removal"]) == (1, 1, True)
    assert client.get(f"{URL}/district/rows").json()["total"] == 1
    assert client.get(f"{URL}/district/rows", params={"include_inactive": True, "q": "budgam"}).json()["rows"][0]["is_active"] is False
    book = client.get(f"{URL}/district/download")
    assert list(openpyxl.load_workbook(io.BytesIO(book.content)).active.values) == [("Code", "Name"), ("01", "ANANTNAG NEW")]
    again = client.post(f"{URL}/district/upload/preview", files={"file": ("d.xlsx", book.content, "x")}).json()
    assert (again["added"], again["changed"], again["deactivated"]) == (0, 0, 0)
    assert len(client.get(f"{URL}/district/history").json()["changes"]) == 2
    one = next(x for x in client.get(URL).json()["lists"] if x["key"] == "district")
    assert (one["active"], one["inactive"]) == (1, 1)
