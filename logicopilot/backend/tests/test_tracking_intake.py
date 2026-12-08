"""Container Tracking T4, intake + merge: ERP register rows, Cargora jobs, extension saves and a person's
list all land as ONE shipment per job; consolidations (one MBL, many HBLs) stay apart; a container is
checked once for every line in it."""
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tracking" / "backend"))

from tracking import config, db, intake  # noqa: E402
from tracking.engine.apply import apply_result  # noqa: E402
from tracking.engine.worker import tick, work_one  # noqa: E402
from tracking.models import Event, Shipment, TenantSettings, TrackedContainer  # noqa: E402
from tracking.readers.base import ReaderResult, ReadEvent  # noqa: E402
from tracking.services import add_shipment  # noqa: E402
from tests.test_tracking_engine import FakeRedis  # noqa: E402

T0 = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)
REG = [  # from 4S's Pending Jobs report: one MBL, four HBLs
    {"erp_job_no": f"MAA/SI/0408{i}/26-27", "trans_mode": "Sea", "job_type": "Import", "report": "pending",
     "party_name": "NOKIA", "dest_port": "(INMAA) Chennai (ex Madras)", "mbl_no": "SITGSHCEVZ20066",
     "hbl_no": f"107863{i}"} for i in range(4, 8)]
JOB_VALUES = {  # a Cargora job's keyed-out values, as 4S's Sea Import template labels them
    "Bill of lading": {"HBL No": "1078634", "container_number": ["CSNU5843116", "TGHU 123456-7"],
                       "container_type": ["40 HC", "20 GP"], "vessel_name": "APL ANTWERP", "voyage_number": "IDM090E19",
                       "mode_of_transport": "S"},
    "Custom": {"MBL No": "SITGSHCEVZ20066", "CustomsHouseCode": "INMAA1", "IGM No": ""},
}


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


def test_register_consolidation_keeps_each_hbl_apart(s):
    assert intake.from_register(s, "t1", REG + [dict(REG[0], erp_job_no="MAA/SE/1/26-27", job_type="Export"),
                                                 dict(REG[1], erp_job_no="MAA/SI/9/26-27", report="completed")]) == 4
    assert s.query(Shipment).count() == 4                         # export and completed left out
    keys = sorted(t.bl_key for t in s.query(TrackedContainer))
    assert keys == [f"SITGSHCEVZ20066|107863{i}" for i in range(4, 8)]
    assert {sh.pod_code for sh in s.query(Shipment)} == {"INMAA"}
    assert intake.from_register(s, "t1", REG) == 4 and s.query(Shipment).count() == 4    # again: no duplicates


def test_job_values_merge_into_register_shipment_and_keep_icegate_events(s):
    intake.from_register(s, "t1", REG[:1])
    line = s.query(TrackedContainer).one()
    apply_result(s, line, ReaderResult(site="icegate", status="found", events=[
        ReadEvent("IGM", event_at=T0, igm_no="1224002", igm_date=T0, line_no="143/1")]), at=T0)
    sh = intake.from_values(s, "t1", JOB_VALUES, erp_job_no="", cargora_job_id="job-1")
    assert s.query(Shipment).count() == 1 and sh.erp_job_no == "MAA/SI/04084/26-27" and sh.cargora_job_id == "job-1"
    boxes = sorted(s.query(TrackedContainer).all(), key=lambda t: t.container_no)
    assert [b.container_no for b in boxes] == ["CSNU5843116", "TGHU1234567"]
    assert all(b.stage == "WAIT_INWARD" for b in boxes)             # the IGM already found carries over
    assert s.query(Event).filter(Event.event_type == "IGM").count() == 2
    assert sh.vessel == "APL ANTWERP"


def test_labels_are_a_setting_and_air_is_left_out(s):
    assert intake.from_values(s, "t1", {"Air Waybill": {"HBL No": "X1", "mode_of_transport": "A"}}) is None
    assert intake.from_values(s, "t1", {"Custom": {"Ocean BL": "OBL1"}}) is None
    s.get(TenantSettings, "t1").job_fields = {"mbl": ["Ocean BL"]}
    s.commit()
    assert intake.from_values(s, "t1", {"Custom": {"Ocean BL": "OBL1"}}).mbl_no == "OBL1"


def test_person_list_csv(s):
    data = (b"Job No,MBL,HBL,Container No,ETA,Party\n"
            b"MAA/SI/1/26-27,M1,H1,\"CSNU5843116, TGHU1234567\",20-12-2026,ACME\n"
            b"MAA/SI/1/26-27,M1,H1,MSCU7654321,,ACME\n"
            b",,,,,\n"
            b"MAA/SI/2/26-27,,,,,X\n")
    got = intake.from_list(s, "t1", data, "list.csv", by="Asha")
    assert got["added"] == 2 and got["skipped"] == 1
    sh = s.query(Shipment).filter(Shipment.erp_job_no == "MAA/SI/1/26-27").one()
    assert sh.eta.replace(tzinfo=sh.eta.tzinfo or timezone.utc).astimezone(timezone(timedelta(hours=5, minutes=30))).date().isoformat() == "2026-12-20"
    assert s.query(TrackedContainer).filter(TrackedContainer.bl_key == "M1|H1").count() == 3


