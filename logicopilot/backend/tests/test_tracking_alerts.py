"""Container Tracking T11, phone alerts: each alert once, to the job's own operator, nothing at night, one
daily summary for managers, and the operator app's API shows an operator only their own jobs."""
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tracking" / "backend"))

from tracking import alerts, config, db, intake  # noqa: E402
from tracking.engine.apply import apply_result  # noqa: E402
from tracking.models import Alert, Shipment, TenantSettings, TrackedContainer  # noqa: E402
from tracking.readers.base import ReaderResult, ReadEvent  # noqa: E402

NOON = datetime(2026, 12, 8, 6, 30, tzinfo=timezone.utc)          # 12:00 India time
NIGHT = datetime(2026, 12, 8, 17, 30, tzinfo=timezone.utc)        # 23:00 India time
MORNING = datetime(2026, 12, 8, 2, 0, tzinfo=timezone.utc)        # 07:30 India time
REG = [{"erp_job_no": f"MAA/SI/0408{i}/26-27", "trans_mode": "Sea", "job_type": "Import", "report": "pending",
        "party_name": "NOKIA", "dest_port": "INMAA", "mbl_no": "SITGSHCEVZ20066", "hbl_no": f"107863{i}"}
       for i in range(4, 7)]


@pytest.fixture()
def s():
    from tracking import models  # noqa: F401

    config.configure("sqlite://")
    db.Base.metadata.create_all(db.engine())
    with db.session() as x:
        x.add(TenantSettings(tenant_id="t1", enabled=True))
        x.commit()
        yield x
    config.configure(None)


def _arrive(s, sh: Shipment, at: datetime, inward: bool = True):
    from tracking.models import ShipmentContainer

    tc = s.query(TrackedContainer).join(ShipmentContainer, ShipmentContainer.tracked_container_id == TrackedContainer.id) \
        .filter(ShipmentContainer.shipment_id == sh.id).first()
    evs = [ReadEvent("IGM", event_at=at, igm_no="1224002", igm_date=at, line_no="143/12")]
    if inward:
        evs.append(ReadEvent("INWARD", event_at=at))
    apply_result(s, tc, ReaderResult(site="icegate", status="found", events=evs), at=at)


def _ships(s):
    return {sh.erp_job_no: sh for sh in s.query(Shipment)}


def test_alerts_once_each_and_old_igm_not_announced(s, monkeypatch):
    intake.from_register(s, "t1", REG)
    sh = _ships(s)
    _arrive(s, sh[REG[0]["erp_job_no"]], NOON)                          # IGM + inward, no BE
    sh[REG[1]["erp_job_no"]].eta = NOON - timedelta(days=5)             # ETA 5 days ago, no IGM
    s.commit()
    kinds = sorted((a.kind, a.erp_job_no[-11:]) for a in alerts.collect(s, "t1", NOON))
    assert kinds == [("igm", "04084/26-27"), ("late_igm", "04085/26-27"), ("no_be", "04084/26-27")]
    igm = s.query(Alert).filter(Alert.kind == "igm").one()
    assert "IGM 1224002" in igm.body and "line 143/12" in igm.body and igm.status == "pending"
    assert alerts.collect(s, "t1", NOON + timedelta(minutes=5)) == []           # never twice
    # an IGM that came in days ago (e.g. alerts switched on later) is not announced
    from tracking.models import Event

    _arrive(s, sh[REG[2]["erp_job_no"]], NOON, inward=False)
    for e in s.query(Event).all():
        e.created_at = NOON - timedelta(days=4)
    s.commit()
    assert [a.kind for a in alerts.collect(s, "t1", NOON)] == []


def test_quiet_hours_and_one_summary_a_day(s):
    assert alerts.quiet(NIGHT) and not alerts.quiet(NOON) and not alerts.quiet(MORNING)
    assert alerts.claim_summary(s, "t1", MORNING) is None                      # before 9 AM
    row = alerts.claim_summary(s, "t1", NOON)
    assert row is not None and row.title.startswith("Tracking today")
    assert alerts.claim_summary(s, "t1", NOON + timedelta(hours=2)) is None    # once a day
    assert alerts.claim_summary(s, "t1", NOON + timedelta(days=1)) is not None


