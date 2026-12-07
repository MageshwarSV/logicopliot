"""Container Tracking module (logicopilot/tracking), T1: mounted through its host adapter, its own
database, off by default per customer, customers kept apart, and the module never imports Cargora."""
import re
import uuid
from pathlib import Path

import pytest

from app.models.user import MANAGER, OPERATOR, SUPER_ADMIN, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user

PKG = Path(__file__).resolve().parents[2] / "tracking" / "backend" / "tracking"


@pytest.fixture(autouse=True)
def _cargora_session(session_factory, monkeypatch):
    import app.db.session as dbs

    monkeypatch.setattr(dbs, "SessionLocal", session_factory)      # customer names come from Cargora's DB


@pytest.fixture()
def tracking_db():
    from tracking import config, db, models  # noqa: F401 - the adapter put the package on sys.path

    config.configure("sqlite://")
    db.Base.metadata.create_all(db.engine())
    yield db
    config.configure(None)


def test_not_set_up_changes_nothing(client, db_session):
    from tracking import config

    config.configure(None)
    t = make_tenant(db_session, name=f"T-{uuid.uuid4().hex[:5]}")
    sa = make_user(db_session, role=SUPER_ADMIN, email=f"sa-{uuid.uuid4().hex[:6]}@x.com")
    assert login(client, sa.email).status_code == 200
    s = client.get(f"/api/v1/tracking/status?tenant_id={t.id}").json()
    assert s["ready"] is False and s["enabled"] is False and "not set up" in s["not_ready_reason"]
    assert client.put("/api/v1/tracking/settings/enabled", json={"tenant_id": t.id, "enabled": True}).status_code == 503


def test_switch_is_saas_admin_only_and_customers_are_kept_apart(client, db_session, tracking_db):
    from tracking.models import Shipment

    t1 = make_tenant(db_session, name=f"T1-{uuid.uuid4().hex[:5]}")
    t2 = make_tenant(db_session, name=f"T2-{uuid.uuid4().hex[:5]}")
    ta = make_user(db_session, role=TENANT_ADMIN, tenant=t1, email=f"ta-{uuid.uuid4().hex[:6]}@x.com")
    assert login(client, ta.email).status_code == 200
    assert client.get("/api/v1/tracking/status").json()["enabled"] is False          # off by default
    assert client.put("/api/v1/tracking/settings/enabled", json={"tenant_id": t1.id, "enabled": True}).status_code == 403
    sa = make_user(db_session, role=SUPER_ADMIN, email=f"sa-{uuid.uuid4().hex[:6]}@x.com")
    assert login(client, sa.email).status_code == 200
    r = client.put("/api/v1/tracking/settings/enabled", json={"tenant_id": t1.id, "enabled": True})
    assert r.status_code == 200 and r.json()["enabled"] is True and r.json()["tenant_name"] == t1.name
    with tracking_db.session() as s:
        s.add_all([Shipment(tenant_id=t1.id, bl_no="BL-ONE"), Shipment(tenant_id=t2.id, bl_no="BL-TWO")])
        s.commit()
    op = make_user(db_session, role=OPERATOR, tenant=t1, email=f"op-{uuid.uuid4().hex[:6]}@x.com")
    assert login(client, op.email).status_code == 200
    # an operator sees only its own customer's shipments, whatever tenant_id it asks for
    got = client.get(f"/api/v1/tracking/shipments?tenant_id={t2.id}").json()
    assert [x["hbl_no"] for x in got["rows"]] == ["BL-ONE"]
    other = client.get("/api/v1/tracking/shipments").json()["rows"][0]["id"]
    with tracking_db.session() as s:
        t2_id = s.query(Shipment.id).filter(Shipment.tenant_id == t2.id).scalar()
    assert client.get(f"/api/v1/tracking/shipments/{t2_id}").status_code == 404        # not its customer's
    assert client.get(f"/api/v1/tracking/shipments/{other}").status_code == 200
    assert client.get("/api/v1/tracking/settings").status_code == 403                 # settings: admins only


