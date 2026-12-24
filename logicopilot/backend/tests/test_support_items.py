"""2026-12-18: Requirements & Defects in Production Support - a developer login sees this list
and no customer data; three statuses, moving back needs a reason; the chat drafts but never
saves, matches the job / customer / person to real records and warns about a similar item."""
import json
from types import SimpleNamespace

from app.models.job import Job
from app.models.template_group import TemplateGroup
from app.models.user import DEVELOPER, SUPER_ADMIN, SUPPORT
from tests.conftest import login, make_tenant, make_user

import pytest

from app.api.v1 import support_items as support_items_api

API = "/api/v1/support/items"


@pytest.fixture(autouse=True)
def pushes(monkeypatch):
    """Phone pushes are captured, never sent."""
    sent = []
    monkeypatch.setattr(support_items_api, "_notify",
                        lambda ids, title, body, item: sent.append((list(ids), title, body)))
    return sent


def _as(client, email, password=None):
    client.post("/api/v1/auth/logout")
    login(client, email, **({"password": password} if password else {}))


def _job(db, tenant, ref="JOB-AB12CD", erp_reason="IEC code not found"):
    group = TemplateGroup(tenant_id=tenant.id, name="Sea Import", status="approved", mode="Sea Import")
    db.add(group)
    db.commit()
    job = Job(tenant_id=tenant.id, group_id=group.id, reference=ref, status="extracted", erp_reason=erp_reason)
    db.add(job)
    db.commit()
    return job


def test_super_admin_creates_a_developer_login_that_sees_only_this_list(client, db_session):
    make_user(db_session, role=SUPER_ADMIN, email="sa-dev@x.com")
    login(client, "sa-dev@x.com")
    r = client.post("/api/v1/users", json={"email": "divya@axioralabs.ai", "password": "Passw0rd!x",
                                           "full_name": "Divya", "role": "developer"})
    assert r.status_code == 201, r.text
    assert r.json()["tenant_id"] is None
    _as(client, "divya@axioralabs.ai", "Passw0rd!x")
    assert client.get(API).status_code == 200
    for path in ("/api/v1/jobs", "/api/v1/users", "/api/v1/tenants", "/api/v1/support/overview",
                 "/api/v1/support/issues"):
        assert client.get(path).status_code in (403, 404), path


def test_raise_assign_and_three_statuses_with_a_reason_to_move_back(client, db_session):
    tenant = make_tenant(db_session, name="4S Logistics")
    job = _job(db_session, tenant)
    make_user(db_session, role=SUPPORT, email="desk@x.com", full_name="Support Desk")
    dev = make_user(db_session, role=DEVELOPER, email="mage@x.com", full_name="Mageshwar")
    login(client, "desk@x.com")

    r = client.post(API, json={"kind": "defect", "title": "BL number not filled in ERP", "priority": "high",
                               "job_ref": "job-ab12cd", "assigned_to_id": dev.id})
    assert r.status_code == 201, r.text
    item = r.json()
    assert item["key"] == "RD-0001" and item["status"] == "open"
    assert item["job_id"] == job.id and item["customer"] == "4S Logistics"      # job found, customer from it
    assert item["assigned_to"] == "Mageshwar" and item["raised_by"] == "Support Desk"
    assert client.post(API, json={"title": "Second one"}).json()["key"] == "RD-0002"
    assert client.post(API, json={"title": "Bad", "priority": "urgent"}).status_code == 422

    _as(client, "mage@x.com")
    lst = client.get(API, params={"assigned": "me"}).json()
    assert [i["key"] for i in lst["items"]] == ["RD-0001"] and lst["mine_open"] == 1
    assert client.post(f"{API}/{item['id']}/status", json={"status": "in_progress"}).json()["status"] == "in_progress"
    done = client.post(f"{API}/{item['id']}/status", json={"status": "fixed"}).json()
    assert done["status"] == "fixed" and done["fixed_at"]

    _as(client, "desk@x.com")
    assert client.post(f"{API}/{item['id']}/status", json={"status": "open"}).status_code == 422   # needs a reason
    back = client.post(f"{API}/{item['id']}/status", json={"status": "open", "comment": "Still on JOB-AB12CD"}).json()
    assert back["status"] == "open" and back["fixed_at"] is None
    history = [(n["kind"], n["from_status"], n["to_status"]) for n in back["notes"]]
    assert ("status", "fixed", "open") in history and history[0][0] == "created"
    counts = client.get(API).json()["counts"]
    assert counts == {"open": 2, "in_progress": 0, "fixed": 0}


