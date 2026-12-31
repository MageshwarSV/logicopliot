"""ERP job register: a Live IMPEX Pending / Completed Jobs export -> jobs in the ERP vs Cargora."""
import io
from datetime import date

from app.core import erp_job_register as reg
from app.models.erp_job_register import ErpJobRegister
from app.models.job import Job, JobFieldValue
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


def test_the_report_guard_lets_generate_through_only_on_a_report_screen():
    from app.core.erp_register_pull import ReportGuard

    class Req:
        method = "POST"
        url = "https://erp.example/Reports/PendingJobs.aspx"
        post_data = "__EVENTTARGET=ctl00%24btnGenerate&__EVENTARGUMENT="

    class Route:
        request = Req()
        done = ""

        def continue_(self):
            self.done = "sent"

        def abort(self):
            self.done = "blocked"
    g = ReportGuard(logged_in=True)
    r = Route()
    g.handle(r)
    assert r.done == "blocked"                                          # not on a report screen: blocked as always
    g.on_report = True
    r = Route()
    g.handle(r)
    assert r.done == "sent"                                             # the report's Generate
    Req.post_data = "__EVENTTARGET=ctl00%24btnSave&__EVENTARGUMENT="
    r = Route()
    g.handle(r)
    assert r.done == "blocked"                                          # anything else stays blocked


def test_a_robot_run_saves_both_reports_and_the_schedule_is_off_by_default(client, db_session, tmp_path, monkeypatch):
    from app.core import erp_register_pull as pull
    from app.core.config import get_settings
    from app.core.erp_learning_scheduler import register_tick
    from app.core.system_settings import get_system_settings
    from app.models.erp_learning import ErpLearningRun

    monkeypatch.setattr(get_settings(), "uploads_dir", str(tmp_path))
    t = make_tenant(db_session)
    rows = reg.read_report(_html(), "x.xls")
    out = pull.run_register_pull(db_session, t.id, date(2026, 12, 5), date(2026, 12, 5),
                                 read=lambda a, b, folder: {"pending": rows[:2], "completed": rows[2:], "report": {}})
    assert out["saved"]["pending"]["read"] == 2 and out["saved"]["completed"]["read"] == 1
    assert {r.report for r in db_session.query(ErpJobRegister).filter(ErpJobRegister.tenant_id == t.id)} == {"pending", "completed"}

    assert pull.due_scheduled(db_session) == []                         # off by default
    admin = make_user(db_session, role=SUPER_ADMIN)
    login(client, admin.email)
    r = client.post("/api/v1/erp-register/read", json={"tenant_id": t.id, "date_from": "2026-12-05"})
    assert r.status_code == 200
    assert client.post("/api/v1/erp-register/read", json={"tenant_id": t.id, "date_from": "2026-12-05"}).status_code == 409
    ran = []
    assert register_tick(db_session, execute=ran.append) == "register" and len(ran) == 1
    assert db_session.get(ErpLearningRun, ran[0]).status == "running"

    assert client.put("/api/v1/erp-register/schedule", json={"tenant_id": t.id, "on": True}).json()["scheduled"] is True
    body = {"from_hour": 22, "to_hour": 6, "every_minutes": 15, "batch": 20, "streams": {"Air Import": 2}}
    assert client.put("/api/v1/skills/learning/schedule", json=body).status_code == 200      # saving the learning schedule...
    assert client.get("/api/v1/erp-register/runs", params={"tenant_id": t.id}).json()["scheduled"] is True   # ...keeps the register's
    get_system_settings(db_session).erp_learning_schedule = None
    db_session.commit()


