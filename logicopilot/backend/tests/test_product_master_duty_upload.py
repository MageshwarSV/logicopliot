"""Product Master: duty values from an uploaded product file. The mapping offers each duty type's
notification / serial / flag / exemption type columns (from the Duty Types list), guesses them from the
headings, counts first, and never overwrites another value unless "replace" was chosen."""
from app.core import product_import as pi
from app.models.product_master import DutyNotification, Product, ProductDutyTreatment, ProductMasterChange
from tests.test_product_master_imports import BASE, _apply, _xlsx, setup  # noqa: F401

HEAD = ["Item Code", "Item Name", "HSN", "BCD Notn", "BCD Sr No", "IGST Notn", "IGST Sl No", "IGST Exm Notn", "IGST Exm Flag", "SWS Notn"]


def _upload(client, s, rows, name="duties.xlsx"):
    r = client.post(f"{BASE}/imports/upload", data={"tenant_id": s["tenant"].id},
                    files={"file": (name, _xlsx([HEAD] + rows), "application/octet-stream")})
    assert r.status_code == 200, r.text
    return r.json()


def _preview(client, up, **kw):
    r = client.post(f"{BASE}/imports/{up['id']}/preview", json={"mapping": up["mapping"], **kw})
    assert r.status_code == 200, r.text
    return r.json()


def test_duty_columns_are_offered_and_guessed(client, db_session, setup):
    up = _upload(client, setup, [["P1", "ONE", "85177990", "050/2017-Customs", "368", "", "", "", "", ""]])
    keys = {f["key"] for f in up["fields"] if f["group"] == "duty"}
    assert {"duty.BCD.notification", "duty.IGST_EXEMPTION.type", "duty.COMP_CESS.flag"} <= keys
    m = up["mapping"]
    assert m["cth"] == "HSN" and m["duty.BCD.notification"] == "BCD Notn" and m["duty.BCD.serial"] == "BCD Sr No"
    assert m["duty.IGST_LEVY.notification"] == "IGST Notn" and m["duty.IGST_LEVY.serial"] == "IGST Sl No"
    assert m["duty.IGST_EXEMPTION.flag"] == "IGST Exm Flag" and m["duty.IGST_EXEMPTION.notification"] == "IGST Exm Notn"
    assert m["duty.SWS.notification"] == "SWS Notn" and "duty.SWS.serial" not in m
    # Only a flag column for a duty: not guessed (it means nothing without the notification).
    lone = client.post(f"{BASE}/imports/upload", data={"tenant_id": setup["tenant"].id}, files={"file": (
        "lone.xlsx", _xlsx([["Item Code", "HSN", "Cess Flag", "Comp Cess Flag"], ["P1", "85177990", "Y", "Y"]]),
        "application/octet-stream")}).json()
    assert not any(k.startswith("duty.") for k in lone["mapping"])
    # A serial without its notification column is refused.
    bad = client.post(f"{BASE}/imports/{up['id']}/preview", json={"mapping": {
        "part_code": "Item Code", "cth": "HSN", "duty.BCD.serial": "BCD Sr No"}})
    assert bad.status_code == 400 and "BCD" in bad.json()["detail"]


def test_duty_values_counted_loaded_and_kept_unless_replace(client, db_session, setup):
    s = setup
    db_session.add(DutyNotification(number="50/2017", number_key="50/2017", issued_by="Customs", title="",
                                    duty_types=["BCD"]))
    db_session.commit()
    rows = [["P1", "ONE", "85177990", "050/2017-Customs", "368", "1/2017", "375", "", "", ""],
            ["P2", "TWO", "84713010", "50/2017", "", "", "", "", "", "SWS 1"],      # SWS notification is not n/yyyy
            ["P3", "THREE", "84713010", "", "12", "", "", "", "", ""]]               # serial without notification
    up = _upload(client, s, rows)
    r = _preview(client, up)
    c = r["counts"]
    assert (c["add"], c["duty_add"], c["duty_skip"]) == (3, 3, 2), c
    assert c["duty_to_check"] == 1                       # 1/2017 is not in the Notifications list
    _apply(client, r)
    db_session.expire_all()
    p1 = db_session.query(Product).filter_by(part_code="P1").one()
    vals = {t.duty_type: t for t in db_session.query(ProductDutyTreatment).filter_by(product_id=p1.id)}
    assert vals["BCD"].notification_key == "50/2017" and vals["BCD"].serial == "368"
    assert vals["IGST_LEVY"].serial == "375" and vals["BCD"].verified is False and vals["BCD"].source == "upload"
    assert vals["BCD"].importer_key == "" and vals["BCD"].group_id is None

    # The same file again: all the same. A changed serial: a conflict, kept - unless replace.
    again = _preview(client, _upload(client, s, rows, "again.xlsx"))
    assert (again["counts"]["duty_same"], again["counts"]["duty_add"]) == (3, 0)
    changed = [["P1", "ONE", "85177990", "50/2017", "369", "", "", "", "", ""]]
    keep = _preview(client, _upload(client, s, changed, "changed.xlsx"))
    assert keep["counts"]["duty_conflict"] == 1 and keep["samples"]["duty_conflict"][0]["current"] == "050/2017-Customs / 368"
    rep = _preview(client, _upload(client, s, changed, "replace.xlsx"), on_conflict="replace", duty_verified=True)
    assert rep["counts"]["duty_update"] == 1
    _apply(client, rep)
    db_session.expire_all()
    bcd = db_session.get(ProductDutyTreatment, vals["BCD"].id)
    assert (bcd.serial, bcd.verified) == ("369", True)
    hist = db_session.query(ProductMasterChange).filter_by(entity="treatment", entity_id=p1.id).one()
    assert hist.before["serial"] == "368" and hist.after["serial"] == "369"


def test_dump_copy_ignores_duty_columns(client, db_session, setup):
    """A dump is read with the dump lookup's own columns only."""
    s = setup
    path = s["tmp"] / "dump.xlsx"
    from tests.test_product_master_imports import DUMP_HEAD, _copy, _write
    _write(path, [DUMP_HEAD + ["BCD Notn"], ["P1", "ONE", "85177990", "", "", "50/2017"]])
    s["dumps"][s["sea"].id] = path
    imp = _copy(client, s, s["sea"])
    assert not any(k.startswith(pi.DUTY_PREFIX) for k in imp["mapping"]) and "duty_add" not in imp["counts"]
