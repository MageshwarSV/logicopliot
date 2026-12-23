"""Product Master phase 4: the Tenant Admin's own products and their duty values - checked on save,
one value per duty + conditions + dates, a person's edit protected from dump re-syncs, history kept,
and "replace notification X with Y from a date" ending old values instead of overwriting them."""
from datetime import date

from app.core import product_master as pm
from app.models.customs_tariff import CustomsTariff
from app.models.product_master import DutyNotification, Product, ProductDutyTreatment
from app.models.template_group import TemplateGroup
from app.models.user import OPERATOR, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user

BASE = "/api/v1/product-master/my"


def _ta(client, db_session, name="ta-pm4@example.com"):
    tenant = make_tenant(db_session)
    make_user(db_session, role=TENANT_ADMIN, tenant=tenant, email=name, full_name="Priya")
    login(client, name)
    return tenant


def _notn(db_session, number, duties, until=None, active=True):
    db_session.add(DutyNotification(number=number, number_key=pm.notification_key(number), issued_by="Customs",
                                    duty_types=duties, valid_until=until, is_active=active))
    db_session.commit()


def test_only_the_tenant_admin_and_only_their_company(client, db_session):
    tenant = make_tenant(db_session)
    make_user(db_session, role=TENANT_ADMIN, tenant=tenant, email="ta-x@example.com")
    make_user(db_session, role=OPERATOR, tenant=tenant, email="op-pm4@example.com")
    other = make_tenant(db_session, name="Other")
    theirs = Product(tenant_id=other.id, part_code="P1", part_key="P1", description="", description_key="", cth="85177990",
                     extra={}, sources=[])
    db_session.add(theirs); db_session.commit()
    login(client, "op-pm4@example.com")
    assert client.get(f"{BASE}/products").status_code == 403
    login(client, "ta-x@example.com")
    assert client.get(f"{BASE}/products").json()["total"] == 0
    assert client.get(f"{BASE}/products/{theirs.id}").status_code == 404


def test_product_add_edit_search_filters_and_history(client, db_session):
    tenant = _ta(client, db_session)
    db_session.add(CustomsTariff(cth="85177990", is_active=True)); db_session.commit()
    assert client.post(f"{BASE}/products", json={"part_code": "P1", "cth": "8517"}).status_code == 400
    assert client.post(f"{BASE}/products", json={"cth": "85177990"}).status_code == 400
    r = client.post(f"{BASE}/products", json={"part_code": "094624a.101", "description": "arec  pa plate a", "cth": "8517 79 90"})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["cth"] == "85177990" and p["cth_in_tariff"] is True and p["source"] == "manual"
    assert client.post(f"{BASE}/products", json={"part_code": "094624A.101", "description": "AREC PA PLATE A",
                       "cth": "85177990"}).status_code == 409
    # The same part for one importer is a separate, importer-specific product.
    r2 = client.post(f"{BASE}/products", json={"part_code": "094624A.101", "description": "AREC PA PLATE A",
                     "cth": "85176290", "importer": "Acme Corp"}).json()
    assert r2["cth_in_tariff"] is False

    body = client.get(f"{BASE}/products", params={"q": "arec"}).json()
    assert body["total"] == 2
    assert client.get(f"{BASE}/products", params={"q": "85176"}).json()["total"] == 1
    assert client.get(f"{BASE}/products", params={"show": "importer"}).json()["total"] == 1
    assert client.get(f"{BASE}/products", params={"show": "not_in_tariff"}).json()["rows"][0]["id"] == r2["id"]

    r = client.put(f"{BASE}/products/{p['id']}", json={**{k: p[k] for k in ("part_code", "description", "importer")},
                   "cth": "85177990", "end_use": "Industrial"})
    assert r.json()["end_use"] == "Industrial"
    hist = client.get(f"{BASE}/products/{p['id']}").json()["history"]
    assert [h["action"] for h in hist] == ["edited", "created"] and hist[0]["by_name"] == "Priya"

    ov = client.get(f"{BASE}/overview").json()
    assert ov["counts"]["active"] == 2 and ov["counts"]["importer"] == 1 and ov["counts"]["not_in_tariff"] == 1
    assert ov["tariff_loaded"] is True and [d["code"] for d in ov["duty_types"]][:2] == ["BCD", "SWS"]
    assert all(g["mode"] in ("off", "shadow", "on") for g in ov["shipment_types"])   # the page's banner


