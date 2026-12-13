"""Product Master phase 3: copying a Shipment Type's CTH dump in (read only - the dump never changes),
re-syncing it, and uploading any product file with a column mapping. Always counted first, loaded on
Apply; a different CTH from another source is a conflict for a person, never overwritten quietly."""
import io
import os

import openpyxl
import pytest

from app.core import material_master as mm
from app.core import product_import as pi
from app.models.product_master import Product, ProductImport
from app.models.template_group import TemplateGroup
from app.models.user import SUPER_ADMIN
from tests.conftest import login, make_tenant, make_user

BASE = "/api/v1/product-master"
DUMP_HEAD = ["Material", "Material Description", "Comm./imp. code no.", "General Description", "End Use"]


def _write(path, rows):
    wb = openpyxl.Workbook()
    for r in rows:
        wb.active.append(r)
    wb.save(path)


def _xlsx(rows) -> bytes:
    buf = io.BytesIO()
    wb = openpyxl.Workbook()
    for r in rows:
        wb.active.append(r)
    wb.save(buf)
    return buf.getvalue()


@pytest.fixture()
def setup(client, db_session, monkeypatch, tmp_path):
    pi.BACKGROUND = False
    dumps = {}
    monkeypatch.setattr(mm, "master_path", lambda gid: dumps.get(gid, tmp_path / f"none-{gid}.xlsx"))
    monkeypatch.setattr(mm, "original_name", lambda gid: "JUNE DUMP.xlsx" if gid in dumps else "")
    monkeypatch.setattr(pi, "imports_dir", lambda: tmp_path)
    tenant = make_tenant(db_session)
    sea = TemplateGroup(tenant_id=tenant.id, name="4S - Sea Import", mode="Sea Import", status="approved")
    air = TemplateGroup(tenant_id=tenant.id, name="4S - Air Import", mode="Air Import", status="approved")
    db_session.add_all([sea, air]); db_session.commit()
    make_user(db_session, role=SUPER_ADMIN, email="sa-imp@example.com", full_name="Cargora")
    login(client, "sa-imp@example.com")
    yield {"tenant": tenant, "sea": sea, "air": air, "dumps": dumps, "tmp": tmp_path}
    pi.BACKGROUND = True


def _copy(client, s, group):
    r = client.post(f"{BASE}/imports/dump", json={"tenant_id": s["tenant"].id, "group_id": group.id})
    assert r.status_code == 200, r.text
    imp = r.json()
    assert imp["status"] == "ready", imp
    return imp


def _apply(client, imp):
    r = client.post(f"{BASE}/imports/{imp['id']}/apply")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "done", r.json()
    return r.json()


def _products(db_session, tenant):
    db_session.expire_all()
    return {(p.part_key, p.description_key): p for p in db_session.query(Product).filter_by(tenant_id=tenant.id)}


def test_dump_copy_is_counted_first_then_loaded_and_the_dump_is_untouched(client, db_session, setup):
    s = setup
    sheet = s["tmp"] / "sea.xlsx"
    _write(sheet, [DUMP_HEAD,
                   ["094624A.101", "AREC PA PLATE  A", "8517 79 90", "PLATE", "INDUSTRIAL"],
                   ["094624A.101", "AREC PA PLATE A", "85177990", "", ""],          # same product again
                   ["29547630", "HOUSING-TRANSMISSION", "87089300", "", ""],
                   ["29547630", "DURABLE CONTAINERS", "39231090", "", ""],        # same part, other product
                   ["X1", "NO CODE", "", "", ""],                                 # no CTH
                   ["", "", "85171300", "", ""]])                                  # nothing to key on
    s["dumps"][s["sea"].id] = sheet
    before = (os.path.getsize(sheet), os.path.getmtime(sheet))

    imp = _copy(client, s, s["sea"])
    assert imp["mapping"] == {"part_code": "Material", "description": "Material Description",
                              "cth": "Comm./imp. code no.", "general_description": "General Description",
                              "end_use": "End Use"}
    c = imp["counts"]
    assert (c["rows"], c["add"], c["repeat"], c["skip"]) == (6, 3, 1, 2)
    assert db_session.query(Product).count() == 0          # a preview loads nothing

    _apply(client, imp)
    rows = _products(db_session, s["tenant"])
    assert len(rows) == 3
    p = rows[(mm._norm("094624A.101"), "AREC PA PLATE A")]
    assert (p.cth, p.general_description, p.end_use, p.importer_key, p.source) == ("85177990", "PLATE", "INDUSTRIAL", "", "dump")
    assert p.sources == [f"dump:{s['sea'].id}"] and p.source_ref == "JUNE DUMP.xlsx"
    assert (os.path.getsize(sheet), os.path.getmtime(sheet)) == before

    ov = client.get(f"{BASE}/imports/overview?tenant_id={s['tenant'].id}").json()
    assert ov["counts"]["active"] == 3
    assert [(d["name"], d["changed_since_copy"]) for d in ov["dumps"]] == [("4S - Sea Import", False)]


