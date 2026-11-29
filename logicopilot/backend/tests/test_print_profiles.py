"""Office printing P3: per-user print settings, the Unassigned row, bulk set, who may edit."""
import uuid

import pytest

from app.core import printing as pr
from app.models.job import Job
from app.models.print_agent import PrintAgent, Printer
from app.models.template_group import TemplateGroup
from app.models.user import TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user


@pytest.fixture(autouse=True)
def _print_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(pr, "print_dir", lambda: tmp_path)


def _setup(db_session, allowed=True):
    t = make_tenant(db_session, name=f"P-{uuid.uuid4().hex[:5]}")
    t.print_allowed = allowed
    db_session.commit()
    ta = make_user(db_session, role=TENANT_ADMIN, tenant=t, email=f"ta-{uuid.uuid4().hex[:5]}@x.com")
    malar = make_user(db_session, role="operator", tenant=t, email=f"m-{uuid.uuid4().hex[:5]}@x.com", full_name="Malar")
    jose = make_user(db_session, role="operator", tenant=t, email=f"j-{uuid.uuid4().hex[:5]}@x.com", full_name="Jose")
    agent = PrintAgent(tenant_id=t.id, name="PC")
    db_session.add(agent)
    db_session.flush()
    p1 = Printer(tenant_id=t.id, agent_id=agent.id, name="1st floor", device="folder:///tmp/a")
    p2 = Printer(tenant_id=t.id, agent_id=agent.id, name="Ground floor", device="folder:///tmp/b")
    db_session.add_all([p1, p2])
    db_session.commit()
    return t, ta, malar, jose, p1, p2


def test_people_lists_unassigned_first_and_saves_one(client, db_session):
    _t, ta, malar, _jose, p1, _p2 = _setup(db_session)
    login(client, ta.email)
    rows = client.get("/api/v1/printing/people").json()["rows"]
    assert rows[0]["key"] == "unassigned" and {r["name"] for r in rows[1:]} == {"Malar", "Jose"}
    r = client.put(f"/api/v1/printing/people/{malar.id}", json={
        "auto_print": True, "print_when": "after_erp", "printer_id": p1.id, "desk": "1st floor, Row B",
        "copies": 2, "hours_from": "9:00", "hours_to": "18:30"})
    assert r.status_code == 200, r.text
    assert r.json() | {} == {**r.json(), "auto_print": True, "print_when": "after_erp", "printer_id": p1.id,
                             "desk": "1st floor, Row B", "copies": 2, "hours_from": "09:00", "hours_to": "18:30"}
    rows = client.get("/api/v1/printing/people").json()["rows"]
    assert next(x for x in rows if x["key"] == malar.id)["desk"] == "1st floor, Row B"


def test_validation(client, db_session):
    _t, ta, malar, _jose, p1, _p2 = _setup(db_session)
    other = _setup(db_session)
    login(client, ta.email)
    put = lambda body: client.put(f"/api/v1/printing/people/{malar.id}", json=body)
    assert put({"auto_print": True}).status_code == 422                       # no printer
    assert put({"print_when": "sometimes"}).status_code == 422
    assert put({"printer_id": other[4].id}).status_code == 422                # another customer's printer
    assert put({"hours_from": "25:00"}).status_code == 422
    assert put({"copies": 0}).status_code == 422
    assert client.put(f"/api/v1/printing/people/{other[2].id}", json={"desk": "x"}).status_code == 404


def test_unassigned_row_and_bulk(client, db_session):
    t, ta, malar, jose, p1, p2 = _setup(db_session)
    login(client, ta.email)
    assert client.put("/api/v1/printing/people/unassigned", json={"desk": "Give to team lead", "printer_id": p2.id}).status_code == 200
    r = client.post("/api/v1/printing/people/bulk", json={"keys": [malar.id, jose.id, "unassigned"],
                                                          "printer_id": p1.id, "auto_print": True})
    assert r.status_code == 200 and r.json()["saved"] == 3
    rows = {x["key"]: x for x in client.get("/api/v1/printing/people").json()["rows"]}
    assert all(rows[k]["printer_id"] == p1.id and rows[k]["auto_print"] for k in (malar.id, jose.id, "unassigned"))
    assert rows["unassigned"]["desk"] == "Give to team lead"                  # untouched by bulk
    # all or nothing
    bad = client.post("/api/v1/printing/people/bulk", json={"keys": [malar.id], "printer_id": ""})
    assert bad.status_code == 422 and "Malar" in bad.json()["detail"]
    # whose settings decide a job
    g = TemplateGroup(tenant_id=t.id, name="Air", status="approved", mode="Air Import")
    db_session.add(g)
    db_session.commit()
    assigned = Job(tenant_id=t.id, group_id=g.id, reference="JOB-A", status="extracted", assigned_operator_id=jose.id)
    loose = Job(tenant_id=t.id, group_id=g.id, reference="JOB-B", status="extracted")
    assert pr.profile_for_job(db_session, assigned).user_id == jose.id
    assert pr.profile_for_job(db_session, loose).user_id is None


def test_only_admins_edit_and_only_when_allowed(client, db_session):
    _t, ta, malar, _jose, p1, _p2 = _setup(db_session, allowed=False)
    login(client, malar.email)
    assert client.get("/api/v1/printing/people").status_code == 403
    assert client.put(f"/api/v1/printing/people/{malar.id}", json={"desk": "mine"}).status_code == 403
    client.post("/api/v1/auth/logout")
    login(client, ta.email)
    assert client.put(f"/api/v1/printing/people/{malar.id}", json={"desk": "x"}).status_code == 409


def test_print_pages_defaults_to_my_printer(client, db_session):
    t, ta, malar, _jose, _p1, p2 = _setup(db_session)
    g = TemplateGroup(tenant_id=t.id, name="Air", status="approved", mode="Air Import")
    db_session.add(g)
    db_session.flush()
    job = Job(tenant_id=t.id, group_id=g.id, reference="JOB-C", status="extracted", assigned_operator_id=malar.id)
    db_session.add(job)
    pr.save_profile(db_session, t.id, malar.id, {"printer_id": p2.id, "desk": "Row C"})
    db_session.commit()
    login(client, malar.email)
    av = client.get("/api/v1/printing/available", params={"job_id": job.id}).json()
    assert av["my_setting"]["printer_id"] == p2.id and av["my_setting"]["desk"] == "Row C"
