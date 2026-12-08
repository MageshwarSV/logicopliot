"""Container Tracking T3, the check engine: when to check what, each container once for every customer,
events once, stages, ERP write-backs, polite queues and the worker - without sites, Redis or a browser."""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tracking" / "backend"))

from tracking import config, db  # noqa: E402
from tracking.engine import queue, rules  # noqa: E402
from tracking.engine.apply import apply_result  # noqa: E402
from tracking.engine.worker import tick, work_one  # noqa: E402
from tracking.models import ErpWriteback, Event, TenantSettings, TrackedContainer  # noqa: E402
from tracking.readers.base import ReaderResult, ReadEvent  # noqa: E402
from tracking.services import add_shipment  # noqa: E402

T0 = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)
IST = timezone(timedelta(hours=5, minutes=30))


class FakeRedis:
    def __init__(self):
        self.kv, self.lists = {}, {}

    def set(self, k, v, nx=False, ex=None, px=None):
        if nx and k in self.kv:
            return None
        self.kv[k] = v
        return True

    def get(self, k):
        return self.kv.get(k)

    def delete(self, k):
        self.kv.pop(k, None)

    def expire(self, k, s):
        return True

    def lpush(self, k, v):
        self.lists.setdefault(k, []).insert(0, v)

    def rpush(self, k, v):
        self.lists.setdefault(k, []).append(v)

    def brpop(self, keys, timeout=0):
        for k in keys:
            if self.lists.get(k):
                return k, self.lists[k].pop()
        return None


@pytest.fixture()
def s():
    from tracking import models  # noqa: F401

    config.configure("sqlite://")
    db.Base.metadata.create_all(db.engine())
    with db.session() as x:
        x.add(TenantSettings(tenant_id="t1", enabled=True))
        x.add(TenantSettings(tenant_id="t2", enabled=True))
        x.commit()
        yield x
    config.configure(None)


def test_rules_eta_minus_five_days_no_eta_daily_and_45_day_stop():
    eta = T0 + timedelta(days=10)
    assert rules.igm_not_due(at=T0, created_at=T0, eta=eta) == (T0 + timedelta(days=5), "WAIT_IGM")
    assert rules.igm_not_due(at=T0 + timedelta(days=6), created_at=T0, eta=eta) is None
    assert rules.igm_not_due(at=T0, created_at=T0, eta=None) is None                 # no ETA: check now
    assert rules.next_check("WAIT_IGM", at=T0, created_at=T0, eta=None) == (T0 + timedelta(days=1), "WAIT_IGM")
    assert rules.igm_not_due(at=T0 + timedelta(days=46), created_at=T0, eta=None) == (None, "STOPPED")
    assert rules.stage_for({"IGM", "PORT_IN"}) == "WAIT_PORT_OUT"                    # out of order is fine
    assert rules.sites_for("WAIT_PORT_IN", has_container=True, terminal_site="dpw") == ["dpw", "ldb"]
    assert rules.sites_for("WAIT_PORT_IN", has_container=False) == []
    assert rules.next_check("WAIT_CFS_IN", at=T0 + timedelta(days=8), created_at=T0, eta=None,
                            stage_since=T0) == (None, "DONE")


def test_one_container_for_two_customers_and_one_shipment_per_job(s):
    a = add_shipment(s, "t1", mbl_no="MBL-001", containers=[("WHSU 828447-1", "40HC")], erp_job_no="MAA/SI/1", at=T0)
    again = add_shipment(s, "t1", mbl_no="mbl001", erp_job_no="", at=T0)            # same BL -> same shipment
    add_shipment(s, "t2", mbl_no="MBL001", containers=[("WHSU8284471", "")], erp_job_no="X/9", at=T0)
    assert again.id == a.id
    tcs = s.query(TrackedContainer).all()
    assert [t.container_no for t in tcs if t.container_no] == ["WHSU8284471"]         # checked ONCE


