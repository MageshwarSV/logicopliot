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
