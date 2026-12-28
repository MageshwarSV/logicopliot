"""2026-12-22: the phone app's after-call sheet - what happened + the next step in one save; a lead is never
left without a next step; last contact / no-answer count; WhatsApp suggested after 3 calls with no answer."""
from datetime import datetime, timedelta, timezone

from app.models.sales import SalesActivity, SalesErp, SalesFollowUp, SalesLead
from tests.test_sales import _sales

BASE = "/api/v1/sales"


def _lead(client, **extra):
    r = client.post(f"{BASE}/leads", json={"company": "Alpha Clearing", "phone": "9840000001", **extra})
    assert r.status_code == 200, r.text
    return r.json()


def _soon(days=1):
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def test_spoke_sets_next_step_closes_the_due_call_and_last_contact(client, db_session):
    _sales(client, db_session)
    lead = _lead(client)                                   # a first call today, due now
    r = client.post(f"{BASE}/leads/{lead['id']}/after-call",
                    json={"result": "spoke", "next_step": "demo", "when": _soon(3), "note": "MD wants a demo", "seconds": 160})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["next_step_type"] == "demo" and out["next_step_at"] and out["last_contact_at"]
    assert out["stage"] == "discussion" and out["no_answer_count"] == 0 and out["suggest_whatsapp"] is False
    fus = db_session.query(SalesFollowUp).filter_by(lead_id=lead["id"]).all()
    assert sorted(f.status for f in fus) == ["done", "open"]
    nxt = next(f for f in fus if f.status == "open")
    assert (nxt.kind, nxt.step) == ("meeting", "demo")
    act = db_session.query(SalesActivity).filter_by(lead_id=lead["id"], kind="call").one()
    assert act.outcome == "Spoke (2m 40s)" and act.note == "MD wants a demo"
    client.post(f"{BASE}/leads/{lead['id']}/after-call", json={"result": "busy", "next_step": "call", "when": _soon(1)})
    db_session.expire_all()
    fus = db_session.query(SalesFollowUp).filter_by(lead_id=lead["id"]).all()
    assert sorted(f.status for f in fus) == ["cancelled", "done", "open"]          # the demo was replaced, not doubled


def test_a_next_step_is_required(client, db_session):
    _sales(client, db_session)
    lead = _lead(client)
    url = f"{BASE}/leads/{lead['id']}/after-call"
    assert client.post(url, json={"result": "spoke"}).status_code == 400
    assert client.post(url, json={"result": "spoke", "next_step": "call"}).status_code == 400        # no "when"
    assert client.post(url, json={"result": "maybe", "next_step": "call", "when": _soon()}).status_code == 400
    assert client.post(url, json={"result": "spoke", "no_next_reason": "x"}).status_code == 400       # only when it ends
    r = client.post(url, json={"result": "not_interested", "no_next_reason": "Has his own team"})
    assert r.status_code == 200 and r.json()["no_followup_reason"] == "Has his own team" and r.json()["next_step_type"] == ""


def test_three_no_answers_suggest_whatsapp_and_a_talk_resets(client, db_session):
    _sales(client, db_session)
    lead = _lead(client)
    url = f"{BASE}/leads/{lead['id']}/after-call"
    for i in range(3):
        r = client.post(url, json={"result": "no_answer", "next_step": "call", "when": _soon()})
        assert r.status_code == 200
    assert r.json()["no_answer_count"] == 3 and r.json()["suggest_whatsapp"] is True
    assert r.json()["last_contact_at"] is None and r.json()["stage"] == "new"          # no answer is not contact
    r = client.post(url, json={"result": "spoke", "next_step": "send_details", "when": _soon()})
    assert r.json()["no_answer_count"] == 0 and r.json()["next_step_type"] == "send_details"


def test_unknown_erp_is_asked_and_filed(client, db_session):
    db_session.add(SalesErp(name="Live IMPEX", aliases=["Logi-Sys"], fit="ready"))
    db_session.commit()
    _sales(client, db_session)
    lead = _lead(client)
    r = client.post(f"{BASE}/leads/{lead['id']}/after-call",
                    json={"result": "spoke", "next_step": "call", "when": _soon(), "erp": "logi-sys"})
    assert (r.json()["erp"], r.json()["erp_fit"]) == ("Live IMPEX", "ready")


def test_add_lead_with_its_first_next_step(client, db_session):
    _sales(client, db_session)
    lead = _lead(client, next_step_type="meeting", next_step_at=_soon(2))
    assert lead["next_step_type"] == "meeting"
    f = db_session.query(SalesFollowUp).filter_by(lead_id=lead["id"]).one()
    assert (f.kind, f.step, f.note) == ("meeting", "meeting", "Meeting")
    other = client.post(f"{BASE}/leads", json={"company": "Beta Shipping", "phone": "9840000002"}).json()
    assert other["next_step_type"] == "call"                                   # the website: a first call today
    assert client.post(f"{BASE}/leads", json={"company": "Gamma", "phone": "9840000003", "next_step_type": "demo"}).status_code == 400
    assert db_session.query(SalesLead).count() == 2


def test_other_kinds_log_with_the_same_next_step_rule(client, db_session):
    _sales(client, db_session)
    lead = _lead(client)
    url = f"{BASE}/leads/{lead['id']}/after-call"
    r = client.post(url, json={"kind": "note", "note": "Heard they use Logi-Sys", "next_step": "call", "when": _soon()})
    assert r.status_code == 200 and r.json()["last_contact_at"] is None and r.json()["stage"] == "new"
    r = client.post(url, json={"kind": "whatsapp", "note": "Sent the brochure", "next_step": "call", "when": _soon(2)})
    assert r.json()["last_contact_at"] and r.json()["stage"] == "new" and r.json()["suggest_whatsapp"] is False
    kinds = {a.kind for a in db_session.query(SalesActivity).filter_by(lead_id=lead["id"]).all()}
    assert {"note", "whatsapp"} <= kinds
    assert client.post(url, json={"kind": "fax", "next_step": "call", "when": _soon()}).status_code == 400
    assert client.post(url, json={"kind": "meeting"}).status_code == 400


def test_ringing_not_picked_and_the_old_no_answer_are_both_not_connected(client, db_session):
    """28 Dec 2026: "No answer" is called "Ringing – Not Picked"; older calls keep the old name and count the same."""
    from app.models.sales import SalesActivity
    _sales(client, db_session)
    lead = _lead(client)
    url = f"{BASE}/leads/{lead['id']}/after-call"
    r = client.post(url, json={"result": "no_answer", "next_step": "call", "when": _soon(), "seconds": 655})
    assert any(a["outcome"] == "Ringing – Not Picked (10m 55s)" for a in r.json()["activities"])
    client.post(url, json={"result": "no_answer", "next_step": "call", "when": _soon()})
    old = db_session.query(SalesActivity).filter(SalesActivity.outcome == "Ringing – Not Picked").one()
    old.outcome = "No answer"
    db_session.commit()
    client.post(url, json={"result": "spoke", "next_step": "call", "when": _soon()})
    week, tiles = client.get(f"{BASE}/me/week").json(), client.get(f"{BASE}/home").json()["tiles"]
    assert (week["calls"], week["connected"]) == (3, 1) and (tiles["calls"], tiles["connected"]) == (3, 1)