def test_apply_events_once_stage_eta_from_igm_and_writebacks_in_india_date(s):
    add_shipment(s, "t1", mbl_no="MBL1", containers=[("WHSU8284471", "")], erp_job_no="MAA/SI/04084", at=T0)
    tc = s.query(TrackedContainer).filter(TrackedContainer.container_no != "").one()
    igm_at = datetime(2026, 11, 26, 0, 0, tzinfo=IST)            # = 25 Nov 18:30 UTC
    r = ReaderResult(site="icegate", status="found", found_port="INMAA1", events=[
        ReadEvent("IGM", event_at=igm_at, igm_no="1224002", igm_date=igm_at, line_no="143/1"),
        ReadEvent("INWARD", event_at=datetime(2026, 12, 5, 0, 0, tzinfo=IST))])
    assert apply_result(s, tc, r, at=T0) == 2
    assert apply_result(s, tc, r, at=T0) == 0                     # the same answer again adds nothing
    assert s.query(Event).count() == 2
    assert tc.stage == "WAIT_PORT_IN" and tc.eta_source == "igm" and tc.pod_code == "INMAA1"
    wb = {(w.field, w.value) for w in s.query(ErpWriteback)}
    assert wb == {("igm_no", "1224002"), ("igm_date", "2026-11-26"), ("line_no", "143/1"), ("inward_date", "2026-12-05")}

    port = ReaderResult(site="dpw", status="found", events=[ReadEvent("PORT_IN", event_at=T0)])
    apply_result(s, tc, port, at=T0)
    assert tc.terminal_site == "dpw" and tc.stage == "WAIT_PORT_OUT"
    assert rules.sites_for(tc.stage, has_container=True, terminal_site=tc.terminal_site) == ["dpw", "ldb"]


def test_error_retries_with_backoff(s):
    add_shipment(s, "t1", mbl_no="MBL2", at=T0)
    tc = s.query(TrackedContainer).one()
    apply_result(s, tc, ReaderResult(site="icegate", status="error", error="timeout"), at=T0)
    apply_result(s, tc, ReaderResult(site="icegate", status="error", error="timeout"), at=T0)
    assert tc.fail_count == 2 and tc.next_check_at.replace(tzinfo=timezone.utc) == T0 + timedelta(hours=1)


def test_tick_queues_once_respects_switch_and_eta(s):
    r = FakeRedis()
    add_shipment(s, "t1", mbl_no="DUE", containers=[("WHSU8284471", "")], at=T0)                  # no ETA: now
    add_shipment(s, "t1", mbl_no="LATER", eta=T0 + timedelta(days=20), at=T0)                     # ETA far away
    s.add(TenantSettings(tenant_id="off", enabled=False))
    s.commit()
    add_shipment(s, "off", mbl_no="OFF", at=T0)                                                   # switched off
    assert tick(s, r, at=T0) == 1
    assert tick(s, r, at=T0) == 0                                  # leased: not queued twice
    later = s.query(TrackedContainer).filter(TrackedContainer.mbl_no == "LATER").one()
    assert later.next_check_at.replace(tzinfo=timezone.utc) == T0 + timedelta(days=15)
    assert len(r.lists[queue.QUEUE.format("icegate")]) == 1


def test_worker_checks_one_job_and_skips_a_stage_that_moved_on(s):
    r = FakeRedis()
    add_shipment(s, "t1", mbl_no="MBL3", bl_no="HBL3", containers=[("WHSU8284471", "")], pod_code="INMAA1", at=T0)
    tick(s, r, at=T0)
    job = queue.take(r, ["icegate"], timeout=0)
    seen = {}

    def fake(site, kw):
        seen.update(kw)
        return ReaderResult(site=site, status="found",
                            events=[ReadEvent("IGM", event_at=T0, igm_no="1", igm_date=T0, line_no="1")])

    assert work_one(s, r, job, fake) == "found"
    assert seen == {"mbl": "MBL3", "hbl": "HBL3", "container_no": "WHSU8284471", "pod": "INMAA1"}
    assert r.get(queue.QUEUED.format("icegate", job["tc_id"])) is None      # may be queued again
    assert work_one(s, r, {"site": "dpw", "tc_id": job["tc_id"]}, fake) == "skipped"   # still WAIT_INWARD
    boom = work_one(s, r, job, lambda *_: (_ for _ in ()).throw(RuntimeError("site down")))
    assert boom == "error"