def test_comment_edit_and_attach_a_screenshot(client, db_session):
    make_user(db_session, role=DEVELOPER, email="ash@x.com", full_name="Ashraf")
    login(client, "ash@x.com")
    item = client.post(API, json={"kind": "requirement", "title": "Export the DSR as Excel"}).json()
    out = client.post(f"{API}/{item['id']}/comments", json={"text": "Needed by Friday"}).json()
    assert out["notes"][-1]["text"] == "Needed by Friday"
    out = client.patch(f"{API}/{item['id']}", json={"priority": "critical", "module": "Reports"}).json()
    assert out["priority"] == "critical" and out["module"] == "Reports"
    assert "priority" in out["notes"][-1]["text"]
    out = client.post(f"{API}/{item['id']}/files", files={"file": ("shot.png", b"\x89PNG data", "image/png")}).json()
    f = out["files"][0]
    assert f["file_name"] == "shot.png"
    assert client.get(f"{API}/files/{f['id']}").content == b"\x89PNG data"


def test_chat_drafts_without_saving_and_matches_job_customer_person_and_similar(client, db_session, monkeypatch):
    tenant = make_tenant(db_session, name="4S Logistics")
    _job(db_session, tenant, ref="JOB-77AA11", erp_reason="Port code invalid")
    make_user(db_session, role=DEVELOPER, email="divya@x.com", full_name="Divya")
    make_user(db_session, role=SUPPORT, email="desk2@x.com", full_name="Desk")
    login(client, "desk2@x.com")
    client.post(API, json={"title": "Port code invalid in ERP entry", "job_ref": "JOB-77AA11"})

    seen = {}

    def fake(client=None, timeout=30, tenant_id=None, **kw):
        seen["messages"] = kw["messages"]
        body = {"reply": "Here is the draft.", "ready": True, "draft": {
            "kind": "defect", "title": "Port code invalid in ERP entry", "details": "What happened: ERP refused",
            "priority": "high", "module": "ERP entry", "customer": "", "job_ref": "job-77aa11", "assign_to": "divya"}}
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(body)))])

    monkeypatch.setenv("SUPPORT_AI_OPENAI_API_KEY", "test-key")
    monkeypatch.setattr("app.api.v1.support_items._ai_client", lambda timeout: None)
    monkeypatch.setattr("app.core.llm.create_chat_completion_with_retry", fake)
    r = client.post(f"{API}/chat", json={"messages": [
        {"role": "user", "content": "4S la JOB-77AA11 port code ERP la error, Divya ku assign pannunga"}]})
    assert r.status_code == 200, r.text
    out = r.json()
    d = out["draft"]
    assert d["job"]["found"] and d["job_ref"] == "JOB-77AA11" and d["customer"] == "4S Logistics"
    assert d["assigned_to"] == "Divya" and "Port code invalid" in d["details"]          # job's ERP error added
    assert [s["key"] for s in out["similar"]] == ["RD-0001"]                             # same job, still open
    assert "Tamil" in seen["messages"][0]["content"]
    assert client.get(API).json()["counts"]["open"] == 1                                 # nothing saved by chat


def test_chat_stops_asking_after_three_questions(client, db_session, monkeypatch):
    make_user(db_session, role=SUPPORT, email="desk3@x.com")
    login(client, "desk3@x.com")
    seen = {}

    def fake(client=None, timeout=30, tenant_id=None, **kw):
        seen["system"] = kw["messages"][0]["content"]
        body = {"reply": "Which screen?", "ready": False, "draft": {"kind": "defect", "title": "Something"}}
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(body)))])

    monkeypatch.setenv("SUPPORT_AI_OPENAI_API_KEY", "test-key")
    monkeypatch.setattr("app.api.v1.support_items._ai_client", lambda timeout: None)
    monkeypatch.setattr("app.core.llm.create_chat_completion_with_retry", fake)
    msgs = []
    for q in ("Defect or requirement?", "Which job?", "What did you expect?"):
        msgs += [{"role": "user", "content": "it is broken"}, {"role": "assistant", "content": q}]
    out = client.post(f"{API}/chat", json={"messages": msgs + [{"role": "user", "content": "no idea"}]}).json()
    assert out["ready"] is True and "do not ask more" in seen["system"]


def test_customers_cannot_open_the_list(client, db_session):
    tenant = make_tenant(db_session, name="Cust")
    make_user(db_session, role="tenant_admin", tenant=tenant, email="ta@cust.com")
    login(client, "ta@cust.com")
    assert client.get(API).status_code == 403
    assert client.post(API, json={"title": "Hello there"}).status_code == 403


