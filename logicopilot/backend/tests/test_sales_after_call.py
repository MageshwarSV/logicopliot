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
    assert r.json()["last_contact_at"] is None and r.json()["stage"] == "trying"       # no answer is not contact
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


def test_trying_called_but_not_reached(client, db_session):
    """30 Dec 2026: New = never called. Ringing / busy: Trying, one attempt each; a wrong number is no attempt; a talk: Discussion."""
    _sales(client, db_session)
    lead = _lead(client)
    url = f"{BASE}/leads/{lead['id']}/after-call"
    r = client.post(url, json={"result": "wrong_number", "next_step": "call", "when": _soon()}).json()
    assert (r["stage"], r["no_answer_count"]) == ("trying", 0)
    r = client.post(url, json={"result": "busy", "next_step": "call", "when": _soon()}).json()
    assert (r["stage"], r["no_answer_count"], r["last_contact_at"], r["suggest_whatsapp"]) == ("trying", 1, None, False)
    client.post(url, json={"result": "no_answer", "next_step": "call", "when": _soon()})
    r = client.post(url, json={"result": "busy", "next_step": "call", "when": _soon()}).json()
    assert (r["no_answer_count"], r["suggest_whatsapp"]) == (3, True)
    r = client.post(url, json={"kind": "whatsapp", "note": "Sent the brochure", "next_step": "wait", "when": _soon()}).json()
    assert (r["stage"], r["no_answer_count"]) == ("trying", 3)                  # sent, not talked
    pipe = {x["stage"]: x["count"] for x in client.get(f"{BASE}/pipeline").json()["stages"]}
    assert pipe["trying"] == 1 and client.get(f"{BASE}/home").json()["pipeline"]["trying"] == 1
    r = client.post(url, json={"result": "spoke", "next_step": "call", "when": _soon()}).json()
    assert (r["stage"], r["no_answer_count"]) == ("discussion", 0)
    r = client.post(url, json={"result": "no_answer", "next_step": "call", "when": _soon()}).json()
    assert (r["stage"], r["no_answer_count"]) == ("discussion", 1)              # never pulled back


def test_after_the_third_attempt_on_hold_or_lost(client, db_session):
    _sales(client, db_session)
    a, b = _lead(client), _lead(client, company="Beta Shipping", phone="9840000002")
    r = client.post(f"{BASE}/leads/{a['id']}/after-call", json={"result": "no_answer", "then": "on_hold"})
    assert r.status_code == 400                                                 # a call-back date is a must
    r = client.post(f"{BASE}/leads/{a['id']}/after-call", json={"result": "no_answer", "then": "on_hold", "next_step": "call", "when": _soon(30)}).json()
    assert r["stage"] == "on_hold" and r["next_step_at"]
    r = client.post(f"{BASE}/leads/{a['id']}/after-call", json={"result": "busy", "next_step": "call", "when": _soon(40)}).json()
    assert r["stage"] == "on_hold"                                              # not reached: stays on hold
    r = client.post(f"{BASE}/leads/{b['id']}/after-call", json={"result": "no_answer", "then": "lost"}).json()
    assert (r["stage"], r["lost_reason"], r["next_followup"]) == ("lost", "no_response", None)
    assert client.post(f"{BASE}/leads/{a['id']}/after-call", json={"result": "busy", "then": "won"}).status_code == 400


def test_log_call_and_done_with_a_missed_call_do_not_move_to_discussion(client, db_session):
    _sales(client, db_session)
    a, b = _lead(client), _lead(client, company="Beta Shipping", phone="9840000002")
    r = client.post(f"{BASE}/leads/{a['id']}/activity", json={"kind": "call", "outcome": "no_answer"}).json()
    assert (r["stage"], r["no_answer_count"]) == ("trying", 1)
    r = client.post(f"{BASE}/leads/{a['id']}/activity", json={"kind": "call", "note": "Spoke to Ravi"}).json()
    assert r["stage"] == "discussion"
    fu = b["next_followup"]["id"]
    client.post(f"{BASE}/followups/{fu}/done", json={"outcome": "Ringing \u2013 Not Picked", "no_next_reason": "later"})
    assert client.get(f"{BASE}/leads/{b['id']}").json()["stage"] == "trying"