def test_coverage_report_for_the_tenant_admin_and_production_support(client, db_session):
    from app.models.user import SUPPORT, TENANT_ADMIN

    t = make_tenant(db_session)
    g = TemplateGroup(tenant_id=t.id, name="Air Import", status="approved", mode="Air Import")
    db_session.add(g)
    db_session.commit()
    db_session.add(Job(tenant_id=t.id, group_id=g.id, reference="x", status="extracted",
                       erp_captured={"ERP_Job_No": {"value": "MAA/AI/36465/26-27"}}))
    typed = Job(tenant_id=t.id, group_id=g.id, reference="y", status="extracted")          # in Cargora, no ERP number
    db_session.add(typed)
    db_session.commit()
    db_session.add(JobFieldValue(tenant_id=t.id, job_id=typed.id, label_name="Invoice Number", extracted_value="JBREX/02"))
    db_session.commit()
    reg.save_rows(db_session, t.id, reg.read_report(_html(), "x.xls"), report="pending")

    ta = make_user(db_session, role=TENANT_ADMIN, tenant=t)
    login(client, ta.email)
    c = client.get("/api/v1/coverage").json()                      # opens on the last 7 days with data
    assert c["total"] == 3 and c["cargora"] == 1 and c["clients_total"] == 2
    assert c["by_client"][0]["gap"] >= 1 and c["by_day"][-1]["erp"] == 3
    assert c["typed_although_in_cargora_count"] == 1 and c["typed_although_in_cargora"][0]["erp_job_no"] == "MUM/SE/0843/26-27"
    assert client.get("/api/v1/coverage/tenants").status_code == 403                    # a customer sees only its own
    client.post("/api/v1/auth/logout")
    client.cookies.clear()
    sup = make_user(db_session, role=SUPPORT)
    login(client, sup.email)
    assert [x["id"] for x in client.get("/api/v1/coverage/tenants").json()["tenants"]] == [t.id]
    assert client.get("/api/v1/coverage", params={"tenant_id": t.id}).json()["gap"] == 2


def test_a_register_run_left_running_by_a_restart_goes_on(db_session):
    """6 Dec 2026: a run left "running" by a deploy blocked every later robot run and the night learning."""
    from datetime import datetime, timedelta, timezone

    from app.core import erp_learning_scheduler as sched
    from app.models.erp_learning import ErpLearningRun

    a = ErpLearningRun(kind="register", status="running", counts={}, report={"from": "2026-11-01", "to": "2026-11-30"},
                       started_at=datetime.now(timezone.utc))
    db_session.add(a)
    db_session.commit()
    sched._fail_interrupted(db_session)
    db_session.refresh(a)
    assert a.status == "requested" and a.report["resumed"] == 1        # 31 Dec 2026: it goes on by itself
    db_session.delete(a)
    b = ErpLearningRun(kind="register", status="running", counts={}, report={"from": "2026-11-01", "to": "2026-11-30"},
                       started_at=datetime.now(timezone.utc) - timedelta(hours=7))
    db_session.add(b)
    db_session.commit()
    assert sched.register_tick(db_session, execute=lambda _id: None) in ("idle", "register")
    db_session.refresh(b)
    assert b.status == "failed"


def test_days_read_before_are_skipped_and_a_full_repeat_is_refused(db_session, monkeypatch):
    """6 Dec 2026: a date or range already downloaded is never read again (unless "Read again")."""
    from datetime import date, datetime, timezone

    from app.core import erp_register_pull as pull
    from app.models.erp_learning import ErpLearningRun
    from app.models.tenant import Tenant

    t = Tenant(name="Skip Co")
    db_session.add(t)
    db_session.commit()
    old = ErpLearningRun(kind="register", tenant_id=t.id, status="done", counts={},
                         report={"from": "2026-12-01", "to": "2026-12-05"}, finished_at=datetime(2026, 12, 6, 3, tzinfo=timezone.utc))
    db_session.add(old)
    db_session.commit()
    out = pull.request(db_session, tenant_id=t.id, date_from=date(2026, 12, 2), date_to=date(2026, 12, 4), by="x")
    assert out.get("already")
    out = pull.request(db_session, tenant_id=t.id, date_from=date(2026, 12, 4), date_to=date(2026, 12, 7), by="x")
    assert out["skipped"] == ["2026-12-04", "2026-12-05"]
    db_session.query(ErpLearningRun).filter(ErpLearningRun.id == out["run"]["id"]).delete()
    db_session.commit()
    out = pull.request(db_session, tenant_id=t.id, date_from=date(2026, 12, 2), date_to=date(2026, 12, 4), by="x", again=True)
    assert out["skipped"] == []

    seen = {}

    def reader(lo, hi, *, folder, on_rows=None, should_stop=None, skip_days=(), on_day=None):
        seen["skip"] = set(skip_days)
        return {"pending": [], "completed": [], "report": {}}
    r = pull.run_register_pull(db_session, t.id, date(2026, 12, 4), date(2026, 12, 7), read=reader,
                               skip_days={date(2026, 12, 4), date(2026, 12, 5)})
    assert seen["skip"] == {date(2026, 12, 4), date(2026, 12, 5)} and r["skipped"] == 2
    seen.clear()
    r = pull.run_register_pull(db_session, t.id, date(2026, 12, 4), date(2026, 12, 5), read=reader,
                               skip_days={date(2026, 12, 4), date(2026, 12, 5)})
    assert "skip" not in seen and r["skipped"] == 2                  # no ERP visit at all


