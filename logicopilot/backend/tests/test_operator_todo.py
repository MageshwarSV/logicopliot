"""The operator's To do list on the phone and the "Checklist sent" swipe (app/core/operator_todo.py)."""
from datetime import datetime, timedelta, timezone

import pytest

from app.models.job import Job, JobFieldValue
from app.models.template_group import TemplateGroup
from app.models.user import MANAGER, OPERATOR, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user


@pytest.fixture(autouse=True)
def _live_long_ago(monkeypatch):
    """These tests use today's clock; the go-live cutoff has its own test below."""
    from app.core import operator_todo

    monkeypatch.setattr(operator_todo, "TODO_SINCE", datetime(2000, 1, 1, tzinfo=timezone.utc))


def _setup(db):
    t = make_tenant(db)
    make_user(db, role=TENANT_ADMIN, tenant=t)
    g = TemplateGroup(tenant_id=t.id, name="Air import", mode="Air Import", entry_mode="excel", status="approved")
    db.add(g)
    db.commit()
    return t, g


def _job(db, t, g, owner, ref, erp_no="", **kw):
    now = datetime.now(timezone.utc)
    j = Job(tenant_id=t.id, group_id=g.id, reference=ref, status=kw.pop("status", "completed" if erp_no else "extracted"),
            assigned_operator_id=owner.id if owner else None,
            erp_captured={"ERP_Job_No": {"value": erp_no}} if erp_no else None,
            erp_first_submitted_at=now - timedelta(hours=1) if erp_no else None, **kw)
    db.add(j)
    db.commit()
    db.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="Consignee", extracted_value="ABC Industries"))
    db.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="Invoice Number", extracted_value="INV/77"))
    db.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="MBL No", extracted_value="MASTER1"))
    db.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="HBL Date", extracted_value="01/12/2026"))
    db.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="HBL No", extracted_value="HOUSE9"))
    db.commit()
    return j


def test_todo_needs_you_swipe_and_undo(client, db_session):
    t, g = _setup(db_session)
    sea = TemplateGroup(tenant_id=t.id, name="Sea export", mode="Sea Export", entry_mode="excel", status="approved")
    db_session.add(sea)
    db_session.commit()
    priya = make_user(db_session, role=OPERATOR, tenant=t, full_name="Priya", email="priya@example.com")
    priya.assigned_modes = ["Air Import"]          # her login's Shipment Types = what she sees before picking
    db_session.commit()
    ravi = make_user(db_session, role=OPERATOR, tenant=t, full_name="Ravi", email="ravi@example.com")
    mine = _job(db_session, t, g, priya, "J1", "MAA/AI/04512/26-27")
    _job(db_session, t, sea, ravi, "J2", "MAA/SE/04513/26-27")                                 # Sea Export: not hers
    stopped = _job(db_session, t, g, priya, "J3", status="failed", erp_reason="Invoice missing")
    reading = _job(db_session, t, g, priya, "J4")                                                # still on its way

    assert login(client, priya.email).status_code == 200
    r = client.get("/api/v1/operator/app/todo").json()
    assert [x["erp_job_no"] for x in r["todo"]] == ["MAA/AI/04512/26-27"]
    assert r["todo"][0]["client"] == "ABC Industries" and r["todo"][0]["invoice_no"] == "INV/77" and r["todo"][0]["mine"]
    assert (r["todo"][0]["bl_label"], r["todo"][0]["bl_no"]) == ("HBL", "HOUSE9")
    assert [x["id"] for x in r["needs_you"]] == [stopped.id] and r["needs_you"][0]["reason"] == "Invoice missing"
    assert [x["id"] for x in r["on_the_way"]] == [reading.id]
    assert all(isinstance(x["status"], str) and x["status"] for x in r["todo"] + r["needs_you"] + r["on_the_way"])
    assert r["today"]["todo"] == 1 and r["today"]["received"] == 3 and r["my_work"]["chosen"] is False

    assert client.post(f"/api/v1/operator/app/jobs/{mine.id}/checklist-sent", json={"sent": True}).status_code == 200
    r = client.get("/api/v1/operator/app/todo").json()
    assert r["todo"] == [] and [x["id"] for x in r["sent_today"]] == [mine.id]
    db_session.expire_all()
    assert db_session.get(Job, mine.id).checklist_sent_by_id == priya.id

    client.post(f"/api/v1/operator/app/jobs/{mine.id}/checklist-sent", json={"sent": False})        # Undo
    assert [x["id"] for x in client.get("/api/v1/operator/app/todo").json()["todo"]] == [mine.id]

    other = db_session.query(Job).filter(Job.reference == "J2").one()
    assert client.post(f"/api/v1/operator/app/jobs/{other.id}/checklist-sent", json={"sent": True}).status_code == 404


