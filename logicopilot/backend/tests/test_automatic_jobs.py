"""31 Dec 2026: SaaS Admin > Automatic Jobs - every automatic job, its time, last and next run, in one list."""
from datetime import datetime, timedelta, timezone

from app.core import automatic_jobs as aj
from app.models.erp_learning import ErpLearningRun
from app.models.dsr import DsrProfile
from app.models.user import SUPER_ADMIN, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user

URL = "/api/v1/automatic-jobs"
NOW = datetime(2026, 12, 31, 7, 0, tzinfo=aj.IST)          # a Thursday


def _jobs(db):
    out = aj.all_jobs(db, NOW)
    assert out["unread"] == []
    return {j["key"]: j for j in out["jobs"]}


def test_slots_are_india_time_and_keep_to_the_days():
    due, nxt = aj.slots(["06:00", "13:30"], NOW)
    assert (due.hour, nxt.hour, nxt.minute) == (6, 13, 30)
    due, nxt = aj.slots(["09:00"], NOW, [0])               # Mondays only
    assert (due.day, nxt.day) == (28, 4)


def test_every_job_is_listed_even_with_nothing_set_up(db_session):
    jobs = _jobs(db_session)
    assert {"erp_register", "dsr_read", "dsr_mail", "brain", "ai_cost", "bi", "backup", "email_puller", "mail_intake", "ooc",
            "erp_quotation", "containers", "stuck", "alerts"} <= set(jobs)
    assert jobs["dsr_read"]["status"] == "off" and jobs["dsr_read"]["next_at"] is None


def test_a_dsr_read_shows_its_time_and_a_missed_night(db_session):
    t = make_tenant(db_session, name="Four Co")
    db_session.add(DsrProfile(tenant_id=t.id, name="JUSDA", enabled=True, run_time="22:00"))
    run = ErpLearningRun(kind="dsr", tenant_id=t.id, status="done", counts={}, report={}, started_at=NOW - timedelta(hours=8, minutes=50))
    db_session.add(run)
    db_session.commit()
    j = _jobs(db_session)["dsr_read"]
    assert (j["when"], j["status"], j["next_at"].hour) == ("10:00 PM", "ok", 22)
    run.started_at = NOW - timedelta(days=2)
    db_session.commit()
    assert _jobs(db_session)["dsr_read"]["status"] == "late"
    run.status, run.error = "failed", "branch login is not live now"
    db_session.commit()
    j = _jobs(db_session)["dsr_read"]
    assert (j["status"], j["note"]) == ("failed", "branch login is not live now")


def test_only_the_saas_admin(client, db_session):
    t = make_tenant(db_session)
    make_user(db_session, email="sa@x.com", role=SUPER_ADMIN, tenant=None)
    make_user(db_session, email="ta@x.com", role=TENANT_ADMIN, tenant=t)
    login(client, "ta@x.com")
    assert client.get(URL).status_code == 403
    login(client, "sa@x.com")
    r = client.get(URL)
    assert r.status_code == 200 and r.json()["jobs"]
    assert datetime.fromisoformat(r.json()["now"].replace("Z", "+00:00")) <= datetime.now(timezone.utc)
