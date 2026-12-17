"""ERP Excel for ERPs that take names, fixed date forms and split columns (eRoyal Impex):
the new column options, and the party master's detail columns (IEC, Address 1-5, City, State,
PIN) read into a job's Excel as "Party ..." values - only for a tenant on one shared list."""
import io
import uuid

import openpyxl

from app.core.excel_entry import _TRANSFORMS, build_for_job, finish_value
from app.core.party_master import detail_values
from app.models.custom_field_reference import CustomFieldReferenceValue as Ref
from tests.conftest import login, make_tenant, make_user
from tests.test_party_master_tenant_scope import _template
from app.models.user import TENANT_ADMIN

HEAD = ["Country", "ERP Importer Name", "Branch", "GSTIN", "Branch Address", "IEC", "Address 1", "Address 2",
        "City", "State", "PIN"]
ROW = ["India", "TVS ELECTRONICS LIMITED", "15 - TUMKUR,KARNATAKA", "29AAACI0886K1Z7",
       "26/12, 47/7 PANDITHANHALLI, URDIGARE HOBLI, TUMKUR, 572168", "0401025772", "26/12, 47/7 PANDITHANHALLI",
       "URDIGARE HOBLI", "TUMKUR", "KARNATAKA", "572168"]


def _xlsx(head, *rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(head)
    for r in rows:
        ws.append(list(r))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _setup(client, db, scope):
    tenant = make_tenant(db, name=f"T-{uuid.uuid4().hex[:6]}", party_master_scope=scope)
    user = make_user(db, role=TENANT_ADMIN, tenant=tenant, email=f"ta-{uuid.uuid4().hex}@example.com")
    assert login(client, user.email).status_code == 200
    gid, _ = _template(db, tenant, "Sea Import")
    r = client.post(f"/api/v1/master-data/importer-directory/{gid}/upload",
                    files={"file": ("x.xlsx", _xlsx(HEAD, ROW), "application/octet-stream")})
    assert r.status_code == 200, r.text
    return tenant, gid


def test_column_options():
    assert _TRANSFORMS["country_name"]("CN") == "CHINA"
    assert _TRANSFORMS["country_name"]("Hong Kong") == "HONG KONG"
    assert _TRANSFORMS["country_name"]("ZZ") == "ZZ"                 # unknown: left as it was
    assert _TRANSFORMS["date_dmy"]("10-Dec-2026") == "10/12/2026"
    assert _TRANSFORMS["date_dmy_dash"]("10/12/2026") == "10-12-2026"
    assert _TRANSFORMS["date_dmy"]("not a date") == "not a date"
    assert finish_value({"value_map": {"s": "Sea", "A": "Air"}}, "S") == "Sea"
    assert finish_value({"value_map": {"S": "Sea"}}, "X") == "X"
    assert finish_value({"value_map": {"S": "Sea"}, "value_map_strict": True}, "X") == ""
    addr = "A2 BUILDING, NO.18, JINGSAN ROAD,\nEAST HIGH TECH INDUSTRIAL PARK, ZENGCHENG"
    assert [finish_value({"chars": c}, addr) for c in ([0, 35], [35, 70], [70, 105])] == [
        "A2 BUILDING, NO.18, JINGSAN ROAD, E", "AST HIGH TECH INDUSTRIAL PARK, ZENG", "CHENG"]
    assert finish_value({"decimals": 3}, "841.94") == "841.940"
    assert finish_value({"decimals": 2}, "N/A") == "N/A"
    assert finish_value({}, "keep") == "keep"


def test_eroyal_style_workbook(tmp_path):
    cfg = {"source": "blank", "file_name": "x.xlsx", "sheets": [
        {"sheet": "GENERAL", "scope": "job", "columns": [
            {"header": "TRANSPORT_MODE", "field": "TransportModeCode", "value_map": {"S": "Sea", "A": "Air"}},
            {"header": "COUNTRY_OF_SHIPMENT", "field": "CountryOfShipmentCode", "transform": "country_name"},
            {"header": "PORT_OF_SHIPMENT", "field": "PortOfShipmentCode", "value_map": {"CNSZX": "SHENZHEN-CNSZX"}},
            {"header": "IEC_NO", "field": "Party IEC"},
            {"header": "BRANCH_SL_NO", "field": "Party Branch No"}]},
        {"sheet": "IGM", "scope": "job", "columns": [
            {"header": "HAWB_HBL_DATE", "field": "HBL Date", "transform": "date_dmy"},
            {"header": "GROSS_WEIGHT", "field": "Gross Wt", "decimals": 3}]},
        {"sheet": "ITEMS", "scope": "line", "columns": [
            {"header": "ITEM_SLNO", "field": "#row"},
            {"header": "ITEM_UNIT_PRICE", "field": "item_unit_price", "decimals": 6},
            {"header": "COUNTRY_OF_ORIGIN", "field": "CountryOfOriginCode", "transform": "country_name"}]}]}
    values = {"TransportModeCode": "S", "CountryOfShipmentCode": "CN", "PortOfShipmentCode": "CNSZX",
              "Party IEC": "0401025772", "Party Branch No": "15", "HBL Date": "20-Nov-2026", "Gross Wt": "841.94"}
    rows = {"item_unit_price": ["16.55", "16"], "CountryOfOriginCode": ["CN", "CN"]}
    wb = openpyxl.load_workbook(build_for_job(cfg, values, rows, tmp_path))
    assert [c.value for c in wb["GENERAL"][2]] == ["Sea", "CHINA", "SHENZHEN-CNSZX", "0401025772", "15"]
    assert [c.value for c in wb["IGM"][2]] == ["20/11/2026", "841.940"]
    assert [[c.value for c in r] for r in wb["ITEMS"].iter_rows(min_row=2)] == [
        ["1", "16.550000", "CHINA"], ["2", "16.000000", "CHINA"]]


def test_shared_list_keeps_details_and_job_reads_them(client, db_session):
    tenant, gid = _setup(client, db_session, "tenant")
    row = db_session.query(Ref).filter(Ref.owner_tenant_id == tenant.id, Ref.party_kind == "address").one()
    assert row.details == {"iec": "0401025772", "address1": "26/12, 47/7 PANDITHANHALLI",
                           "address2": "URDIGARE HOBLI", "city": "TUMKUR", "state": "KARNATAKA", "pin": "572168"}
    got = detail_values(db_session, tenant.id, {"ERP Consignee Name": "TVS Electronics Limited",
                                                "ERP Importer Address / Branch Code": "15 - TUMKUR,KARNATAKA"})
    assert got["Party IEC"] == "0401025772" and got["Party Address 2"] == "URDIGARE HOBLI"
    assert got["Party GSTIN"] == "29AAACI0886K1Z7" and got["Party State Code"] == "29"
    assert got["Party Branch No"] == "15" and got["Party PIN"] == "572168"
    # Nothing picked / another branch: nothing added.
    assert detail_values(db_session, tenant.id, {"ERP Consignee Name": "TVS ELECTRONICS LIMITED"}) == {}
    assert detail_values(db_session, tenant.id, {"ERP Consignee Name": "TVS ELECTRONICS LIMITED",
                                                 "ERP Importer Address / Branch Code": "0 - CHENNAI"}) == {}
    # The download carries the columns back; a second upload only fills parts not on file.
    out = openpyxl.load_workbook(io.BytesIO(client.get(f"/api/v1/master-data/importer-directory/{gid}/export").content))
    head = [c.value for c in next(out.active.iter_rows(max_row=1))]
    assert head[-9:] == ["IEC", "Address 1", "Address 2", "Address 3", "Address 4", "Address 5", "City", "State", "PIN"]
    more = list(ROW)
    more[5] = "9999999999"          # a different IEC is not taken over the one on file
    r = client.post(f"/api/v1/master-data/importer-directory/{gid}/upload",
                    files={"file": ("x.xlsx", _xlsx(HEAD + ["Address 3"], more + ["TUMKUR,KARNATAKA"]),
                                    "application/octet-stream")}).json()
    assert r["details_filled"] == 1
    db_session.refresh(row)
    assert row.details["iec"] == "0401025772" and row.details["address3"] == "TUMKUR,KARNATAKA"


def test_per_template_list_unchanged(client, db_session):
    """A tenant on per-template lists (4S): detail columns are ignored, no details are stored,
    the download has no extra columns, and a job gets no Party values."""
    tenant, gid = _setup(client, db_session, "template")
    row = db_session.query(Ref).filter(Ref.resolved_value == ROW[4]).one()
    assert row.details is None and row.owner_tenant_id is None
    out = openpyxl.load_workbook(io.BytesIO(client.get(f"/api/v1/master-data/importer-directory/{gid}/export").content))
    assert [c.value for c in next(out.active.iter_rows(max_row=1))] == HEAD[:5]
    assert detail_values(db_session, tenant.id, {"ERP Consignee Name": "TVS ELECTRONICS LIMITED",
                                                 "ERP Importer Address / Branch Code": "15 - TUMKUR,KARNATAKA"}) == {}
