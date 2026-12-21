"""Product Master Excel template (21 Dec 2026): a Tenant Admin downloads the template or the company's own
products, fills / changes them and uploads - mapped by itself, counted first, loaded on Load. Only the
Tenant Admin's own company's uploads are seen."""
import io

import openpyxl
import pytest

from app.core import product_import as pi
from app.core.product_template import HEADINGS
from app.models.product_master import Product, ProductDutyTreatment
from app.models.user import TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user

BASE = "/api/v1/product-master/my"


@pytest.fixture()
def ta(client, db_session, monkeypatch, tmp_path):
    pi.BACKGROUND = False
    monkeypatch.setattr(pi, "imports_dir", lambda: tmp_path)
    tenant = make_tenant(db_session)
    make_user(db_session, role=TENANT_ADMIN, tenant=tenant, email="ta-tpl@example.com", full_name="Priya")
    login(client, "ta-tpl@example.com")
    yield tenant
    pi.BACKGROUND = True


def _book(content: bytes):
    return openpyxl.load_workbook(io.BytesIO(content))


def _upload(client, content: bytes, name="products.xlsx"):
    r = client.post(f"{BASE}/imports/upload", files={"file": (name, content, "application/octet-stream")})
    assert r.status_code == 200, r.text
    return r.json()


def test_template_maps_every_column_and_loads_products_with_duties(client, db_session, ta):
    r = client.get(f"{BASE}/template")
    assert r.status_code == 200 and "spreadsheetml" in r.headers["content-type"]
    wb = _book(r.content)
    ws = wb["Products"]
    assert [c.value for c in ws[1]] == list(HEADINGS) and "How to fill" in wb.sheetnames

    up = _upload(client, r.content, "Cargora_Product_Master_Template.xlsx")
    mapped = set(up["mapping"])
    assert {"part_code", "description", "cth", "importer", "duty.IGST_LEVY.notification",
            "duty.IGST_LEVY.serial", "duty.AIDC.notification", "duty.COMP_CESS.flag"} <= mapped
    assert len(mapped) == len(HEADINGS)                     # every heading found its field by itself

    r = client.post(f"{BASE}/imports/{up['id']}/preview", json={"mapping": up["mapping"]})
    assert r.status_code == 200, r.text
    assert r.json()["counts"]["add"] == 2, r.json()
    r = client.post(f"{BASE}/imports/{up['id']}/apply")
    assert r.status_code == 200 and r.json()["status"] == "done", r.text

    db_session.expire_all()
    rows = db_session.query(Product).filter_by(tenant_id=ta.id).all()
    assert sorted(p.cth for p in rows) == ["85044010", "85319000"]
    igst = db_session.query(ProductDutyTreatment).filter_by(tenant_id=ta.id, duty_type="IGST_LEVY").all()
    assert sorted(t.serial for t in igst) == ["II477", "II503"]

    # Download my products: the same layout, the plain duty values filled - ready to change and upload.
    r = client.get(f"{BASE}/download")
    assert r.status_code == 200
    ws = _book(r.content)["Products"]
    rows = list(ws.iter_rows(values_only=True))
    assert list(rows[0]) == list(HEADINGS) and len(rows) == 3
    col = {h: i for i, h in enumerate(HEADINGS)}
    led = next(x for x in rows[1:] if x[col["CTH"]] == "85319000")
    assert led[col["IGST_LevyNotnSrNo"]] == "II503" and led[col["AIDC_LevyNotn"]]

    assert [i["id"] for i in client.get(f"{BASE}/imports").json()] == [up["id"]]


def test_another_companys_upload_is_not_found(client, db_session, ta):
    up = _upload(client, client.get(f"{BASE}/template").content)
    other = make_tenant(db_session, name="Other Co")
    make_user(db_session, role=TENANT_ADMIN, tenant=other, email="ta-other@example.com")
    login(client, "ta-other@example.com")
    assert client.get(f"{BASE}/imports/{up['id']}").status_code == 404
    assert client.post(f"{BASE}/imports/{up['id']}/apply").status_code == 404
    assert client.get(f"{BASE}/imports").json() == []
