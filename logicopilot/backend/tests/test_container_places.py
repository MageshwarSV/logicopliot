"""The CFS / DPD of a DSR's containers from the LDB site: which numbers are asked, what is kept, what the DSR shows."""
from datetime import date, datetime, timedelta, timezone

from app.core import container_places as cp
from app.core import dsr
from app.integrations.tracking_host import _import_tracking
from app.models.container_place import ContainerPlace
from app.models.dsr import DsrProfile, ErpJobDetail
from app.models.erp_job_register import ErpJobRegister
from app.models.erp_learning import ErpLearningRun
from tests.conftest import make_tenant

_import_tracking()
from tracking.readers.base import ReaderResult, ReadEvent  # noqa: E402

A, B, C, OLD = "HPCU5268141", "SITU9175619", "TIIU2885560", "TRHU8776448"


def ist(m, d, hh=12, y=2026):
    return datetime(y, m, d, hh, tzinfo=timezone(timedelta(hours=5, minutes=30))).astimezone(timezone.utc)


def found(*events, **raw):
    return ReaderResult(site="ldb", status="found", events=[ReadEvent(k, event_at=at, terminal=where) for k, at, where in events], raw=raw)


REACHED = found(("PORT_IN", ist(12, 28), "CCTL"), ("PORT_OUT", ist(12, 29, 5), "CCTL"),
                ("CFS_IN", ist(12, 29, 10), "Chennai/Continental Warehousing Corporation CFS (Nhava Seva), Chennai"),
                dpd=False, next_cfs="CONTINENTAL WAREHOUSING CORPN")


def _setup(db, monkeypatch, containers: dict, fmt="foxconn_technology", enabled=True):
    t = make_tenant(db)
    f = dsr.start(fmt)
    p = DsrProfile(tenant_id=t.id, enabled=enabled, format=fmt, customer=f["customer"], match_by=f["match_by"], branches=["MAA"],
                   sheets=f["sheets"], columns=f["columns"], cleared_sheet=f["cleared_sheet"], cleared_from=date(2026, 12, 1))
    db.add(p)
    for no in containers:
        db.add(ErpJobRegister(tenant_id=t.id, erp_job_no=no, branch="MAA", stream="Sea Import", job_date=date(2026, 12, 15),
                              party_name=f["customer"] + " LTD", customer=f["customer"] + " LTD"))
    db.commit()
    monkeypatch.setattr(dsr, "linked_values", lambda _db, _t, rows: {
        r.erp_job_no: {"container_no": containers[r.erp_job_no]} for r in rows if containers.get(r.erp_job_no)})
    return t, p


def _rows(db, p):
    return {r["ref"]: r for s in dsr.build(db, p)["sheets"] for r in s["rows"]}


def test_numbers_and_names():
    assert cp.valid("HPCU 526814-1") == A and cp.valid("HCPU5268141") == "" and cp.valid("TTIU7899206") == ""
    assert cp.valid("") == "" and cp.valid("AS PER BL") == ""
    assert cp.short_name("Chennai/Continental Warehousing Corporation CFS (Nhava Seva), Chennai") == "CONTINENTAL"
    assert cp.short_name("CHANDRA CFS @ TERM OPERATORS") == "CHANDRA"
    assert cp.short_name("Chennai/Kailash Shipping Services CFS, Chennai") == "KAILASH"
    assert cp.short_name("SEZC ZONE") == cp.short_name("SPECIAL ECONOMIC ZONE") == "SEZ"
    assert cp.short_name("Chennai/Sun Global CFS, Chennai") == "SUN GLOBAL CFS"


def test_the_dsr_shows_where_the_containers_are(db_session, monkeypatch):
    jobs = {"MAA/SI/1/26-27": [A], "MAA/SI/2/26-27": [B], "MAA/SI/3/26-27": [C], "MAA/SI/4/26-27": [OLD],
            "MAA/SI/5/26-27": [A, C], "MAA/SI/6/26-27": []}
    t, p = _setup(db_session, monkeypatch, jobs)
    cp.keep(db_session, t.id, A, REACHED)
    cp.keep(db_session, t.id, B, found(("PORT_IN", ist(12, 29), "CCTL"), dpd=False, next_cfs="CHANDRA CFS & TERM OPERATORS"))
    cp.keep(db_session, t.id, C, found(("PORT_IN", ist(12, 28), "CCTL"), dpd=True, next_cfs=""))
    cp.keep(db_session, t.id, OLD, found(("PORT_IN", ist(10, 29), "CCTL"), dpd=False, next_cfs="CONTINENTAL"))
    r = _rows(db_session, p)
    assert [r[no]["cfs"] for no in jobs] == ["CONTINENTAL", "CHANDRA", "DPD", "", "CONTINENTAL, DPD", ""]   # OLD: another trip
    assert r["MAA/SI/1/26-27"]["cfs_arrival_date"] == "29.12.2026" and r["MAA/SI/5/26-27"]["cfs_arrival_date"] == ""
    assert r["MAA/SI/1/26-27"]["cntr_in_out"] == "28-12-26/29-12-26/ CFS 29-12-26"
    assert r["MAA/SI/3/26-27"]["cntr_in_out"] == "28-12-26/"
    # the ERP's own value wins over the site, the staff's over both
    db_session.add(ErpJobDetail(tenant_id=t.id, erp_job_no="MAA/SI/1/26-27", data={"cfs": "TRIWAY"}))
    db_session.commit()
    assert _rows(db_session, p)["MAA/SI/1/26-27"]["cfs"] == "TRIWAY"
    dsr.type_cell(db_session, p, "MAA/SI/1/26-27", "cfs", "ECCT", by="x")
    assert _rows(db_session, p)["MAA/SI/1/26-27"]["cfs"] == "ECCT"


