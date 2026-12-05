"""2026-12-05: the phone Focus - hot and referred leads only, one big button per step
(book demo -> owner said yes -> won), only the chosen people mark Won, the goal counts wins in its dates."""
from datetime import datetime, timedelta, timezone

from app.core import sales_goal
from app.models.sales import SalesLead
from app.models.user import SALES, SUPER_ADMIN
from tests.conftest import login, make_user


def _as(client, email):
    client.post("/api/v1/auth/logout")
    login(client, email)


def test_focus_queue_steps_and_who_marks_won(client, db_session):
    senthil = make_user(db_session, role=SALES, email="senthil-s@x.com", full_name="Senthil")
    make_user(db_session, role=SALES, email="pandian-f@x.com", full_name="Pandian")
    make_user(db_session, role=SUPER_ADMIN, email="sa-focus@x.com", full_name="Admin")
    _as(client, "pandian-f@x.com")

    ref = client.post("/api/v1/sales/leads", json={"company": "Referral Co", "phone": "9000001001", "contact_name": "Kumar",
                                                 "referred_by": "Pandian"}).json()
    hot = client.post("/api/v1/sales/leads", json={"company": "Hot Co", "phone": "9000001002", "interest": "hot"}).json()
    cold = client.post("/api/v1/sales/leads", json={"company": "Cold Co", "phone": "9000001003"}).json()
    assert ref["focus"] and ref["source"] == "referral" and hot["focus"] and not cold["focus"]
    assert ref["step"] == "hot"

    q = client.get("/api/v1/sales/focus").json()
    assert [x["company"] for x in q["leads"]] == ["Referral Co", "Hot Co"]       # referral before hot; cold not shown
    assert q["can_mark_won"] is False and q["won_by_names"] == "the Super Admin"

    # anyone can switch focus
    assert client.patch(f"/api/v1/sales/leads/{cold['id']}", json={"focus": True}).json()["focus"] is True
    client.patch(f"/api/v1/sales/leads/{cold['id']}", json={"focus": False})

    # book demo -> Demo step, it jumps ahead of the referral
    assert client.post(f"/api/v1/sales/leads/{hot['id']}/next", json={"action": "demo"}).status_code == 400   # when?
    at = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    out = client.post(f"/api/v1/sales/leads/{hot['id']}/next", json={"action": "demo", "at": at, "place": "Parrys"}).json()
    assert out["step"] == "demo"
    q = client.get("/api/v1/sales/focus").json()
    assert q["leads"][0]["company"] == "Hot Co" and q["leads"][0]["demo"]["place"] == "Parrys"

    # owner said yes -> Confirm (always first after today's demos)
    out = client.post(f"/api/v1/sales/leads/{hot['id']}/next", json={"action": "confirm", "note": "price ok"}).json()
    assert out["step"] == "confirm" and out["stage"] == "pilot"
    assert client.get("/api/v1/sales/focus").json()["leads"][0]["company"] == "Hot Co"

    # Pandian cannot mark Won; the Super Admin picks Senthil as the only one who can
    r = client.post(f"/api/v1/sales/leads/{hot['id']}/next", json={"action": "won"})
    assert r.status_code == 403 and "Super Admin" in r.json()["detail"]
    _as(client, "sa-focus@x.com")
    g = client.get("/api/v1/sales/goal").json()
    r = client.put("/api/v1/sales/goal", json={"target": 10, "start_date": g["start_date"], "end_date": g["end_date"],
                                                "won_by": [senthil.id]})
    assert r.status_code == 200 and r.json()["won_by_names"] == "Senthil"
    assert client.post(f"/api/v1/sales/leads/{hot['id']}/next", json={"action": "won"}).status_code == 403   # admin not listed now
    _as(client, "pandian-f@x.com")
    assert client.put("/api/v1/sales/goal", json={"target": 5, "start_date": g["start_date"], "end_date": g["end_date"]}).status_code == 403
    _as(client, "senthil-s@x.com")
    out = client.post(f"/api/v1/sales/leads/{hot['id']}/next", json={"action": "won", "note": "signed"}).json()
    assert out["stage"] == "won" and not out["focus"]

    g = client.get("/api/v1/sales/goal").json()
    assert g["won"] == 1 and g["target"] == 10 and g["can_mark_won"] and g["steps"]["hot"] == 1
    assert g["referrers"] == [{"name": "Pandian", "referred": 1, "won": 0}]
    assert [x["company"] for x in client.get("/api/v1/sales/focus").json()["leads"]] == ["Referral Co"]


def test_a_win_outside_the_goal_dates_does_not_count(db_session):
    goal = sales_goal.get_goal(db_session)
    goal.start_date = datetime(2026, 12, 7).date()
    goal.end_date = datetime(2027, 1, 6).date()
    db_session.add_all([SalesLead(company="In", stage="won", won_at=datetime(2026, 12, 20, 6, tzinfo=timezone.utc)),
                        SalesLead(company="Before", stage="won", won_at=datetime(2026, 12, 6, 6, tzinfo=timezone.utc)),
                        SalesLead(company="Last day IST", stage="won", won_at=datetime(2027, 1, 6, 17, tzinfo=timezone.utc))])
    db_session.commit()
    assert sales_goal.won_in_goal(db_session, goal) == 2


def test_hot_from_a_call_or_edit_goes_to_focus(client, db_session):
    make_user(db_session, role=SALES, email="v-f@x.com")
    login(client, "v-f@x.com")
    lead = client.post("/api/v1/sales/leads", json={"company": "Warm Co", "phone": "9000001009"}).json()
    assert not lead["focus"]
    assert client.patch(f"/api/v1/sales/leads/{lead['id']}", json={"interest": "hot"}).json()["focus"] is True