def test_a_persons_edit_is_not_overwritten_by_a_dump_resync(client, db_session):
    tenant = _ta(client, db_session)
    p = Product(tenant_id=tenant.id, part_code="P1", part_key="P1", description="ONE", description_key="ONE",
                cth="85177990", extra={}, source="dump", sources=["dump:g1"])
    db_session.add(p); db_session.commit()
    client.put(f"{BASE}/products/{p.id}", json={"part_code": "P1", "description": "ONE", "cth": "85176290"})
    db_session.expire_all()
    assert db_session.get(Product, p.id).sources == ["dump:g1", "manual"]


def test_duty_values_are_checked_and_one_per_conditions(client, db_session):
    tenant = _ta(client, db_session)
    air = TemplateGroup(tenant_id=tenant.id, name="4S - Air Import", mode="Air Import", status="approved")
    db_session.add(air); db_session.commit()
    _notn(db_session, "50/2017", ["BCD", "IGST_LEVY"])
    _notn(db_session, "1/2017", ["IGST_LEVY"], until=date(2025, 9, 21))
    pid = client.post(f"{BASE}/products", json={"part_code": "P1", "cth": "85177990"}).json()["id"]

    add = lambda **kw: client.post(f"{BASE}/products/{pid}/duties", json={"duty_type": "IGST_LEVY", **kw})  # noqa: E731
    assert add(notification="").status_code == 400                       # a serial alone is not enough
    assert add(notification="fifty").status_code == 400
    assert client.post(f"{BASE}/products/{pid}/duties", json={"duty_type": "BCD", "notification": "50/2017",
                       "flag": "Y"}).status_code == 400                    # BCD has no flag
    r = add(notification="050/2017", serial="368", flag="Y")
    assert r.status_code == 200, r.text
    d = r.json()["duties"][0]
    assert (d["notification_key"], d["notification_check"], d["in_force"], d["verified"]) == ("50/2017", "ok", True, True)
    assert add(notification="50/2017", serial="1").status_code == 409     # same duty, same conditions, overlapping
    # Another condition (one Shipment Type, one importer) is its own value.
    r = add(notification="1/2017", serial="5", group_id=air.id, importer="acme corp")
    assert r.status_code == 200
    d2 = [x for x in r.json()["duties"] if x["notification"] == "1/2017"][0]
    assert (d2["notification_check"], d2["shipment_type"], d2["importer_key"]) == ("ended", "Air Import", "ACME CORP")
    # An unknown number is allowed but flagged; a number listed only for another duty is flagged too.
    r = client.post(f"{BASE}/products/{pid}/duties", json={"duty_type": "SWS", "notification": "11/2018"}).json()
    assert [x["notification_check"] for x in r["duties"] if x["duty_type"] == "SWS"] == ["not_listed"]
    r = client.post(f"{BASE}/products/{pid}/duties", json={"duty_type": "AIDC", "notification": "1/2017"}).json()
    assert [x["notification_check"] for x in r["duties"] if x["duty_type"] == "AIDC"] == ["other_duty"]

    assert client.get(f"{BASE}/products", params={"show": "notification_problem"}).json()["total"] == 1
    assert client.get(f"{BASE}/products", params={"duty_type": "IGST_LEVY"}).json()["total"] == 1
    assert client.get(f"{BASE}/products", params={"show": "no_duties"}).json()["total"] == 0

    # Edit: switch the SWS value off - kept, not deleted.
    sws = [x for x in r["duties"] if x["duty_type"] == "SWS"][0]
    r = client.put(f"{BASE}/duties/{sws['id']}", json={"duty_type": "SWS", "notification": "11/2018", "status": "inactive"})
    assert r.status_code == 200 and db_session.query(ProductDutyTreatment).count() == 4
    assert len(client.get(f"{BASE}/products/{pid}").json()["history"]) == 6


