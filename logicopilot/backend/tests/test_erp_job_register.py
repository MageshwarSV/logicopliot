"""ERP job register: a Live IMPEX Pending / Completed Jobs export -> jobs in the ERP vs Cargora."""
import io
from datetime import date

from app.core import erp_job_register as reg
from app.models.erp_job_register import ErpJobRegister
from app.models.job import Job
from app.models.template_group import TemplateGroup
from app.models.user import SUPER_ADMIN
from tests.conftest import login, make_tenant, make_user

HEAD = ["Job No", "Job Date", "Type", "Mode", "Party Name", "BE/SB No.", "BE/SB Date", "Invoice No", "Invoice Date",
        "Invoice Header", "Load Port", "Dest Port"]
ROWS = [
    ["MAA/SI/04157/26-27", "05-Dec-2026", "Import", "Sea", "NOKIA SOLUTIONS AND NETWORKS", "", "", "125626", "20-Nov-2026", "IND CHOKE", "(CNSHA) Shanghai", "(INMAA1) Chennai"],
    ["MAA/AI/36465/26-27", "05-Dec-2026", "Import", "Air", "NOKIA SOLUTIONS AND NETWORKS", "", "", "X1", "", "", "(CNPVG) Shanghai", "(INMAA4) Chennai"],
    ["MUM/SE/0843/26-27", "05-Dec-2026", "Export", "Sea", "CARBORUNDUM UNIVERSAL", "9317139", "05-Dec-2026", "JBREX/02", "", "", "(INNSA1) Nhava Sheva", "(ZADUR) Durban"],
    ["Total: 3", "", "", "", "", "", "", "", "", "", "", ""],
]


def _html() -> bytes:
    tr = lambda cells, tag="td": "<tr>" + "".join(f"<{tag}>{c}</{tag}>" for c in cells) + "</tr>"
    return ("<html><body><table>" + tr(["Pending Jobs"]) + tr(HEAD, "th") + "".join(tr(r) for r in ROWS)
            + "</table></body></html>").encode()


def _xlsx() -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.append(["Completed Jobs"])
    ws.append(HEAD)
    for r in ROWS:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_the_report_export_is_read_as_html_or_xlsx():
    for data, name in ((_html(), "PendingJobs.xls"), (_xlsx(), "CompletedJobs.xlsx")):
        rows = reg.read_report(data, name)
        assert [r["erp_job_no"] for r in rows] == ["MAA/SI/04157/26-27", "MAA/AI/36465/26-27", "MUM/SE/0843/26-27"]
        assert rows[0]["stream"] == "Sea Import" and rows[0]["branch"] == "MAA" and rows[0]["job_date"] == date(2026, 12, 5)
        assert rows[2]["stream"] == "Sea Export" and rows[2]["be_sb_no"] == "9317139" and rows[2]["be_sb_date"] == date(2026, 12, 5)


def test_upload_matches_cargora_jobs_and_counts_the_gap(client, db_session):
    t = make_tenant(db_session)
    g = TemplateGroup(tenant_id=t.id, name="Air Import", status="approved", mode="Air Import")
    db_session.add(g)
    db_session.commit()
    db_session.add(Job(tenant_id=t.id, group_id=g.id, reference="x", status="extracted",
                       erp_captured={"ERP_Job_No": {"value": "MAA/AI/36465/26-27"}}))
    db_session.commit()
    admin = make_user(db_session, role=SUPER_ADMIN)
    assert login(client, admin.email).status_code == 200

    r = client.post("/api/v1/erp-register/upload", data={"tenant_id": t.id},
                    files={"file": ("PendingJobs.xls", _html(), "application/vnd.ms-excel")})
    assert r.status_code == 200, r.text
    assert r.json()["read"] == 3 and r.json()["added"] == 3 and r.json()["matched"] == 1 and r.json()["report"] == "pending"
    again = client.post("/api/v1/erp-register/upload", data={"tenant_id": t.id, "report": "completed"},
                        files={"file": ("x.xlsx", _xlsx(), "application/octet-stream")}).json()
    assert again["added"] == 0 and again["updated"] == 3                                   # no duplicates

    s = client.get("/api/v1/erp-register/summary", params={"tenant_id": t.id}).json()      # opens on the newest day
    assert s["from"] == "2026-12-05" and s["total"] == 3 and s["cargora"] == 1 and s["gap"] == 2 and s["share"] == 33
    streams = {x["name"]: x for x in s["by_stream"]}
    assert streams["Air Import"]["cargora"] == 1 and streams["Sea Import"]["gap"] == 1
    assert {x["name"] for x in s["by_branch"]} == {"MAA", "MUM"}
    assert [j["erp_job_no"] for j in s["gap_jobs"]] == ["MUM/SE/0843/26-27", "MAA/SI/04157/26-27"]
    assert db_session.query(ErpJobRegister).count() == 3


def test_a_file_without_the_job_list_is_refused(client, db_session):
    t = make_tenant(db_session)
    admin = make_user(db_session, role=SUPER_ADMIN)
    login(client, admin.email)
    r = client.post("/api/v1/erp-register/upload", data={"tenant_id": t.id},
                    files={"file": ("x.csv", b"name,city\nA,B\n", "text/csv")})
    assert r.status_code == 400 and "Job No" in r.json()["detail"]
