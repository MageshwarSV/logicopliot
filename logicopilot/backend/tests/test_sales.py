"""2026-12-11: the Sales CRM - a sales login sees no customer data; leads need a mobile and a
salesperson and warn on duplicates; levels are enforced by the API; a lead goes from first call to
demo, follow-up, proposal and Won (a customer record, never two), or Lost with a reason."""
from datetime import datetime, timedelta, timezone

from app.models.sales import SalesLead, SalesMember
from app.models.user import SALES, SUPER_ADMIN
from tests.conftest import login, make_user

API = "/api/v1/sales"


def _sales(client, db, email="visha@axiora-sales.com", name="Visha", level=None):
    u = make_user(db, role=SALES, email=email, full_name=name)
    if level:
        db.add(SalesMember(user_id=u.id, level=level))
        db.commit()
    login(client, email)
    return u


def _as(client, email, password=None):
    client.post("/api/v1/auth/logout")
    login(client, email, **({"password": password} if password else {}))


def _soon(days=1, hours=0):
    return (datetime.now(timezone.utc) + timedelta(days=days, hours=hours)).isoformat()


def test_super_admin_creates_a_sales_login_that_sees_no_customer_data(client, db_session):
    make_user(db_session, role=SUPER_ADMIN, email="sa-sales@x.com")
    login(client, "sa-sales@x.com")
    assert client.get(f"{API}/me").json()["level"] == "admin"
    r = client.post("/api/v1/users", json={"email": "pandian@axiora-sales.com", "password": "Passw0rd!x", "full_name": "Pandian", "role": "sales"})
    assert r.status_code == 201, r.text
    assert r.json()["tenant_id"] is None
    _as(client, "pandian@axiora-sales.com", "Passw0rd!x")
    assert client.get(f"{API}/dashboard").status_code == 200
    assert client.get(f"{API}/me").json()["level"] == "executive"          # no level set = executive
    for path in ("/api/v1/jobs", "/api/v1/users", "/api/v1/skills/rules", "/api/v1/tenants"):
        assert client.get(path).status_code in (403, 404), path            # never a customer's data


def test_add_lead_needs_mobile_warns_on_duplicates_and_plans_a_first_call(client, db_session):
    _sales(client, db_session)
    assert client.post(f"{API}/leads", json={"company": "No Phone Co"}).status_code == 400
    a = client.post(f"{API}/leads", json={"company": "M/s. Sri Murugan Logistics Pvt. Ltd.", "phone": "+91 98400 12345",
                                         "source": "linkedin", "business_type": "cha", "streams": ["Air Import", "Sea Import"],
                                         })
    assert a.status_code == 200, a.text
    a = a.json()
    assert a["owner_name"] == "Visha" and a["source"] == "linkedin" and a["streams"] == ["Air Import", "Sea Import"]
    assert a["next_followup"]["kind"] == "call" and a["next_followup"]["owner_name"] == "Visha"
    for dup in ({"company": "sri murugan logistics private limited", "phone": "9000000009"},
                {"company": "Other Co", "phone": "098400-12345"}):
        r = client.post(f"{API}/leads", json=dup)
        assert r.status_code == 409 and r.json()["detail"]["lead"]["id"] == a["id"]
    forced = client.post(f"{API}/leads", json={"company": "Other Co", "phone": "098400-12345", "force": True})
    assert forced.status_code == 200
    assert any("warned" in x["note"] for x in client.get(f"{API}/leads/{forced.json()['id']}").json()["activities"])


