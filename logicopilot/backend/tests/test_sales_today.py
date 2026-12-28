"""2026-12-22: "Best to call" score (spec section 7) with why tags, and the phone app's Today."""
from datetime import datetime, timedelta, timezone

from app.api.v1.sales import call_score
from app.models.sales import SalesErp, SalesLead
from tests.test_sales import _sales

BASE = "/api/v1/sales"


def _ago(days):
    return datetime.now(timezone.utc) - timedelta(days=days)


def test_score_follows_the_spec_and_says_why():
    now = datetime.now(timezone.utc)
    l = SalesLead(company="A", erp_fit="ready", interest="hot", stage="decision_pending", source="reference",
                  jobs_month=150, no_answer_count=0, next_action_at=now - timedelta(days=2))
    assert call_score(l, now) == (100, ["ERP ready", "Hot", "Decision", "Late", "100+ jobs", "Referral"])
    assert call_score(l)[0] == 100                               # stored: without the due part (115 capped)
    l2 = SalesLead(company="B", erp_fit="other", interest="cold", stage="new", source="import", no_answer_count=3)
    assert call_score(l2, now) == (0, ["3 calls not picked"])
    l3 = SalesLead(company="C", erp_fit="unknown", interest="warm", stage="discussion", data_entry_staff=12, source="other")
    assert call_score(l3, now) == (35, ["Ask the ERP", "Warm", "10+ staff"])
    assert call_score(SalesLead(company="D", erp_fit="ready", stage="on_hold"), now) == (0, [])


def test_today_sorts_by_score_splits_meetings_and_finds_cold_leads(client, db_session):
    db_session.add(SalesErp(name="Live IMPEX", aliases=["Logi-Sys"], fit="ready"))
    db_session.commit()
    _sales(client, db_session)
    plain = client.post(f"{BASE}/leads", json={"company": "Plain Co", "phone": "9840000011"}).json()
    ready = client.post(f"{BASE}/leads", json={"company": "Ready Co", "phone": "9840000012", "erp": "Logi-Sys",
                                               "interest": "hot"}).json()
    client.post(f"{BASE}/leads/{ready['id']}/after-call",
                json={"result": "spoke", "note": "Asked to call after lunch", "next_step": "call",
                      "when": (datetime.now(timezone.utc) + timedelta(minutes=20)).isoformat()})
    soon = datetime.now(timezone.utc) + timedelta(minutes=30)
    demo = client.post(f"{BASE}/leads", json={"company": "Demo Co", "phone": "9840000013", "next_step_type": "demo",
                                              "next_step_at": soon.isoformat()}).json()
    cold = client.post(f"{BASE}/leads", json={"company": "Cold Co", "phone": "9840000014", "interest": "warm",
                                              "next_step_type": "call", "next_step_at": (soon + timedelta(days=5)).isoformat()}).json()
    row = db_session.get(SalesLead, cold["id"])
    row.created_at = _ago(40)
    row.last_contact_at = _ago(23)
    db_session.commit()

    t = client.get(f"{BASE}/today").json()
    names = [r["company"] for r in t["due"]]
    from app.api.v1.sales import _day_bounds
    late_enough = soon < _day_bounds(datetime.now(timezone.utc))[1]
    assert names[0] == "Ready Co" and "Plain Co" in names and "Cold Co" not in names
    assert t["call_first"]["company"] == "Ready Co" and t["call_first"]["last_note"] == "Asked to call after lunch"
    assert "ERP ready" in t["call_first"]["why"]
    if late_enough:                                           # 30 min from now is still today (not just before midnight)
        assert [m["company"] for m in t["meetings"]] == ["Demo Co"] and "Demo Co" not in names
    assert [c["company"] for c in t["cold"]] == ["Cold Co"] and t["cold"][0]["cold_days"] == 23
    assert t["counts"] == {"due": len(t["due"]), "meetings": len(t["meetings"]), "cold": 1, "new": len(t["new_leads"]), "demo_results": 0, "stuck": 0}
    assert plain["id"] and demo["id"]
