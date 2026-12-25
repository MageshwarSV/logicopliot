"""Production Support (S1): the role, its overview / issues, read access, and Retry limits."""
import uuid
from datetime import datetime, timedelta, timezone

from app.models.job import Job, JobDocument
from app.models.job_event import JobEvent
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from app.models.user import SUPER_ADMIN, SUPPORT, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user


def _email(p):
    return f"{p}-{uuid.uuid4().hex[:8]}@example.com"


def _world(db):
    now = datetime.now(timezone.utc)
    out = {}
    for name in ("4S Logistics", "KCL"):
        t = make_tenant(db, name=f"{name}-{uuid.uuid4().hex[:4]}")
        make_user(db, role=TENANT_ADMIN, tenant=t, email=_email("ta"))
        g = TemplateGroup(tenant_id=t.id, name="Sea import", status="approved", mode="Sea Import")
        db.add(g)
        db.flush()
        td = TemplateDocument(tenant_id=t.id, group_id=g.id, name="Invoice", doc_type="INVOICE", is_required=False)
        db.add(td)
        db.flush()
        out[name] = (t, g, td)
    t, g, td = out["4S Logistics"]

    def job(ref, tenant, group, **kw):
        j = Job(tenant_id=tenant.id, group_id=group.id, reference=ref, created_at=kw.pop("created_at", now), **kw)
        db.add(j)
        db.flush()
        return j

    job("JOB-OK", t, g, status="completed", ai_submitted_at=now)
    failed = job("JOB-ERR", t, g, status="extracted", gk2_status="failed", gk2_skipped=True,
                 erp_status="failed", erp_failed_at=now - timedelta(minutes=30),
                 erp_help={"items": [{"display": "Country of Origin Code", "needs": "A 2-letter country code."}]})
    unfinished = job("JOB-DRAFT", t, g, status="draft", created_at=now - timedelta(minutes=30))
    db.add(JobDocument(tenant_id=t.id, job_id=unfinished.id, template_document_id=td.id,
                       file_path="uploads/x.pdf", page_count=3))
    slow = job("JOB-SLOW", t, g, status="extracting")
    t2, g2, _ = out["KCL"]
    job("JOB-KCL", t2, g2, status="extracted")
    db.commit()
    # Every status change writes its own event; extraction "started" 9 minutes ago.
    db.query(JobEvent).filter(JobEvent.job_id == slow.id).update(
        {"created_at": now - timedelta(minutes=9)}, synchronize_session=False)
    db.commit()
    return failed, unfinished


def _support(client, db):
    u = make_user(db, role=SUPPORT, email=_email("sup"), full_name="Desk One")
    assert login(client, u.email).status_code == 200
    return u


def test_super_admin_creates_a_support_user(client, db_session):
    sa = make_user(db_session, role=SUPER_ADMIN, email=_email("sa"))
    assert login(client, sa.email).status_code == 200
    r = client.post("/api/v1/users", json={"email": _email("desk"), "password": "Passw0rd!x",
                                           "full_name": "Desk", "role": "support"})
    assert r.status_code in (200, 201), r.text
    assert r.json()["role"] == "support" and r.json().get("tenant_id") is None


def test_overview_counts_every_customer(client, db_session):
    _world(db_session)
    _support(client, db_session)
    today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date().isoformat()
    body = client.get("/api/v1/support/overview", params={"date_from": today, "date_to": today}).json()
    tiles = body["tiles"]
    assert tiles["total_jobs"] >= 4 and tiles["failed"] >= 1 and tiles["submitted"] >= 1
    assert tiles["auto_submitted"] + tiles["manual_submitted"] == tiles["submitted"]
    assert tiles["manual_submitted_pct"] is not None
    assert tiles["manual_in_review"] >= 1 and tiles["auto_in_progress"] == 0
    stages = {p["key"]: p["count"] for p in body["pipeline"]}
    assert stages["failed"] >= 1 and stages["ai_processing"] >= 1 and stages["ready_for_review"] >= 1
    attention = {a["key"]: a["count"] for a in body["attention"]}
    assert attention["erp_failed"] >= 1 and attention["extraction_failed"] >= 1 and attention["extraction_slow"] >= 1