def test_screens_list_detail_add_check_stop(client, db_session, tracking_db):
    from tracking.models import TenantSettings

    t = make_tenant(db_session, name=f"T-{uuid.uuid4().hex[:5]}")
    with tracking_db.session() as s:
        s.add(TenantSettings(tenant_id=t.id, enabled=True))
        s.commit()
    make_user(db_session, role=TENANT_ADMIN, tenant=t, email=f"ta-{uuid.uuid4().hex[:6]}@x.com")
    op = make_user(db_session, role=OPERATOR, tenant=t, email=f"op-{uuid.uuid4().hex[:6]}@x.com")
    assert login(client, op.email).status_code == 200
    r = client.post("/api/v1/tracking/shipments", json={"erp_job_no": "MAA/SI/1/26-27", "mbl_no": "M1", "hbl_no": "H1",
                                                        "containers": ["CSNU5843116"], "eta": "20-12-2026"})
    assert r.status_code == 200
    sid = r.json()["id"]
    assert client.post("/api/v1/tracking/shipments", json={"erp_job_no": "X"}).status_code == 422
    got = client.get("/api/v1/tracking/shipments?q=csnu 5843116").json()
    assert got["total"] == 1 and got["counts"]["igm"] == 1 and got["rows"][0]["containers"][0]["container_no"] == "CSNU5843116"
    assert client.get("/api/v1/tracking/shipments?group=done").json()["total"] == 0
    d = client.get(f"/api/v1/tracking/shipments/{sid}").json()
    assert d["containers"][0]["stage"] == "WAIT_IGM" and d["writebacks"] == []
    assert client.post(f"/api/v1/tracking/shipments/{sid}/stop").status_code == 403         # GK1: leads stop
    assert client.post("/api/v1/tracking/shipments/upload", files={"file": ("l.csv", b"MBL\nM9\n")}).status_code == 403
    mgr = make_user(db_session, role=MANAGER, tenant=t, email=f"mg-{uuid.uuid4().hex[:6]}@x.com")
    assert login(client, mgr.email).status_code == 200
    assert client.post(f"/api/v1/tracking/shipments/{sid}/stop").json()["group"] == "stopped"
    d = client.post(f"/api/v1/tracking/shipments/{sid}/check").json()
    assert d["group"] == "igm" and d["containers"][0]["active"] is True
    up = client.post("/api/v1/tracking/shipments/upload", files={"file": ("l.csv", b"MBL,Container No\nM9,MSCU7654321\n")})
    assert up.status_code == 200 and up.json()["added"] == 1
    assert client.get("/api/v1/tracking/settings/job-fields").status_code == 403       # admins only
    assert client.get("/api/v1/tracking/shipments?group=no_be").json()["total"] == 0


def test_module_never_imports_cargora():
    bad = []
    for f in PKG.rglob("*.py"):
        for n, line in enumerate(f.read_text().splitlines(), 1):
            if re.match(r"\s*(from|import)\s+app(\.|\s|$)", line):
                bad.append(f"{f.relative_to(PKG)}:{n}")
    assert not bad, f"tracking must use tracking.host, not Cargora code: {bad}"


def test_unmigrated_database_says_so(client, db_session):
    from tracking import config

    config.configure("sqlite://")                      # reachable, but no tables yet
    sa = make_user(db_session, role=SUPER_ADMIN, email=f"sa-{uuid.uuid4().hex[:6]}@x.com")
    t = make_tenant(db_session, name=f"T-{uuid.uuid4().hex[:5]}")
    assert login(client, sa.email).status_code == 200
    s = client.get(f"/api/v1/tracking/status?tenant_id={t.id}").json()
    assert s["ready"] is False and "not migrated" in s["not_ready_reason"]
    config.configure(None)
