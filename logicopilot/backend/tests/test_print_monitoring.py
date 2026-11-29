"""Office printing P5: monitoring - the Application Health box, alerts for an offline agent and
failed prints, Production Support's overview and Retry."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.core import printing as pr
from app.core import support_alerts
from app.core.support_health import components
from app.models.print_agent import PrintAgent, Printer, PrintJob
from app.models.support_activity import SupportActivity
from app.models.user import SUPPORT, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user

NOW = datetime.now(timezone.utc)


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setattr(pr, "print_dir", lambda: tmp_path)
    monkeypatch.setattr(pr, "in_office_hours", lambda now=None: True)
    monkeypatch.setattr(support_alerts, "_push", lambda db, raised: None)


def _setup(db_session, seen_ago=timedelta(seconds=10), printers=1):
    t = make_tenant(db_session, name=f"M-{uuid.uuid4().hex[:5]}")
    t.print_allowed = True
    agent = PrintAgent(tenant_id=t.id, name="Chennai PC", paired_at=NOW, last_seen_at=NOW - seen_ago)
    db_session.add(agent)
    db_session.flush()
    for i in range(printers):
        db_session.add(Printer(tenant_id=t.id, agent_id=agent.id, name=f"Floor {i}", device="folder:///tmp/x"))
    db_session.commit()
    return t, agent


def _printing_box(db):
    return next((b for b in components(db)["components"] if b["key"] == "printing"), None)


def test_no_box_until_some_customer_uses_printing(db_session):
    make_tenant(db_session, name=f"N-{uuid.uuid4().hex[:5]}")
    assert _printing_box(db_session) is None


def test_box_ok_then_down_when_agent_silent(db_session):
    t, agent = _setup(db_session)
    box = _printing_box(db_session)
    assert box["status"] == "ok" and "1/1 print agents online" in box["detail"]
    agent.last_seen_at = NOW - timedelta(minutes=25)
    db_session.commit()
    box = _printing_box(db_session)
    assert box["status"] == "down" and "Chennai PC" in box["detail"]


def test_offline_outside_office_hours_is_only_a_warning(db_session, monkeypatch):
    monkeypatch.setattr(pr, "in_office_hours", lambda now=None: False)
    _setup(db_session, seen_ago=timedelta(hours=3))
    assert _printing_box(db_session)["status"] == "warn"


def test_agent_without_printers_is_not_a_problem(db_session):
    _setup(db_session, seen_ago=timedelta(hours=3), printers=0)
    assert _printing_box(db_session)["status"] == "ok"


def test_alerts_offline_agent_and_failed_print_once(db_session):
    t, agent = _setup(db_session, seen_ago=timedelta(minutes=30))
    printer = db_session.query(Printer).filter(Printer.agent_id == agent.id).first()
    db_session.add(PrintJob(tenant_id=t.id, printer_id=printer.id, kind="manual", status="failed",
                            title="JOB-ABC123 · sent by Malar", error="Paper out"))
    db_session.commit()
    since = NOW - timedelta(minutes=5)
    raised = support_alerts.check_once(db_session, since)
    assert any("Print agent 'Chennai PC'" in r for r in raised)
    assert any("JOB-ABC123" in r and "Paper out" in r for r in raised)
    assert not any("Office printing is DOWN" in r for r in raised)        # no duplicate generic alert
    assert support_alerts.check_once(db_session, since) == []               # not repeated within the hour


def test_support_sees_every_customer_and_can_retry(client, db_session):
    t, agent = _setup(db_session)
    printer = db_session.query(Printer).filter(Printer.agent_id == agent.id).first()
    pj = pr.queue_pdf(db_session, printer, b"%PDF-1.4 test", kind="manual", title="JOB-RETRY · sent by Jose", pages=1)
    pr._finish(pj, "failed", "Printer offline")
    db_session.commit()
    sup = make_user(db_session, role=SUPPORT, email=f"sup-{uuid.uuid4().hex[:5]}@x.com")
    login(client, sup.email)
    ov = client.get("/api/v1/printing/overview").json()
    assert any(a["name"] == "Chennai PC" for a in ov["agents"]) and ov["failed"][0]["title"].startswith("JOB-RETRY")
    r = client.post(f"/api/v1/printing/jobs/{pj.id}/retry")
    assert r.status_code == 200 and r.json()["status"] == "queued"
    assert db_session.query(SupportActivity).filter(SupportActivity.kind == "retry").count() == 1
    # Support still cannot change printers or settings
    assert client.post(f"/api/v1/printing/printers/{printer.id}/test").status_code == 403


def test_tenant_admin_overview_is_their_own(client, db_session):
    _setup(db_session)
    t2, _a2 = _setup(db_session)
    ta = make_user(db_session, role=TENANT_ADMIN, tenant=t2, email=f"ta-{uuid.uuid4().hex[:5]}@x.com")
    login(client, ta.email)
    ov = client.get("/api/v1/printing/overview").json()
    assert {a["tenant_id"] for a in ov["agents"]} == {t2.id}