def test_levels_are_enforced_by_the_api(client, db_session):
    visha = _sales(client, db_session)
    mine = client.post(f"{API}/leads", json={"company": "Visha Co", "phone": "9000000101"}).json()
    _sales(client, db_session, "mkt@axiora-sales.com", "Kavya")
    theirs = client.post(f"{API}/leads", json={"company": "Kavya Co", "phone": "9000000102"}).json()
    assert client.get(f"{API}/leads/{mine['id']}").json()["company"] == "Visha Co"      # everyone sees every lead
    assert {x["company"] for x in client.get(f"{API}/leads").json()["leads"]} == {"Visha Co", "Kavya Co"}
    assert {x["company"] for s in client.get(f"{API}/pipeline").json()["stages"] for x in s["leads"]} == {"Visha Co", "Kavya Co"}
    assert client.post(f"{API}/leads/{mine['id']}/contacts", json={"name": "Mr. Kumar"}).status_code == 200    # and changes it
    assert client.post(f"{API}/leads/{mine['id']}/stage", json={"stage": "on_hold"}).status_code == 200
    kept = client.get(f"{API}/leads/{mine['id']}").json()
    assert kept["owner_name"] == "Visha" and kept["stage"] == "on_hold"                  # its owner stays
    assert any(a["by"] == "Kavya" for a in kept["activities"])                      # the history says who did it
    assert client.get(f"{API}/home").json()["tiles"]["total"] == 2                       # the numbers are the team's, for everyone
    assert client.get(f"{API}/dashboard").json()["kpis"]["total"] == 2
    db_session.get(SalesLead, mine["id"]).stage = "implementation_pending"
    db_session.commit()
    assert client.get(f"{API}/home").json()["pipeline"]["implementation_pending"] == 1      # Visha's, on Kavya's dashboard
    due = {f["lead_id"] for v in ("today", "overdue") for f in client.get(f"{API}/followups?view={v}").json()["followups"]}
    assert mine["id"] in due and mine["id"] in {x["id"] for x in client.get(f"{API}/today").json()["due"]}     # the team's work
    assert client.get(f"{API}/reports").status_code == 200 and client.get(f"{API}/me").json()["sees_all"] is True
    assert client.put(f"{API}/team/{visha.id}", json={"level": "manager"}).status_code == 403

    pandian = _sales(client, db_session, "pandian@axiora-sales.com", "Pandian", level="manager")
    assert {x["company"] for x in client.get(f"{API}/leads").json()["leads"]} == {"Visha Co", "Kavya Co"}
    r = client.patch(f"{API}/leads/{theirs['id']}", json={"owner_id": visha.id})
    assert r.status_code == 200 and r.json()["owner_name"] == "Visha"
    assert r.json()["next_followup"]["owner_name"] == "Visha"                 # the open follow-up moves with the lead
    assert client.post(f"{API}/leads", json={"company": "Nobody Co", "phone": "9000000103", "owner_id": "x"}).status_code == 400

    make_user(db_session, role=SUPER_ADMIN, email="sa-lv@x.com")
    _as(client, "sa-lv@x.com")
    assert client.put(f"{API}/team/{pandian.id}", json={"level": "admin"}).status_code == 200
    assert {m["name"]: m["level"] for m in client.get(f"{API}/team").json()["team"]}["Pandian"] == "admin"


def test_unassigned_website_lead_is_seen_by_executives_and_taken_on_first_action(client, db_session):
    r = client.post("/api/v1/public/demo-request", headers={"X-Requested-With": "XMLHttpRequest"},
                    json={"name": "Ravi", "company": "Harbour Clearing", "phone": "9840011111", "page": "case-studies/4s"})
    assert r.status_code == 200, r.text
    _sales(client, db_session)
    lead = client.get(f"{API}/leads").json()["leads"][0]
    assert lead["source"] == "website" and lead["owner_id"] is None and lead["next_followup"]["kind"] == "call"
    assert client.get(f"{API}/dashboard").json()["unassigned"] == 1
    client.post(f"{API}/leads/{lead['id']}/activity", json={"kind": "call", "note": "Spoke to Ravi"})
    out = client.get(f"{API}/leads/{lead['id']}").json()
    assert out["owner_name"] == "Visha" and out["stage"] == "discussion"


