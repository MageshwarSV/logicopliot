"""Job owners: an unowned job goes to the operator whose rule (client, branch, shipment type) matches
most specifically (app/core/job_owner.py, 8 Dec 2026)."""
from app.core import job_owner as core
from app.models.job import Job, JobFieldValue
from app.models.template_group import TemplateGroup
from app.models.user import MANAGER, OPERATOR, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user


def _setup(db):
    t = make_tenant(db)
    make_user(db, role=TENANT_ADMIN, tenant=t)               # a company needs an active admin to log in
    g = TemplateGroup(tenant_id=t.id, name="Air import", mode="Air Import", entry_mode="excel", status="approved")
    db.add(g)
    db.commit()
    return t, g


def _job(db, t, g, client, ref="J1", erp_no=""):
    j = Job(tenant_id=t.id, group_id=g.id, reference=ref, status="extracted",
            erp_captured={"ERP_Job_No": erp_no} if erp_no else None)
    db.add(j)
    db.commit()
    db.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="Consignee", extracted_value=client))
    db.commit()
    return j


def _op(db, t, name, rule):
    u = make_user(db, role=OPERATOR, tenant=t, full_name=name)
    u.job_owner_rule = rule
    db.commit()
    return u


def test_matches_and_specificity():
    facts = {"client": "ABC Industries Pvt. Ltd.", "branch": "MAA", "stream": "Air Import"}
    assert core.matches({}, facts) == 0                                                   # empty rule never owns
    assert core.matches({"clients": ["ABC INDUSTRIES PRIVATE LIMITED"]}, facts) > 0        # spelling ignored
    assert core.matches({"branches": ["Chennai"]}, facts) > 0                              # Chennai = MAA
    assert core.matches({"branches": ["BLR"]}, facts) == 0
    named = core.matches({"clients": ["ABC Industries"], "streams": ["Air Import"]}, facts)
    general = core.matches({"branches": ["MAA"], "streams": ["Air Import"]}, facts)
    assert named > general                                                                 # a named client wins


def test_most_specific_operator_owns_the_job(db_session):
    t, g = _setup(db_session)
    priya = _op(db_session, t, "Priya", {"clients": ["ABC Industries"], "streams": ["Air Import"]})
    _op(db_session, t, "Ravi", {"streams": ["Air Import", "Sea Import"]})
    j = _job(db_session, t, g, "ABC INDUSTRIES (I) PVT LTD")
    assert core.assign_if_unowned(db_session, j) == priya.id

    other = _job(db_session, t, g, "Global Traders", ref="J2")
    assert core.pick_owner(db_session, other) != priya.id                                  # Ravi's "all clients"


def test_owned_and_unmatched_jobs_are_left_alone(db_session):
    t, g = _setup(db_session)
    a = _op(db_session, t, "A", {"streams": ["Sea Export"]})
    j = _job(db_session, t, g, "ABC Industries")
    assert core.assign_if_unowned(db_session, j) is None and j.assigned_operator_id is None
    j.assigned_operator_id = a.id
    assert core.assign_if_unowned(db_session, j) is None and j.assigned_operator_id == a.id


def test_branch_from_the_erp_job_number(db_session):
    t, g = _setup(db_session)
    j = _job(db_session, t, g, "ABC", erp_no="MAA/AI/04512/26-27")
    assert core.job_branch(db_session, j) == "MAA"


def test_manager_sets_rules_and_assigns(client, db_session):
    t, g = _setup(db_session)
    op = _op(db_session, t, "Priya", None)
    j = _job(db_session, t, g, "Prime Components")
    mgr = make_user(db_session, role=MANAGER, tenant=t)
    lr = login(client, mgr.email)
    assert lr.status_code == 200, lr.text

    resp = client.get("/api/v1/job-owners")
    assert resp.status_code == 200, resp.text
    r = resp.json()
    assert [o["id"] for o in r["operators"]] == [op.id] and r["unassigned"][0]["client"] == "Prime Components"
    assert "Air Import" in r["streams"]

    r = client.put(f"/api/v1/job-owners/{op.id}", json={"clients": ["ABC", "abc"], "branches": [], "streams": ["Air Import"]})
    assert r.status_code == 200 and r.json()["rule"]["clients"] == ["ABC"]

    r = client.post("/api/v1/job-owners/assign", json={"job_id": j.id, "user_id": op.id, "add_client": True})
    assert r.status_code == 200 and r.json()["client_added"] == "Prime Components"
    db_session.expire_all()
    assert db_session.get(Job, j.id).assigned_operator_id == op.id
    assert "Prime Components" in client.get("/api/v1/job-owners").json()["operators"][0]["rule"]["clients"]

    other = make_tenant(db_session, name="Other")
    stranger = make_user(db_session, role=OPERATOR, tenant=other)
    assert client.put(f"/api/v1/job-owners/{stranger.id}", json={}).status_code == 404     # another company's operator


def test_operator_cannot_set_rules(client, db_session):
    t, _g = _setup(db_session)
    op = _op(db_session, t, "Priya", None)
    login(client, op.email)
    assert client.get("/api/v1/job-owners").status_code == 403


def test_clients_come_from_live_impex_too(client, db_session):
    from datetime import date

    from app.models.erp_job_register import ErpJobRegister

    t, g = _setup(db_session)
    _job(db_session, t, g, "ABC Industries Pvt Ltd")
    for no, party in (("MAA/AI/1/26-27", "ABC INDUSTRIES PRIVATE LIMITED"), ("MAA/AI/2/26-27", "Never On Cargora Ltd")):
        db_session.add(ErpJobRegister(tenant_id=t.id, erp_job_no=no, job_date=date.today(), branch="MAA",
                                      stream="Air Import", party_name=party))
    db_session.commit()
    mgr = make_user(db_session, role=MANAGER, tenant=t, email="mgr-reg@example.com")
    assert login(client, mgr.email).status_code == 200
    got = client.get("/api/v1/job-owners/clients").json()["clients"]
    names = [c["name"] for c in got]
    assert "Never On Cargora Ltd" in names                                  # only in Live IMPEX
    assert len([n for n in names if "ABC" in n.upper()]) == 1               # one ABC, both spellings
    assert next(c for c in got if "ABC" in c["name"].upper())["jobs"] == 2
    assert [c["name"] for c in client.get("/api/v1/job-owners/clients?q=never").json()["clients"]] == ["Never On Cargora Ltd"]