def test_one_box_two_lines_checked_once(s):
    r = FakeRedis()
    for h in ("H1", "H2"):                                          # LCL: two HBLs in one container
        add_shipment(s, "t1", mbl_no="M1", bl_no=h, containers=[("CSNU5843116", "")], at=T0)
    for t in s.query(TrackedContainer):
        t.stage = "WAIT_PORT_IN"
    s.commit()
    # 4 terminals + LDB once for the box, + ICEGATE for each line (neither has its IGM yet - port fallback)
    assert tick(s, r, at=T0) == 7
    calls = []

    def fake(site, kw):
        calls.append(site)
        return ReaderResult(site=site, status="found", events=[ReadEvent("PORT_IN", event_at=T0)])

    job = next(j for j in [__import__("json").loads(x) for x in r.lists["trk:q:dpw"]])
    assert work_one(s, r, job, fake) == "found" and calls == ["dpw"]
    assert {t.stage for t in s.query(TrackedContainer)} == {"WAIT_PORT_OUT"}


def test_no_bl_box_goes_straight_to_the_port(s):
    r = FakeRedis()
    add_shipment(s, "t1", containers=[("CSNU5843116", "")], at=T0)
    tick(s, r, at=T0)
    assert s.query(TrackedContainer).one().stage == "WAIT_PORT_IN" and "trk:q:icegate" not in r.lists


def test_host_sync_reads_register_jobs_and_extension(db_session, s):
    from app.integrations.tracking_host import sync_tenant
    from app.models.erp_extension import ErpObservation
    from app.models.erp_job_register import ErpJobRegister
    from app.models.job import Job
    from app.models.template_group import TemplateGroup
    from tests.conftest import make_tenant

    t = make_tenant(db_session, name=f"T-{uuid.uuid4().hex[:5]}")
    db_session.add(ErpJobRegister(tenant_id=t.id, **{k: v for k, v in REG[0].items() if k != "report"}, report="pending"))
    sea = TemplateGroup(tenant_id=t.id, name="Sea", status="approved", mode="Sea Import")
    air = TemplateGroup(tenant_id=t.id, name="Air", status="approved", mode="Air Import")
    db_session.add_all([sea, air])
    db_session.flush()
    db_session.add(Job(tenant_id=t.id, group_id=sea.id, reference="J1", status="extracted",
                       extracted_keyouted_data=JOB_VALUES, eta_date="2026-12-20",
                       erp_captured={"ERP_Job_No": {"value": "MAA/SI/04084/26-27"}}))
    db_session.add(Job(tenant_id=t.id, group_id=air.id, reference="J2", status="extracted",
                       extracted_keyouted_data={"Custom": {"MBL No": "AIRX"}}))
    db_session.add(ErpObservation(tenant_id=t.id, device_id="d", user_id="u", erp_job_no="MAA/SI/05000/26-27",
                                  mapped={"MBL No": "EXT-MBL", "container_number": "MSCU7654321"},
                                  fields={"#ifrmInfo": {"txtBENo": "5490001", "txtBEDt": "06-Dec-2026"}}))
    db_session.commit()
    row = TenantSettings(tenant_id=t.id, enabled=True,
                         writeback={"targets": {"be_no": ["#txtBENo"], "be_date": ["#txtBEDt"]}, "date_format": ""})
    s.add(row)
    s.commit()
    got = sync_tenant(db_session, s, row, datetime.now(timezone.utc))
    s.commit()
    assert got == {"register": 1, "jobs": 1, "extension": 2}                  # the save also brought a BE
    jobs = {sh.erp_job_no: sh for sh in s.query(Shipment).filter(Shipment.tenant_id == t.id)}
    assert set(jobs) == {"MAA/SI/04084/26-27", "MAA/SI/05000/26-27"}          # register + job merged; air out
    assert jobs["MAA/SI/04084/26-27"].eta_source == "email"
    assert (jobs["MAA/SI/05000/26-27"].be_no, jobs["MAA/SI/05000/26-27"].be_date) == ("5490001", "2026-12-06")


def test_be_from_register_and_values_and_the_no_be_flag(s):
    from datetime import date

    from tracking import views
    from tracking.engine.apply import apply_result as _apply

    intake.from_register(s, "t1", REG[:2])
    lines = {t.bl_key: t for t in s.query(TrackedContainer)}
    for t in lines.values():                                         # both arrived
        _apply(s, t, ReaderResult(site="icegate", status="found", events=[
            ReadEvent("IGM", event_at=T0, igm_no="1", igm_date=T0, line_no="1"), ReadEvent("INWARD", event_at=T0)]), at=T0)
    rows = {r["erp_job_no"]: r for r in views.rows_for(s, "t1")}
    assert all(r["needs_be"] for r in rows.values())
    # the register (job completed since) brings the BE for the first job; a BE alone never starts tracking
    intake.from_register(s, "t1", [dict(REG[0], report="completed", mbl_no="", hbl_no="", be_sb_no="5489127.0",
                                        be_sb_date=date(2026, 12, 4)),
                                   dict(REG[2], be_sb_no="1", be_sb_date=None, mbl_no="", hbl_no="")])
    assert s.query(Shipment).count() == 2
    # the extension's save (label -> value) brings the second job's BE
    intake.from_values(s, "t1", {"job": {"BE No": "5488872", "BE Date": "04-Dec-2026"}}, erp_job_no=REG[1]["erp_job_no"])
    rows = {r["erp_job_no"]: r for r in views.rows_for(s, "t1")}
    assert rows[REG[0]["erp_job_no"]]["be_no"] == "5489127" and rows[REG[0]["erp_job_no"]]["be_date"] == "2026-12-04"
    assert rows[REG[1]["erp_job_no"]]["be_no"] == "5488872" and rows[REG[1]["erp_job_no"]]["be_date"] == "2026-12-04"
    assert not any(r["needs_be"] for r in rows.values())