def test_my_work_picks_decide_what_an_operator_sees(client, db_session):
    """Everyone whose picks fit a job sees it (no Take it); the owner always does; nothing picked =
    the login's Shipment Types; picks never go outside the login's Shipment Types."""
    t, g = _setup(db_session)
    priya = make_user(db_session, role=OPERATOR, tenant=t, full_name="Priya", email="priya5@example.com")
    ravi = make_user(db_session, role=OPERATOR, tenant=t, full_name="Ravi", email="ravi5@example.com")
    priya.assigned_modes = ["Air Import"]
    db_session.commit()
    ravis = _job(db_session, t, g, ravi, "J1", "MAA/AI/1/26-27")            # Ravi's job, client ABC Industries
    db_session.add(JobFieldValue(tenant_id=t.id, job_id=ravis.id, label_name="Importer", extracted_value="ABC Industries"))
    db_session.commit()

    assert login(client, priya.email).status_code == 200
    w = client.get("/api/v1/operator/app/my-work").json()
    assert w["chosen"] is False and w["streams"] == ["Air Import"] and w["can_pick"] is True
    assert w["options"]["streams"] == ["Air Import"]
    todo = client.get("/api/v1/operator/app/todo").json()["todo"]
    assert [x["id"] for x in todo] == [ravis.id] and todo[0]["mine"] is False and todo[0]["owner"] == "Ravi"

    w = client.put("/api/v1/operator/app/my-work", json={"streams": ["Air Import", "Sea Export"], "clients": ["Nokia"]}).json()
    assert w["chosen"] is True and w["streams"] == ["Air Import"] and w["clients"] == ["Nokia"]   # Sea Export not hers
    assert client.get("/api/v1/operator/app/todo").json()["todo"] == []                              # not Nokia
    assert client.post(f"/api/v1/operator/app/jobs/{ravis.id}/checklist-sent", json={"sent": True}).status_code == 404

    client.put("/api/v1/operator/app/my-work", json={"clients": [], "streams": [], "branches": []})   # back to default
    db_session.expire_all()
    assert db_session.get(type(priya), priya.id).job_owner_rule is None

    mgr = make_user(db_session, role=MANAGER, tenant=t, email="mgr5@example.com")
    client.post("/api/v1/auth/logout")
    assert login(client, mgr.email).status_code == 200
    assert client.get("/api/v1/operator/app/my-work").json()["can_pick"] is False
    assert client.put("/api/v1/operator/app/my-work", json={"clients": ["X"]}).status_code == 403


def test_manager_sees_everyone_with_the_owner(client, db_session):
    t, g = _setup(db_session)
    priya = make_user(db_session, role=OPERATOR, tenant=t, full_name="Priya", email="priya@example.com")
    _job(db_session, t, g, priya, "J1", "MAA/AI/1/26-27")
    mgr = make_user(db_session, role=MANAGER, tenant=t)
    assert login(client, mgr.email).status_code == 200
    r = client.get("/api/v1/operator/app/todo").json()
    assert r["sees_all"] and r["todo"][0]["owner"] == "Priya"


