"""DSR - Daily Status Report: reading a Live IMPEX job's screen, building JUSDA's sheets, the Excel, the night
read's schedule and turn, and the Tenant Admin endpoints."""
import io
from datetime import date, datetime, timedelta, timezone

from app.core import dsr, dsr_formats
from app.core import erp_learning_scheduler as sched
from app.integrations.erp_job_details_read import parse
from app.models.dsr import DsrProfile, ErpJobDetail
from app.models.erp_job_register import ErpJobRegister
from app.models.erp_learning import ErpLearningRun
from app.models.ooc_copies import OocCopy
from app.models.user import TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user

# What the step captured on MAA/SI/04224/26-27 (17 Dec 2026), trimmed
RAW = {
    "General": {"fields": [
        {"id": "txtJobNo", "value": "MAA/SI/04224/26-27"}, {"id": "dtJobRecdDate", "value": "09-Dec-2026 12:05"},
        {"id": "ddlBEType", "value": "In-Bond"}, {"id": "ddlConsignType", "value": "FCL"},
        {"id": "puOrgName_txtName", "value": "FOXCONN HON HAI TECHNOLOGY INDIA MEGA DEVELOPMENT PRIVATE LIMITED"},
        {"id": "puOrgAddress_ddlCodeTop", "value": "DEVANAHALLI - BR-2 (2)"},
        {"id": "txtImpRefNo", "value": "INB820261208000003"}, {"id": "puCFSPopup_txtName", "value": ""},
        {"id": "txtBEHeading", "value": "MOOWR -BLR-FATP-CAPEX"}, {"id": "txtWareHouseCode", "value": "WFD6R134"},
        {"id": "txtBENumber", "value": "5619058"}, {"id": "dtBEDate", "value": "10-Dec-2026"},
        {"id": "dtIGMDate", "value": "dd-mmm-yyyy"}]},
    "Shipment": {"tables": [
        [["Task : Update", "541 mins left", "Active"]],                       # the page header: never the vessel
        [["Shipping Line", "Vessel Name", "Voyage No"]],
        [["", "", ""], ["", "VRMW7", "076E"]],
        [["Shipping Line", "Vessel Name", "Voyage No", "Vessel Berthing", "GLD", "Last Free Date", "IGM No", "IGM Date",
          "MBL No", "MBL Date", "HBL No", "HBL Date", "Packages", "Gross Weight", "Net Weight", "Volume",
          "Chargeable Weight", "Marks & Nos", "Manifest Line No"]],
        [["", "", "", "", "14-Dec-2026", "", "1224973", "02-Dec-2026", "A33GY45607", "03-Dec-2026",
          "ELCKSZP26110241", "03-Dec-2026", "20 PLT", "3269.000 KGS", "0.000 KGS", "0.000", "0.000", "AS PER BL", "80"]]]},
    "Invoice": {"tables": [[["1", "HF20261106004", "06-Nov-2026", "CIF", "USD", "57735.30", "", "57735.30", ""]],
                           [["Invoice Number", ":", "HF20261106004"]]]},
    "Product": {"tables": [[["1", "[TRAY-01] SINGLE UNIT TRAY", "500.000000", "PCS", "115.47", "57735.30", "39239090", "No"]]]},
    "Bond/Cert.": {"tables": [[["Bond", "M1:MOOWR - Private Warehouse", "2002595318", "", "Chennai Sea"]]]},
}


def test_parse_reads_the_job_screen():
    d = parse(RAW)
    assert d["importer_ref_no"] == "INB820261208000003"
    assert d["be_heading"] == "MOOWR -BLR-FATP-CAPEX" and d["warehouse_code"] == "WFD6R134"
    assert d["vessel"] == "VRMW7" and d["voyage"] == "076E"
    assert d["gld"] == "14-Dec-2026" and d["igm_no"] == "1224973"
    assert d["mbl_no"] == "A33GY45607" and d["hbl_no"] == "ELCKSZP26110241"
    assert d["packages"] == "20 PLT" and d["gross_wt"] == "3269.000 KGS"
    assert d["invoices"] == [{"no": "HF20261106004", "date": "06-Nov-2026", "terms": "CIF", "currency": "USD", "value": "57735.30"}]
    assert d["description"] == "SINGLE UNIT TRAY" and d["cth"] == "39239090"
    assert d["bond_no"] == "2002595318" and "shipping_line" not in d
    assert "cfs" not in d                       # empty values are left out


