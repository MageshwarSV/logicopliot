"""Office printing P1: pairing, the agent's own login, the queue (claim / lease / retry / expiry),
revoke, and customer isolation."""
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.core import printing as pr
from app.models.print_agent import PrintAgent, PrintJob
from app.models.user import TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user


@pytest.fixture(autouse=True)
def _print_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(pr, "print_dir", lambda: tmp_path)
    return tmp_path


def _admin(client, db_session, name="Print Co", allowed=True):
    t = make_tenant(db_session, name=name)
    t.print_allowed = allowed
    db_session.commit()
    u = make_user(db_session, role=TENANT_ADMIN, tenant=t, email=f"ta-{name.replace(' ', '')}@x.com")
    assert login(client, u.email).status_code == 200
    return t


def _paired_agent(client, db_session):
    """A tenant admin adds an agent and a folder printer; the agent pairs. -> (headers, printer id)"""
    r = client.post("/api/v1/printing/agents", json={"name": "Office PC"})
    assert r.status_code == 200, r.text
    code = r.json()["pairing_code"]
    agent_id = r.json()["agent"]["id"]
    p = client.post("/api/v1/printing/printers", json={"agent_id": agent_id, "name": "1st floor",
                                                       "device": "folder:///tmp/x"})
    assert p.status_code == 200, p.text
    r = client.post("/api/v1/print-agent/pair", json={"code": code, "platform": "Test", "version": "1.0.0"})
    assert r.status_code == 200, r.text
    return {"X-Print-Agent-Token": r.json()["token"]}, p.json()["id"], code


def test_pairing_code_works_once(client, db_session):
    _admin(client, db_session)
    headers, _printer, code = _paired_agent(client, db_session)
    assert headers["X-Print-Agent-Token"].startswith("cpa_")
    assert client.post("/api/v1/print-agent/pair", json={"code": code}).status_code == 400
    assert client.post("/api/v1/print-agent/pair", json={"code": "ZZZZZZZZ"}).status_code == 400


def test_expired_code_is_refused(client, db_session):
    _admin(client, db_session)
    r = client.post("/api/v1/printing/agents", json={"name": "Late PC"})
    agent = db_session.get(PrintAgent, r.json()["agent"]["id"])
    agent.pairing_expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()
    assert client.post("/api/v1/print-agent/pair", json={"code": r.json()["pairing_code"]}).status_code == 400


def test_agent_needs_its_token(client, db_session):
    _admin(client, db_session)
    assert client.get("/api/v1/print-agent/next?wait=0").status_code == 401
    assert client.get("/api/v1/print-agent/next?wait=0", headers={"X-Print-Agent-Token": "cpa_nope"}).status_code == 401


def test_test_print_goes_through_the_queue(client, db_session, _print_dir):
    _admin(client, db_session)
    h, printer_id, _ = _paired_agent(client, db_session)
    r = client.post(f"/api/v1/printing/printers/{printer_id}/test")
    assert r.status_code == 200 and r.json()["agent_online"] is True
    pj_id = r.json()["print_job"]["id"]

    job = client.get("/api/v1/print-agent/next?wait=0", headers=h)
    assert job.status_code == 200 and job.json()["id"] == pj_id
    assert job.json()["printer"]["device"] == "folder:///tmp/x"
    pdf = client.get(f"/api/v1/print-agent/jobs/{pj_id}/file", headers=h)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert client.get("/api/v1/print-agent/next?wait=0", headers=h).status_code == 204  # nothing else
    r = client.post(f"/api/v1/print-agent/jobs/{pj_id}/result", headers=h, json={"ok": True})
    assert r.json()["status"] == "printed"
    assert list(_print_dir.glob("*.pdf")) == []          # PDF removed once printed
    jobs = client.get("/api/v1/printing/jobs").json()["items"]
    assert jobs[0]["status"] == "printed" and jobs[0]["kind"] == "test"


def test_failure_is_retried_then_fails_then_retry_button(client, db_session):
    _admin(client, db_session)
    h, printer_id, _ = _paired_agent(client, db_session)
    pj_id = client.post(f"/api/v1/printing/printers/{printer_id}/test").json()["print_job"]["id"]
    for attempt in range(1, pr.MAX_ATTEMPTS + 1):
        pj = db_session.get(PrintJob, pj_id)
        db_session.refresh(pj)
        pj.not_before = None                       # skip the wait between attempts
        db_session.commit()
        assert client.get("/api/v1/print-agent/next?wait=0", headers=h).status_code == 200
        r = client.post(f"/api/v1/print-agent/jobs/{pj_id}/result", headers=h,
                        json={"ok": False, "error": "Paper out", "retryable": True})
        assert r.json()["status"] == ("failed" if attempt == pr.MAX_ATTEMPTS else "queued")
    pj = db_session.get(PrintJob, pj_id)
    db_session.refresh(pj)
    assert pj.error == "Paper out" and pj.file_path and Path(pj.file_path).exists()  # kept for Retry
    assert client.post(f"/api/v1/printing/jobs/{pj_id}/retry").json()["status"] == "queued"


