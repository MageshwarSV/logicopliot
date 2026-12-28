"""2026-12-22 the phone app drives the pipeline: New leads to call on Today, demo booking from the after-call
sheet, demo feedback, the hand-over to Support at Implementation Pending, weekly targets, stuck flags."""
from datetime import datetime, timedelta, timezone

from app.models.sales import SalesDailyPick, SalesErp, SalesLead
from tests.conftest import make_user
from tests.test_sales import _as, _sales
from app.models.user import SALES

BASE = "/api/v1/sales"


def _new_leads(db, n, erp_ready=0):
    """n imported New leads (no follow-up, never called); the first erp_ready of them on a Ready ERP."""
    db.add(SalesErp(name="Live IMPEX", fit="ready"))
    db.commit()
    ids = []
    for i in range(n):
        l = SalesLead(company=f"Lead {i:02d}", company_key=f"lead{i:02d}", phone=f"98400{i:05d}", source="import",
                      stage="new", erp="Live IMPEX" if i < erp_ready else "", erp_fit="ready" if i < erp_ready else "unknown")
        db.add(l)
        db.flush()
        ids.append(l.id)
    db.commit()
    return ids


def _soon(hours=2):
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()


def test_today_hands_out_a_daily_batch_of_new_leads_best_first_one_person_each(client, db_session):
    _new_leads(db_session, 14, erp_ready=3)
    _sales(client, db_session)
    make_user(db_session, role=SALES, email="viswa@axiora-sales.com", full_name="Viswa")
    assert client.put(f"{BASE}/me/goal", json={"daily_new": 0}).status_code == 400
    assert client.put(f"{BASE}/me/goal", json={"daily_new": 10}).json() == {"daily_new": 10}     # my own calls a day

    t = client.get(f"{BASE}/today").json()
    assert t["counts"]["new"] == 10 and t["new_batch"] == {"done": 0, "target": 10}
    names = [l["company"] for l in t["new_leads"]]
    assert names[:3] == ["Lead 00", "Lead 01", "Lead 02"]             # Ready ERP first
    assert client.get(f"{BASE}/today").json()["new_leads"] == t["new_leads"]   # the same batch all day

    # a call from the batch: done, and the caller owns the lead
    first = t["new_leads"][0]
    r = client.post(f"{BASE}/leads/{first['id']}/after-call", json={"result": "no_answer", "next_step": "call", "when": _soon()})
    assert r.status_code == 200, r.text
    t2 = client.get(f"{BASE}/today").json()
    assert t2["new_batch"]["done"] == 1 and t2["counts"]["new"] == 9
    assert db_session.get(SalesLead, first["id"]).owner_name == "Visha"

    # skip: back to the pool, and the batch is topped up from the rest
    skip = t2["new_leads"][0]
    t3 = client.post(f"{BASE}/today/picks/{skip['pick_id']}/skip").json()
    assert skip["id"] not in [l["id"] for l in t3["new_leads"]] and t3["counts"]["new"] == 9
    mine = {l["id"] for l in t3["new_leads"]} | {first["id"]}

    # the other person never gets my leads today, but may get the one I skipped
    _as(client, "viswa@axiora-sales.com")
    other = {l["id"] for l in client.get(f"{BASE}/today").json()["new_leads"]}
    assert not (other & mine) and skip["id"] in other
    assert db_session.query(SalesDailyPick).filter(SalesDailyPick.status.in_(("open", "called"))).count() == 14


def test_the_sales_admin_sets_new_leads_a_day(client, db_session):
    _new_leads(db_session, 6)
    viswa = make_user(db_session, role=SALES, email="viswa@axiora-sales.com", full_name="Viswa")
    _sales(client, db_session, email="boss@axiora-sales.com", name="Boss", level="admin")
    r = client.put(f"{BASE}/team/{viswa.id}/targets", json={"daily_new": 4})
    assert r.status_code == 200, r.text
    assert next(m for m in r.json()["team"] if m["id"] == viswa.id)["targets"]["daily_new"] == 4
    assert client.put(f"{BASE}/team/{viswa.id}/targets", json={"daily_new": 99}).status_code == 400
    _as(client, "viswa@axiora-sales.com")
    assert client.put(f"{BASE}/team/{viswa.id}/targets", json={"daily_new": 8}).status_code == 403
    assert client.get(f"{BASE}/today").json()["counts"]["new"] == 4


