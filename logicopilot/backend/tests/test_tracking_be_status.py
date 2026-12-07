"""Container Tracking T12, BE status from the ERP: the ERP's ICEGATE messages (job tab and ICEGATE Communicator)
are read once each onto the right shipment, repeats left out, the BE no. filled, the furthest stage kept, the
operator alerted for a query / rejection / exam / out of charge (new messages only), and the reader runs only
in its slots and only for customers who switched it on."""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tracking" / "backend"))

from tracking import alerts, be_status, config, db, intake, views  # noqa: E402
from tracking.models import Alert, BeEvent, Shipment, TenantSettings  # noqa: E402
from tracking.readers.base import IST  # noqa: E402

JOB = "MAA/SI/03602/26-27"
# MAA/SI/03602/26-27's ICEGATE tab as Live IMPEX showed it (8 Dec 2026), newest first
JOB_TAB = [
    ["19-Nov-2026 10:16:35 PM", "Out of Charge", "(SKIPPED-CHCAI-OOC already processed for this job) Out of Charge received",
     "Icegate", "View", "Download", "", ""],
    ["19-Nov-2026 10:12:15 PM", "Gate Pass", "Gatepass received", "Icegate", "View", "Download", "", ""],
    ["19-Nov-2026 10:12:15 PM", "Out of Charge", "Out of Charge received, Duty details from OOC PDF TotAmount=2713673",
     "Icegate", "View", "Download", "", ""],
    ["12-Nov-2026 11:05:51 AM", "B/E Qry", "BE No=4878158 BE Date=04-Nov-2026 QueryNo=1 QueryDt=05-Nov-2026 Query=NOC PENDING",
     "Icegate INMAA1", "View", "Download", "", "Query Reply"],
    ["12-Nov-2026 11:02:27 AM", "B/E Neg Ack", "Reason=(820) Supporting Document reference no wrong or invalid",
     "Icegate INMAA1", "View", "Download", "820", ""],
    ["05-Nov-2026 04:48:50 PM", "B/E Examination Order", "Examination Order", "Icegate", "View", "Download", "", ""],
    ["04-Nov-2026 07:52:25 PM", "Processed B/E", "Processed BE received", "Icegate", "View", "Download", "", ""],
    ["04-Nov-2026 07:39:05 PM", "B/E Ack", "BENo=4878158 BEDate=04-Nov-2026 CustomHouse=INMAA1", "Icegate INMAA1",
     "View", "Download", "", ""],
    ["04-Nov-2026 07:35:50 PM", "Submit B/E", "SUBMITTED B/E to ICEGATE Via API [JSON]", "4smaasea01 at Chennai",
     "View", "Download", "", ""],
]
REG = [{"erp_job_no": JOB, "trans_mode": "Sea", "job_type": "Import", "report": "pending", "party_name": "ASP",
        "dest_port": "INMAA", "mbl_no": "MBL1", "hbl_no": "HBL1"}]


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


def test_parse_job_tab_and_communicator_rows():
    msgs = be_status.parse_rows(JOB_TAB, JOB)
    assert [m["kind"] for m in msgs] == ["gate_pass", "ooc", "query", "rejected", "exam", "assessed", "ack", "filed"]
    assert all(m["job_no"] == JOB for m in msgs)                                  # the (SKIPPED-...) repeat left out
    assert msgs[1]["text"].endswith("TotAmount=2713673") and msgs[3]["error_code"] == "820"
    assert msgs[0]["at"] == datetime(2026, 11, 19, 22, 12, 15, tzinfo=IST)
    # ICEGATE Communicator: remarks BEFORE the transaction, the job no. in the row, a long organisation name
    comm = [["", "08-Dec-2026 11:02:27 AM", "maa/si/04084/26-27", "AAACZ3050ACCB019", "Icegate INMAA1",
             "Out of Charge received, Duty details", "Out of Charge", "FLEXTRONICS TECHNOLOGIES (INDIA) PRIVATELIMITED",
             "View", "Download", "", ""],
            ["ColName", "EntryDate", "Date"]]                                       # a heading / settings row: ignored
    got = be_status.parse_rows(comm)
    assert len(got) == 1 and got[0]["job_no"] == "MAA/SI/04084/26-27" and got[0]["kind"] == "ooc"
    assert got[0]["text"] == "Out of Charge received, Duty details"


