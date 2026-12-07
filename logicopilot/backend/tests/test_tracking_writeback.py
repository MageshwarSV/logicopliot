"""Container Tracking T6, ERP write-back through the extension: the open job's values offered with their
ERP boxes (labels from the ERP scripts, or #ids), empty boxes only, a box with another value never
changed, and a Save that carries the value confirms it."""
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tracking" / "backend"))

from tracking import config, db, writeback  # noqa: E402
from tracking.models import ErpWriteback, TenantSettings  # noqa: E402

from app.core import erp_extension as ex  # noqa: E402
from app.models.erp_script import ErpScript  # noqa: E402
from app.models.user import OPERATOR, TENANT_ADMIN  # noqa: E402
from tests.conftest import make_tenant, make_user  # noqa: E402

JOB = "MAA/SI/04084/26-27"
STEPS = [{"action": "get_text", "selector": "#txtJobNo", "capture_as": "ERP_Job_No"},
         {"action": "fill", "selector": "#txtIGMNo", "field_label": "IGM No"},
         {"action": "fill", "selector": "#txtIGMDt", "field_label": "IGM Date"}]


@pytest.fixture()
def tdb():
    from tracking import models  # noqa: F401

    config.configure("sqlite://")
    db.Base.metadata.create_all(db.engine())
    yield db
    config.configure(None)


def _wb(s, tid, field, value):
    w = ErpWriteback(tenant_id=tid, shipment_id=str(uuid.uuid4()), erp_job_no=JOB, field=field, value=value)
    s.add(w)
    s.commit()
    return w.id


def test_offer_record_and_confirm_rules(tdb):
    with tdb.session() as s:
        s.add(TenantSettings(tenant_id="t", enabled=True))
        a, b, c, d = (_wb(s, "t", "igm_no", "1224002"), _wb(s, "t", "igm_date", "2026-11-26"),
                      _wb(s, "t", "line_no", "143/1"), _wb(s, "t", "inward_date", "2026-12-05"))
        ids = {"igm_no": ["txtIGMNo"], "igm_date": ["txtIGMDt"]}
        got = {x["field"]: x for x in writeback.offer(s, "t", JOB, ids)}
        assert got["igm_date"]["value"] == "26-Nov-2026" and got["igm_no"]["ids"] == ["txtIGMNo"]
        assert got["line_no"]["ids"] == []                               # box not known: still listed
        assert writeback.offer(s, "t", "OTHER/1", ids) == []
        r = writeback.record(s, "t", [{"id": a, "outcome": "filled"}, {"id": b, "outcome": "different", "existing": "26/11/2026"},
                                      {"id": c, "outcome": "different", "existing": "99"}, {"id": d, "outcome": "missing"}], by="Malar")
        assert r == {"filled": 1, "done": 1, "mismatch": 1, "missing": 1}
        st = {w.field: w.status for w in s.query(ErpWriteback)}
        assert st == {"igm_no": "filled", "igm_date": "done", "line_no": "mismatch", "inward_date": "pending"}
        assert writeback.confirm_saved(s, "t", JOB, {"txtIGMNo": "1224002"}, ids) == 1
        assert s.get(ErpWriteback, a).status == "done"
        s.get(TenantSettings, "t").writeback = {"targets": {}, "date_format": "%d/%m/%Y"}
        s.commit()
        assert writeback.offer(s, "t", JOB, {})[0]["value"] == "05/12/2026"   # only inward is still open


def test_extension_offer_fill_result_and_save_confirms(client, db_session, tdb):
    t = make_tenant(db_session, name=f"W-{uuid.uuid4().hex[:5]}")
    make_user(db_session, role=TENANT_ADMIN, tenant=t, email=f"ta-{uuid.uuid4().hex[:6]}@x.com")
    op = make_user(db_session, role=OPERATOR, tenant=t, email=f"op-{uuid.uuid4().hex[:6]}@x.com", full_name="Malar")
    db_session.add(ErpScript(tenant_id=t.id, name="SOFTLINK", url="https://x.liveimpex.pro", status="ready", steps=STEPS))
    db_session.commit()
    ex.set_enabled(db_session, t.id, True)
    _d, tok = ex.new_device(db_session, op, "Chrome", "1.1.0")
    h = {"X-Cargora-Ext-Token": tok}
    assert client.get(f"/api/v1/ext/tracking/offer?erp_job_no={JOB}", headers=h).json()["items"] == []   # tracking off
    with tdb.session() as s:
        s.add(TenantSettings(tenant_id=t.id, enabled=True))
        a = _wb(s, t.id, "igm_no", "1224002")
        _wb(s, t.id, "igm_date", "2026-11-26")
    items = client.get(f"/api/v1/ext/tracking/offer?erp_job_no={JOB.lower()}", headers=h).json()["items"]
    assert {x["field"]: x["ids"] for x in items} == {"igm_no": ["txtIGMNo"], "igm_date": ["txtIGMDt"]}
    r = client.post("/api/v1/ext/tracking/result", headers=h, json={"results": [{"id": a, "outcome": "filled"}]})
    assert r.json()["filled"] == 1
    obs = client.post("/api/v1/ext/observe", headers=h, json={"event": "save", "erp_job_no": JOB, "fields": {
        "#ifrmInfo": {"txtJobNo": JOB, "txtIGMNo": "1224002", "txtIGMDt": "26-Nov-2026"}}})
    assert obs.status_code == 200
    with tdb.session() as s:
        assert {w.field: w.status for w in s.query(ErpWriteback)} == {"igm_no": "done", "igm_date": "done"}