def test_lead_to_demo_to_followup_to_proposal_to_won(client, db_session):
    _sales(client, db_session)
    lid = client.post(f"{API}/leads", json={"company": "Bay Cargo", "phone": "9444000001", "jobs_month": 400,
                                           "streams": ["Air Import"]}).json()["id"]
    first = client.get(f"{API}/followups", params={"view": "today"}).json()["followups"][0]
    # done without a next step is refused while the lead is open
    assert client.post(f"{API}/followups/{first['id']}/done", json={"outcome": "Owner keen"}).status_code == 400
    client.post(f"{API}/followups/{first['id']}/done", json={"outcome": "Owner keen", "no_next_reason": "Booking a demo now"})
    assert client.get(f"{API}/leads/{lid}").json()["stage"] == "discussion"

    demo = client.post(f"{API}/leads/{lid}/demos", json={"at": _soon(2), "demo_type": "online", "attendees": "MD, ops head",
                                                         "streams": ["Air Import", "Sea Import"], "erp": "Live IMPEX"}).json()
    assert demo["with_name"] == "Visha" and demo["status"] == "planned"
    lead = client.get(f"{API}/leads/{lid}").json()
    assert lead["stage"] == "demo_scheduled" and lead["erp"] == "Live IMPEX" and lead["no_followup_reason"] == ""
    assert client.get(f"{API}/demos", params={"view": "upcoming"}).json()["demos"][0]["id"] == demo["id"]
    moved = client.patch(f"{API}/demos/{demo['id']}", json={"action": "reschedule", "at": _soon(3)})
    assert moved.status_code == 200
    assert client.patch(f"{API}/demos/{demo['id']}", json={"action": "feedback", "outcome": "maybe"}).status_code == 400
    fb = client.patch(f"{API}/demos/{demo['id']}", json={"action": "feedback", "outcome": "very_interested", "feedback": "Wants pricing",
                                                         "next": {"kind": "whatsapp", "due_at": _soon(4), "note": "Send pricing"}}).json()
    assert fb["status"] == "done" and fb["outcome"] == "very_interested"
    lead = client.get(f"{API}/leads/{lid}").json()
    assert lead["stage"] == "decision_pending" and lead["next_followup"]["kind"] == "whatsapp"

    assert client.get(f"{API}/pricing").json()["plans"][0]["platform_fee"] == 4999
    p = client.post(f"{API}/leads/{lid}/proposals", json={"plan": "annual", "platform_fee": 4999, "price_page": 2.5,
                                                          "price_page_above": 2.0, "tier_pages": 50000, "est_pages": 60000}).json()
    assert p["version"] == 1 and p["est_revenue"] == 4999 + 50000 * 2.5 + 10000 * 2.0
    client.patch(f"{API}/proposals/{p['id']}", json={"shared_at": datetime.now().date().isoformat(), "expected_close": "2026-12-31"})
    assert client.get(f"{API}/leads/{lid}").json()["stage"] == "decision_pending"
    ho = client.post(f"{API}/leads/{lid}/handover", json={"price_page": 2.4, "platform_fee": 4500, "start_date": "2027-01-01",
                                                         "streams": ["Air Import"], "setup_contact": "Kumar"})   # 2026-12-22
    assert ho.status_code == 200, ho.text
    p2 = client.post(f"{API}/leads/{lid}/proposals", json={"plan": "annual", "platform_fee": 4500, "price_page": 2.4,
                                                           "price_page_above": 2.0, "est_pages": 4000}).json()
    assert p2["version"] == 2 and client.get(f"{API}/leads/{lid}").json()["stage"] == "implementation_pending"   # never pulled back
    assert client.get(f"{API}/reports").json()["expected_revenue"]["total"] == p2["est_revenue"]

    assert client.post(f"{API}/leads/{lid}/stage", json={"stage": "won"}).status_code == 400   # won has its own call
    assert client.post(f"{API}/leads/{lid}/won", json={"start_date": "2027-01-01", "plan": "annual"}).status_code == 400   # no price
    won = client.post(f"{API}/leads/{lid}/won", json={"start_date": "2027-01-01", "plan": "annual", "platform_fee": 4500,
                                                       "price_page": 2.4, "streams": ["Air Import"], "handover_notes": "Start with Chennai"})
    assert won.status_code == 200, won.text
    won = won.json()
    assert won["stage"] == "won" and won["customer"]["onboarding"] == "not_started" and won["next_followup"] is None
    assert all(f["status"] != "open" for f in won["followups"])
    assert client.post(f"{API}/leads/{lid}/won", json={"start_date": "2027-01-01", "platform_fee": 1, "price_page": 1,
                                                        "streams": ["Air Import"]}).status_code == 400
    # the same company under another lead cannot become a second customer
    other = client.post(f"{API}/leads", json={"company": "Bay Cargo Pvt Ltd", "phone": "9444000002", "force": True}).json()
    r = client.post(f"{API}/leads/{other['id']}/won", json={"start_date": "2027-01-01", "platform_fee": 1, "price_page": 1,
                                                             "streams": ["Air Import"]})
    assert r.status_code == 409
    cust = client.get(f"{API}/customers").json()["customers"]
    assert [c["company"] for c in cust] == ["Bay Cargo"] and cust[0]["salesperson_name"] == "Visha"
    c = client.patch(f"{API}/customers/{cust[0]['id']}", json={"onboarding": "in_progress"}).json()
    assert c["onboarding"] == "in_progress"
    assert client.patch(f"{API}/customers/{cust[0]['id']}", json={"tenant_id": "x"}).status_code == 403   # admin only

    dash = client.get(f"{API}/dashboard").json()
    assert dash["kpis"]["won"] == 1 and dash["kpis"]["demos_completed"] == 1
    assert dash["upcoming_demos"] == [] and sum(x["leads"] for x in dash["sources_month"]) >= 1   # this month's lead sources
    rep = client.get(f"{API}/reports").json()
    assert rep["won_lost"]["won"] == 1 and rep["demo_conversion"]["rate"] == 100.0
    kinds = [a["kind"] for a in client.get(f"{API}/leads/{lid}").json()["activities"]]
    assert {"stage", "demo", "proposal", "call", "added"} <= set(kinds)