def test_issues_say_what_and_who_may_retry(client, db_session):
    _world(db_session)
    _support(client, db_session)
    body = client.get("/api/v1/support/issues").json()
    by_ref = {i["reference"]: i for i in body["items"]}
    err = by_ref["JOB-ERR"]
    assert err["tab"] == "erp" and err["can_retry_erp"] is True
    assert err["reason"] == "ERP did not accept Country of Origin Code: A 2-letter country code."
    assert err["client"].startswith("4S Logistics")
    assert by_ref["JOB-DRAFT"]["kind"] == "extraction_failed" and by_ref["JOB-DRAFT"]["can_retry_extraction"]
    assert by_ref["JOB-SLOW"]["kind"] == "extraction_slow" and not by_ref["JOB-SLOW"]["can_retry_extraction"]
    assert "JOB-OK" not in by_ref and "JOB-KCL" not in by_ref
    erp_only = client.get("/api/v1/support/issues", params={"tab": "erp"}).json()
    assert {i["reference"] for i in erp_only["items"]} == {"JOB-ERR"}


def test_support_reads_jobs_but_cannot_manage(client, db_session):
    failed, _ = _world(db_session)
    _support(client, db_session)
    assert client.get(f"/api/v1/jobs/{failed.id}").status_code == 200
    # Super Admin pages stay closed (templates, queues, users)
    assert client.get("/api/v1/system-settings/queues").status_code == 403
    assert client.get("/api/v1/users").status_code == 403
    assert client.post("/api/v1/users", json={"email": _email("x"), "password": "Passw0rd!x",
                                              "full_name": "X", "role": "support"}).status_code == 403
    # Since 2026-12-22 Support fixes a job as its operator would (test_support_fixes_jobs.py),
    # but never deletes one.
    assert client.delete(f"/api/v1/jobs/{failed.id}").status_code == 403


def test_retry_only_on_failed_jobs(client, db_session):
    failed, unfinished = _world(db_session)
    _support(client, db_session)
    # ERP retry on a job that has not failed: refused
    failed.gk2_status = "pending"
    db_session.commit()
    r = client.post(f"/api/v1/jobs/{failed.id}/gk2/approve")
    assert r.status_code == 403


def test_support_re_runs_extraction_like_an_operator(client, db_session, monkeypatch):
    """Since 2026-12-25 Support may re-run the extraction of a job already read, as its operator
    may - with a history line naming who did it. (The run itself is stubbed: no AI in tests.)"""
    from app.api.v1 import jobs as jobs_api
    from app.models.job_event import JobEvent

    failed, _ = _world(db_session)
    _support(client, db_session)
    ran = []
    monkeypatch.setattr(jobs_api, "_begin_extraction", lambda db, job, **kw: (ran.append((job.id, kw)), db.commit()))
    r = client.post(f"/api/v1/jobs/{failed.id}/extract")
    assert r.status_code == 200, r.text
    assert ran and ran[0][0] == failed.id and ran[0][1]["is_rerun"] is True
    notes = [e.note for e in db_session.query(JobEvent).filter(JobEvent.job_id == failed.id)]
    assert any("Extraction re-run by Production Support" in (n or "") for n in notes)


def test_operator_cannot_open_support(client, db_session):
    t = make_tenant(db_session, name=f"T-{uuid.uuid4().hex[:4]}")
    make_user(db_session, role=TENANT_ADMIN, tenant=t, email=_email("ta"))
    assert login(client, make_user(db_session, role="operator", tenant=t, email=_email("op")).email).status_code == 200
    assert client.get("/api/v1/support/issues").status_code == 403


# ---------------------------------------------------------------- S2-S5

def _today():
    return datetime.now(timezone(timedelta(hours=5, minutes=30))).date().isoformat()