def test_health_sites_worker_customer_and_prune(s):
    from tracking import health
    from tracking.models import SiteCheck

    add_shipment(s, "t1", mbl_no="M1", erp_job_no="MAA/SI/1/26-27", source="erp_register", at=T0)
    now = rules.now()
    for res in ("error", "error", "error"):
        s.add(SiteCheck(site="citpl", result=res, error="timeout", created_at=now))
    s.add_all([SiteCheck(site="icegate", result="found", seconds=40, created_at=now),
               SiteCheck(site="icegate", result="not_yet", seconds=20, created_at=now),
               SiteCheck(site="ldb", result="found", created_at=now - timedelta(days=100))])
    s.commit()
    by = {x["site"]: x for x in health.sites(s)}
    assert by["citpl"]["state"] == "down" and by["icegate"]["state"] == "ok" and by["icegate"]["avg_seconds"] == 30
    assert by["ldb"]["state"] == "idle"
    w = health.worker(s)
    assert w["active"] == 1 and w["overdue"] == 1                  # due at T0, long ago
    c = health.customer(s, "t1")
    assert c["by_source"] == {"erp_register": 1} and c["without_container_no"] == 1
    assert health.prune(s) == 1


def test_port_fallback_when_icegate_cannot_find_the_igm(s):
    """No MBL, only the HBL + a container: ICEGATE (asked by the HBL) finds nothing - from ETA + 3 days the
    terminals + LDB are checked by container too, ICEGATE keeps being asked, and the screen says why."""
    from tracking import views
    from tracking.engine.worker import sites_now

    eta = T0 - timedelta(days=1)
    add_shipment(s, "t1", bl_no="HBL777", containers=[("TRHU7376690", "40 HC")], eta=eta, at=T0 - timedelta(days=10))
    tc = s.query(TrackedContainer).one()
    tc.stage = "WAIT_IGM"
    s.commit()
    assert sites_now(s, tc, eta + timedelta(days=2)) == ["icegate"]                           # not overdue yet
    assert sites_now(s, tc, eta + timedelta(days=3, hours=1)) == ["icegate", "dpw", "citpl", "adani_kattupalli",
                                                                   "adani_ennore", "ldb"]
    # the box is found at the port without any IGM: the port stage, and ICEGATE still asked
    apply_result(s, tc, ReaderResult(site="dpw", status="found", events=[ReadEvent("PORT_IN", event_at=T0)]), at=T0)
    assert tc.stage == "WAIT_PORT_OUT" and tc.active
    assert sites_now(s, tc, T0) == ["dpw", "ldb", "icegate"]
    row = views.rows_for(s, "t1")[0]
    assert row["igm_note"] == "IGM not found by the HBL - add the MBL"
    # the IGM turns up later: ICEGATE stops, the note goes, the stage stays at the port
    igm_at = T0 - timedelta(days=2)
    apply_result(s, tc, ReaderResult(site="icegate", status="found", events=[
        ReadEvent("IGM", event_at=igm_at, igm_no="1230001", igm_date=igm_at, line_no="12")]), at=T0)
    assert tc.stage == "WAIT_PORT_OUT" and sites_now(s, tc, T0) == ["dpw", "ldb"]
    assert views.rows_for(s, "t1")[0]["igm_note"] == ""
    # no container: no fallback - ICEGATE only
    assert rules.sites_for("WAIT_IGM", has_container=False, port_fallback=True) == ["icegate"]