def test_phone_push_on_assign_and_move_back_only_to_the_assignee(client, db_session, pushes):
    make_user(db_session, role=SUPPORT, email="desk2@x.com", full_name="Desk")
    dev = make_user(db_session, role=DEVELOPER, email="dev2@x.com", full_name="Divya")
    login(client, "desk2@x.com")

    item = client.post(API, json={"title": "No push yet"}).json()
    assert pushes == []                                            # nobody assigned
    client.patch(f"{API}/{item['id']}", json={"assigned_to_id": dev.id})
    assert pushes == [([dev.id], f"{item['key']} assigned to you", "No push yet - from Desk")]
    client.patch(f"{API}/{item['id']}", json={"assigned_to_id": dev.id})
    assert len(pushes) == 1                                        # same person again: no push

    client.post(f"{API}/{item['id']}/status", json={"status": "fixed"})
    assert len(pushes) == 1                                        # forward moves: no push
    r = client.post(f"{API}/{item['id']}/status", json={"status": "open", "comment": "Still on JOB-1"})
    assert r.status_code == 200
    assert pushes[-1] == ([dev.id], f"{item['key']} moved back to Open", "Still on JOB-1 - Desk")

    me = client.get(f"{API}/options").json()["me"]
    mine = client.post(API, json={"title": "Self", "assigned_to_id": me})
    assert mine.status_code == 201 and len(pushes) == 2           # assigning yourself: no push


def test_voice_uses_the_chosen_language_and_never_returns_a_hindi_guess(client, db_session, monkeypatch):
    make_user(db_session, role=SUPPORT, email="voice@x.com")
    login(client, "voice@x.com")
    calls = []

    def create(**kw):
        calls.append(kw.get("language"))
        heard = {"en": "BL number missing", "ta": "BL எண் இல்லை"}.get(kw.get("language"), "बीएल नंबर मिसिंग")
        return SimpleNamespace(text=heard)

    fake = SimpleNamespace(audio=SimpleNamespace(transcriptions=SimpleNamespace(create=create)))
    monkeypatch.setattr(support_items_api, "_ai_client", lambda timeout: fake)
    send = lambda **form: client.post(f"{API}/chat/voice", data=form,
                                      files={"file": ("voice.m4a", b"audio", "audio/mp4")})

    assert send(language="en").json()["text"] == "BL number missing" and calls == ["en"]
    assert send(language="ta").json()["text"] == "BL எண் இல்லை" and calls[-1] == "ta"
    calls.clear()
    assert send().json()["text"] == "BL number missing" and calls == [None, "en"]   # guessed Hindi -> English
    calls.clear()
    assert send(language="hi").json()["text"] == "BL number missing" and calls == [None, "en"]  # only en / ta


def test_my_tickets_are_the_ones_assigned_to_me_or_raised_by_me(client, db_session):
    make_user(db_session, role=SUPPORT, email="mine-a@x.com", full_name="A")
    b = make_user(db_session, role=DEVELOPER, email="mine-b@x.com", full_name="B")
    login(client, "mine-a@x.com")
    raised = client.post(API, json={"title": "A raised, B works on it", "assigned_to_id": b.id}).json()
    _as(client, "mine-b@x.com")
    client.post(API, json={"title": "B raised for nobody"})
    client.post(API, json={"title": "B raised for A"})
    _as(client, "mine-a@x.com")
    other = client.post(API, json={"title": "A to self later"}).json()
    client.post(f"{API}/{other['id']}/status", json={"status": "fixed"})

    mine = client.get(API, params={"assigned": "mine"}).json()
    titles = {i["title"] for i in mine["items"]}
    assert titles == {"A raised, B works on it", "A to self later"}
    assert mine["counts"] == {"open": 1, "in_progress": 0, "fixed": 1} and mine["mine_open"] == 1
    _as(client, "mine-b@x.com")
    b_mine = client.get(API, params={"assigned": "mine"}).json()
    assert {i["title"] for i in b_mine["items"]} == {"A raised, B works on it", "B raised for nobody", "B raised for A"}
    assert raised["id"] in {i["id"] for i in b_mine["items"]}
    assert len(client.get(API).json()["items"]) == 4                       # All