def test_replace_notification_ends_old_values_and_starts_new_ones(client, db_session):
    tenant = _ta(client, db_session)
    _notn(db_session, "9/2025", ["IGST_LEVY"])
    ids = [client.post(f"{BASE}/products", json={"part_code": f"P{i}", "cth": "85177990"}).json()["id"] for i in range(3)]
    for pid in ids[:2]:
        client.post(f"{BASE}/products/{pid}/duties", json={"duty_type": "IGST_LEVY", "notification": "1/2017", "serial": "375"})
    client.post(f"{BASE}/products/{ids[2]}/duties", json={"duty_type": "BCD", "notification": "1/2017"})

    used = client.get(f"{BASE}/duties/notifications").json()
    assert used[0]["number"] == "1/2017" and used[0]["total"] == 3 and used[0]["duty_types"] == {"IGST_LEVY": 2, "BCD": 1}

    body = {"from_number": "01/2017", "to_number": "9/2025", "duty_type": "IGST_LEVY", "effective_from": "2025-09-22"}
    prev = client.post(f"{BASE}/duties/replace", json=body).json()
    assert (prev["count"], prev["products"], prev["to_check"], prev["applied"]) == (2, 2, "ok", False)
    assert db_session.query(ProductDutyTreatment).count() == 3

    done = client.post(f"{BASE}/duties/replace", json={**body, "apply": True}).json()
    assert done["applied"] is True
    db_session.expire_all()
    rows = db_session.query(ProductDutyTreatment).filter_by(duty_type="IGST_LEVY").all()
    old = [t for t in rows if t.notification_key == "1/2017"]
    new = [t for t in rows if t.notification_key == "9/2025"]
    assert len(old) == 2 and all(t.valid_until == date(2025, 9, 21) for t in old)
    assert len(new) == 2 and all(t.valid_from == date(2025, 9, 22) and t.serial == "375" for t in new)
    assert db_session.query(ProductDutyTreatment).filter_by(duty_type="BCD").one().valid_until is None
    # Run again: nothing left to replace.
    assert client.post(f"{BASE}/duties/replace", json=body).json()["count"] == 0


def test_list_shows_tariff_text_part_from_description_and_how_it_is_found(client, db_session):
    tenant = _ta(client, db_session, "ta-pm-find@example.com")
    db_session.add(CustomsTariff(cth="85286200", description="  Projectors   capable of directly connecting ", is_active=True))
    rows = [("", "4K1400A-KS (DIGITAL CINEMA PROJECTOR) SL NO:K14", "85286200"),
            ("", "4K1400A-KS (DIGITAL CINEMA PROJECTOR) SL NO:K14", "85286900"),
            ("29547630", "HOUSING", "87089300"), ("29547630", "CONTAINERS", "39231090"),
            ("094624A.101", "AREC PA PLATE A", "85177990")]
    made = {}
    for part, desc, cth in rows:
        p = Product(tenant_id=tenant.id, part_code=part, part_key=pm.part_key(part), description=desc,
                    description_key=pm.description_key(desc), cth=cth, importer="", importer_key="", extra={},
                    sources=["dump:x"], source="dump")
        db_session.add(p); db_session.flush()
        made[(part, cth)] = p.id
    db_session.commit()
    listed = {(r["part_code"], r["cth"]): r for r in client.get(f"{BASE}/products", params={"per": 50}).json()["rows"]}
    proj = listed[("", "85286200")]
    assert proj["part_from_description"] == "4K1400A-KS" and proj["tariff_description"] == "Projectors capable of directly connecting"
    assert listed[("29547630", "87089300")]["part_from_description"] == ""

    def finding(key):
        return " | ".join(f["tone"] + ": " + f["text"] for f in client.get(f"{BASE}/products/{made[key]}").json()["finding"])
    f = finding(("", "85286200"))
    assert "description only (4K1400A-KS" in f and "warn: The same description is listed under 85286900" in f
    f = finding(("29547630", "87089300"))
    assert "warn: Part code 29547630 is also listed under 39231090" in f and "ok: A line with this description gets 87089300" in f
    f = finding(("094624A.101", "85177990"))
    assert "ok: A line with part code 094624A.101 gets 85177990" in f and "just 094624A gets it too" in f
