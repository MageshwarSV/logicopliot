"""2026-12-05: copy an ERP Screen Map between servers (SIT -> production) as one .zip - screens,
fields, meanings, links, work paths and screenshots; the customer matched by name; a second import
replaces the map's contents instead of making a copy."""
import io
import zipfile

from app.core import erp_screen_map as esm
from app.core.config import get_settings
from app.models.erp_learning import ErpWorkPath
from app.models.erp_screen_map import ErpMapElement, ErpMapLink, ErpMapRun, ErpMapScreen, ErpScreenMap
from app.models.tenant import Tenant
from app.models.user import SUPER_ADMIN
from tests.conftest import login, make_tenant, make_user
from tests.test_erp_screen_map import SNAP

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


def _build(db, tmp_path, tenant):
    m = ErpScreenMap(erp_name="Live IMPEX Pro", site_label="4S Logistics", tenant_id=tenant.id, streams=["Air Import"], modules=["Import"])
    db.add(m)
    db.commit()
    esm.save_snapshot(db, m, SNAP, source="snapshot", started_by_name="test")
    igm = db.query(ErpMapScreen).filter_by(map_id=m.id, key="import>job>igm").one()
    igm.meaning = "The IGM tab of the job"
    shot = tmp_path / "igm.png"
    shot.write_bytes(PNG)
    igm.screenshot_path = str(shot)
    field = db.query(ErpMapElement).filter_by(screen_id=igm.id, key="igm_no").one()
    field.meaning, field.standard_field = "IGM number", "shipment.igm_no"
    db.add(ErpWorkPath(map_id=m.id, erp_name="Live IMPEX Pro", task_key="IGM", screen_id=igm.id, steps=["IGM"],
                       fields=[{"header": "IGM No", "element_id": field.id, "label": "IGM No"}]))
    db.commit()
    return m


def test_copy_a_map_to_another_server(client, db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "uploads_dir", str(tmp_path / "uploads"))
    make_user(db_session, role=SUPER_ADMIN, email="sa-transfer@x.com")
    login(client, "sa-transfer@x.com")
    sit_tenant = make_tenant(db_session, name="4S Logistics")
    m = _build(db_session, tmp_path, sit_tenant)

    r = client.get(f"/api/v1/erp-screen-map/maps/{m.id}/export")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert "erp-map-live-impex-pro-4s-logistics.zip" in r.headers["content-disposition"]
    data = r.content
    assert set(zipfile.ZipFile(io.BytesIO(data)).namelist()) == {"map.json", "screens/2.png"}

    # "production": the same customer under another id, and no map yet
    old_ids = [s.id for s in db_session.query(ErpMapScreen).filter_by(map_id=m.id)]
    db_session.query(ErpMapElement).filter(ErpMapElement.screen_id.in_(old_ids)).delete(synchronize_session=False)
    for model in (ErpMapScreen, ErpMapLink, ErpMapRun, ErpWorkPath):
        db_session.query(model).filter_by(map_id=m.id).delete(synchronize_session=False)
    db_session.delete(m)
    db_session.delete(sit_tenant)
    db_session.commit()
    prod_tenant = make_tenant(db_session, name="4S Logistics")

    out = client.post("/api/v1/erp-screen-map/import", files={"file": ("map.zip", data, "application/zip")}).json()
    assert out["replaced"] is False and out["customer"] == "4S Logistics" and not out["customer_missing"]
    assert out["counts"] == {"screens": 2, "elements": 7, "links": 1, "work_paths": 1, "screenshots": 1}
    new = db_session.get(ErpScreenMap, out["map_id"])
    assert new.tenant_id == prod_tenant.id and new.streams == ["Air Import"]
    igm = db_session.query(ErpMapScreen).filter_by(map_id=new.id, key="import>job>igm").one()
    job = db_session.query(ErpMapScreen).filter_by(map_id=new.id, key="import>job").one()
    assert igm.meaning == "The IGM tab of the job" and igm.parent_id == job.id
    field = db_session.query(ErpMapElement).filter_by(screen_id=igm.id, key="igm_no").one()
    assert field.meaning == "IGM number" and field.standard_field == "shipment.igm_no"
    assert db_session.query(ErpMapElement).filter_by(screen_id=igm.id, key="btn-save").one().action_safety == "blocked"
    link = db_session.query(ErpMapLink).filter_by(map_id=new.id).one()
    assert (link.from_screen_id, link.to_screen_id) == (job.id, igm.id)
    wp = db_session.query(ErpWorkPath).filter_by(map_id=new.id).one()
    assert wp.screen_id == igm.id and wp.fields[0]["element_id"] == field.id
    shot = client.get(f"/api/v1/erp-screen-map/screens/{igm.id}/screenshot")
    assert shot.status_code == 200 and shot.content == PNG

    # a second copy replaces the contents (same map id, nothing doubled)
    again = client.post("/api/v1/erp-screen-map/import", files={"file": ("map.zip", data, "application/zip")}).json()
    assert again["replaced"] is True and again["map_id"] == new.id
    db_session.expire_all()
    assert db_session.query(ErpMapScreen).filter_by(map_id=new.id).count() == 2
    assert db_session.query(ErpWorkPath).filter_by(map_id=new.id).count() == 1
    assert db_session.query(ErpMapRun).filter_by(map_id=new.id, source="import").count() == 2


def test_customer_not_on_this_server_and_bad_files(client, db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "uploads_dir", str(tmp_path / "uploads"))
    make_user(db_session, role=SUPER_ADMIN, email="sa-transfer2@x.com")
    login(client, "sa-transfer2@x.com")
    t = make_tenant(db_session, name="Only On SIT")
    m = _build(db_session, tmp_path, t)
    data = client.get(f"/api/v1/erp-screen-map/maps/{m.id}/export").content
    db_session.query(Tenant).filter_by(id=t.id).update({"name": "Renamed"})
    db_session.commit()
    out = client.post("/api/v1/erp-screen-map/import", files={"file": ("m.zip", data, "application/zip")}).json()
    assert out["customer_missing"] is True and out["replaced"] is False       # kept, just not tied to a customer
    assert db_session.get(ErpScreenMap, out["map_id"]).tenant_id is None

    bad = client.post("/api/v1/erp-screen-map/import", files={"file": ("x.zip", b"not a zip", "application/zip")})
    assert bad.status_code == 400 and "not an ERP map export" in bad.json()["detail"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("map.json", '{"format": "something-else", "screens": [], "map": {}}')
    assert client.post("/api/v1/erp-screen-map/import", files={"file": ("y.zip", buf.getvalue(), "application/zip")}).status_code == 400