def test_home_starts_with_discussion_and_demo_pending(client, db_session):
    from app.models.sales import SalesAppointment
    _sales(client, db_session)
    now = datetime.now(timezone.utc)
    ids = [_lead(client, company=n, phone=f"984000001{i}")["id"] for i, n in enumerate(("Late", "Soon", "Over", "Coming", "Nodate"))]
    for lid, st in zip(ids, ("discussion", "discussion", "demo_scheduled", "demo_scheduled", "demo_scheduled")):
        db_session.get(SalesLead, lid).stage = st
    db_session.get(SalesLead, ids[0]).next_action_at = now - timedelta(days=2)
    db_session.get(SalesLead, ids[1]).next_action_at = now + timedelta(days=2)
    db_session.add_all([SalesAppointment(lead_id=ids[2], at=now - timedelta(days=1)), SalesAppointment(lead_id=ids[3], at=now + timedelta(days=1))])
    db_session.commit()
    h = client.get(f"{BASE}/home").json()
    assert h["discussion_pending"]["count"] == 2 and [x["company"] for x in h["discussion_pending"]["leads"]] == ["Late", "Soon"]
    assert [(d["company"], d["over"]) for d in h["demo_pending"]["demos"]] == [("Over", True), ("Coming", False), ("Nodate", False)]


def test_ceo_view_what_needs_a_push_and_the_week_per_person(client, db_session):
    from app.models.sales import SalesAppointment
    _sales(client, db_session)
    now = datetime.now(timezone.utc)
    ids = [_lead(client, company=n, phone=f"984000002{i}")["id"] for i, n in enumerate(("Late", "Nodemo", "Fine", "Fresh", "Nostep"))]
    for lid, st, due in zip(ids, ("decision_pending", "demo_scheduled", "discussion", "new", "decision_pending"), (-3, 2, 2, -3, None)):
        l = db_session.get(SalesLead, lid)
        l.stage, l.stage_at, l.next_action_at = st, now, now + timedelta(days=due) if due else None
    db_session.add_all([SalesAppointment(lead_id=ids[1], at=now - timedelta(days=1)), SalesAppointment(lead_id=ids[2], at=now + timedelta(days=1), with_name="Senthil")])
    db_session.commit()
    client.post(f"{BASE}/leads/{ids[3]}/after-call", json={"result": "busy", "next_step": "call", "when": _soon()})
    c = client.get(f"{BASE}/home").json()["ceo"]
    assert [(a["company"], a["why"]) for a in c["attention"]] == [("Nodemo", "No demo result")]
    assert [(a["company"], a["why"]) for a in c["deciding"]] == [("Late", "3 days late"), ("Nostep", "No next step")]
    assert c["decision_late"] == 1 and [d["company"] for d in c["coming"]] == ["Fine"]
    me = next(p for p in c["people"] if p["name"] == "Visha")
    assert (me["calls"], me["connected"]) == (1, 0)


def test_implementation_steps_and_their_dates(client, db_session):
    from app.models.sales import SalesCustomer
    _sales(client, db_session)
    lid = _lead(client, company="Setting Up Co", phone="9840000771")["id"]
    now = datetime.now(timezone.utc)
    db_session.get(SalesLead, lid).stage = "implementation_pending"
    db_session.add(SalesCustomer(lead_id=lid, company="Setting Up Co", won_at=now, handed_over_at=now))
    db_session.commit()
    c = client.get(f"{BASE}/home").json()["ceo"]["implementation"][0]
    assert c["setup"] == {} and c["onboarding"] == "not_started"
    url = f"{BASE}/customers/{c['id']}"
    day = lambda n: (now + timedelta(days=n)).date().isoformat()  # noqa: E731
    step = lambda s, on: client.patch(url, json={"step": s, "on": on})  # noqa: E731
    assert step("nda", day(-2)).status_code == 400                       # not started yet
    assert step("start", day(3)).status_code == 400                      # in the future
    assert step("start", day(-5)).json()["onboarding"] == "in_progress"
    assert step("nda", day(-9)).status_code == 400                       # before the start
    assert client.patch(url, json={"waiting_for": "NDA from them"}).json()["setup"]["waiting_for"] == "NDA from them"
    assert step("nda", day(-2)).json()["setup"] == {"start": day(-5), "nda": day(-2)}
    assert step("start", None).status_code == 400
    assert step("live", day(-1)).json()["onboarding"] == "live"
    assert step("live", None).json()["onboarding"] == "in_progress"
    assert client.get(f"{BASE}/home").json()["ceo"]["implementation"][0]["setup"]["nda"] == day(-2)