def test_after_call_books_a_demo_which_becomes_the_next_step(client, db_session):
    from app.models.sales import SalesDailyPick, SalesAppointment, SalesFollowUp
    _sales(client, db_session)
    lead = client.post(f"{BASE}/leads", json={"company": "Sarvam Logistics", "phone": "9840000101"}).json()
    at = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    r = client.post(f"{BASE}/leads/{lead['id']}/after-call", json={
        "result": "spoke", "next_step": "demo", "note": "Wants to see Air Import",
        "demo": {"at": at, "demo_type": "online", "attendees": "Ram, Saravanan", "place": "https://meet.example/abc"}})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["stage"] == "demo_scheduled" and out["next_step_type"] == "demo"
    assert out["next_demo"]["attendees"] == "Ram, Saravanan" and out["next_demo"]["place"] == "https://meet.example/abc"
    assert db_session.query(SalesAppointment).filter_by(lead_id=lead["id"], status="planned").count() == 1
    # the automatic first call was closed by the call; no separate "demo" follow-up
    assert db_session.query(SalesFollowUp).filter_by(lead_id=lead["id"], status="open").count() == 0

    # Demo without the booking (an older app): still a planned follow-up, stage unchanged
    other = client.post(f"{BASE}/leads", json={"company": "Old App Co", "phone": "9840000102"}).json()
    r = client.post(f"{BASE}/leads/{other['id']}/after-call", json={"result": "spoke", "next_step": "demo", "when": at})
    assert r.json()["stage"] == "discussion" and r.json()["next_followup"]["step"] == "demo"


def test_a_past_demo_asks_how_it_went_and_feedback_moves_to_decision(client, db_session):
    from app.models.sales import SalesDailyPick, SalesAppointment
    _sales(client, db_session)
    lead = client.post(f"{BASE}/leads", json={"company": "Professional Impex", "phone": "9840000201"}).json()
    at = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    client.post(f"{BASE}/leads/{lead['id']}/after-call", json={"result": "spoke", "next_step": "demo",
                                                              "demo": {"at": at, "demo_type": "in_person"}})
    assert client.get(f"{BASE}/today").json()["demo_results"] == []
    a = db_session.query(SalesAppointment).filter_by(lead_id=lead["id"]).one()
    a.at = datetime.now(timezone.utc) - timedelta(hours=3)
    db_session.commit()
    t = client.get(f"{BASE}/today").json()
    assert [d["company"] for d in t["demo_results"]] == ["Professional Impex"] and t["counts"]["demo_results"] == 1

    r = client.patch(f"{BASE}/demos/{a.id}", json={
        "action": "feedback", "outcome": "very_interested", "feedback": "Whole team impressed",
        "needs": ["proposal", "md_approval"], "decider": "P.V. Nagaraj (MD)",
        "next": {"step": "proposal", "due_at": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()}})
    assert r.status_code == 200, r.text
    assert "Needs: Price / proposal, MD approval" in r.json()["outcome_note"]
    full = client.get(f"{BASE}/leads/{lead['id']}").json()
    assert full["stage"] == "decision_pending" and full["decision_maker"] == "P.V. Nagaraj (MD)"
    assert full["next_step_type"] == "proposal" and full["next_followup"]["kind"] == "email"
    assert client.get(f"{BASE}/today").json()["demo_results"] == []
    bad = client.patch(f"{BASE}/demos/{a.id}", json={"action": "feedback", "outcome": "interested", "needs": ["coffee"]})
    assert bad.status_code == 400