def test_rules():
    assert dsr.department("MOOWR -BLR-FATP-CAPEX") == "FATP-CAPEX"
    assert dsr.boe_type("MOOWR -BLR-FATP-CAPEX", "WFD6R134", "In-Bond") == "MOOWR-WFD6R134"
    assert dsr.boe_type("", "", "Home") == "H/C"
    assert dsr.sims(["73269099"]) == "SIMS" and dsr.sims(["76169990"]) == "NFMIMS" and dsr.sims(["85322400"]) == "NA"
    assert dsr.liner("OOLU2175543650") == "OOCL" and dsr.liner("025G898675") == "" and dsr.liner("X", "WAN HAI") == "WAN HAI"
    assert dsr.place("ORAGADAM - BR-0 (0)") == "ORAGADAM" and dsr.place("9 (9)") == ""
    assert dsr.dmy("21-Nov-2026 16:57") == "21.11.2026" and dsr.dmy(date(2026, 12, 1)) == "01.12.2026"
    assert dsr.number("3269.000 KGS") == 3269 and dsr.number("57735.30") == 57735.3
    sheets = dsr_formats.JUSDA_SHEETS
    assert dsr.sheet_for(sheets, "FOXCONN HON HAI TECH", "MOOWR -BLR-FATP")["name"] == "FHH BLR SHIPMENT"
    assert dsr.sheet_for(sheets, "FOXCONN HON HAI TECH", "MOOWR - FATP SUNGUVARCHATRAM")["name"] == "FHH MAA SHIPMENT"
    assert dsr.sheet_for(sheets, "YUZHAN TECHNOLOGY (INDIA)", "")["name"] == "YT SHIPMENT"
    assert dsr.sheet_for(sheets, "CINDA ENGINEERING", "")["name"] == "OTHER SHIPMENT"


def _setup(db):
    t = make_tenant(db, name="4S")
    p = DsrProfile(tenant_id=t.id, name="JUSDA", enabled=True, run_time="22:00", customer="JUSDA", stream="Sea Import",
                   branches=["MAA"], jobs_from=date(2026, 11, 1), cleared_from=date(2026, 12, 1),
                   sheets=dsr_formats.JUSDA_SHEETS, cleared_sheet="CLEARED")
    db.add(p)

    def reg(no, party, **kw):
        db.add(ErpJobRegister(tenant_id=t.id, erp_job_no=no, branch=no.split("/")[0], stream=kw.pop("stream", "Sea Import"),
                              customer=kw.pop("customer", "JUSDA INDIA SUPPLY CHAIN MANAGEMENT PRIVATE LIMITED"),
                              party_name=party, job_date=kw.pop("job_date", date(2026, 12, 9)), **kw))
    reg("MAA/SI/04224/26-27", "FOXCONN HON HAI TECHNOLOGY INDIA MEGA DEVELOPMENT PRIVATE LIMITED", be_sb_no="5619058")
    reg("MAA/SI/04171/26-27", "YUZHAN TECHNOLOGY (INDIA) PRIVATE LIMITED", be_sb_no="5637604", be_sb_date=date(2026, 12, 11))
    reg("MAA/SI/03953/26-27", "YUZHAN TECHNOLOGY (INDIA) PRIVATE LIMITED", be_sb_no="5283649")      # OOC came: cleared
    reg("MAA/SI/03500/26-27", "CINDA ENGINEERING", pending_for="Delivery", job_date=date(2026, 11, 20))                         # cleared before go-live
    reg("MAA/SI/04225/26-27", "CINDA ENGINEERING")                                                 # no BE yet
    reg("MAA/AI/40000/26-27", "FOXCONN HON HAI", stream="Air Import")                              # not this DSR
    reg("BLR/SI/00100/26-27", "FOXCONN HON HAI")                                                   # not Chennai
    reg("MAA/SI/04300/26-27", "NOKIA", customer="NOKIA SOLUTIONS")                                 # another customer
    db.add(ErpJobDetail(tenant_id=t.id, erp_job_no="MAA/SI/04224/26-27", data=parse(RAW),
                        read_at=datetime(2026, 12, 17, 17, 0, tzinfo=timezone.utc)))
    db.add(OocCopy(tenant_id=t.id, mailbox_id="m", message_id="x1", be_no="5283649", erp_job_no="", status="sent",
                   received_at=datetime(2026, 12, 7, 6, 0, tzinfo=timezone.utc)))
    db.commit()
    return t, p