def test_old_jobs_drop_off(client, db_session):
    t, g = _setup(db_session)
    priya = make_user(db_session, role=OPERATOR, tenant=t, full_name="Priya", email="priya@example.com")
    j = _job(db_session, t, g, priya, "J1", "MAA/AI/1/26-27")
    j.erp_first_submitted_at = datetime.now(timezone.utc) - timedelta(days=20)
    j.created_at = datetime.now(timezone.utc) - timedelta(days=20)
    db_session.commit()
    assert login(client, priya.email).status_code == 200
    assert client.get("/api/v1/operator/app/todo").json()["todo"] == []


def _phone(db, user, tok):
    from app.models.operator_app import OperatorDevice

    db.add(OperatorDevice(user_id=user.id, push_token=tok, platform="android"))
    db.commit()


def test_grouped_push_once_quiet_night_and_reminder(db_session, monkeypatch):
    from zoneinfo import ZoneInfo

    from app.core import operator_app, operator_todo

    t, g = _setup(db_session)
    priya = make_user(db_session, role=OPERATOR, tenant=t, full_name="Priya", email="priya2@example.com")
    _phone(db_session, priya, "ExponentPushToken[p]")
    _job(db_session, t, g, priya, "J1", "MAA/AI/1/26-27")
    _job(db_session, t, g, priya, "J2", "MAA/AI/2/26-27")
    _job(db_session, t, g, priya, "J3", status="failed", erp_reason="Invoice missing")
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(operator_app, "push", lambda db, toks, title, body, data=None: sent.append((title, body)) or len(toks))

    noon = datetime(2026, 12, 8, 12, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    for j in db_session.query(Job).all():                      # in the ERP an hour before noon
        if j.erp_first_submitted_at:
            j.erp_first_submitted_at = noon - timedelta(hours=1)
    db_session.commit()

    assert operator_todo._push_new(db_session, t.id, noon) == 1
    assert sent[-1][0] == "2 new jobs in ERP" and "MAA/AI/1/26-27" in sent[-1][1]
    assert operator_todo._push_new(db_session, t.id, noon) == 0                        # told once
    assert operator_todo._push_needs(db_session, t.id, noon) == 1 and sent[-1][0] == "A job needs you"

    assert operator_todo.quiet(datetime(2026, 12, 8, 23, 0, tzinfo=ZoneInfo("Asia/Kolkata")))
    assert operator_todo._remind(db_session, t.id, noon) == 0                          # not a reminder hour
    two = datetime(2026, 12, 8, 14, 5, tzinfo=ZoneInfo("Asia/Kolkata"))
    assert operator_todo._remind(db_session, t.id, two) == 1 and sent[-1][0] == "2 checklists not sent yet"
    assert operator_todo._remind(db_session, t.id, two) == 0                           # once per slot


def test_jobs_before_go_live_never_show(client, db_session, monkeypatch):
    from app.core import operator_todo

    t, g = _setup(db_session)
    priya = make_user(db_session, role=OPERATOR, tenant=t, full_name="Priya", email="priya3@example.com")
    _job(db_session, t, g, priya, "J1", "MAA/AI/1/26-27")          # in the ERP an hour ago
    monkeypatch.setattr(operator_todo, "TODO_SINCE", datetime.now(timezone.utc) + timedelta(minutes=1))
    assert login(client, priya.email).status_code == 200
    assert client.get("/api/v1/operator/app/todo").json()["todo"] == []


def test_unowned_job_tells_the_managers_once(db_session, monkeypatch):
    from app.core import operator_app, operator_todo

    t, g = _setup(db_session)
    mgr = make_user(db_session, role=MANAGER, tenant=t, full_name="Mani", email="mani@example.com")
    _phone(db_session, mgr, "ExponentPushToken[m]")
    j = _job(db_session, t, g, None, "J9")
    j.extraction_finished_at = datetime.now(timezone.utc)
    db_session.commit()
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(operator_app, "push", lambda db, toks, title, body, data=None: sent.append((title, body)) or len(toks))
    now = datetime.now(timezone.utc)
    assert operator_todo._push_unowned(db_session, t.id, now) == 1 and sent[-1][0] == "A job has no owner"
    assert "ABC Industries" in sent[-1][1]
    assert operator_todo._push_unowned(db_session, t.id, now) == 0


def test_manager_team_rows(client, db_session):
    t, g = _setup(db_session)
    priya = make_user(db_session, role=OPERATOR, tenant=t, full_name="Priya", email="priya4@example.com")
    make_user(db_session, role=OPERATOR, tenant=t, full_name="Ravi", email="ravi4@example.com")
    _job(db_session, t, g, priya, "J1", "MAA/AI/1/26-27")
    done = _job(db_session, t, g, priya, "J2", "MAA/AI/2/26-27")
    done.checklist_sent_at = datetime.now(timezone.utc)
    db_session.commit()
    mgr = make_user(db_session, role=MANAGER, tenant=t, email="mgr4@example.com")
    assert login(client, mgr.email).status_code == 200
    team = {r["owner"]: r for r in client.get("/api/v1/operator/app/todo").json()["team"]}
    assert team["Priya"]["todo"] == 1 and team["Priya"]["sent_today"] == 1 and team["Priya"]["oldest_in_erp_at"]
    assert team["Ravi"] == {"owner": "Ravi", "todo": 0, "sent_today": 0, "oldest_in_erp_at": None}


def test_pushes_follow_my_work_and_managers_see_gaps(client, db_session, monkeypatch):
    """A new job in the ERP reaches its owner AND every operator whose picks fit; one whose picks do
    not fit hears nothing. The manager sees the Shipment Type nobody follows."""
    from app.core import operator_app, operator_todo

    t, g = _setup(db_session)
    sea = TemplateGroup(tenant_id=t.id, name="Sea export", mode="Sea Export", entry_mode="excel", status="approved")
    db_session.add(sea)
    priya = make_user(db_session, role=OPERATOR, tenant=t, full_name="Priya", email="priya6@example.com")
    ravi = make_user(db_session, role=OPERATOR, tenant=t, full_name="Ravi", email="ravi6@example.com")
    anu = make_user(db_session, role=OPERATOR, tenant=t, full_name="Anu", email="anu6@example.com")
    ravi.job_owner_rule = {"streams": ["Air Import"]}
    anu.job_owner_rule = {"streams": ["Air Import"], "clients": ["Nokia"]}
    priya.job_owner_rule = {"streams": ["Air Import"], "clients": ["ABC Industries"]}
    db_session.commit()
    for u, tok in ((priya, "p"), (ravi, "r"), (anu, "a")):
        _phone(db_session, u, f"ExponentPushToken[{tok}]")
    _job(db_session, t, g, priya, "J1", "MAA/AI/1/26-27")
    got: list[tuple[list, str]] = []
    monkeypatch.setattr(operator_app, "push", lambda db, toks, title, body, data=None: got.append((toks, title)) or len(toks))

    assert operator_todo._push_new(db_session, t.id, datetime.now(timezone.utc)) == 2
    assert sorted(tok for toks, _ in got for tok in toks) == ["ExponentPushToken[p]", "ExponentPushToken[r]"]   # not Anu

    mgr = make_user(db_session, role=MANAGER, tenant=t, email="mgr6@example.com")
    assert login(client, mgr.email).status_code == 200
    gaps = client.get("/api/v1/operator/app/todo").json()["gaps"]
    assert {"stream": "Sea Export", "branch": "", "partly": False} in gaps
    assert not any(x["stream"] == "Air Import" for x in gaps)                  # Ravi follows all of Air Import
    work = client.get("/api/v1/operator/app/team-work").json()
    assert {o["name"]: o["clients"] for o in work["operators"]}["Anu"] == ["Nokia"]
    client.post("/api/v1/auth/logout")
    assert login(client, ravi.email).status_code == 200
    assert client.get("/api/v1/operator/app/team-work").status_code == 403


def test_bl_awb_label_ranks():
    from app.core.operator_todo import _bl_rank, _BL_KINDS
    kind = lambda label: None if _bl_rank(label.lower()) is None else _BL_KINDS[_bl_rank(label.lower())]
    assert kind("HBL No") == "HBL" and kind("MAWB Number") == "MAWB" and kind("MBL No") == "MBL"
    assert kind("HAWB No.") == "HAWB" and kind("Bill of Lading No") == "BL" and kind("Airway Bill Number") == "AWB"
    assert kind("HBL Date") is None and kind("Bill of Entry No") is None and kind("Invoice No") is None


def test_status_pill_is_the_websites_word_and_job_already_exists_needs_you(client, db_session):
    """19 Dec 2026: the phone shows Cargora's own status words only; "Job Already Exists" (the ERP
    already has this importer + invoice) is a job that needs the operator."""
    t, g = _setup(db_session)
    priya = make_user(db_session, role=OPERATOR, tenant=t, full_name="Priya", email="priya2@example.com")
    _job(db_session, t, g, priya, "J1", "MAA/AI/04512/26-27", gk2_status="submitted")
    exists = _job(db_session, t, g, priya, "J2", gk2_status="already_submitted", erp_status="already_submitted",
                  erp_reason="Job already exists for this invoice")
    failed = _job(db_session, t, g, priya, "J3", status="failed", erp_reason="Invoice missing")
    assert login(client, priya.email).status_code == 200
    r = client.get("/api/v1/operator/app/todo").json()
    assert r["todo"][0]["status"] == "AI - ERP Submitted"
    by_id = {x["id"]: x for x in r["needs_you"]}
    assert by_id[exists.id]["status"] == "Job Already Exists" and by_id[exists.id]["reason"] == "Job already exists for this invoice"
    assert by_id[failed.id]["status"] == "Failed"
    tabs = {x["reference"]: x["tab"] for x in r["jobs"]}
    assert tabs == {"J1": "submitted", "J2": "failed", "J3": "failed"}
    assert r["counts"] == {"all": 3, "failed": 2, "submitted": 1, "review": 0}
    made = [x["created_at"] for x in r["jobs"]]
    assert made == sorted(made, reverse=True)                     # newest mail first


def test_watchers_one_per_operator_with_a_phone(db_session):
    """Operators with a phone, each once (two phones = one), no SELECT DISTINCT over the users row:
    Postgres cannot compare its json columns, and that failure stopped every To do push (19-21 Dec 2026)."""
    from sqlalchemy import event

    from app.core.my_work import watchers

    t, _g = _setup(db_session)
    two = make_user(db_session, role=OPERATOR, tenant=t, email="w-two@example.com")
    one = make_user(db_session, role=OPERATOR, tenant=t, email="w-one@example.com")
    make_user(db_session, role=OPERATOR, tenant=t, email="w-none@example.com")   # no phone
    boss = make_user(db_session, role=MANAGER, tenant=t, email="w-boss@example.com")
    _phone(db_session, two, "tok-a")
    _phone(db_session, two, "tok-b")
    _phone(db_session, one, "tok-c")
    _phone(db_session, boss, "tok-d")

    seen: list[str] = []
    engine = db_session.get_bind()
    grab = lambda *a: seen.append(a[2])                            # noqa: E731 - (conn, cursor, statement, ...)
    event.listen(engine, "before_cursor_execute", grab)
    try:
        got = watchers(db_session, t.id)
    finally:
        event.remove(engine, "before_cursor_execute", grab)

    assert sorted(x.user.id for x in got) == sorted([two.id, one.id])
    assert not [s for s in seen if "DISTINCT users." in s]
