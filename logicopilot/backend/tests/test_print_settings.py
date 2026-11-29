"""Office printing P2: the customer's switches, who may change them, and "Send to office printer"
from Print pages (with the cover sheet)."""
import uuid

import fitz
import pytest

from app.core import printing as pr
from app.models.job import Job
from app.models.print_agent import PrintAgent, Printer, PrintJob
from app.models.template_group import TemplateGroup
from app.models.user import SUPER_ADMIN, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user


@pytest.fixture(autouse=True)
def _print_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(pr, "print_dir", lambda: tmp_path)
    return tmp_path


def _pdf(pages=2) -> bytes:
    d = fitz.open()
    for i in range(pages):
        d.new_page().insert_text((72, 72), f"page {i + 1}")
    data = d.tobytes()
    d.close()
    return data


def _setup(db_session, allowed=True):
    t = make_tenant(db_session, name=f"P-{uuid.uuid4().hex[:5]}")
    t.print_allowed = allowed
    g = TemplateGroup(tenant_id=t.id, name="Air Import", status="approved", mode="Air Import")
    db_session.add(g)
    db_session.commit()
    make_user(db_session, role=TENANT_ADMIN, tenant=t, email=f"ta0-{uuid.uuid4().hex[:5]}@x.com")  # operators need one to log in
    op = make_user(db_session, role="operator", tenant=t, email=f"op-{uuid.uuid4().hex[:5]}@x.com", full_name="Malar")
    job = Job(tenant_id=t.id, group_id=g.id, reference="JOB-PRINT1", status="extracted", assigned_operator_id=op.id)
    agent = PrintAgent(tenant_id=t.id, name="Office PC")
    db_session.add_all([job, agent])
    db_session.flush()
    printer = Printer(tenant_id=t.id, agent_id=agent.id, name="1st floor", device="folder:///tmp/p")
    db_session.add(printer)
    db_session.commit()
    return t, op, job, printer


def test_only_saas_admin_allows_and_tenant_admin_sets_switches(client, db_session):
    t, _op, _job, _p = _setup(db_session, allowed=False)
    ta = make_user(db_session, role=TENANT_ADMIN, tenant=t, email=f"ta-{uuid.uuid4().hex[:5]}@x.com")
    login(client, ta.email)
    assert client.get("/api/v1/printing/settings").json()["allowed"] is False
    assert client.put("/api/v1/printing/settings/allowed", json={"tenant_id": t.id, "allowed": True}).status_code == 403
    assert client.put("/api/v1/printing/settings", json={"cover_sheet": False}).status_code == 409   # not allowed yet
    assert client.post("/api/v1/printing/agents", json={"name": "PC"}).status_code == 409
    client.post("/api/v1/auth/logout")

    sa = make_user(db_session, role=SUPER_ADMIN, email=f"sa-{uuid.uuid4().hex[:5]}@x.com")
    login(client, sa.email)
    r = client.put("/api/v1/printing/settings/allowed", json={"tenant_id": t.id, "allowed": True})
    assert r.status_code == 200 and r.json()["allowed"] is True
    client.post("/api/v1/auth/logout")

    login(client, ta.email)
    r = client.put("/api/v1/printing/settings", json={"auto_print_enabled": True, "cover_sheet": False})
    assert r.json() == {**r.json(), "allowed": True, "auto_print_enabled": True, "cover_sheet": False}


def test_disallowing_cancels_waiting_prints(client, db_session):
    t, _op, _job, printer = _setup(db_session)
    pj = pr.queue_pdf(db_session, printer, _pdf(), kind="manual", title="x", pages=2)
    db_session.commit()
    sa = make_user(db_session, role=SUPER_ADMIN, email=f"sa-{uuid.uuid4().hex[:5]}@x.com")
    login(client, sa.email)
    r = client.put("/api/v1/printing/settings/allowed", json={"tenant_id": t.id, "allowed": False})
    assert r.json()["cancelled"] == 1
    db_session.refresh(pj)
    assert pj.status == "cancelled"