def test_build_splits_and_fills(db_session):
    t, p = _setup(db_session)
    built = dsr.build(db_session, p)
    by = {s["name"]: s for s in built["sheets"]}
    assert [s["name"] for s in built["sheets"]] == ["FHH MAA SHIPMENT", "FHH BLR SHIPMENT", "YT SHIPMENT", "OTHER SHIPMENT", "CLEARED"]
    blr = by["FHH BLR SHIPMENT"]["rows"]
    assert [r["ref"] for r in blr] == ["MAA/SI/04224/26-27"]
    r = blr[0]
    assert r["sno"] == 1 and r["consignee"] == "FOXCONN HON HAI - BLR" and r["delivery_place"] == "BLR"
    assert r["batch"] == "INB820261208000003" and r["department"] == "FATP-CAPEX" and r["boe_type"] == "MOOWR-WFD6R134"
    assert r["pre_alert"] == "09.12.2026" and r["be_date"] == "10.12.2026" and r["invoice_value"] == 57735.3
    assert r["status"] == "BOE FILED 10.12.2026, INWARD 14.12.2026" and r["sims"] == "NA" and r["supplier"] == ""
    yt = by["YT SHIPMENT"]
    assert [x["ref"] for x in yt["rows"]] == ["MAA/SI/04171/26-27"] and "cntr_in_out" in yt["columns"]
    assert yt["rows"][0]["department"] == "YT" and yt["rows"][0]["status"] == "BOE FILED 11.12.2026, AWAIT INWARD"
    assert "cntr_in_out" not in by["FHH MAA SHIPMENT"]["columns"]
    assert [x["status"] for x in by["OTHER SHIPMENT"]["rows"]] == ["UNDER BOE PROCESS"]
    cleared = by["CLEARED"]["rows"]
    assert [x["ref"] for x in cleared] == ["MAA/SI/03953/26-27"]            # 03500: delivered, job before cleared_from
    assert cleared[0]["ooc_date"] == "07.12.2026" and cleared[0]["status"] == "CLEARED ON 07.12.2026"
    assert {j["ref"] for j in built["jobs"]} == {"MAA/SI/04224/26-27", "MAA/SI/04171/26-27", "MAA/SI/03953/26-27", "MAA/SI/04225/26-27"}
    assert [r.erp_job_no for r in dsr.live_jobs(db_session, p)] == ["MAA/SI/04171/26-27", "MAA/SI/04224/26-27", "MAA/SI/04225/26-27"]


def test_excel_has_the_customers_layout(db_session):
    from openpyxl import load_workbook

    t, p = _setup(db_session)
    wb = load_workbook(io.BytesIO(dsr.to_excel(dsr.build(db_session, p))))
    assert wb.sheetnames == ["FHH MAA SHIPMENT", "FHH BLR SHIPMENT", "YT SHIPMENT", "OTHER SHIPMENT", "CLEARED"]
    head = [c.value for c in wb["FHH BLR SHIPMENT"][1]]
    assert len(head) == 34 and head[0] == "S.no" and head[5] == "BATCH NO " and head[-1] == "DELIVERY PLACE "
    assert len([c.value for c in wb["YT SHIPMENT"][1]]) == 35
    assert wb["FHH BLR SHIPMENT"]["C2"].value == "MAA/SI/04224/26-27"
    assert dsr.file_name(p, date(2026, 12, 13)) == "13.12.2026 -JUSDA of DSR.xlsx"


