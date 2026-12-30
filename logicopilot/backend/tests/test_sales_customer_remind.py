"""The customer's WhatsApp reminder an hour before a demo (core/sales_customer_remind.py)."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.core import sales_customer_remind as cr, sales_push, wa_cloud
from app.models.sales import SalesAppointment, SalesLead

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
                            "remind": {"name": "Ram", "phone": "98400 00000"}, **k})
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