def test_who_is_asked_and_when(db_session, monkeypatch):
    t, p = _setup(db_session, monkeypatch, {"MAA/SI/1/26-27": [A, "HCPU5268141"], "MAA/SI/2/26-27": [B], "MAA/SI/3/26-27": [OLD]})
    now = ist(12, 29, 20)
    assert [n for _t, n in cp.due(db_session, now)] == [A, B, OLD]            # the misread number is not asked
    cp.keep(db_session, t.id, A, REACHED, now)
    cp.keep(db_session, t.id, B, ReaderResult.error_("ldb", "timeout"), now)
    cp.keep(db_session, t.id, OLD, found(("PORT_IN", ist(10, 29), "x"), ("CFS_IN", ist(10, 30), "x"), dpd=False), now)
    assert cp.due(db_session, now + timedelta(minutes=30)) == []
    assert [n for _t, n in cp.due(db_session, now + timedelta(hours=2))] == [B]
    later = [n for _t, n in cp.due(db_session, now + timedelta(hours=13))]    # A is at its CFS; OLD's next trip may come
    assert sorted(later) == [B, OLD]
    # a failed look keeps what was known
    cp.keep(db_session, t.id, A, ReaderResult.error_("ldb", "timeout"), now)
    c = db_session.query(ContainerPlace).filter_by(container_no=A).one()
    assert c.cfs_in_at is not None and c.error == "timeout" and c.tries == 1


def test_only_switched_on_dsrs_with_such_a_column(db_session, monkeypatch):
    t, p = _setup(db_session, monkeypatch, {"MAA/SI/1/26-27": [A]}, fmt="nokia")
    assert cp.due(db_session) == []                                            # Nokia's layout has no CFS column
    p.columns = [*p.columns, {"key": "cfs", "label": "CFS"}]
    db_session.commit()
    assert len(cp.due(db_session)) == 1
    p.enabled = False
    db_session.commit()
    assert cp.due(db_session) == []
    db_session.add(ErpLearningRun(kind="dsr", tenant_id=t.id, status="requested", report={"profile_id": p.id}))
    db_session.commit()
    assert len(cp.due(db_session)) == 1                                        # "Read now" was pressed


def test_a_pass_stops_when_the_site_is_down(db_session, monkeypatch):
    nos = [A, B, C, OLD]
    t, p = _setup(db_session, monkeypatch, {f"MAA/SI/{i}/26-27": [n] for i, n in enumerate(nos)})
    closed = []
    down = lambda: ((lambda no: ReaderResult.error_("ldb", "down")), lambda: closed.append(1))
    assert cp.tick(db_session, site=down, pause=0) == {"looked": 3, "found": 0, "failed": 3} and closed == [1]
    up = lambda: ((lambda no: REACHED), lambda: closed.append(1))
    assert cp.tick(db_session, site=up, pause=0) == {"looked": 1, "found": 1, "failed": 0}
    assert cp.tick(db_session, site=up, pause=0) == {} and len(closed) == 2    # nothing due: no browser is opened


# ----------------------------------------------------------------- the IGM of a job without a container number

M1, M2 = "025G889420", "KMTCPKG2795325"


def igm(no="1222430", containers=(A,), inward=ist(12, 2)):
    return ReaderResult(site="icegate", status="found", raw={"containers": list(containers)}, events=[
        ReadEvent("IGM", event_at=ist(11, 17), igm_no=no, igm_date=ist(11, 17)), ReadEvent("INWARD", event_at=inward)])


def _mbl(db, no, mbl, hbl="", port="(INMAA) Chennai (ex Madras)", day=date(2026, 12, 15)):
    r = db.query(ErpJobRegister).filter_by(erp_job_no=no).one()
    r.mbl_no, r.hbl_no, r.dest_port, r.job_date = mbl, hbl, port, day
    db.commit()