def test_due_and_run_time(db_session):
    t, p = _setup(db_session)
    from zoneinfo import ZoneInfo

    at = lambda h, m: datetime(2026, 12, 17, h, m, tzinfo=ZoneInfo("Asia/Kolkata"))
    assert dsr.due(db_session, at(21, 59)) == []
    assert dsr.due(db_session, at(22, 5)) == [{"tenant_id": t.id, "slot": "2026-12-17"}]
    db_session.add(ErpLearningRun(kind="dsr", tenant_id=t.id, status="done", report={"slot": "2026-12-17"}))
    db_session.commit()
    assert dsr.due(db_session, at(23, 0)) == []                            # once a day
    assert dsr.valid_run_time("22:00") == "" and dsr.valid_run_time("00:45") and dsr.valid_run_time("25:00")


def test_tick_takes_its_turn(db_session):
    t, p = _setup(db_session)
    ran = []
    db_session.add(ErpLearningRun(kind="register", tenant_id=t.id, status="running"))
    db_session.commit()
    now = datetime(2026, 12, 17, 17, 0, tzinfo=timezone.utc)               # 22:30 India
    assert sched.dsr_tick(db_session, now=now, execute=ran.append) == "busy"   # never beside the register read
    db_session.query(ErpLearningRun).delete()
    db_session.commit()
    assert sched.dsr_tick(db_session, now=now, execute=ran.append) == "dsr" and len(ran) == 1
    run = db_session.get(ErpLearningRun, ran[0])
    assert run.kind == "dsr" and run.status == "running" and run.report["slot"] == "2026-12-17"


def test_run_saves_what_was_read(db_session, monkeypatch):
    t, p = _setup(db_session)
    from app.core import erp_learning

    monkeypatch.setattr(erp_learning, "schedule", lambda db=None: {"branch_codes": {}})
    seen = []

    monkeypatch.setattr(dsr, "_now", lambda: datetime(2026, 12, 17, 17, 0, tzinfo=timezone.utc))   # 22:30 India
    db_session.add(ErpJobDetail(tenant_id=t.id, erp_job_no="MAA/SI/04225/26-27", data={},
                                read_at=datetime(2026, 12, 16, 17, 0, tzinfo=timezone.utc)))
    db_session.commit()

    def reader(branch, mode, rows, on_done, stop):
        assert stop() is False
        seen.append((branch, mode, [r.erp_job_no for r in rows]))
        for r in rows:
            on_done(r, {"show_me": {"data": {"importer_ref_no": "B-" + r.erp_job_no[-8:-6]}}} if "04171" in r.erp_job_no
                    else {"error": "job not found"})

    out = dsr.run(db_session, t.id, reader=reader)
    db_session.expire_all()
    # never read first, then the oldest read (04225 was read on the 16th, 04224 later)
    assert seen == [("Chennai", "Sea", ["MAA/SI/04171/26-27", "MAA/SI/04225/26-27", "MAA/SI/04224/26-27"])]
    assert out == {"jobs": 3, "read": 1, "failed": 2, "no_branch_login": 0, "left": 0}
    got = {d.erp_job_no: d for d in db_session.query(ErpJobDetail).all()}
    assert got["MAA/SI/04171/26-27"].data == {"importer_ref_no": "B-71"}
    assert got["MAA/SI/04224/26-27"].data["importer_ref_no"] == "INB820261208000003"   # a failed read keeps old values
    assert got["MAA/SI/04224/26-27"].error == "job not found" and got["MAA/SI/04224/26-27"].tries == 1