def test_performance_measures_stages_and_delayed(client, db_session):
    failed, _ = _world(db_session)
    now = datetime.now(timezone.utc)
    # created -> "extracting" 1 min later -> read 6 min (over the 4 min SLA)
    failed.extraction_started_at = now - timedelta(minutes=20)
    failed.extraction_finished_at = now - timedelta(minutes=14)
    failed.erp_submitted_at = now - timedelta(minutes=12)
    failed.erp_failed_at = now - timedelta(minutes=10)
    db_session.query(JobEvent).filter(JobEvent.job_id == failed.id, JobEvent.status == "extracting").delete()
    db_session.add(JobEvent(tenant_id=failed.tenant_id, job_id=failed.id, status="extracting",
                            created_at=now - timedelta(minutes=21)))
    db_session.commit()
    _support(client, db_session)
    body = client.get("/api/v1/support/performance", params={"date_from": _today(), "date_to": _today()}).json()
    st = {s["key"]: s for s in body["stages"]}
    assert st["extraction"]["avg"] == 6.0 and st["extraction"]["over_sla"] == 1 and st["extraction"]["sla"] == 4
    assert st["queue_wait"]["avg"] == 1.0 and st["erp"]["avg"] == 2.0
    assert any(d["reference"] == "JOB-ERR" for d in body["delayed"])
    tiles = client.get("/api/v1/support/overview", params={"date_from": _today(), "date_to": _today()}).json()["tiles"]
    assert tiles["delayed"] >= 1


def test_handled_hides_the_issue_and_logs_it(client, db_session):
    failed, _ = _world(db_session)
    _support(client, db_session)
    r = client.post(f"/api/v1/support/issues/{failed.id}/handled", json={"text": "Told 4S to fix the country"})
    assert r.status_code == 200
    refs = {i["reference"] for i in client.get("/api/v1/support/issues").json()["items"]}
    assert "JOB-ERR" not in refs
    refs_all = {i["reference"]: i for i in client.get("/api/v1/support/issues", params={"include_handled": True}).json()["items"]}
    assert refs_all["JOB-ERR"]["handled"] is True
    act = client.get("/api/v1/support/activity").json()["items"]
    assert act[0]["kind"] == "handled" and "Told 4S" in act[0]["text"] and act[0]["by"] == "Desk One"


def test_customer_call_and_note(client, db_session):
    failed, _ = _world(db_session)
    _support(client, db_session)
    r = client.post("/api/v1/support/activity", json={"kind": "customer_call", "text": "4S called about failed jobs",
                                                      "tenant_id": failed.tenant_id})
    assert r.status_code == 200 and r.json()["client"].startswith("4S")
    assert client.post("/api/v1/support/activity", json={"kind": "alert", "text": "x"}).status_code == 422
    ov = client.get("/api/v1/support/overview", params={"date_from": _today(), "date_to": _today()}).json()
    assert ov["activity"][0]["kind"] == "customer_call"


def test_health_settings_and_alerts(client, db_session, monkeypatch):
    from app.core import support_alerts

    failed, _ = _world(db_session)
    _support(client, db_session)
    h = client.get("/api/v1/support/health").json()
    keys = {c["key"] for c in h["components"]}
    assert {"web", "database", "servers", "queues", "email", "ai", "erp", "disk"} <= keys
    s = client.put("/api/v1/support/settings", json={"sla": {"extraction": 6}, "alert_emails": ["Ops@Example.com", "bad"]}).json()
    assert s["sla"]["extraction"] == 6 and s["sla"]["erp"] == 5 and s["alert_emails"] == ["ops@example.com"]
    # alerts: a failed job since the last check is raised once, logged, not repeated
    sent = []
    monkeypatch.setattr(support_alerts, "email_configured", lambda: True)
    monkeypatch.setattr(support_alerts, "send_email", lambda to, subj, body: sent.append((to, body)))
    since = datetime.now(timezone.utc) - timedelta(hours=1)
    raised = support_alerts.check_once(db_session, since)
    assert any("JOB-ERR" in t for t in raised) and sent and sent[0][0] == ["ops@example.com"]
    assert not any("JOB-ERR" in t for t in support_alerts.check_once(db_session, since))