def test_stop_button(db_session):
    from app.core import erp_register_pull as pull
    from app.models.erp_learning import ErpLearningRun

    a = ErpLearningRun(kind="register", status="requested", counts={}, report={"from": "2026-11-01", "to": "2026-11-30"})
    b = ErpLearningRun(kind="register", status="running", counts={}, report={"from": "2026-11-01", "to": "2026-11-30"})
    db_session.add_all([a, b])
    db_session.commit()
    assert pull.stop(db_session, a.id, by="Ashraf")["run"]["status"] == "stopped"
    out = pull.stop(db_session, b.id, by="Ashraf")
    assert out["run"]["stopping"] and b.report["stop_requested"]
    assert pull.stop(db_session, a.id, by="Ashraf").get("error")

    def reader(lo, hi, *, folder, on_rows=None, should_stop=None, skip_days=(), on_day=None):
        if should_stop():
            raise pull.StopRequested()
    from datetime import date
    r = pull.run_register_pull(db_session, None, date(2026, 11, 1), date(2026, 11, 2), read=reader, should_stop=lambda: True)
    assert r["stopped"]


def test_a_branch_day_at_the_cap_is_read_again_in_four_pieces(monkeypatch, tmp_path):
    """6 Dec 2026: Chennai had more than 200 jobs on busy days; the report shows only 200."""
    from datetime import date

    from app.core import erp_register_pull as pull

    state = {"f": ("B", "A")}
    def job(n, stream):
        return {"erp_job_no": f"MAA/{'AI' if stream == 'Air Import' else 'SI'}/{n:05d}/26-27", "job_date": date(2026, 11, 4),
                "stream": stream, "branch": "MAA"}
    air = [job(i, "Air Import") for i in range(1, 231)]
    sea = [job(i, "Sea Import") for i in range(1, 21)]

    def gen(fr, page, guard, folder, name):
        f = state["f"]
        if f == ("B", "A"):
            return air[:200]
        if f == ("A", "I"):
            return air[-200:] if state.get("sort") == "P" else air[:200]
        return {("S", "I"): sea}.get(f, [])
    monkeypatch.setattr(pull, "_set_filter", lambda fr, m, t: state.__setitem__("f", (m, t)))
    monkeypatch.setattr(pull, "_set_sort", lambda fr, v: state.__setitem__("sort", v))
    monkeypatch.setattr(pull, "_set_date", lambda *a, **k: None)
    monkeypatch.setattr(pull, "_only_branch", lambda *a, **k: None)
    monkeypatch.setattr(pull, "_generate_and_read", gen)
    warnings: list[str] = []
    got = pull._read_in_pieces(None, None, None, tmp_path, "pending", "Pending Jobs", date(2026, 11, 4), "Chennai", warnings)
    nos = {r["erp_job_no"] for r in got}
    assert {r["erp_job_no"] for r in sea} <= nos                     # the cut-off Sea Import jobs now read
    assert state["f"] == ("B", "A")                                  # filters put back
    assert {r["erp_job_no"] for r in air} <= nos                     # 230 Air Import: the Party-sorted read added the rest
    assert not warnings and state["sort"] == "J"
    assert pull.missing_by_number([{"erp_job_no": "MAA/AI/00010/26-27"}, {"erp_job_no": "MAA/AI/00014/26-27"}]) == 3