def test_maintenance_window_stops_and_waits(db_session, monkeypatch):
    t, p = _setup(db_session)
    from app.core import erp_learning

    monkeypatch.setattr(erp_learning, "schedule", lambda db=None: {"branch_codes": {}})
    clock = {"now": datetime(2026, 12, 17, 18, 50, tzinfo=timezone.utc)}         # 00:20 India
    monkeypatch.setattr(dsr, "_now", lambda: clock["now"])

    def reader(branch, mode, rows, on_done, stop):
        on_done(rows[0], {"show_me": {"data": {"importer_ref_no": "B-1"}}})
        clock["now"] = datetime(2026, 12, 17, 19, 0, tzinfo=timezone.utc)        # 00:30 India: Live IMPEX goes down
        assert stop() is True

    out = dsr.run(db_session, t.id, reader=reader)
    assert out["read"] == 1 and out["failed"] == 0 and out["left"] == 2
    assert "maintenance" in dsr.request(db_session, tenant_id=t.id, by="x")["error"]
    db_session.add(ErpLearningRun(kind="dsr", tenant_id=t.id, status="requested"))
    db_session.commit()
    ran = []
    assert sched.dsr_tick(db_session, now=clock["now"], execute=ran.append) == "idle" and ran == []
    later = datetime(2026, 12, 17, 20, 5, tzinfo=timezone.utc)                     # 01:35 India
    assert sched.dsr_tick(db_session, now=later, execute=ran.append) == "dsr" and len(ran) == 1


def test_endpoints(client, db_session, monkeypatch):
    monkeypatch.setattr(dsr, "_now", lambda: datetime(2026, 12, 17, 6, 30, tzinfo=timezone.utc))   # noon India
    t = make_tenant(db_session, name="4S")
    admin = make_user(db_session, role=TENANT_ADMIN, tenant=t)
    assert login(client, admin.email).status_code == 200
    r = client.get("/api/v1/dsr").json()
    assert r["profiles"] == [] and r["formats"][0]["key"] == "jusda" and len(r["formats"]) == 7
    start = next(f["start"] for f in r["formats"] if f["key"] == "jusda")
    assert client.post("/api/v1/dsr", json=start | {"run_time": "00:45"}).status_code == 400          # maintenance window
    r = client.post("/api/v1/dsr", json=start | {"enabled": True})
    assert r.status_code == 200 and r.json()["profile"]["enabled"] is True and r.json()["profile"]["cleared_from"]
    pid = r.json()["profile"]["id"]
    assert client.post("/api/v1/dsr", json=start | {"name": "Second"}).status_code == 409   # one per customer and branch
    assert client.post("/api/v1/dsr", json=start | {"name": "Second", "branches": ["BLR"]}).status_code == 200
    assert client.put(f"/api/v1/dsr/{pid}", json=start | {"enabled": True, "mail_mode": "auto"}).status_code == 400   # no To
    assert client.put(f"/api/v1/dsr/{pid}", json=start | {"mail_subject": "Your Cargora report"}).status_code == 400
    assert client.get(f"/api/v1/dsr/{pid}").json()["live"] == 0
    x = client.get(f"/api/v1/dsr/{pid}/excel")
    assert x.status_code == 200 and "JUSDA of DSR.xlsx" in x.headers["content-disposition"]
    assert client.post(f"/api/v1/dsr/{pid}/read-now").status_code == 200
    assert client.post(f"/api/v1/dsr/{pid}/read-now").status_code == 409             # one at a time
    other = make_user(db_session, email="x@other.com", role=TENANT_ADMIN, tenant=make_tenant(db_session, name="Other"))
    login(client, other.email)
    assert client.get(f"/api/v1/dsr/{pid}").status_code == 404                        # their own company only
    assert client.delete(f"/api/v1/dsr/{pid}").status_code == 404


