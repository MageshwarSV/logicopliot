"""Product Master phase 2: the global Duty Types and Notifications lists (Super Admin only).
A notification is checked, never duplicated, ended with its replacement instead of deleted, and an
upload previews before it changes anything."""
import io
from datetime import date

import openpyxl

from app.core import product_master as pm
from app.models.fixed_value_skill import FixedValueSkill
from app.models.product_master import DutyNotification, ProductMasterChange
from app.models.user import SUPER_ADMIN, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user

BASE = "/api/v1/product-master"


def _sa(client, db_session):
    make_user(db_session, role=SUPER_ADMIN, email="sa-notn@example.com", full_name="Cargora")
    login(client, "sa-notn@example.com")


def test_only_super_admin(client, db_session):
    tenant = make_tenant(db_session)
    make_user(db_session, role=TENANT_ADMIN, tenant=tenant, email="ta-notn@example.com")
    login(client, "ta-notn@example.com")
    assert client.get(f"{BASE}/notifications").status_code == 403
    assert client.post(f"{BASE}/notifications", json={"number": "50/2017", "duty_types": ["BCD"]}).status_code == 403


def test_add_check_edit_end_and_history(client, db_session):
    _sa(client, db_session)
    bad = client.post(f"{BASE}/notifications", json={"number": "fifty", "duty_types": ["BCD"]})
    assert bad.status_code == 400
    assert client.post(f"{BASE}/notifications", json={"number": "50/2017", "duty_types": ["NOPE"]}).status_code == 400
    assert client.post(f"{BASE}/notifications", json={"number": "50/2017", "duty_types": []}).status_code == 400
    assert client.post(f"{BASE}/notifications", json={"number": "50/2017", "duty_types": ["BCD"],
                       "valid_from": "2025-01-10", "valid_until": "2025-01-01"}).status_code == 400

    r = client.post(f"{BASE}/notifications", json={
        "number": "050/2017-Customs", "issued_by": "Customs", "title": "Effective rates",
        "duty_types": ["bcd", "IGST_LEVY"], "valid_from": "01-07-2017"})
    assert r.status_code == 200, r.text
    old = r.json()
    assert old["duty_types"] == ["BCD", "IGST_LEVY"] and old["status"] == "in_force" and old["valid_from"] == "2017-07-01"
    # Same number from the same issuer, spelt differently: refused.
    dup = client.post(f"{BASE}/notifications", json={"number": "50/2017", "issued_by": " customs ", "duty_types": ["BCD"]})
    assert dup.status_code == 409
    # The same number from another issuer is a different notification.
    other = client.post(f"{BASE}/notifications", json={"number": "50/2017", "issued_by": "Integrated Tax (Rate)",
                        "duty_types": ["IGST_LEVY"]})
    assert other.status_code == 200

    new = client.post(f"{BASE}/notifications", json={"number": "9/2025", "issued_by": "Customs",
                      "duty_types": ["IGST_LEVY"], "valid_from": "2025-09-22"}).json()
    r = client.put(f"{BASE}/notifications/{old['id']}", json={**{k: old[k] for k in ("number", "issued_by", "duty_types")},
                   "title": "Effective rates of BCD", "valid_from": "2017-07-01"})
    assert r.status_code == 200 and r.json()["title"] == "Effective rates of BCD"

    assert client.post(f"{BASE}/notifications/{old['id']}/end", json={"valid_until": "2025-09-21",
                       "replaced_by_id": old["id"]}).status_code == 400
    r = client.post(f"{BASE}/notifications/{old['id']}/end", json={"valid_until": "21-09-2025",
                    "replaced_by_id": new["id"], "note": "GST rate change"})
    assert r.status_code == 200, r.text
    ended = r.json()
    assert ended["status"] == "ended" and ended["replaced_by"] == "9/2025 - Customs" and ended["valid_until"] == "2025-09-21"
    assert db_session.query(DutyNotification).count() == 3  # never deleted

    hist = client.get(f"{BASE}/notifications/{old['id']}/history").json()
    assert [h["action"] for h in hist] == ["edited", "edited", "created"]
    assert hist[0]["by_name"] == "Cargora" and hist[0]["note"] == "GST rate change"

    duty = {d["code"]: d for d in client.get(f"{BASE}/duty-types").json()}
    assert duty["IGST_LEVY"]["notifications"] == 3 and duty["BCD"]["notifications"] == 1