def test_host_sends_to_owner_holds_at_night_and_summary_to_managers(db_session, s, monkeypatch):
    from app.core import operator_app
    from app.models.job import Job
    from app.models.operator_app import OperatorDevice
    from app.models.template_group import TemplateGroup
    from app.models.user import MANAGER, OPERATOR
    from tests.conftest import make_tenant, make_user

    t = make_tenant(db_session, name=f"T-{uuid.uuid4().hex[:5]}")
    op = make_user(db_session, role=OPERATOR, tenant=t)
    mgr = make_user(db_session, role=MANAGER, tenant=t)
    g = TemplateGroup(tenant_id=t.id, name="Sea", status="approved", mode="Sea Import")
    db_session.add(g)
    db_session.flush()
    job = Job(tenant_id=t.id, group_id=g.id, reference="J1", status="extracted", assigned_operator_id=op.id)
    db_session.add(job)
    db_session.add_all([OperatorDevice(user_id=op.id, push_token="ExponentPushToken[op]"),
                        OperatorDevice(user_id=mgr.id, push_token="ExponentPushToken[mgr]")])
    db_session.commit()
    s.add(TenantSettings(tenant_id=t.id, enabled=True))
    s.commit()
    intake.from_register(s, t.id, REG[:2])
    sh = _ships(s)
    sh[REG[0]["erp_job_no"]].cargora_job_id = job.id                   # REG[1] has no Cargora job: no owner
    s.commit()
    _arrive(s, sh[REG[0]["erp_job_no"]], NIGHT - timedelta(hours=1))
    _arrive(s, sh[REG[1]["erp_job_no"]], NIGHT - timedelta(hours=1))
    sent = []
    monkeypatch.setattr("app.core.support_app._post",
                        lambda msgs: [sent.append((m["to"], m["title"])) or {"status": "ok"} for m in msgs])

    got = operator_app.run_tenant(db_session, s, t.id, NIGHT)
    assert sent == [] and got["sent"] == 0                              # 11 PM: held
    assert s.query(Alert).filter(Alert.tenant_id == t.id, Alert.status == "pending").count() == 4

    got = operator_app.run_tenant(db_session, s, t.id, NIGHT + timedelta(hours=8, minutes=40))  # 07:40 next day
    assert got == {"sent": 2, "no_owner": 2, "no_phone": 0, "summary": 0}
    assert sorted(sent) == [("ExponentPushToken[op]", "Arrived, no BE - MAA/SI/04084/26-27"),
                            ("ExponentPushToken[op]", "IGM filed - MAA/SI/04084/26-27")]
    sent.clear()
    got = operator_app.run_tenant(db_session, s, t.id, NIGHT + timedelta(hours=11))           # 10 AM: summary
    assert got["summary"] == 1 and len(sent) == 1 and sent[0][0] == "ExponentPushToken[mgr]"
    summary = s.query(Alert).filter(Alert.tenant_id == t.id, Alert.kind == "summary").one()
    assert "2 arrived without BE" in summary.body and "2 alerts had no operator" in summary.body


def test_operator_app_api_shows_only_my_jobs(client, db_session, session_factory, monkeypatch):
    import app.db.session as dbs
    from app.models.job import Job
    from app.models.operator_app import OperatorDevice
    from app.models.template_group import TemplateGroup
    from app.models.user import MANAGER, OPERATOR, TENANT_ADMIN
    from tests.conftest import login, make_tenant, make_user

    monkeypatch.setattr(dbs, "SessionLocal", session_factory)
    config.configure("sqlite://")
    db.Base.metadata.create_all(db.engine())
    try:
        t = make_tenant(db_session, name=f"T-{uuid.uuid4().hex[:5]}")
        make_user(db_session, role=TENANT_ADMIN, tenant=t)
        op = make_user(db_session, role=OPERATOR, tenant=t)
        other = make_user(db_session, role=OPERATOR, tenant=t, email=f"o2-{uuid.uuid4().hex[:8]}@example.com")
        mgr = make_user(db_session, role=MANAGER, tenant=t)
        g = TemplateGroup(tenant_id=t.id, name="Sea", status="approved", mode="Sea Import")
        db_session.add(g)
        db_session.flush()
        j1 = Job(tenant_id=t.id, group_id=g.id, reference="J1", status="extracted", assigned_operator_id=op.id)
        j2 = Job(tenant_id=t.id, group_id=g.id, reference="J2", status="extracted", created_by_id=other.id)
        db_session.add_all([j1, j2])
        db_session.commit()
        with db.session() as x:
            x.add(TenantSettings(tenant_id=t.id, enabled=True))
            x.commit()
            intake.from_register(x, t.id, REG[:2])
            sh = _ships(x)
            sh[REG[0]["erp_job_no"]].cargora_job_id = j1.id
            sh[REG[1]["erp_job_no"]].cargora_job_id = j2.id
            x.commit()
            _arrive(x, sh[REG[0]["erp_job_no"]], NOON)

        assert login(client, op.email).status_code == 200
        home = client.get("/api/v1/operator/app/home").json()
        assert home["tracking_on"] and home["total"] == 1 and home["counts"]["no_be"] == 1 and not home["sees_all"]
        items = client.get("/api/v1/operator/app/shipments").json()["items"]
        assert [i["erp_job_no"] for i in items] == [REG[0]["erp_job_no"]]
        assert client.get("/api/v1/operator/app/shipments?group=bad").status_code == 422
        assert client.post("/api/v1/operator/app/devices", json={"token": "nope"}).status_code == 422
        assert client.post("/api/v1/operator/app/devices",
                           json={"token": "ExponentPushToken[abc]", "platform": "android"}).status_code == 200
        assert db_session.query(OperatorDevice).filter(OperatorDevice.user_id == op.id).count() == 1

        assert login(client, mgr.email).status_code == 200
        home = client.get("/api/v1/operator/app/home").json()
        assert home["sees_all"] and home["total"] == 2
    finally:
        config.configure(None)