def test_record_once_fills_be_and_furthest_stage(s):
    intake.from_register(s, "t1", REG)
    msgs = be_status.parse_rows(JOB_TAB, JOB)
    assert len(be_status.record(s, "t1", msgs[::-1])) == 8
    assert be_status.record(s, "t1", msgs) == []                                    # never twice
    sh = s.query(Shipment).one()
    assert (sh.be_no, sh.be_date, sh.be_status) == ("4878158", "2026-11-04", "gate_pass")
    assert be_status.record(s, "t2", msgs) == []                                    # another customer: no shipment
    d = views.detail(s, sh)
    assert d["be_status"] == "gate_pass" and d["be_events"][0]["kind"] == "gate_pass" and len(d["be_events"]) == 8
    jobs = [["", "", "", "13-Nov-2026", JOB, "ASP", "In-Bond", "(USNFF) Norfolk", "Chennai Sea", "Out of charge", "No", "No"]]
    assert be_status.record_status(s, "t1", be_status.job_statuses(jobs)) == 1
    assert s.query(Shipment).one().erp_status == "Out of charge"


def test_alerts_for_new_be_messages_only(s):
    intake.from_register(s, "t1", REG)
    now = datetime(2026, 11, 20, 6, 0, tzinfo=timezone.utc)                          # the day after the OOC
    be_status.record(s, "t1", be_status.parse_rows(JOB_TAB, JOB))
    got = sorted(a.kind for a in alerts.collect(s, "t1", now))
    assert got == ["be_ooc"]                     # the query / rejection / exam of 12 and 5 Nov are older than 2 days
    a = s.query(Alert).filter(Alert.kind == "be_ooc").one()
    assert a.title == f"Out of charge - {JOB}" and "TotAmount=2713673" in a.body
    # a new query today
    q = [["20-Nov-2026 10:00:00 AM", "B/E Qry", "BE No=4878158 Query=PROVIDE COO", "Icegate INMAA1", "View"]]
    be_status.record(s, "t1", be_status.parse_rows(q, JOB))
    new = alerts.collect(s, "t1", now + timedelta(hours=1))
    assert [a.kind for a in new] == ["be_query"] and "PROVIDE COO" in new[0].body
    assert alerts.collect(s, "t1", now + timedelta(hours=2)) == []


def test_reader_slots_switch_and_run(s, monkeypatch):
    from app.integrations import tracking_be_reader as r

    at = lambda h, m=5: datetime(2026, 12, 8, h, m, tzinfo=IST)  # noqa: E731
    assert r.slot_due({}, at(8)) is None                                            # before 9 AM
    assert r.slot_due({}, at(9)).hour == 9
    assert r.slot_due({"last_run": at(9, 1).isoformat()}, at(10)) is None          # 9 o'clock done
    assert r.slot_due({"last_run": at(9, 1).isoformat()}, at(11)).hour == 11
    assert r.slot_due({"last_try": at(11, 1).isoformat()}, at(11, 10)) is None     # failed: wait 15 min
    assert r.slot_due({"last_try": at(11, 1).isoformat()}, at(11, 20)).hour == 11

    intake.from_register(s, "t1", REG)
    reads = []

    def fake_read(branch, days):
        reads.append((branch, days))
        comm = [[r[0], JOB] + r[1:] for r in JOB_TAB[:3]]            # Communicator rows carry the job no.
        return {"icegate": [comm], "jobs": [[["", "", "", "13-Nov-2026", JOB, "ASP", "In-Bond", "x", "Chennai Sea",
                                                      "Out of charge", "No", "No"]]], "seconds": 3}

    assert r.run_once(at(11), read=fake_read) == {} and reads == []                 # switched off for the customer
    be_status.set_settings(s, "t1", on=True, branch="Chennai")
    got = r.run_once(at(11), read=fake_read)
    assert got["t1"] == {"messages": 2, "new_events": 2, "status_changed": 1, "seconds": 3} and reads == [("Chennai", 7)]   # the first read: a week back
    assert r.run_once(at(11, 30), read=fake_read) == {}                              # slot done
    cfg = be_status.settings(s, "t1")
    assert cfg["last_result"]["new_events"] == 2 and cfg["last_run"]
    # a failed read: kept as the result, tried again after 15 min
    be_status.set_settings(s, "t1", last_run=None)
    got = r.run_once(at(13), read=lambda b, d: {"error": "Another explorer run is already going"})
    assert "already going" in got["t1"]["error"] and be_status.settings(s, "t1")["last_result"]["error"]
    assert r.run_once(at(13, 10), read=fake_read) == {}
    be_status.set_settings(s, "t1", last_run=at(11).isoformat())
    r.run_once(at(13, 20), read=fake_read)
    assert reads[-1] == ("Chennai", 1)                                              # later reads: yesterday + today
