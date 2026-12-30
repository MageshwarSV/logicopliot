"""The managers' Clearance / Pending / Track screens (app/core/manager_desk.py)."""
from datetime import date, datetime, timedelta, timezone

import pytest

from app.core import manager_desk as M
from app.models.erp_job_register import ErpJobRegister as R
from app.models.user import MANAGER, OPERATOR, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user

TODAY = date(2026, 12, 30)
NOW = datetime(2026, 12, 30, 14, 30, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _day(monkeypatch):
    monkeypatch.setattr(M, "_today", lambda: TODAY)


def _row(db, t, no, days_ago, word="", be="", *, stream="Sea Import", branch="MAA", client="Sample One", seen=NOW, be_ago=None, **kw):
    jt = "Export" if "Export" in stream else "Import"
    r = R(tenant_id=t.id, erp_job_no=no, job_date=TODAY - timedelta(days=days_ago), branch=branch, stream=stream, job_type=jt,
          trans_mode=stream.split()[0], pending_for=word, be_sb_no=be, party_name=client, report="pending", last_seen_at=seen,
          be_sb_date=TODAY - timedelta(days=be_ago) if be_ago is not None else None, **kw)
    db.add(r)
    db.commit()
    return r


def _on(db, **more):
    t = make_tenant(db)
    t.manager_app = {"on": True, **more}
    db.commit()
    return t


def test_open_jobs_of_every_month_by_stage(db_session):
    t = _on(db_session)
    _row(db_session, t, "A1", 0, "BE Filed")
    _row(db_session, t, "A2", 45, "BE Filed", client="Sample Two")                   # last month, still not filed
    _row(db_session, t, "A3", 10, "Duty Paid", "123", be_ago=2)
    _row(db_session, t, "A4", 12, "Out of charge", "124", be_ago=9)
    _row(db_session, t, "A5", 12, "", "125", be_ago=9)                               # nothing left to wait for
    _row(db_session, t, "A6", 40, "Delivery", "126", be_ago=1, branch="BLR")
    _row(db_session, t, "X1", 1, "SB Filed", stream="Air Export")
    out = M.clearance(db_session, t.id, "Sea Import")
    assert (out["open"], out["earlier"], out["month"], out["today"], out["late"]) == (5, 2, 4, 1, 2)
    assert [(s["key"], s["open"], s["late"], s["oldest"]) for s in out["stages"]] == [
        ("be", 2, 1, 45), ("duty", 1, 0, 0), ("ooc", 1, 1, 9), ("delivery", 1, 0, 0)]
    assert sum(s["open"] for s in out["stages"]) == out["open"]
    assert [(d["label"], d["count"]) for d in out["month_done"]] == [("BE filed", 3), ("OOC", 1), ("Finished", 1)]
    assert M.clearance(db_session, t.id, "Sea Import", "BLR")["open"] == 1
    assert out["streams"] == ["Sea Import", "Air Export"] and out["branches"][0] == "MAA"
    rows = M.pending(db_session, t.id, "be", "Sea Import", late=False)
    assert [i["erp_job_no"] for i in rows["items"]] == ["A2", "A1"]
    assert M.pending(db_session, t.id, "be", "Sea Import")["total"] == 1


def test_a_job_that_left_the_erps_pending_list_is_finished(db_session):
    t = _on(db_session)
    _row(db_session, t, "A1", 5, "Delivery", "1", seen=NOW - timedelta(days=3))      # its day was read again, without it
    _row(db_session, t, "A2", 5, "Delivery", "2")
    _row(db_session, t, "A3", 50, "Delivery", "3", seen=NOW - timedelta(days=15))    # its day was never read again: still open
    assert {i["erp_job_no"] for i in M.pending(db_session, t.id, "delivery", "Sea Import", late=False)["items"]} == {"A2", "A3"}
    assert {i["erp_job_no"]: i["finished"] for i in M.track(db_session, t.id, "sample one")["items"]} == {"A1": True, "A2": False, "A3": False}


def test_export_words_and_the_customers_own_limits(db_session):
    t = _on(db_session, limits={"sb": 1}, words={"export": {"reach at destination": "docket"}})
    assert M.stage_of("Sea Export", "Reach at Destination", "9") == M.DONE
    assert M.stage_of("Sea Export", "SB Filed", "") == "sb"
    assert M.stage_of("Sea Export", "SB Filed", "9") == "goods"                      # it has its number: the word is behind
    assert M.stage_of("Air Export", "Something new", "9") == "other"
    _row(db_session, t, "E1", 3, "SB Filed", stream="Sea Export")
    _row(db_session, t, "E2", 3, "Reach at Destination", "9", stream="Sea Export", be_ago=2)
    out = M.clearance(db_session, t.id, "Sea Export")
    assert [(s["key"], s["open"], s["late"]) for s in out["stages"]] == [("sb", 1, 1), ("goods", 0, 0), ("docket", 1, 0)]


def test_sea_import_is_late_only_after_the_ship(db_session):
    from app.models.job import Job
    from app.models.template_group import TemplateGroup

    t = _on(db_session)
    g = TemplateGroup(tenant_id=t.id, name="Sea", mode="Sea Import", entry_mode="excel", status="approved")
    db_session.add(g)
    db_session.commit()
    ids = []
    for ref, eta in (("J1", TODAY + timedelta(days=4)), ("J2", TODAY - timedelta(days=1))):
        j = Job(tenant_id=t.id, group_id=g.id, reference=ref, status="completed", eta_date=eta.isoformat())
        db_session.add(j)
        db_session.commit()
        ids.append(j.id)
    _row(db_session, t, "S1", 20, "BE Filed", cargora_job_id=ids[0])
    _row(db_session, t, "S2", 3, "BE Filed", cargora_job_id=ids[1])
    assert [i["erp_job_no"] for i in M.pending(db_session, t.id, "be", "Sea Import")["items"]] == ["S2"]


def test_track_finds_by_any_number(db_session):
    from app.models.ooc_copies import OocCopy

    t = _on(db_session)
    _row(db_session, t, "MAA/SI/1/26-27", 5, "Out of charge", "5551", be_ago=2, hbl_no="HOUSE_9", invoice_no="INV-1")
    _row(db_session, t, "MAA/SI/2/26-27", 5, "BE Filed", hbl_no="HOUSEX9")
    one = M.track(db_session, t.id, "house_9")["items"]                              # "_" is a letter here, not "any letter"
    assert [i["erp_job_no"] for i in one] == ["MAA/SI/1/26-27"] and one[0]["status"] == "OOC awaited"
    assert [(s["label"], s["state"]) for s in one[0]["steps"]] == [
        ("Job received", "done"), ("BE filed", "done"), ("Duty paid", "done"), ("OOC", "now"), ("Delivered", "next")]
    db_session.add(OocCopy(tenant_id=t.id, mailbox_id="m", message_id="x", erp_job_no="MAA/SI/1/26-27", received_at=NOW, status="sent"))
    db_session.commit()
    assert M.track(db_session, t.id, "5551")["items"][0]["status"] == "Not delivered"
    assert M.track(db_session, t.id, "ho")["items"] == [] and len(M.track(db_session, t.id, "sample one")["items"]) == 2


def test_only_managers_of_a_customer_with_it_on(client, db_session):
    t = _on(db_session)
    other = make_tenant(db_session, name="Other Co")
    _row(db_session, other, "SECRET1", 1, "BE Filed")
    make_user(db_session, role=TENANT_ADMIN, tenant=t)
    boss = make_user(db_session, role=MANAGER, tenant=t, email="boss@example.com")
    boss.manager_view = {"streams": ["Sea Import"], "branches": []}
    db_session.commit()
    op = make_user(db_session, role=OPERATOR, tenant=t, email="op@example.com")
    base = "/api/v1/operator/app/manager"
    assert login(client, boss.email).status_code == 200
    assert client.get(base).json() == {"on": True}
    assert client.get(f"{base}/clearance").json()["open"] == 0 and client.get(f"{base}/track?q=SECRET1").json() == {"items": []}
    t.manager_app = None
    db_session.commit()
    assert client.get(base).json() == {"on": False} and client.get(f"{base}/clearance").status_code == 403
    t.manager_app = {"on": True}
    db_session.commit()
    assert login(client, op.email).status_code == 200
    assert client.get(base).json() == {"on": False} and client.get(f"{base}/pending?stage=be").status_code == 403


def test_old_open_days_in_turn(db_session):
    t = _on(db_session)
    edge = TODAY - timedelta(days=21)
    _row(db_session, t, "O1", 30, "Delivery", "1", seen=NOW - timedelta(days=9))
    _row(db_session, t, "O2", 40, "Delivery", "1", seen=NOW - timedelta(days=14))
    _row(db_session, t, "O3", 50, "", "1", seen=NOW - timedelta(days=20))            # finished: not read again
    _row(db_session, t, "O4", 5, "Delivery", "1", seen=NOW - timedelta(days=20))     # inside the days read anyway
    assert M.old_open_days(db_session, t.id, edge, 1) == {TODAY - timedelta(days=40)}
    assert M.old_open_days(db_session, t.id, edge, 5) == {TODAY - timedelta(days=40), TODAY - timedelta(days=30)}
    assert M.old_open_days(db_session, t.id, edge, 0) == set()


def test_each_manager_sees_only_what_they_look_after(client, db_session):
    t = _on(db_session)
    _row(db_session, t, "C-SE", 3, "SB Filed", stream="Sea Export", hbl_no="HH1")
    _row(db_session, t, "C-SI", 3, "BE Filed", hbl_no="HH2")
    _row(db_session, t, "B-SE", 3, "SB Filed", stream="Sea Export", branch="BLR", hbl_no="HH3")
    _row(db_session, t, "H-AI", 30, "BE Filed", stream="Air Import", branch="HYD", hbl_no="HH4")
    admin = make_user(db_session, role=TENANT_ADMIN, tenant=t, email="director@example.com")
    both = make_user(db_session, role=TENANT_ADMIN, tenant=t, email="both@example.com")
    mgr = make_user(db_session, role=MANAGER, tenant=t, email="mgr@example.com")
    app = "/api/v1/operator/app/manager"

    def numbers(q=""):
        out = client.get(f"{app}/clearance{q}").json()
        found = {i["erp_job_no"] for i in client.get(f"{app}/track?q=HH").json()["items"] or client.get(f"{app}/track?q=C-S").json()["items"]}
        return out, found

    assert login(client, mgr.email).status_code == 200                                # nothing set yet: nothing seen
    out, _ = numbers()
    assert out["not_set"] and out["open"] == 0 and client.get(f"{app}/track?q=C-SE").json()["items"] == []
    assert client.get(f"{app}/pending?stage=sb&stream=Sea Export&late=false").json()["items"] == []
    assert client.put(f"/api/v1/users/{mgr.id}/looks-after", json={"streams": ["Sea Export"]}).status_code == 403

    assert login(client, admin.email).status_code == 200
    got = client.get(f"/api/v1/users/{mgr.id}/looks-after").json()
    assert got["streams"] == [] and {"code": "MAA", "name": "Chennai"} in got["options"]["branches"]
    assert client.put(f"/api/v1/users/{mgr.id}/looks-after", json={"branches": ["MAA"]}).status_code == 400
    r = client.put(f"/api/v1/users/{mgr.id}/looks-after", json={"streams": ["Sea Export"], "branches": ["MAA"]})
    assert r.json()["manager_view"] == {"streams": ["Sea Export"], "branches": ["MAA"]}
    assert client.put(f"/api/v1/users/{both.id}/looks-after", json={"streams": list(M.STREAMS), "branches": ["BLR", "HYD"]}).status_code == 200
    out, _ = numbers()                                                                # only a Tenant Admin: everything
    assert out["stream"] == "All" and out["open"] == 4 and not out["not_set"]
    assert [(x["key"], x["open"], x["late"]) for x in out["by_stream"]] == [("Sea Export", 2, 0), ("Sea Import", 1, 0), ("Air Import", 1, 1)]
    assert {x["key"]: x["open"] for x in out["by_branch"]} == {"MAA": 2, "BLR": 1, "HYD": 1}

    assert login(client, both.email).status_code == 200                               # Tenant Admin and manager of the others
    out, _ = numbers("?branch=MAA")
    assert out["open"] == 2 and set(out["branches"]) == {"BLR", "HYD"} and out["branch"] == ""
    assert client.get(f"{app}/track?q=HH1").json()["items"] == [] and len(client.get(f"{app}/track?q=HH3").json()["items"]) == 1

    assert login(client, mgr.email).status_code == 200
    out, _ = numbers("?stream=Sea Import&branch=BLR")                                  # asked for more: still only theirs
    assert (out["stream"], out["branch"], out["open"], out["streams"], out["branches"]) == ("Sea Export", "MAA", 1, ["Sea Export"], ["MAA"])
    assert client.get(f"{app}/track?q=HH2").json()["items"] == []


def test_a_managers_jobs_on_the_phone_follow_it_too(db_session):
    from app.core.my_work import Seer
    from app.models.job import Job
    from app.models.template_group import TemplateGroup

    t = _on(db_session)
    jobs = {}
    for mode in ("Sea Export", "Air Import"):
        g = TemplateGroup(tenant_id=t.id, name=mode, mode=mode, entry_mode="excel", status="approved")
        db_session.add(g)
        db_session.commit()
        jobs[mode] = Job(tenant_id=t.id, group_id=g.id, reference=mode, status="extracted")
        db_session.add(jobs[mode])
    mgr = make_user(db_session, role=MANAGER, tenant=t, email="m@example.com")
    db_session.commit()
    assert all(Seer(db_session, mgr).sees(j) for j in jobs.values())                  # nothing set: as before
    mgr.manager_view = {"streams": ["Sea Export"], "branches": []}
    assert Seer(db_session, mgr).sees(jobs["Sea Export"]) and not Seer(db_session, mgr).sees(jobs["Air Import"])