def test_job_monitoring_and_customers(client, db_session):
    _world(db_session)
    _support(client, db_session)
    body = client.get("/api/v1/support/jobs", params={"date_from": _today(), "date_to": _today(), "stage": "failed"}).json()
    assert {r["reference"] for r in body["items"]} == {"JOB-ERR"}
    found = client.get("/api/v1/support/jobs", params={"date_from": _today(), "date_to": _today(), "q": "kcl"}).json()
    assert [r["reference"] for r in found["items"]] == ["JOB-KCL"]
    cust = client.get("/api/v1/support/customers", params={"date_from": _today(), "date_to": _today()}).json()["items"]
    four_s = next(c for c in cust if c["name"].startswith("4S"))
    assert four_s["failed"] == 1 and four_s["submitted"] == 1 and four_s["open_issues"] >= 2


def test_backup_box_reads_the_nightly_backup_status(db_session, monkeypatch):
    import json as _json
    from datetime import datetime, timedelta, timezone

    from app.core import support_health

    store = {}

    class FakeRedis:
        def scan_iter(self, match=None, count=None):
            return list(store)

        def get(self, k):
            return store.get(k)

    monkeypatch.setattr("app.core.erp_redis_queue._redis", lambda: FakeRedis())

    def box():
        return next(b for b in support_health.components(db_session)["components"] if b["key"] == "backup")

    assert box()["status"] == "warn"
    store["cargora:backup:prod"] = _json.dumps({"status": "ok", "at": datetime.now(timezone.utc).isoformat(),
                                                "detail": "prod-cargora-x.dump, 20000000 bytes"})
    assert box()["status"] == "ok"
    store["cargora:backup:prod"] = _json.dumps({"status": "ok", "at": (datetime.now(timezone.utc) - timedelta(hours=30)).isoformat(),
                                                "detail": "old"})
    assert box()["status"] == "down"
    store["cargora:backup:prod"] = _json.dumps({"status": "failed", "at": datetime.now(timezone.utc).isoformat(),
                                                "detail": "the dump cannot be read back"})
    assert box()["status"] == "down" and "FAILED" in box()["detail"]


def test_first_erp_send_is_kept_across_retries(client, db_session):
    failed, _ = _world(db_session)
    t1 = datetime.now(timezone.utc) - timedelta(hours=5)
    failed.erp_submitted_at = t1
    db_session.commit()
    failed.erp_submitted_at = datetime.now(timezone.utc) - timedelta(minutes=10)   # a retry
    db_session.commit()
    db_session.refresh(failed)
    assert abs((failed.erp_first_submitted_at.replace(tzinfo=timezone.utc) - t1).total_seconds()) < 2
    _support(client, db_session)
    row = next(i for i in client.get("/api/v1/support/issues").json()["items"] if i["reference"] == "JOB-ERR")
    assert row["created_at"] and row["first_erp_at"] and row["last_erp_at"]
    assert 295 <= row["since_first_erp_minutes"] <= 305


def test_job_monitoring_views_and_user(client, db_session):
    """The overview tiles open Job Monitoring on the same jobs; each row says who has the job."""
    _world(db_session)
    _support(client, db_session)
    today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date().isoformat()
    base = {"date_from": today, "date_to": today}
    ov = client.get("/api/v1/support/overview", params=base).json()["tiles"]
    for view, tile in (("failed", "failed"), ("submitted", "submitted"), ("manual", "manual_submitted"),
                       ("auto", "auto_submitted"), ("in_review", "manual_in_review"), ("delayed", "delayed")):
        body = client.get("/api/v1/support/jobs", params={**base, "view": view}).json()
        assert body["total"] == ov[tile], view
    body = client.get("/api/v1/support/jobs", params=base).json()
    assert {v["key"] for v in body["views"]} >= {"auto", "manual", "failed", "delayed"}
    assert all("user" in r and "user_how" in r for r in body["items"])


