"""Container Tracking T2: the India-side site readers' parsing (no internet) - ICEGATE IGM / inward,
LDB port / CFS in / out, DPW / Adani / CITPL terminal gate in / out with the CFS code, CFS matching."""
from datetime import datetime, timezone

import app.integrations.tracking_host as th

th._import_tracking()

from tracking.readers import icegate, ldb, terminals  # noqa: E402
from tracking.readers.base import parse_dt  # noqa: E402
from tracking.readers.cfs import match_cfs  # noqa: E402


def utc(y, m, d, hh=0, mm=0):
    # site times are India time: 05:30 ahead of UTC
    from zoneinfo import ZoneInfo

    return datetime(y, m, d, hh, mm, tzinfo=ZoneInfo("Asia/Kolkata")).astimezone(timezone.utc)


def test_dates_are_read_as_india_time():
    assert parse_dt("20-Apr-2026 12:04:00") == utc(2026, 4, 20, 12, 4)
    assert parse_dt("07-12-2026 14:30 IST") == utc(2026, 12, 7, 14, 30)
    assert parse_dt("N.A.") is None and parse_dt("") is None


def test_icegate_ports_and_search_bl():
    assert icegate.port_candidates("INMAA1") == ["INMAA", "INENR", "INKAT"]
    assert icegate.port_candidates(None, "Ennore") == ["INENR", "INMAA", "INKAT"]
    assert icegate.port_candidates("INNSA1") == ["INNSA"]
    assert icegate.port_candidates("", "") == ["INMAA", "INENR", "INKAT"]
    assert icegate.search_bl("NONE", "TGHU1234567") == "TGHU1234567"
    assert icegate.search_bl("HBL55", "TGHU1234567") == "HBL55"


def test_icegate_detail_gives_igm_and_inward():
    tables = [{"headers": ["Container No", "IGM No", "IGM Date", "Line No", "Sub Line No", "Inward Date"],
               "rows": [["TGHU1234567", "2345678", "16-Jul-2026", "12", "3", "02-Aug-2026 00:00:00"]]}]
    r = icegate.to_result(icegate.parse_detail(tables), "INMAA1 CHENNAI SEA")
    assert r.status == "found" and r.found_port == "INMAA1 CHENNAI SEA"
    igm, inward = r.events
    assert (igm.event_type, igm.igm_no, igm.igm_date, igm.line_no) == ("IGM", "2345678", utc(2026, 7, 16), "12/3")
    assert (inward.event_type, inward.event_at) == ("INWARD", utc(2026, 8, 2))
    nothing = icegate.to_result(icegate.parse_detail([{"headers": ["IGM No"], "rows": [["N.A."]]}]), "")
    assert nothing.status == "not_yet" and not nothing.events


def test_icegate_consolidation_line_is_our_hbl_not_the_first_row():
    """Real ICEGATE page, 8 Dec 2026: MBL SITGSHCEVZ20066 has 33 house BLs on IGM line 143; 4S's job
    MAA/SI/04084 is HBL 1078638957 = sub-line 12 (the reader used to take row 1 and say 143/1)."""
    heads = ["Sl. No", "Line Number", "Subline Number", "BL No", "BL Date", "House BL No", "House BL Date",
             "Cargo Movement", "Gross Weight", "Unit Of Weight", "Total Package", "Package Code", "Port Destination",
             "Desc Of Goods", "View"]
    lines = {"headers": heads, "rows": [
        ["1", "143", "1", "SITGSHCEVZ20066", "22-Nov-2026", "1078672176", "22-Nov-2026", "LC", "347", "KGS", "20", "CTN", "INMAA1", "SPRING", "View"],
        ["2", "143", "2", "SITGSHCEVZ20066", "22-Nov-2026", "1078671646", "22-Nov-2026", "TI", "40", "KGS", "1", "PKG", "INWFD6", "COVER", "View"],
        ["12", "143", "12", "SITGSHCEVZ20066", "22-Nov-2026", "1078638957", "22-Nov-2026", "LC", "109", "KGS", "1", "PKG", "INMAA1", "LMI CAP", "View"]]}
    igm = {"headers": ["Sl. No", "IGM No", "IGM Date", "INW Date", "File Name", "Gateway Port", "Voyage Number", "IMO No",
                       "Vessel Code", "Container Details"],
           "rows": [["1", "1224002", "26-Nov-2026", "05-Dec-2026", "1309215", "INMAA1", "2619", "9845726", "VRSV2", "Container Details"]]}
    got = icegate.parse_detail([lines, igm], "1078638957")
    assert (got["igm_no"], got["line_no"], got["sub_line_no"]) == ("1224002", "143", "12")
    assert (got["cargo_movement"], got["port_destination"], got["gross_weight"], got["packages"]) == ("LC", "INMAA1", "109", "1")
    r = icegate.to_result(got, "INMAA1")
    assert r.events[0].line_no == "143/12" and r.events[1].event_at == utc(2026, 12, 5)
    assert icegate.parse_detail([lines, igm], "1078671646")["cargo_movement"] == "TI"     # moves on to an ICD
    unknown = icegate.parse_detail([lines, igm], "9999")                     # not our line: no guessed line
    assert unknown["igm_no"] == "1224002" and unknown["line_no"] == ""