def test_resync_changes_only_what_this_dump_owns(client, db_session, setup):
    s = setup
    sea, air = s["tmp"] / "sea.xlsx", s["tmp"] / "air.xlsx"
    _write(sea, [DUMP_HEAD, ["P1", "ONE", "85177990"], ["P2", "TWO", "39231090"], ["P3", "THREE", "84713010"]])
    _write(air, [DUMP_HEAD, ["P3", "THREE", "84713010"], ["P4", "FOUR", "85044090"]])
    s["dumps"].update({s["sea"].id: sea, s["air"].id: air})
    _apply(client, _copy(client, s, s["sea"]))
    imp = _copy(client, s, s["air"])
    assert (imp["counts"]["add"], imp["counts"]["same"]) == (1, 1)
    _apply(client, imp)
    assert _products(db_session, s["tenant"])[("P3", "THREE")].sources == [f"dump:{s['sea'].id}", f"dump:{s['air'].id}"]

    # The Sea dump is edited: P1's CTH changes, P2 is removed, P3 (also in Air) gets another CTH.
    _write(sea, [DUMP_HEAD, ["P1", "ONE", "85176290"], ["P3", "THREE", "99999999"]])
    os.utime(sea, (1, 1))
    ov = client.get(f"{BASE}/imports/overview?tenant_id={s['tenant'].id}").json()
    assert {d["name"]: d["changed_since_copy"] for d in ov["dumps"]}["4S - Sea Import"] is True

    imp = _copy(client, s, s["sea"])
    c = imp["counts"]
    assert (c["update"], c["conflict"], c["switch_off"]) == (1, 1, 1)
    assert imp["samples"]["conflict"][0]["current"] == "84713010"
    _apply(client, imp)
    rows = _products(db_session, s["tenant"])
    assert rows[("P1", "ONE")].cth == "85176290"
    assert rows[("P2", "TWO")].status == "inactive"                 # switched off, never deleted
    assert rows[("P3", "THREE")].cth == "84713010"                  # conflict: kept


def test_apply_refuses_a_dump_changed_after_the_preview(client, db_session, setup):
    s = setup
    sea = s["tmp"] / "sea.xlsx"
    _write(sea, [DUMP_HEAD, ["P1", "ONE", "85177990"]])
    s["dumps"][s["sea"].id] = sea
    imp = _copy(client, s, s["sea"])
    _write(sea, [DUMP_HEAD, ["P1", "ONE", "85177990"], ["P2", "TWO", "85177990"]])
    os.utime(sea, (2, 2))
    r = client.post(f"{BASE}/imports/{imp['id']}/apply").json()
    assert r["status"] == "failed" and "changed after this preview" in r["error"]
    assert db_session.query(Product).count() == 0


def test_upload_with_mapping_importer_and_conflicts(client, db_session, setup):
    s = setup
    sea = s["tmp"] / "sea.xlsx"
    _write(sea, [DUMP_HEAD, ["P1", "ONE", "85177990"]])
    s["dumps"][s["sea"].id] = sea
    _apply(client, _copy(client, s, s["sea"]))

    content = _xlsx([["Item Code", "Item Name", "HSN", "Brand"],
                     ["P1", "ONE", "85176290", "X"],
                     ["P9", "NINE", "84713010", "Y"]])
    r = client.post(f"{BASE}/imports/upload", data={"tenant_id": s["tenant"].id},
                    files={"file": ("acme.xlsx", content, "application/octet-stream")})
    assert r.status_code == 200, r.text
    up = r.json()
    assert up["status"] == "mapping" and up["samples"]["head"][0][:3] == ["P1", "ONE", "85176290"]
    assert up["mapping"]["cth"] == "HSN" and up["options"]["mapping_saved"] is False

    bad = client.post(f"{BASE}/imports/{up['id']}/preview", json={"mapping": {"part_code": "Item Code"}})
    assert bad.status_code == 400
    mapping = {"part_code": "Item Code", "description": "Item Name", "cth": "HSN"}
    r = client.post(f"{BASE}/imports/{up['id']}/preview", json={"mapping": mapping, "importer": ""}).json()
    assert (r["counts"]["add"], r["counts"]["conflict"]) == (1, 1)           # P1 has another CTH: kept

    r = client.post(f"{BASE}/imports/{up['id']}/preview", json={"mapping": mapping, "on_conflict": "replace"}).json()
    assert (r["counts"]["add"], r["counts"]["update"], r["counts"]["conflict"]) == (1, 1, 0)
    _apply(client, r)
    rows = _products(db_session, s["tenant"])
    assert rows[("P1", "ONE")].cth == "85176290" and rows[("P9", "NINE")].source == "upload"

    # The same layout again: the mapping is remembered. An importer for the whole file scopes it.
    r2 = client.post(f"{BASE}/imports/upload", data={"tenant_id": s["tenant"].id},
                     files={"file": ("acme2.xlsx", content, "application/octet-stream")}).json()
    assert r2["options"]["mapping_saved"] is True and r2["mapping"] == mapping
    r2 = client.post(f"{BASE}/imports/{r2['id']}/preview", json={"mapping": mapping, "importer": "Acme  Corp"}).json()
    assert r2["counts"]["add"] == 2                                          # importer-specific rows are new
    _apply(client, r2)
    scoped = db_session.query(Product).filter_by(importer_key="ACME CORP").all()
    assert len(scoped) == 2 and scoped[0].importer == "Acme Corp"

    assert client.post(f"{BASE}/imports/{r2['id']}/apply").status_code == 409   # applied once only
    assert db_session.query(ProductImport).filter_by(status="done").count() == 3