def test_available_printers_hidden_when_not_allowed(client, db_session):
    _t, op, job, _p = _setup(db_session, allowed=False)
    login(client, op.email)
    assert client.get("/api/v1/printing/available", params={"job_id": job.id}).json() == {
        "allowed": False, "printers": [], "can_send": False}


def test_send_job_adds_cover_sheet_and_queues(client, db_session, _print_dir):
    _t, op, job, printer = _setup(db_session)
    login(client, op.email)
    av = client.get("/api/v1/printing/available", params={"job_id": job.id}).json()
    assert av["allowed"] and av["can_send"] and av["printers"][0]["name"] == "1st floor"
    r = client.post(f"/api/v1/printing/send-job/{job.id}", data={"printer_id": printer.id},
                    files={"file": ("p.pdf", _pdf(2), "application/pdf")})
    assert r.status_code == 200, r.text
    pj = db_session.get(PrintJob, r.json()["print_job"]["id"])
    assert pj.pages == 3 and pj.kind == "manual" and pj.job_id == job.id     # cover + 2
    with fitz.open(pj.file_path) as d:
        first = d[0].get_text()
    assert "MALAR" in first and "JOB-PRINT1" in first


def test_send_job_without_cover_sheet(client, db_session):
    t, op, job, printer = _setup(db_session)
    t.print_cover_sheet = False
    db_session.commit()
    login(client, op.email)
    r = client.post(f"/api/v1/printing/send-job/{job.id}", data={"printer_id": printer.id},
                    files={"file": ("p.pdf", _pdf(2), "application/pdf")})
    assert db_session.get(PrintJob, r.json()["print_job"]["id"]).pages == 2


def test_send_job_refuses_bad_input(client, db_session):
    _t, op, job, printer = _setup(db_session)
    other_t, _o, _j, other_printer = _setup(db_session)
    login(client, op.email)
    bad = client.post(f"/api/v1/printing/send-job/{job.id}", data={"printer_id": printer.id},
                      files={"file": ("p.pdf", b"not a pdf", "application/pdf")})
    assert bad.status_code == 422
    foreign = client.post(f"/api/v1/printing/send-job/{job.id}", data={"printer_id": other_printer.id},
                          files={"file": ("p.pdf", _pdf(1), "application/pdf")})
    assert foreign.status_code == 404


def test_manager_sees_printers_but_cannot_send(client, db_session):
    t, _op, job, printer = _setup(db_session)
    mgr = make_user(db_session, role="manager", tenant=t, email=f"m-{uuid.uuid4().hex[:5]}@x.com")
    login(client, mgr.email)
    assert client.get("/api/v1/printing/available", params={"job_id": job.id}).json()["can_send"] is False
    r = client.post(f"/api/v1/printing/send-job/{job.id}", data={"printer_id": printer.id},
                    files={"file": ("p.pdf", _pdf(1), "application/pdf")})
    assert r.status_code == 403


def test_switching_auto_print_on_stamps_the_time_and_retry_rebuilds(client, db_session):
    t, _op, job, printer = _setup(db_session)
    ta = make_user(db_session, role=TENANT_ADMIN, tenant=t, email=f"ta2-{uuid.uuid4().hex[:5]}@x.com")
    login(client, ta.email)
    assert t.auto_print_enabled_at is None
    client.put("/api/v1/printing/settings", json={"auto_print_enabled": True})
    db_session.refresh(t)
    first = t.auto_print_enabled_at
    assert first is not None
    client.put("/api/v1/printing/settings", json={"cover_sheet": False})     # other changes keep the stamp
    db_session.refresh(t)
    assert t.auto_print_enabled_at == first
    pj = PrintJob(tenant_id=t.id, printer_id=printer.id, job_id=job.id, kind="ready_for_review",
                  status="failed", error="Could not prepare", attempts=3)
    db_session.add(pj)
    db_session.commit()
    r = client.post(f"/api/v1/printing/jobs/{pj.id}/retry")
    assert r.status_code == 200 and r.json()["status"] == "preparing"