def test_a_rescheduled_demo_or_a_lead_past_demo_is_not_asked_for_a_result(client, db_session):
    from app.models.sales import SalesAppointment
    _sales(client, db_session)
    now = datetime.now(timezone.utc)
    moved, on, only = (_lead(client, company=n, phone=f"984000088{i}")["id"] for i, n in enumerate(("Moved", "Past Demo", "Only One")))
    for lid, stage in ((moved, "demo_scheduled"), (on, "implementation_pending"), (only, "demo_scheduled")):
        db_session.get(SalesLead, lid).stage = stage
    db_session.get(SalesLead, moved).next_action_at = now - timedelta(days=13)      # the old call: the new demo is the next step
    db_session.add_all([SalesAppointment(lead_id=moved, at=now - timedelta(days=13)), SalesAppointment(lead_id=moved, at=now + timedelta(days=1)),
                        SalesAppointment(lead_id=on, at=now - timedelta(days=14)), SalesAppointment(lead_id=only, at=now - timedelta(days=2))])
    db_session.commit()
    h = client.get(f"{BASE}/home").json()
    assert [(d["company"], d["over"]) for d in h["demo_pending"]["demos"]] == [("Only One", True), ("Moved", False)]
    assert [a["why"] for a in h["ceo"]["attention"]] == ["No demo result"]
    up = client.get(f"{BASE}/demos?view=upcoming").json()
    assert [d["company"] for d in up["demos"]] == ["Only One", "Moved"] and up["counts"]["upcoming"] == 2
    # the later demo cancelled: the first one is asked for again
    db_session.query(SalesAppointment).filter(SalesAppointment.lead_id == moved, SalesAppointment.at > now).one().status = "cancelled"
    db_session.commit()
    assert [d["company"] for d in client.get(f"{BASE}/demos?view=upcoming").json()["demos"]] == ["Moved", "Only One"]


def test_the_teams_meeting_link_goes_into_online_demos_and_the_invite_is_noted(client, db_session):
    from app.models.sales import SalesActivity, SalesAppointment
    _sales(client, db_session)
    now = datetime.now(timezone.utc)
    lead = _lead(client, company="Linked", phone="9840000991")["id"]
    old = SalesAppointment(lead_id=lead, at=now + timedelta(days=2))
    office = SalesAppointment(lead_id=lead, at=now + timedelta(days=3), demo_type="in_person")
    db_session.add_all([old, office])
    db_session.commit()
    link = "https://meet.google.com/abc-defg-hij"
    r = client.put(f"{BASE}/meet-link", json={"link": link})
    if r.status_code == 403:                                   # only a Sales admin
        from app.models.sales import SalesMember
        me = client.get(f"{BASE}/me").json()["id"]
        row = db_session.query(SalesMember).filter_by(user_id=me).first()
        if row is None:
            db_session.add(SalesMember(user_id=me, level="admin"))
        else:
            row.level = "admin"
        db_session.commit()
        r = client.put(f"{BASE}/meet-link", json={"link": link})
    assert r.json() == {"meet_link": link, "filled": 1}, r.text
    assert client.put(f"{BASE}/meet-link", json={"link": "javascript:alert(1)"}).status_code == 400
    assert client.get(f"{BASE}/me").json()["meet_link"] == link
    db_session.expire_all()
    assert (old.place, office.place) == (link, "")
    at = (now + timedelta(days=4)).isoformat()
    d = client.post(f"{BASE}/leads/{lead}/demos", json={"at": at}).json()
    assert d["place"] == link
    assert client.post(f"{BASE}/leads/{lead}/demos", json={"at": at, "place": "https://zoom.us/j/1"}).json()["place"] == "https://zoom.us/j/1"
    assert client.post(f"{BASE}/demos/{d['id']}/invite", json={"via": "email", "to": "nobody"}).status_code == 400
    assert client.post(f"{BASE}/demos/{d['id']}/invite", json={"via": "email", "to": "ram@sun.in"}).json()["email"] == "ram@sun.in"
    client.post(f"{BASE}/demos/{d['id']}/invite", json={"via": "whatsapp", "to": "98400 00992"})
    db_session.expire_all()
    row = db_session.get(SalesLead, lead)
    assert row.email == "ram@sun.in" and row.phone.endswith("9840000991")        # the lead's own number stays
    assert db_session.query(SalesActivity).filter(SalesActivity.lead_id == lead, SalesActivity.note.like("Demo invite%")).count() == 2