def test_lost_needs_a_reason_and_can_be_reopened(client, db_session):
    _sales(client, db_session)
    lid = client.post(f"{API}/leads", json={"company": "Lost Co", "phone": "9000000201"}).json()["id"]
    assert client.post(f"{API}/leads/{lid}/lost", json={"reason": ""}).status_code == 400
    assert client.post(f"{API}/leads/{lid}/lost", json={"reason": "other"}).status_code == 400     # other needs remarks
    out = client.post(f"{API}/leads/{lid}/lost", json={"reason": "pricing", "competitor": "LogiLENS"}).json()
    assert out["stage"] == "lost" and out["lost_competitor"] == "LogiLENS" and out["next_followup"] is None
    _sales(client, db_session, "pandian@axiora-sales.com", "Pandian")                # any salesperson may
    out = client.post(f"{API}/leads/{lid}/reopen").json()
    assert out["stage"] == "discussion" and out["lost_reason"] == "" and out["next_followup"]["kind"] == "call"
    # On Hold is set by hand; the next real step (a demo) takes it off hold.
    assert client.post(f"{API}/leads/{lid}/stage", json={"stage": "on_hold", "note": "budget in April"}).json()["stage"] == "on_hold"
    client.post(f"{API}/leads/{lid}/demos", json={"at": _soon(2), "demo_type": "online", "streams": ["Air Import"]})
    assert client.get(f"{API}/leads/{lid}").json()["stage"] == "demo_scheduled"


def test_followup_views_and_overdue(client, db_session):
    _sales(client, db_session)
    lid = client.post(f"{API}/leads", json={"company": "Late Co", "phone": "9000000301"}).json()["id"]
    past = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    client.post(f"{API}/leads/{lid}/followups", json={"kind": "email", "due_at": past, "note": "send brochure"})
    client.post(f"{API}/leads/{lid}/followups", json={"kind": "meeting", "due_at": _soon(5)})
    assert [f["kind"] for f in client.get(f"{API}/followups", params={"view": "overdue"}).json()["followups"]] == ["email"]
    assert [f["kind"] for f in client.get(f"{API}/followups", params={"view": "upcoming"}).json()["followups"]] == ["meeting"]
    assert client.get(f"{API}/dashboard").json()["today"]["overdue"] == 1
    fid = client.get(f"{API}/followups", params={"view": "overdue"}).json()["followups"][0]["id"]
    assert client.patch(f"{API}/followups/{fid}", json={"status": "cancelled"}).status_code == 400   # why?
    client.patch(f"{API}/followups/{fid}", json={"status": "cancelled", "reason": "sent on WhatsApp instead"})
    assert client.get(f"{API}/followups", params={"view": "completed"}).json()["followups"][0]["status"] == "cancelled"


def test_active_opportunities_card_opens_exactly_the_leads_it_counts(client, db_session):
    """2026-12-21: the dashboard's Active opportunities card counted 2 but opened every open lead."""
    from app.models.sales import SalesLead

    _sales(client, db_session)
    ids = [client.post(f"{API}/leads", json={"company": f"Co {i}", "phone": f"90000002{i:02d}"}).json()["id"]
           for i in range(4)]
    for lid, stage in zip(ids, ("new", "discussion", "decision_pending", "implementation_pending")):
        db_session.get(SalesLead, lid).stage = stage
    db_session.commit()
    active = client.get(f"{API}/dashboard").json()["kpis"]["active"]
    listed = {x["company"] for x in client.get(f"{API}/leads", params={"stage": "active"}).json()["leads"]}
    assert active == 2 and listed == {"Co 2", "Co 3"}


def test_leads_filter_by_erp(client, db_session):
    """2026-12-21: ERP filter on the Leads list - one entry per ERP whatever the capitals, and "Not known"."""
    _sales(client, db_session)
    for i, erp in enumerate(("Live IMPEX", "live impex ", "Softlink", "")):
        client.post(f"{API}/leads", json={"company": f"E{i}", "phone": f"90000003{i:02d}", "erp": erp})
    out = client.get(f"{API}/leads").json()
    assert sorted(x.lower() for x in out["erps"]) == ["live impex", "softlink"]
    names = lambda erp: {x["company"] for x in client.get(f"{API}/leads", params={"erp": erp}).json()["leads"]}
    assert names("LIVE IMPEX") == {"E0", "E1"} and names("Softlink") == {"E2"} and names("none") == {"E3"}