def test_lost_agent_lease_is_offered_again_as_possible_duplicate(client, db_session):
    _admin(client, db_session)
    h, printer_id, _ = _paired_agent(client, db_session)
    pj_id = client.post(f"/api/v1/printing/printers/{printer_id}/test").json()["print_job"]["id"]
    # claimed but never downloaded (e.g. the answer was lost in a server restart): back, no duplicate mark
    assert client.get("/api/v1/print-agent/next?wait=0", headers=h).status_code == 200
    pj = db_session.get(PrintJob, pj_id)
    pj.claimed_until = datetime.now(timezone.utc) - timedelta(seconds=1)
    db_session.commit()
    again = client.get("/api/v1/print-agent/next?wait=0", headers=h)
    assert again.status_code == 200 and again.json()["possibly_duplicate"] is False
    # downloaded, then the agent went silent: offered again, marked possibly printed twice
    assert client.get(f"/api/v1/print-agent/jobs/{pj_id}/file", headers=h).status_code == 200
    db_session.refresh(pj)
    assert pj.claimed_until and (pj.claimed_until.replace(tzinfo=timezone.utc) - datetime.now(timezone.utc)) > timedelta(minutes=4)
    pj.claimed_until = datetime.now(timezone.utc) - timedelta(seconds=1)
    db_session.commit()
    third = client.get("/api/v1/print-agent/next?wait=0", headers=h)
    assert third.status_code == 200 and third.json()["possibly_duplicate"] is True


def test_expired_print_is_never_printed(client, db_session):
    _admin(client, db_session)
    h, printer_id, _ = _paired_agent(client, db_session)
    pj_id = client.post(f"/api/v1/printing/printers/{printer_id}/test").json()["print_job"]["id"]
    pj = db_session.get(PrintJob, pj_id)
    pj.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()
    assert client.get("/api/v1/print-agent/next?wait=0", headers=h).status_code == 204
    db_session.refresh(pj)
    assert pj.status == "expired" and pj.file_path is None


def test_revoke_stops_the_agent(client, db_session):
    _admin(client, db_session)
    h, _printer, _ = _paired_agent(client, db_session)
    agent_id = client.get("/api/v1/printing/agents").json()["items"][0]["id"]
    assert client.post(f"/api/v1/printing/agents/{agent_id}/revoke").json()["revoked"] is True
    assert client.get("/api/v1/print-agent/next?wait=0", headers=h).status_code == 401


def test_customers_are_isolated(client, db_session):
    _admin(client, db_session, name="Alpha Co")
    h_a, printer_a, _ = _paired_agent(client, db_session)
    pj_a = client.post(f"/api/v1/printing/printers/{printer_a}/test").json()["print_job"]["id"]
    client.post("/api/v1/auth/logout")
    _admin(client, db_session, name="Beta Co")
    assert client.get("/api/v1/printing/agents").json()["items"] == []
    assert client.post(f"/api/v1/printing/printers/{printer_a}/test").status_code == 404
    h_b, _printer_b, _ = _paired_agent(client, db_session)
    # Beta's agent never gets, downloads or reports Alpha's print
    assert client.get("/api/v1/print-agent/next?wait=0", headers=h_b).status_code == 204
    assert client.get(f"/api/v1/print-agent/jobs/{pj_a}/file", headers=h_b).status_code == 404
    assert client.get("/api/v1/print-agent/next?wait=0", headers=h_a).json()["id"] == pj_a


def test_heartbeat_records_printers_and_offers_update(client, db_session):
    _admin(client, db_session)
    h, _printer, _ = _paired_agent(client, db_session)
    r = client.post("/api/v1/print-agent/heartbeat", headers=h,
                    json={"version": "0.9.0", "platform": "Windows 11", "printers": [{"name": "Canon", "status": "3"}]})
    assert r.status_code == 200 and r.json()["latest_version"]          # read from the agent program
    a = client.get("/api/v1/printing/agents").json()["items"][0]
    assert a["online"] and a["version"] == "0.9.0" and a["printers_seen"][0]["name"] == "Canon"
    upd = client.get("/api/v1/print-agent/update", headers=h)
    assert upd.status_code == 200 and b"class Agent" in upd.content