def test_the_customers_reminder_is_on_only_when_asked_and_needs_a_number(client, db_session):
    _sales(client, db_session)
    lead = _lead(client, company="Remind", phone="9840000771")["id"]
    at = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    book = lambda **k: client.post(f"{BASE}/leads/{lead}/demos", json={"at": at, **k})  # noqa: E731
    assert book().json()["remind"] == []
    assert book(remind=True).status_code == 400
    assert book(remind=True, remind_to=[{"phone": "12"}]).status_code == 400
    assert book(remind=True, remind_to=[{"phone": "98400 00771 / 98400 00772"}]).status_code == 400     # two people's numbers
    ops = {"name": "Priya", "phone": "98400 00772"}
    d = book(remind=True, remind_to=[ops, ops]).json()
    assert d["remind"] == [ops]
    assert [p["name"] for p in client.get(f"{BASE}/leads/{lead}/reminder-people").json()][0] == "Priya"      # kept in the lead's People
    edit = lambda **k: client.patch(f"{BASE}/demos/{d['id']}", json={"action": "edit", "details": {"at": at, **k}}).json()["remind"]  # noqa: E731
    assert edit(note="x") == [ops] and edit(remind=True, remind_to=[ops, {"name": "Ram", "phone": "9840000771"}])[1]["name"] == "Ram"
    assert len(client.get(f"{BASE}/leads/{lead}/reminder-people").json()) == 2 and edit(remind=False) == []
    assert client.get(f"{BASE}/me").json()["contact_name"] == "Viswa"


def test_jobs_a_month_is_one_number_changed_at_any_stage(client, db_session):
    _sales(client, db_session)
    lead = _lead(client, company="Jobs", phone="9840000881")["id"]
    put = lambda n: client.put(f"{BASE}/leads/{lead}/jobs", json={"jobs_month": n})  # noqa: E731
    assert put(200).json() == {"jobs_month": 200} and put(0).status_code == 400
    assert put(7500).json() == {"jobs_month": 7500} and client.get(f"{BASE}/leads/{lead}").json()["jobs_month"] == 7500
    assert client.get(f"{BASE}/jobs").json() == {lead: 7500}


def test_success_lists_only_who_is_a_customer_now(client, db_session):
    from app.models.sales import SalesCustomer
    _sales(client, db_session)
    for n, stage in enumerate(("won", "implementation_pending", "decision_pending", "new")):
        lead = SalesLead(company=stage, phone=f"98400008{n}0", stage=stage)
        db_session.add(lead)
        db_session.flush()
        db_session.add(SalesCustomer(lead_id=lead.id, company=stage, won_at=datetime.now(timezone.utc)))
    db_session.commit()
    assert sorted(c["company"] for c in client.get(f"{BASE}/customers").json()["customers"]) == ["implementation_pending", "won"]


def test_editing_a_demo_saves_its_place_and_time(client, db_session):
    _sales(client, db_session)
    lead = _lead(client, company="Place", phone="9840000661")
    at, later = (datetime.now(timezone.utc) + timedelta(days=n) for n in (2, 3))
    d = client.post(f"{BASE}/leads/{lead['id']}/demos", json={"at": at.isoformat(), "demo_type": "in_person", "place": "Parrys"}).json()
    edit = lambda **k: client.patch(f"{BASE}/demos/{d['id']}", json={"action": "edit", "details": {"at": at.isoformat(), **k}}).json()  # noqa: E731
    assert edit(demo_type="in_person", place="Choolai")["place"] == "Choolai"
    assert edit(demo_type="in_person")["place"] == "Choolai"                       # not sent: as it was
    assert edit(demo_type="online", place="https://meet.google.com/new")["place"] == "https://meet.google.com/new"
    assert edit(demo_type="online", at=later.isoformat())["at"][:16] != d["at"][:16]
    assert db_session.query(SalesActivity).filter(SalesActivity.lead_id == lead["id"], SalesActivity.note.like("Demo moved to%")).count() == 1
