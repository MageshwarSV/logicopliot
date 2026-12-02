"""User Job Summary: the ERP branch filter (default all branches) and the same report in
Production Support (one customer, or all customers with each user's customer)."""
import io
import uuid
from datetime import datetime, timezone

import openpyxl

from app.models.erp_script import ErpScript
from app.models.job import Job, JobFieldValue
from app.models.template_group import TemplateGroup
from app.models.user import OPERATOR, SUPPORT, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user

DAY = {"date_from": "2026-11-17", "date_to": "2026-11-17"}


def _setup(db_session, name):
    t = make_tenant(db_session, name=name)
    ops = [make_user(db_session, role=OPERATOR, tenant=t, email=f"o{i}-{uuid.uuid4().hex}@x.com", full_name=f"{name} Op{i}") for i in (1, 2)]
    g = TemplateGroup(tenant_id=t.id, name="Sea import", status="approved", mode="Sea Import")
    db_session.add(g)
    db_session.commit()
    db_session.add(ErpScript(tenant_id=t.id, name="ERP", url="https://erp", status="ready", template_ids=[g.id], branch_field="Destination"))
    when = datetime(2026, 11, 17, 6, 0, tzinfo=timezone.utc)
    for i, (op, branch) in enumerate([(ops[0], "Bangalore"), (ops[0], "Chennai"), (ops[1], "Chennai"), (ops[1], None)]):
        j = Job(tenant_id=t.id, group_id=g.id, reference=f"{name}-{i}", status="extracted", created_by_id=op.id, created_at=when)
        db_session.add(j)
        db_session.commit()
        if branch:
            db_session.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="Destination", extracted_value=branch))
    db_session.commit()
    return t, ops


def test_branch_filter_defaults_to_all(client, db_session):
    t, ops = _setup(db_session, "4S")
    admin = make_user(db_session, role=TENANT_ADMIN, tenant=t, email=f"ta-{uuid.uuid4().hex}@x.com")
    login(client, admin.email)
    allb = client.get("/api/v1/jobs/user-summary", params=DAY).json()
    assert allb["branches"] == ["Bangalore", "Chennai"] and allb["branch"] is None and allb["totals"]["total"] == 4
    ch = client.get("/api/v1/jobs/user-summary", params={**DAY, "branch": "Chennai"}).json()
    assert ch["totals"]["total"] == 2 and {u["name"]: u["total"] for u in ch["users"]} == {"4S Op1": 1, "4S Op2": 1}
    blr = client.get("/api/v1/jobs/user-summary", params={**DAY, "branch": "Bangalore"}).json()
    assert [(u["name"], u["total"]) for u in blr["users"]] == [("4S Op1", 1)]          # idle operators not listed for one branch
    wb = openpyxl.load_workbook(io.BytesIO(client.get("/api/v1/jobs/user-summary/export", params={**DAY, "branch": "Chennai"}).content))
    assert "Chennai" in wb.active["A1"].value


def test_production_support_sees_one_or_all_customers(client, db_session):
    a, _ = _setup(db_session, "4S")
    b, _ = _setup(db_session, "Other")
    sup = make_user(db_session, role=SUPPORT, email=f"sup-{uuid.uuid4().hex}@x.com")
    login(client, sup.email)
    every = client.get("/api/v1/support/user-summary", params=DAY).json()
    assert every["totals"]["total"] == 8 and {"4S", "Other"} <= {c["name"] for c in every["customers"]}
    assert {u["customer"] for u in every["users"] if u["user_id"]} == {"4S", "Other"}
    one = client.get("/api/v1/support/user-summary", params={**DAY, "tenant_id": a.id, "branch": "Chennai"}).json()
    assert one["totals"]["total"] == 2 and one["customer_name"] == "4S" and all(u["customer"] == "" for u in one["users"])
    x = client.get("/api/v1/support/user-summary/export", params={**DAY, "tenant_id": a.id})
    assert x.status_code == 200 and "4S" in openpyxl.load_workbook(io.BytesIO(x.content)).active["A1"].value
    assert client.get("/api/v1/support/user-summary", params={**DAY, "tenant_id": "nope"}).status_code == 404