def test_ldb_port_and_cfs_events():
    strings = ["Home", "Inland Transit Information", "05-08-2026", "CHENNAI CONTAINER TERMINAL", "05-08-2026 10:15:00 IST",
               "PORT IN", "LADEN", "06-08-2026", "CHENNAI CONTAINER TERMINAL", "06-08-2026 18:40:00 IST", "PORT OUT",
               "07-08-2026", "BALMER LAWRIE", "07-08-2026 09:00:00 IST", "CFS IN", "Disclaimer", "ignored"]
    r = ldb.to_result(strings)
    got = {e.event_type: e for e in r.events}
    assert r.status == "found" and set(got) == {"PORT_IN", "PORT_OUT", "CFS_IN"}
    assert got["PORT_IN"].event_at == utc(2026, 8, 5, 10, 15) and got["PORT_IN"].terminal == "CHENNAI CONTAINER TERMINAL"
    assert got["CFS_IN"].cfs_code == "INMAA1BLC1"
    assert ldb.to_result(["Inland Transit Information", "No data", "Disclaimer"]).status == "not_yet"   # never "success" on empty


def test_terminals_gate_in_out_with_cfs_code():
    dpw = terminals.parse_dpw({"Destination Code": "INMAA1SDL1", "In- Time": "05-08-2026 10:15", "Out Time": ""})
    assert dpw.status == "found" and [e.event_type for e in dpw.events] == ["PORT_IN"]
    assert dpw.events[0].cfs_code == "INMAA1SDL1" and dpw.events[0].terminal == "DP World CCT"
    adani = terminals.parse_adani({"Destination Code": "MAA1CWC1", "Entry DTTM": "2026-08-05 10:15:00",
                                   "Exit DTTM": "2026-08-06 08:00:00"}, "Kattupalli")
    assert adani.site == "adani_kattupalli" and [e.event_type for e in adani.events] == ["PORT_IN", "PORT_OUT"]
    assert adani.events[0].cfs_code == "INMAA1CWC1"                      # matched past the missing IN
    citpl = terminals.parse_citpl({"success": True, "data": [{"ctrPrmryDto": {"entryDttm": "05-08-2026 10:15",
                                                                             "exitDttm": None, "fpd": "INMAA1MRK1"}}]})
    assert citpl.status == "found" and citpl.events[0].cfs_code == "INMAA1MRK1"
    assert terminals.parse_citpl({"success": None, "data": []}).status == "not_yet"
    assert terminals.parse_dpw({"Destination Code": "X"}).status == "not_yet"


def test_cfs_matching():
    assert match_cfs("INMAA1AGL1") == ("INMAA1AGL1", "ALL CARGO LOGISTICS")
    assert match_cfs("AGL1")[0] == "INMAA1AGL1"
    assert match_cfs("BALMER LAWRIE")[0] == "INMAA1BLC1"
    assert match_cfs("ZZZZZZ") is None