def test_the_igm_gives_the_container_and_the_container_its_cfs(db_session, monkeypatch):
    t, p = _setup(db_session, monkeypatch, {"MAA/SI/1/26-27": [], "MAA/SI/2/26-27": [B], "MAA/SI/3/26-27": []})
    _mbl(db_session, "MAA/SI/1/26-27", " 025G 889420")
    _mbl(db_session, "MAA/SI/2/26-27", M2)                                      # its papers gave the container: not asked
    now = ist(12, 29, 20)
    assert cp.igm_due(db_session, now) == [(t.id, M1, "", "INMAA")]             # job 3 has no MBL
    asked = []
    site = lambda: ((lambda *a: asked.append(a) or igm()), lambda: None)
    assert cp.igm_tick(db_session, site=site, pause=0) == {"bls": 1, "igm": 1, "with_containers": 1, "failed": 0}
    assert asked == [(M1, "", "INMAA")] and cp.igm_due(db_session, now + timedelta(days=2)) == []
    assert (t.id, A) in cp.due(db_session, now)
    cp.keep(db_session, t.id, A, REACHED, now)
    r = _rows(db_session, p)["MAA/SI/1/26-27"]
    assert r["container_no"] == A and r["containers"] == 1 and r["cfs"] == "CONTINENTAL"
    assert r["igm_no"] == "1222430" and r["igm_date"] == "17.11.2026" and r["inward_date"] == "02.12.2026"


def test_when_icegate_is_asked_again(db_session, monkeypatch):
    t, p = _setup(db_session, monkeypatch, {"MAA/SI/1/26-27": [], "MAA/SI/2/26-27": [], "MAA/SI/3/26-27": []})
    _mbl(db_session, "MAA/SI/1/26-27", M1)
    _mbl(db_session, "MAA/SI/2/26-27", M2, "PKGBLR02402", "(INWFD) Bangalore")
    _mbl(db_session, "MAA/SI/3/26-27", "OLDMBL123456", day=date(2026, 10, 1))    # no IGM comes after so long
    now = ist(12, 29, 20)
    assert [k[1:] for k in cp.igm_due(db_session, now)] == [(M1, "", "INMAA"), (M2, "PKGBLR02402", "INWFD")]
    cp.keep_igm(db_session, t.id, M1, "", ReaderResult(site="icegate", status="not_yet"), now)
    cp.keep_igm(db_session, t.id, M2, "PKGBLR02402", ReaderResult.error_("icegate", "timeout"), now)
    assert cp.igm_due(db_session, now + timedelta(minutes=30)) == []
    assert [k[1] for k in cp.igm_due(db_session, now + timedelta(hours=2))] == [M2]
    assert [k[1] for k in cp.igm_due(db_session, now + timedelta(hours=13))] == [M1, M2]
    # an IGM without containers (another importer's lines under the master): the IGM shows, asked again
    cp.keep_igm(db_session, t.id, M1, "", igm(containers=()), now)
    r = _rows(db_session, p)["MAA/SI/1/26-27"]
    assert r["igm_no"] == "1222430" and r["container_no"] == "" and r["containers"] is None
    down = lambda: ((lambda *a: ReaderResult.error_("icegate", "down")), lambda: None)
    monkeypatch.setattr(dsr, "_now", lambda: now + timedelta(days=1))
    assert cp.igm_tick(db_session, site=down, pause=0) == {"bls": 2, "igm": 0, "with_containers": 0, "failed": 2}
    assert _rows(db_session, p)["MAA/SI/1/26-27"]["igm_no"] == "1222430"         # a failed look keeps what was known


def test_the_erps_own_igm_wins_and_the_papers_give_the_mbl(db_session, monkeypatch):
    t, p = _setup(db_session, monkeypatch, {"MAA/SI/1/26-27": []})
    monkeypatch.setattr(dsr, "linked_values", lambda *_a: {"MAA/SI/1/26-27": {"mbl": M1, "hbl": "HBL12345"}})
    assert cp.igm_due(db_session, ist(12, 29))[0][1:3] == (M1, "HBL12345")
    cp.keep_igm(db_session, t.id, M1, "HBL12345", igm())
    db_session.add(ErpJobDetail(tenant_id=t.id, erp_job_no="MAA/SI/1/26-27", data={"igm_no": "999", "hbl_no": "HBL12345"}))
    db_session.commit()
    r = _rows(db_session, p)["MAA/SI/1/26-27"]
    assert r["igm_no"] == "999" and r["mbl"] == M1 and r["hbl"] == "HBL12345" and r["container_no"] == A


def test_the_trip_is_the_one_of_the_igm(db_session, monkeypatch):
    """A job opened months after the ship came (KN, MBL ONEYSING06730400): the IGM's date tells the trip."""
    t, p = _setup(db_session, monkeypatch, {"MAA/SI/1/26-27": []})
    _mbl(db_session, "MAA/SI/1/26-27", M1)
    cp.keep_igm(db_session, t.id, M1, "", igm(inward=ist(3, 30)))
    cp.keep(db_session, t.id, A, found(("PORT_IN", ist(3, 31), "CCTL"), dpd=False, next_cfs="CHANDRA CFS"))
    assert _rows(db_session, p)["MAA/SI/1/26-27"]["cfs"] == "CHANDRA"
    cp.keep(db_session, t.id, A, REACHED)                                       # the box came again in December
    assert _rows(db_session, p)["MAA/SI/1/26-27"]["cfs"] == ""