def test_a_read_cut_off_by_a_restart_goes_on_by_itself(db_session, monkeypatch):
    """31 Dec 2026: a deploy at 01:31 ended the night's DSR read until a person pressed Read now."""
    from app.core import erp_learning

    t, p = _setup(db_session)
    monkeypatch.setattr(erp_learning, "schedule", lambda db=None: {"branch_codes": {}})
    began = datetime(2026, 12, 17, 17, 30, tzinfo=timezone.utc)                                      # 23:00 India
    monkeypatch.setattr(sched, "_now", lambda: began + timedelta(minutes=20))
    db_session.add(ErpLearningRun(kind="dsr", tenant_id=t.id, status="running", started_at=began,
                                  report={"trigger": "schedule", "slot": "2026-12-17"}))
    db_session.add(ErpJobDetail(tenant_id=t.id, erp_job_no="MAA/SI/04171/26-27", data={},
                                read_at=began + timedelta(minutes=5)))                              # read before the restart
    db_session.commit()
    sched._fail_interrupted(db_session)
    run = db_session.query(ErpLearningRun).filter(ErpLearningRun.kind == "dsr").one()
    assert run.status == "requested" and run.report["resumed"] == 1 and run.report["slot"] == "2026-12-17"
    ran = []
    assert sched.dsr_tick(db_session, now=began + timedelta(minutes=21), execute=ran.append) == "dsr" and ran == [run.id]

    seen = []
    monkeypatch.setattr(dsr, "_now", lambda: began + timedelta(minutes=21))
    dsr.run(db_session, t.id, since=datetime.fromisoformat(run.report["first_started"]),
            reader=lambda branch, mode, rows, on_done, stop: seen.extend(r.erp_job_no for r in rows))
    assert sorted(seen) == ["MAA/SI/04224/26-27", "MAA/SI/04225/26-27"]                              # only what is left

    for _ in range(2):                                    # cut off again and again: twice more is tried, then closed
        run.status = "running"
        db_session.commit()
        sched._fail_interrupted(db_session)
    assert run.status == "failed" and "restart" in run.error


def test_the_register_goes_on_without_the_days_it_finished(db_session, monkeypatch):
    t = make_tenant(db_session, name="4S")
    began = datetime(2026, 12, 31, 0, 30, tzinfo=timezone.utc)
    monkeypatch.setattr(sched, "_now", lambda: began + timedelta(minutes=20))

    def cut_off(**report):
        run = ErpLearningRun(kind="register", tenant_id=t.id, status="running", started_at=began,
                             report={"from": "2026-12-10", "to": "2026-12-13", "skip": ["2026-12-11"], **report})
        db_session.add(run)
        db_session.commit()
        sched._fail_interrupted(db_session)
        return run
    run = cut_off(kinds=["pending"], days_done={"pending": ["2026-12-10"]})
    assert run.status == "requested" and run.report["skip"] == ["2026-12-10", "2026-12-11"]
    run = cut_off(days_done={"pending": ["2026-12-10", "2026-12-12"], "completed": ["2026-12-10"]})  # both reports are due
    assert run.status == "requested" and run.report["skip"] == ["2026-12-10", "2026-12-11"]
    assert cut_off(stop_requested=True).status == "failed"                                           # a person had stopped it
    monkeypatch.setattr(sched, "_now", lambda: began + timedelta(hours=7))
    assert cut_off().status == "failed"                                                              # too long ago


def test_after_a_restart_the_reads_wait_for_the_branch_logins(db_session, monkeypatch):
    """31 Dec 2026: the read that went on 5 seconds after a deploy failed - "branch login is not live now"."""
    from app.core import branch_reads, branch_sessions
    from app.models.erp_branch_session import ErpBranchSession

    t = make_tenant(db_session, name="4S")
    for b, on in (("Chennai", True), ("Mumbai", True), ("FTWZ", False)):
        db_session.add(ErpBranchSession(tenant_id=t.id, branch=b, enabled=on, login_script_id="s"))
    db_session.commit()
    ids = {b.branch: b.id for b in db_session.query(ErpBranchSession).all()}
    live = {ids["Chennai"]}
    monkeypatch.setattr(branch_sessions, "live_state", lambda i, branch=None: ({}, "u") if i in live else (None, None))
    monkeypatch.setattr(branch_reads, "reads_with", lambda db: branch_reads.BRANCH)
    assert sched._logins_coming_back(db_session, 5) is True
    assert sched._logins_coming_back(db_session, sched.LOGINS_WAIT_SECONDS) is False       # one that stays down never blocks
    live.add(ids["Mumbai"])                                                                # the one switched off is not waited for
    assert sched._logins_coming_back(db_session, 5) is False
    monkeypatch.setattr(branch_reads, "reads_with", lambda db: branch_reads.SPARE)
    live.clear()
    assert sched._logins_coming_back(db_session, 5) is False