def test_hand_over_to_support_makes_one_customer_a_ticket_and_won_reuses_it(client, db_session, monkeypatch):
    from app.core import support_app
    from app.models.sales import SalesDailyPick, SalesCustomer
    from app.models.support_item import SupportItem
    pushed = []
    monkeypatch.setattr(support_app, "push_to_users_later", lambda ids, title, body, data=None: pushed.append((ids, title, body)))
    _sales(client, db_session)
    lead = client.post(f"{BASE}/leads", json={"company": "Ryan Logitech Pvt Ltd", "phone": "9840000301"}).json()

    r = client.post(f"{BASE}/leads/{lead['id']}/stage", json={"stage": "implementation_pending"})
    assert r.status_code == 400 and "Hand over" in r.json()["detail"]
    body = {"price_page": 2.5, "start_date": "2027-01-05", "streams": ["Air Import", "Sea Import"], "erp": "Live IMPEX",
            "jobs_month": 150, "setup_contact": "Elango", "setup_phone": "8754571166", "notes": "Air Import live first"}
    assert client.post(f"{BASE}/leads/{lead['id']}/handover", json={**body, "setup_contact": ""}).status_code == 400
    r = client.post(f"{BASE}/leads/{lead['id']}/handover", json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["stage"] == "implementation_pending" and out["customer"]["setup_contact"] == "Elango"
    assert out["customer"]["est_revenue"] == 150 * 10 * 2.5 and out["next_followup"] is None
    item = db_session.query(SupportItem).one()
    assert item.title == "Set up new customer: Ryan Logitech Pvt Ltd" and "Elango - 8754571166" in item.details
    assert pushed and pushed[0][0] is None and pushed[0][1] == "New customer to set up"
    assert client.post(f"{BASE}/leads/{lead['id']}/handover", json=body).status_code == 409
    assert client.post(f"{BASE}/leads/{lead['id']}/stage", json={"stage": "decision_pending"}).status_code == 200
    assert client.post(f"{BASE}/leads/{lead['id']}/stage", json={"stage": "implementation_pending"}).status_code == 200

    # Won later: the same record, with the deal
    r = client.post(f"{BASE}/leads/{lead['id']}/won", json={"plan": "annual", "platform_fee": 5000, "price_page": 2.5,
                                                            "start_date": "2027-01-05", "streams": ["Air Import"]})
    assert r.status_code == 200, r.text
    assert db_session.query(SalesCustomer).filter_by(lead_id=lead["id"]).count() == 1
    c = db_session.query(SalesCustomer).filter_by(lead_id=lead["id"]).one()
    db_session.refresh(c)
    assert c.plan == "annual" and float(c.platform_fee) == 5000 and c.setup_contact == "Elango"


def test_week_targets_count_stage_changes_and_hint_what_to_do(client, db_session):
    u = _sales(client, db_session)
    a = client.post(f"{BASE}/leads", json={"company": "Indo Overseas", "phone": "9840000401"}).json()
    b = client.post(f"{BASE}/leads", json={"company": "V Unit Logistics", "phone": "9840000402"}).json()
    for lid in (a["id"], b["id"]):
        client.post(f"{BASE}/leads/{lid}/after-call", json={"result": "spoke", "next_step": "send_details", "when": _soon()})
    w = client.get(f"{BASE}/me/week").json()
    assert w["targets"]["calls"] == {"done": 2, "target": 50}
    assert w["targets"]["discussions"]["done"] == 2 and w["targets"]["demos"] == {"done": 0, "target": 4}
    assert w["hint"]["action"] == "book_demo" and {x["company"] for x in w["hint"]["leads"]} == {"Indo Overseas", "V Unit Logistics"}
    assert "said \"send details\"" in w["hint"]["text"]
    # a lead moved back and forward again still counts once
    client.post(f"{BASE}/leads/{a['id']}/stage", json={"stage": "new"})
    client.post(f"{BASE}/leads/{a['id']}/stage", json={"stage": "discussion"})
    assert client.get(f"{BASE}/me/week").json()["targets"]["discussions"]["done"] == 2
    t = client.get(f"{BASE}/today").json()
    assert set(t["week"]) == {"discussions", "demos", "decisions"}
    from app.models.sales import SalesDailyPick, SalesTarget
    db_session.add(SalesTarget(user_id=u.id, demos=1))
    db_session.commit()
    assert client.get(f"{BASE}/me/week").json()["targets"]["demos"]["target"] == 1


def test_stuck_leads_are_flagged_in_every_stage(client, db_session):
    from app.models.sales import SalesDailyPick, SalesAppointment
    _sales(client, db_session)
    a = client.post(f"{BASE}/leads", json={"company": "Indo Overseas", "phone": "9840000501"}).json()
    b = client.post(f"{BASE}/leads", json={"company": "V Unit Logistics", "phone": "9840000502"}).json()
    client.post(f"{BASE}/leads/{a['id']}/after-call", json={"result": "spoke", "next_step": "call",
                                                           "when": (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()})
    client.post(f"{BASE}/leads/{b['id']}/after-call", json={"result": "spoke", "next_step": "demo",
                                                           "demo": {"at": _soon(), "demo_type": "online"}})
    la = db_session.get(SalesLead, a["id"])
    la.stage_at = datetime.now(timezone.utc) - timedelta(days=12)
    demo = db_session.query(SalesAppointment).filter_by(lead_id=b["id"]).one()
    demo.at = datetime.now(timezone.utc) - timedelta(days=2)
    db_session.commit()
    p = {st["stage"]: st for st in client.get(f"{BASE}/pipeline").json()["stages"]}
    assert p["discussion"]["leads"][0]["stuck"] == {"text": "12 days, no demo booked", "action": "book_demo"}
    s = p["demo_scheduled"]["leads"][0]["stuck"]
    assert s["action"] == "demo_result" and s["demo"]["id"] == demo.id and p["demo_scheduled"]["stuck"] == 1
    t = client.get(f"{BASE}/today").json()
    assert [r["company"] for r in t["stuck"]] == ["Indo Overseas"] and t["counts"]["stuck"] == 1
    assert [d["company"] for d in t["demo_results"]] == ["V Unit Logistics"]


def test_outreach_asks_jobs_a_month_and_dashboard_counts_the_day(client, db_session):
    """2026-12-23 five-tab app: the after-call sheet saves jobs a month; Today's done_today counts my day;
    the customers list says the stage (Success: Implementation Pending vs Won)."""
    ids = _new_leads(db_session, 2)
    _sales(client, db_session)
    r = client.post(f"{BASE}/leads/{ids[0]}/after-call",
                    json={"result": "spoke", "next_step": "call", "when": _soon(), "jobs_month": 450})
    assert r.status_code == 200, r.text
    assert db_session.get(SalesLead, ids[0]).jobs_month == 450
    bad = client.post(f"{BASE}/leads/{ids[1]}/after-call",
                      json={"result": "spoke", "next_step": "call", "when": _soon(), "jobs_month": 0})
    assert bad.status_code == 400
    assert db_session.get(SalesLead, ids[1]).last_contact_at is None          # nothing saved
    client.post(f"{BASE}/leads/{ids[1]}/after-call", json={"result": "no_answer", "next_step": "call", "when": _soon()})

    day = client.get(f"{BASE}/today").json()["done_today"]
    assert day == {"calls": 2, "connected": 1, "demos": 0, "conversions": 0}

    for k in ("discussion", "demo_scheduled", "decision_pending"):
        client.post(f"{BASE}/leads/{ids[0]}/stage", json={"stage": k})
    h = client.post(f"{BASE}/leads/{ids[0]}/handover", json={
        "platform_fee": 25000, "price_page": 3, "jobs_month": 450, "start_date": (datetime.now(timezone.utc) + timedelta(days=9)).date().isoformat(),
        "erp": "Live IMPEX", "streams": ["Air Import"], "setup_contact": "Ravi", "setup_phone": "9840000000"})
    assert h.status_code == 200, h.text
    cust = client.get(f"{BASE}/customers").json()["customers"]
    assert [c["stage"] for c in cust] == ["implementation_pending"]
    assert client.get(f"{BASE}/today").json()["done_today"]["conversions"] == 1


def test_outreach_hands_out_only_leads_that_can_be_called(client, db_session):
    """28 Dec 2026, the phone's simple Outreach: 20 a day unless changed; no lead without a mobile, and a wrong
    number is not handed out again on another day."""
    ids = _new_leads(db_session, 24)
    db_session.get(SalesLead, ids[0]).phone = ""
    db_session.commit()
    _sales(client, db_session)
    t = client.get(f"{BASE}/today").json()
    assert t["new_batch"] == {"done": 0, "target": 20} and len(t["new_leads"]) == 20
    assert ids[0] not in {l["id"] for l in t["new_leads"]}
    wrong = t["new_leads"][0]["id"]
    r = client.post(f"{BASE}/leads/{wrong}/after-call", json={"result": "wrong_number", "no_next_reason": "Wrong number"})
    assert r.status_code == 200, r.text
    t = client.get(f"{BASE}/today").json()
    assert t["done_today"]["calls"] == 1 and wrong not in {l["id"] for l in t["new_leads"]}
    db_session.query(SalesDailyPick).delete()                 # the next day: a fresh batch
    db_session.commit()
    client.put(f"{BASE}/me/goal", json={"daily_new": 50})
    assert wrong not in {l["id"] for l in client.get(f"{BASE}/today").json()["new_leads"]}
