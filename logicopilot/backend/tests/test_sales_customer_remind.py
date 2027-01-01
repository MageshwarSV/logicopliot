"""The customer's WhatsApp reminder an hour before a demo (core/sales_customer_remind.py)."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.core import sales_customer_remind as cr, sales_push, wa_cloud
from app.models.sales import SalesAppointment, SalesContact, SalesLead

AT = datetime(2026, 12, 31, 9, 30, tzinfo=timezone.utc)      # Thursday 3:00 PM IST


@pytest.fixture
def out(monkeypatch):
    got = SimpleNamespace(sent=[], told=[], fail=False)

    def send(db, *, to, template, components, **k):
        if got.fail:
            raise wa_cloud.WaCloudBlocked("not a test number")
        got.sent.append((to, template, [p["text"] for p in components[0]["parameters"]]))
        return SimpleNamespace(status="accepted")
    monkeypatch.setattr(wa_cloud, "send_template", send)
    monkeypatch.setattr(sales_push, "notify", lambda db, ids, title, body, *a, **k: got.told.append((ids, title, body)) or 1)
    return got


def _demo(db, **k):
    lead = SalesLead(company="Sun Cargo", stage="demo_scheduled")
    db.add(lead)
    db.flush()
    a = SalesAppointment(**{"lead_id": lead.id, "at": AT, "with_id": "giver", "booked_by_id": "booker", "place": "https://meet.google.com/abc",
                            "remind": [{"name": "Ram", "phone": "98400 00000"}], **k})
    db.add(a)
    db.commit()
    return a


def test_sent_once_an_hour_before_with_viswa_to_call(db_session, out):
    _demo(db_session)
    _demo(db_session, demo_type="in_person", place="")
    _demo(db_session, remind=None)
    _demo(db_session, status="cancelled")
    assert cr.send_due(db_session, AT - timedelta(minutes=90)) == 0
    assert cr.send_due(db_session, AT - timedelta(minutes=60)) == 2
    assert sorted(out.sent, key=lambda x: x[1]) == [
        ("919840000000", "cargora_ai_demo_office", ["Ram", "Thursday, 31 Dec", "3:00 PM", "Viswa"]),
        ("919840000000", "cargora_ai_demo_online", ["Ram", "Thursday, 31 Dec", "3:00 PM", "https://meet.google.com/abc", "Viswa"])]
    assert cr.send_due(db_session, AT - timedelta(minutes=55)) == 0 and len(out.sent) == 2 and not out.told


def test_too_late_to_say_one_hour(db_session, out):
    _demo(db_session)
    assert cr.send_due(db_session, AT - timedelta(minutes=40)) == 0 and not out.sent


def test_the_team_is_told_when_it_cannot_go(db_session, out):
    _demo(db_session, place="")
    assert cr.send_due(db_session, AT - timedelta(minutes=60)) == 0
    out.fail = True
    _demo(db_session)
    assert cr.send_due(db_session, AT - timedelta(minutes=60)) == 0
    assert [t[1] for t in out.told] == ["Customer not reminded - please call"] * 2 and out.told[0][0] == ["giver", "booker"]
    assert "no meeting link" in out.told[0][2]


def test_who_joins_every_demo_is_reminded_of_every_demo(db_session, out):
    from app.core.system_settings import get_system_settings
    get_system_settings(db_session).sales_config = {"join_name": "Divya", "join_phone": "98400 00009"}
    db_session.commit()
    _demo(db_session, remind=None, with_name="Senthil")
    _demo(db_session, remind=None, demo_type="in_person", place="")
    assert cr.send_due(db_session, AT - timedelta(hours=7)) == 0                       # 8 AM
    assert cr.send_due(db_session, AT - timedelta(hours=6)) == 1                       # 9 AM: the day in one message
    assert cr.send_due(db_session, AT - timedelta(hours=5)) == 0
    assert out.sent.pop() == ("919840000009", "cargora_ai_demo_team_day",
                              ["Divya", "Thursday, 31 Dec", "2", "3:00 PM Sun Cargo (online); 3:00 PM Sun Cargo (at their office)"])
    assert cr.send_due(db_session, AT - timedelta(minutes=60)) == 2 and cr.send_due(db_session, AT - timedelta(minutes=55)) == 0
    assert sorted(x[2][-2:] for x in out.sent) == [["Senthil", "https://meet.google.com/abc"], ["the team", "At their office"]]
    assert {(x[0], x[1], *x[2][:4]) for x in out.sent} == {("919840000009", "cargora_ai_demo_team", "Divya", "Sun Cargo", "Thursday, 31 Dec", "3:00 PM")}
    out.fail = True
    _demo(db_session, remind=None)
    assert cr.send_due(db_session, AT - timedelta(minutes=58)) == 0 and out.told[-1][1] == "Divya not reminded - please tell them"


def test_each_chosen_person_gets_their_own_and_the_first_form_still_goes(db_session, out):
    _demo(db_session, remind=[{"name": "Ram", "phone": "98400 00001"}, {"name": "Priya", "phone": "+91 98400 00002"}])
    assert cr.send_due(db_session, AT - timedelta(minutes=60)) == 2 and cr.send_due(db_session, AT - timedelta(minutes=55)) == 0
    assert [(x[0], x[2][0]) for x in out.sent] == [("919840000001", "Ram"), ("919840000002", "Priya")]
    _demo(db_session, remind={"name": "Old", "phone": "98400 00003"})
    assert cr.send_due(db_session, AT - timedelta(minutes=60)) == 1 and out.sent[-1][2][0] == "Old"


def test_the_leads_people_once_each_with_two_in_the_phone_field(db_session):
    lead = SalesLead(company="Two", contact_name="Kumar / Ram", contact_role="MD", phone="98400 00001 / 9840000002", alt_phone="")
    db_session.add(lead)
    db_session.flush()
    db_session.add(SalesContact(lead_id=lead.id, name="Ram", role="Operations", phone="+91 98400 00002"))
    db_session.add(SalesContact(lead_id=lead.id, name="No number"))
    db_session.commit()
    assert [(p["name"], p["role"], p["phone"]) for p in cr.people(db_session, lead)] == [
        ("Ram", "Operations", "+91 98400 00002"), ("Kumar", "MD", "98400 00001")]


def test_told_once_when_booked(db_session, out):
    soon = datetime.now(timezone.utc) + timedelta(days=3)
    a = _demo(db_session, at=soon, demo_type="in_person", place="")
    assert cr.send_booked(db_session, a.id) == 1 and cr.send_booked(db_session, a.id) == 0
    assert out.sent[0][:2] == ("919840000000", "cargora_ai_demo_booked_office") and out.sent[0][2][0] == "Ram" and out.sent[0][2][-1] == "Viswa"
    b = _demo(db_session, at=soon)
    assert cr.send_booked(db_session, b.id) == 1 and out.sent[-1][1] == "cargora_ai_demo_booked_online"
    assert cr.send_due(db_session, soon - timedelta(minutes=60)) == 2          # the reminders still go
    for k in ({"remind": None}, {"status": "cancelled"}, {"at": datetime.now(timezone.utc) - timedelta(hours=1)}):
        assert cr.send_booked(db_session, _demo(db_session, **{"at": soon, **k}).id) == 0
    assert not out.told
    out.fail = True
    assert cr.send_booked(db_session, _demo(db_session, at=soon).id) == 0
    assert out.told[0][1] == "Booking WhatsApp not sent - please tell the customer"