def test_status_from_dates():
    n = DutyNotification(number="1/2030", number_key="1/2030", duty_types=["BCD"], is_active=True,
                         valid_from=date(2030, 1, 1))
    assert pm.notification_status(n, today=date(2026, 1, 1)) == "not_yet"
    assert pm.notification_status(n, today=date(2030, 1, 1)) == "in_force"
    n.valid_until = date(2030, 12, 31)
    assert pm.notification_status(n, today=date(2031, 1, 1)) == "ended"
    n.is_active = False
    assert pm.notification_status(n, today=date(2030, 6, 1)) == "ended"


def test_duty_types_add_and_edit(client, db_session):
    _sa(client, db_session)
    r = client.post(f"{BASE}/duty-types", json={"code": "anti dumping", "name": "Anti-dumping duty",
                    "parts": ["serial", "notification", "bogus"], "sort_order": 70})
    assert r.status_code == 200, r.text
    assert r.json()["code"] == "ANTI_DUMPING" and r.json()["parts"] == ["notification", "serial"]
    assert client.post(f"{BASE}/duty-types", json={"code": "ANTI_DUMPING", "name": "x", "parts": ["notification"]}).status_code == 409
    assert client.post(f"{BASE}/duty-types", json={"code": "X", "name": "x", "parts": ["serial"]}).status_code == 400
    r = client.put(f"{BASE}/duty-types/ANTI_DUMPING", json={"name": "Anti-dumping", "parts": ["notification"], "is_active": False})
    assert r.status_code == 200 and r.json()["is_active"] is False
    assert db_session.query(ProductMasterChange).filter_by(entity="duty_type").count() == 2


def _xlsx(rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_upload_previews_then_applies(client, db_session):
    _sa(client, db_session)
    client.post(f"{BASE}/notifications", json={"number": "50/2017", "issued_by": "Customs", "duty_types": ["BCD"]})
    content = _xlsx([
        ["Notification No", "Issued by", "Duty Type", "Title", "Valid From"],
        ["050/2017", "Customs", "BCD, IGST_LEVY", "Effective rates", "01-07-2017"],   # change
        ["01/2017", "Integrated Tax (Rate)", "IGST_LEVY", "IGST rates", "28/06/2017"],  # add
        ["01/2017", "Integrated Tax (Rate)", "IGST_LEVY", "again", ""],                 # repeated
        ["abc", "Customs", "BCD", "", ""],                                              # bad number
        ["2/2018", "Customs", "WHAT", "", ""],                                          # bad duty type
    ])
    files = {"file": ("notns.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
    r = client.post(f"{BASE}/notifications/upload", files=files)
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["add"], body["change"], body["skipped_count"], body["applied"]) == (1, 1, 3, False)
    assert db_session.query(DutyNotification).count() == 1   # preview changes nothing

    r = client.post(f"{BASE}/notifications/upload?apply=true", files=files)
    assert r.json()["applied"] is True
    db_session.expire_all()
    rows = {n.number_key: n for n in db_session.query(DutyNotification).all()}
    assert set(rows) == {"50/2017", "1/2017"}
    assert rows["50/2017"].duty_types == ["BCD", "IGST_LEVY"] and rows["50/2017"].title == "Effective rates"
    assert rows["1/2017"].valid_from == date(2017, 6, 28)

    bad = client.post(f"{BASE}/notifications/upload", files={"file": ("x.xlsx", _xlsx([["A", "B"], [1, 2]]), "application/octet-stream")})
    assert bad.status_code == 422


def test_in_use_reads_live_fixed_value_skills(client, db_session):
    tenant = make_tenant(db_session)
    db_session.add_all([
        FixedValueSkill(tenant_id=tenant.id, target="excel", excel_column="IGST_LevyNotn", value="050/2017", status="live"),
        FixedValueSkill(tenant_id=tenant.id, target="excel", excel_column="IGST_LevyNotn", value="50/2017", status="live"),
        FixedValueSkill(tenant_id=tenant.id, target="excel", excel_column="Basic_NotnSrNo", value="368", status="live"),
        FixedValueSkill(tenant_id=tenant.id, target="excel", excel_column="SWS_Notn", value="11/2018", status="stopped"),
    ])
    db_session.commit()
    _sa(client, db_session)
    items = client.get(f"{BASE}/notifications/in-use").json()
    assert [(i["number"], i["skills"], i["companies"], i["listed"]) for i in items] == [("50/2017", 2, 1, False)]
    assert items[0]["columns"] == ["IGST_LevyNotn"]
    client.post(f"{BASE}/notifications", json={"number": "50/2017", "duty_types": ["IGST_LEVY"]})
    assert client.get(f"{BASE}/notifications/in-use").json()[0]["listed"] is True
