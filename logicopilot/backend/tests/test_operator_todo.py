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
    db.commit()
    return j


def test_todo_needs_you_swipe_and_undo(client, db_session):
    t, g = _setup(db_session)
    priya = make_user(db_session, role=OPERATOR, tenant=t, full_name="Priya", email="priya@example.com")
    ravi = make_user(db_session, role=OPERATOR, tenant=t, full_name="Ravi", email="ravi@example.com")
    mine = _job(db_session, t, g, priya, "J1", "MAA/AI/04512/26-27")
    _job(db_session, t, g, ravi, "J2", "MAA/AI/04513/26-27")                                   # Ravi's, not on Priya's list
    stopped = _job(db_session, t, g, priya, "J3", status="failed", erp_reason="Invoice missing")
    _job(db_session, t, g, priya, "J4")                                                          # still on its way: nowhere

    assert login(client, priya.email).status_code == 200
    r = client.get("/api/v1/operator/app/todo").json()
    assert [x["erp_job_no"] for x in r["todo"]] == ["MAA/AI/04512/26-27"]
    assert r["todo"][0]["client"] == "ABC Industries" and r["todo"][0]["invoice_no"] == "INV/77"
    assert [x["id"] for x in r["needs_you"]] == [stopped.id] and r["needs_you"][0]["reason"] == "Invoice missing"

    assert client.post(f"/api/v1/operator/app/jobs/{mine.id}/checklist-sent", json={"sent": True}).status_code == 200
    r = client.get("/api/v1/operator/app/todo").json()
    assert r["todo"] == [] and [x["id"] for x in r["sent_today"]] == [mine.id]
    db_session.expire_all()
    assert db_session.get(Job, mine.id).checklist_sent_by_id == priya.id

    client.post(f"/api/v1/operator/app/jobs/{mine.id}/checklist-sent", json={"sent": False})        # Undo
    assert [x["id"] for x in client.get("/api/v1/operator/app/todo").json()["todo"]] == [mine.id]

    other = db_session.query(Job).filter(Job.reference == "J2").one()
    assert client.post(f"/api/v1/operator/app/jobs/{other.id}/checklist-sent", json={"sent": True}).status_code == 404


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