def test_ldb_two_statuses_in_one_block_and_where_it_goes():
    """The page as it is (29 Dec 2026): port out and port in in one block, each followed by its own time."""
    page = ["Inland Transit Information", "29-12-2026", "Chennai/Continental Warehousing Corporation CFS (Nhava Seva), Chennai",
            "CFS IN", "29-12-2026 10:35:15 \xa0 IST", "29-12-2026", "CPT, Chennai", "Chennai/Chennai Port Zero Gate",
            "GATE CROSSED", "29-12-2026 09:39:45 \xa0 IST", "29-12-2026",
            "Chennai/Chennai Container Terminal Pvt. Ltd. (CCTL) - Import", "15Hr.39Min.", "TN04BB5230", "PORT OUT",
            "29-12-2026 05:57:52 \xa0 IST", "PORT IN", "28-12-2026 14:18:05 \xa0 IST", "28-12-2026", "Received as", "Laden",
            "Non-DPD", "Next Delivery to", "CONTINENTAL WAREHOUSING CORPN", "Disclaimer"]
    r = ldb.to_result(page)
    at = {e.event_type: e.event_at for e in r.events}
    assert at["PORT_IN"].replace(second=0) == utc(2026, 12, 28, 14, 18)
    assert at["PORT_OUT"].replace(second=0) == utc(2026, 12, 29, 5, 57)
    assert at["CFS_IN"].replace(second=0) == utc(2026, 12, 29, 10, 35)
    assert r.raw == {"dpd": False, "next_cfs": "CONTINENTAL WAREHOUSING CORPN"}
    port = ["Inland Transit Information", "28-12-2026", "Chennai/CCTL - Import", "PORT IN", "28-12-2026 14:18:05 IST", "Laden"]
    assert ldb.to_result(port + ["DPD", "Next Delivery to", "DPD"]).raw == {"dpd": True, "next_cfs": ""}
    assert ldb.to_result(port + ["Non-DPD", "Next Delivery to", "DPD DPD(DIRECT PORT DELIVERY)"]).raw["dpd"] is True
    assert ldb.to_result(port + ["Non-DPD"]).raw == {"dpd": False, "next_cfs": ""}


def test_ldb_takes_the_import_not_the_same_box_going_out_again():
    page = ["Inland Transit Information", "16-12-2026", "Adani Kattupalli Port", "Tiruvallur/Marine Infrastructure - Export",
            "PORT IN", "16-12-2026 00:47:31 IST", "15-12-2026", "Kanchipuram/Foxconn LTD,Sriperumbudur SEZ,Kanchipuram",
            "GATE CROSSED", "15-12-2026 13:10:54 IST", "14-12-2026", "Chennai/CITPL - Import", "2Days4Hr.57Min.", "TN88H7366",
            "PORT OUT", "14-12-2026 20:56:25 IST", "PORT IN", "12-12-2026 15:58:40 IST", "12-12-2026", "Received as", "Laden",
            "Non-DPD", "Next Delivery to", "SPECIAL ECONOMIC ZONE"]
    r = ldb.to_result(page)
    assert [(e.event_type, e.event_at.replace(second=0)) for e in r.events] == [
        ("PORT_IN", utc(2026, 12, 12, 15, 58)), ("PORT_OUT", utc(2026, 12, 14, 20, 56))]
    assert r.raw == {"dpd": False, "next_cfs": "SPECIAL ECONOMIC ZONE"}
    # stuffed for export at a CFS weeks later: not this import's CFS; a CFS in the same days is
    late = ["Inland Transit Information", "05-01-2027", "Chennai/Kailash CFS, Chennai", "CFS IN", "05-01-2027 10:00:00 IST"]
    near = ["Inland Transit Information", "15-12-2026", "Chennai/Triway CFS, Chennai", "CFS IN", "15-12-2026 10:00:00 IST"]
    assert "CFS_IN" not in {e.event_type for e in ldb.to_result(late + page[10:]).events}
    assert ldb.to_result(late + near[1:] + page[10:]).events[-1].terminal == "Chennai/Triway CFS, Chennai"
    # out again as export while the import never left: no port out of the import
    assert [e.event_type for e in ldb.to_result(["Chennai/CCTL - Import", "PORT IN", "12-12-2026 15:58:40 IST", "Laden"]).events] == ["PORT_IN"]


def test_icegate_container_details():
    """The table behind "Container Details" (29 Dec 2026, MBL 025G889420)."""
    t = {"headers": ["Sl. No", "IGM No", "Line Number", "Subline Number", "Container Details", "Container Status"],
         "rows": [["1", "1222430", "292", "0", "WHSU8270631", "LCL"], ["2", "1222430", "292", "0", "WHSU8270631", "LCL"]]}
    button = {"headers": ["Sl. No", "IGM No", "Container Details"], "rows": [["1", "1222430", "Container Details"]]}
    assert icegate.containers_of([button, t]) == ["WHSU8270631"] and icegate.containers_of([button]) == []
    assert icegate.parse_detail([t], "x")["line_no"] == ""                      # never our line from that table