def test_dashboard_says_what_to_do_first_and_every_number_opens_the_same_tickets(client, db_session):
    """2026-12-24: high priority first, then late (2 days), a customer's before ours, oldest on top;
    My work / Team; two people with the same name stay apart; the list filters match the numbers."""
    from datetime import datetime, timedelta, timezone

    from app.models.support_item import SupportItem

    t = make_tenant(db_session, name="Dash Co")
    dev = make_user(db_session, role=DEVELOPER, email="dash-dev@x.com", full_name="Divya")
    twin = make_user(db_session, role=SUPPORT, email="dash-twin@x.com", full_name="Divya")
    make_user(db_session, role=SUPPORT, email="dash-sup@x.com", full_name="Sam")
    _as(client, "dash-sup@x.com")

    def add(title, priority, hours, who=None, module="Extraction", customer=False):
        k = client.post(API, json={"title": title, "priority": priority, "module": module, "tenant_id": t.id,
                                   "assigned_to_id": who.id if who else None}).json()
        row = db_session.get(SupportItem, k["id"])
        row.created_at, row.from_customer = datetime.now(timezone.utc) - timedelta(hours=hours), customer
        db_session.commit()
        return k

    new = add("New medium", "medium", 1, dev)
    late = add("Late medium", "medium", 60, twin, module="")
    high = add("New high", "high", 2, dev)
    theirs = add("Customer high", "high", 1, twin, customer=True)
    doing = add("Being done", "critical", 100, dev)
    done = add("Done", "low", 5, dev)
    client.post(f"{API}/{doing['id']}/status", json={"status": "in_progress"})
    client.post(f"{API}/{done['id']}/status", json={"status": "fixed"})

    d = client.get(f"{API}/dashboard").json()
    assert d["who"] == "all"                                     # Sam has nothing to do: the team
    assert d["totals"] == {"open": 4, "in_progress": 1, "urgent": 3, "late": 2, "from_customer": 1, "raised_7d": 6, "fixed_7d": 1}
    assert [x["key"] for x in d["do_first"]] == [theirs["key"], high["key"], late["key"], new["key"]]
    assert [x["key"] for x in d["working"]] == [doing["key"]] and [x["key"] for x in d["recent_fixed"]] == [done["key"]]
    assert {p["id"]: (p["open"], p["in_progress"], p["urgent"], p["late"], p["fixed_7d"]) for p in d["people"]} == {
        dev.id: (2, 1, 2, 1, 1), twin.id: (2, 0, 1, 1, 0)}
    assert d["by_module"] == [{"name": "Extraction", "count": 4, "late": 1}, {"name": "", "count": 1, "late": 1}]
    assert len(d["trend"]) == 14 and d["trend"][-1]["fixed"] == 1

    def listed(**params):
        return {i["key"] for i in client.get(API, params=params).json()["items"]}
    assert len(listed(status="live", priority="urgent")) == 3
    assert listed(status="live", older_hours=d["late_hours"]) == {late["key"], doing["key"]}
    assert listed(status="live", from_customer="true") == {theirs["key"]}
    assert listed(status="live", module="none") == {late["key"]}
    assert len(listed(status="live", assigned=dev.id)) == 3

    _as(client, "dash-dev@x.com")
    mine = client.get(f"{API}/dashboard").json()
    assert mine["who"] == "me" and [x["key"] for x in mine["do_first"]] == [high["key"], new["key"]]
    assert mine["totals"]["open"] == 2 and len(mine["people"]) == 2
    assert client.get(f"{API}/dashboard", params={"who": "all"}).json()["totals"]["open"] == 4


def test_new_tickets_go_to_the_default_owner_and_a_photo_opens_in_the_page(client, db_session, pushes, monkeypatch):
    """SUPPORT_DEFAULT_OWNER: a ticket nobody was chosen for goes to the support manager; a chosen person
    stays. Still-to-do tickets come oldest first. A photo is served inline, other files download."""
    from app.core.config import get_settings
    boss = make_user(db_session, email="divya@axiora.ai", role="support", full_name="Divya")
    other = make_user(db_session, email="ashraf@axiora.ai", role="support", full_name="Ashraf")
    make_user(db_session, email="desk@axiora.ai", role="support", full_name="Desk")
    monkeypatch.setattr(get_settings(), "support_default_owner", "Divya@axiora.ai")
    _as(client, "desk@axiora.ai")
    a = client.post(API, json={"title": "Nobody chosen"}).json()
    b = client.post(API, json={"title": "Ashraf chosen", "assigned_to_id": other.id}).json()
    c = client.post(API, json={"title": "Third one"}).json()
    assert (a["assigned_to"], b["assigned_to"], a["raised_by"]) == ("Divya", "Ashraf", "Desk")
    assert [p[0] for p in pushes] == [[boss.id], [other.id], [boss.id]]
    assert client.get(f"{API}/options").json()["default_owner_id"] == boss.id
    client.post(f"{API}/{a['id']}/status", json={"status": "fixed"})
    assert [i["key"] for i in client.get(API).json()["items"]] == [b["key"], c["key"], a["key"]]
    for name, ctype, how in (("s.png", "image/png", "inline"), ("s.svg", "image/svg+xml", "attachment")):
        d = client.post(f"{API}/{b['id']}/files", files={"file": (name, b"x", ctype)}).json()
        r = client.get(f"{API}/files/{next(f['id'] for f in d['files'] if f['file_name'] == name)}")
        assert r.headers["content-disposition"].startswith(how)
    monkeypatch.setattr(get_settings(), "support_default_owner", "gone@axiora.ai")
    assert client.post(API, json={"title": "No such login"}).json()["assigned_to_id"] is None
