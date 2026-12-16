"""ERP Job Register > All jobs: the paged list of every register row with every column."""
from datetime import date

from app.models.erp_job_register import ErpJobRegister
from app.models.user import SUPER_ADMIN
from tests.conftest import login, make_tenant, make_user


def test_jobs_list_pages_every_column(client, db_session):
    """ERP Job Register > All jobs (16 Dec 2026): every column, a page at a time, search + quotation filter."""
    t = make_tenant(db_session)
    for i in range(12):
        db_session.add(ErpJobRegister(tenant_id=t.id, erp_job_no=f"MAA/SI/{i:05d}/26-27", job_date=date(2026, 12, 1 + i),
                                      branch="MAA", job_type="Import", be_sb_no=f"57{i:05d}", report="pending",
                                      quotation="NOKIA" if i < 3 else "", quotation_branch="ORAGADAM" if i < 3 else ""))
    db_session.commit()
    login(client, make_user(db_session, role=SUPER_ADMIN).email)
    r = client.get("/api/v1/erp-register/jobs", params={"tenant_id": t.id, "page": 2, "page_size": 10}).json()
    assert r["total"] == 12 and len(r["rows"]) == 2 and r["rows"][0]["erp_job_no"] == "MAA/SI/00001/26-27"
    keys = [c["key"] for c in r["columns"]]
    assert keys[0] == "erp_job_no" and "quotation_error" in keys and "net_wt" in keys and "tenant_id" not in keys
    assert client.get("/api/v1/erp-register/jobs", params={"tenant_id": t.id, "quotation": "missing"}).json()["total"] == 9
    assert client.get("/api/v1/erp-register/jobs", params={"tenant_id": t.id, "q": "00011"}).json()["total"] == 1
    assert client.get("/api/v1/erp-register/jobs", params={"tenant_id": t.id, "quotation": "has"}).json()["total"] == 3
    assert client.get("/api/v1/erp-register/jobs", params={"tenant_id": t.id, "quotation": "empty"}).json()["total"] == 9
    assert r["branches"] == ["MAA"]