def test_an_archived_job_that_is_not_a_duplicate_is_not_counted():
    """20 Dec 2026: mails that were not pre-alerts were archived; Support must stop counting them."""
    from datetime import datetime, timezone
    from types import SimpleNamespace

    from app.api.v1.support import _split_duplicates

    live = SimpleNamespace(status="extracted", archived_at=None)
    gone = SimpleNamespace(status="extracted", archived_at=datetime.now(timezone.utc))
    dup = SimpleNamespace(status="possible_duplicate", archived_at=datetime.now(timezone.utc))
    real, dups = _split_duplicates([live, gone, dup])
    assert real == [live] and dups == [dup]


def test_support_groups_the_jobs_list_word_never_its_own():
    """20 Dec 2026: Support read "Ready for Review" for jobs the Jobs list called Missing Documents
    or Job Already Exists. Every Jobs-list word has its Support stage."""
    from app.api.v1.support import PIPELINE_LABEL, stage_of

    assert stage_of("Job Already Exists") == "already_exists"
    assert PIPELINE_LABEL["already_exists"] == "Job Already Exists"
    assert stage_of("Missing Documents") == "missing_documents"
    assert stage_of("GK1 Review") == "ready_for_review"
    assert stage_of("GK1 Reviewing") == "in_review"
    assert stage_of("AI - ERP Submitted") == "erp_submitted"
    assert stage_of("Pending GK2 Approval") == "waiting_approval"


def test_support_shows_the_same_word_as_the_jobs_list_and_keeps_it_until_the_job_changes(db_session):
    from unittest.mock import patch

    from app.api.v1 import support
    from app.models.job import Job
    from app.models.template_group import TemplateGroup
    from tests.conftest import make_tenant

    t = make_tenant(db_session)
    g = TemplateGroup(tenant_id=t.id, name="Air Import", status="approved")
    db_session.add(g)
    db_session.commit()
    done = Job(tenant_id=t.id, group_id=g.id, reference="JOB-DONE", status="extracted",
               gk2_status="already_submitted")
    open_ = Job(tenant_id=t.id, group_id=g.id, reference="JOB-OPEN", status="extracted")
    db_session.add_all([done, open_])
    db_session.commit()
    support._word_cache.clear()
    from app.api.v1.jobs import _outer_status

    words = support.status_words(db_session, [done, open_])
    assert words[done.id] == "Job Already Exists" == _outer_status(db_session, done)
    assert words[open_.id] == _outer_status(db_session, open_)
    with patch("app.api.v1.jobs._outer_status", side_effect=AssertionError("not again")):
        assert support.status_words(db_session, [open_])[open_.id] == words[open_.id]
    open_.stage_override = "Document Classifying"
    db_session.commit()
    assert support.status_words(db_session, [open_])[open_.id] == _outer_status(db_session, open_)


def test_dashboard_filters_by_customer(client, db_session):
    """22 Dec 2026: the Dashboard's customer filter - every figure for one customer; default every customer."""
    failed, _ = _world(db_session)
    _support(client, db_session)
    today = _today()
    base = {"date_from": today, "date_to": today}
    kcl = next(c for c in client.get("/api/v1/support/overview", params=base).json()["customers"]
               if c["name"].startswith("KCL"))
    four_s = failed.tenant_id

    every = client.get("/api/v1/support/overview", params=base).json()["tiles"]
    only_kcl = client.get("/api/v1/support/overview", params={**base, "tenant_id": kcl["id"]}).json()
    only_4s = client.get("/api/v1/support/overview", params={**base, "tenant_id": four_s}).json()["tiles"]
    assert only_kcl["tiles"]["total_jobs"] == 1 and only_kcl["tiles"]["failed"] == 0
    assert only_4s["total_jobs"] == every["total_jobs"] - 1 and only_4s["failed"] == every["failed"]
    assert {a["key"]: a["count"] for a in only_kcl["attention"]}["erp_failed"] == 0

    assert client.get("/api/v1/support/issues", params={"tenant_id": kcl["id"]}).json()["items"] == []
    assert "JOB-ERR" in {i["reference"] for i in client.get("/api/v1/support/issues", params={"tenant_id": four_s}).json()["items"]}
    assert client.get("/api/v1/support/performance", params={**base, "tenant_id": kcl["id"]}).json()["jobs"] == 1
