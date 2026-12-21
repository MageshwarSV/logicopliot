"""2026-12-22: the website's bulk bar and Home's "Plan first calls" (POST /sales/leads/bulk), and the Leads
"Due today" / "No next step" views (due=today / none)."""
from datetime import datetime

from app.models.sales import SalesFollowUp, SalesLead
from tests.test_sales import _sales, _soon

BASE = "/api/v1/sales"


def _leads(client, n, start=81):
    return [client.post(f"{BASE}/leads", json={"company": f"Broker {i}", "phone": f"98400000{start + i:02d}"}).json()["id"]
            for i in range(n)]


def test_plan_first_calls_spreads_per_working_day(client, db_session):
    _sales(client, db_session, level="admin")
    ids = _leads(client, 5)
    r = client.post(f"{BASE}/leads/bulk", json={"ids": ids, "next": {"step": "call", "start": "2026-12-26", "per_day": 2,
                                                                       "time": "10:30"}}).json()
    assert r["planned"] == 5
    days = [f.due_at for f in db_session.query(SalesFollowUp).filter(SalesFollowUp.status == "open").order_by(SalesFollowUp.due_at)]
    # Sat 26 Dec x2, (Sunday skipped) Mon 28 x2, Tue 29 x1
    assert [d.strftime("%d") for d in days] == ["26", "26", "28", "28", "29"]
    assert all(db_session.get(SalesLead, i).next_step_type == "call" for i in ids)


def test_one_next_step_replaces_the_open_ones(client, db_session):
    _sales(client, db_session, level="admin")
    [lid] = _leads(client, 1)
    client.post(f"{BASE}/leads/{lid}/followups", json={"kind": "call", "due_at": _soon(2)})
    client.post(f"{BASE}/leads/bulk", json={"ids": [lid], "next": {"step": "demo", "due_at": _soon(5)}})
    open_ = db_session.query(SalesFollowUp).filter(SalesFollowUp.lead_id == lid, SalesFollowUp.status == "open").all()
    assert len(open_) == 1 and open_[0].step == "demo"


def test_owner_stage_and_send_to_my_phone(client, db_session):
    boss = _sales(client, db_session, email="senthil@x.com", name="Senthil", level="admin")
    viswa = _sales(client, db_session, email="viswa@x.com", name="Viswa")
    client.post("/api/v1/auth/logout")
    from tests.test_sales import _as
    _as(client, "senthil@x.com")
    ids = _leads(client, 3)
    r = client.post(f"{BASE}/leads/bulk", json={"ids": ids, "owner_id": viswa.id, "stage": "discussion"}).json()
    assert (r["assigned"], r["moved"]) == (3, 3)
    assert {db_session.get(SalesLead, i).owner_name for i in ids} == {"Viswa"}
    r = client.post(f"{BASE}/leads/bulk", json={"ids": ids[:2], "to_phone": True}).json()
    assert r["to_phone"] == 2
    mine = client.get(f"{BASE}/today").json()
    assert len(mine["due"]) >= 2
    assert client.post(f"{BASE}/leads/bulk", json={"ids": ids, "stage": "won"}).status_code == 400
    assert boss.id


def test_an_executive_cannot_reassign(client, db_session):
    _sales(client, db_session)
    ids = _leads(client, 1)
    other = _sales(client, db_session, email="o@x.com", name="O")
    from tests.test_sales import _as
    _as(client, "visha@axiora-sales.com")
    assert client.post(f"{BASE}/leads/bulk", json={"ids": ids, "owner_id": other.id}).status_code == 403


def test_due_today_and_no_next_step_views(client, db_session):
    _sales(client, db_session, level="admin")
    a, b, c = _leads(client, 3)          # added by hand: each gets a "First call" today
    client.post(f"{BASE}/leads/bulk", json={"ids": [b], "next": {"step": "call", "due_at": _soon(4)}})
    for f in db_session.query(SalesFollowUp).filter(SalesFollowUp.lead_id == c).all():
        f.status = "cancelled"               # as an imported lead: nothing planned
    lead = db_session.get(SalesLead, c)
    lead.next_action_at = None
    db_session.commit()
    assert datetime.now()
    names = lambda q: {x["id"] for x in client.get(f"{BASE}/leads?{q}").json()["leads"]}
    assert names("due=today") == {a}
    assert names("due=none") == {c}


def test_view_counts(client, db_session):
    _sales(client, db_session, level="admin")
    _leads(client, 2)
    v = client.get(f"{BASE}/leads").json()["views"]
    assert v["all"] == 2 and v["due"] == 2 and v["never"] == 2 and v["best"] == 0
