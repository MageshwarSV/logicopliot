"""BI Snapshots "job_status" and "branch_scorecard" (2026-12-23): open jobs in the ERP right now, from
the latest ERP Job Register read - by the step they wait for, and per branch."""
from datetime import date, datetime, timedelta, timezone

from app.core import bi_snapshots
from app.models.erp_job_register import ErpJobRegister
from tests.conftest import make_tenant

READ = datetime(2026, 12, 23, 0, 30, tzinfo=timezone.utc)          # 6:00 AM IST


def _row(db, t, no, *, branch="MAA", job_type="Import", step="Delivery", seen=READ, cj=None, jd=date(2026, 12, 22),
         report="pending"):
    db.add(ErpJobRegister(tenant_id=t.id, erp_job_no=no, branch=branch, job_type=job_type, pending_for=step,
                          last_seen_at=seen, cargora_job_id=cj, job_date=jd, report=report))


def test_counts_only_the_latest_read(db_session):
    t = make_tenant(db_session, name="Job Status Co")
    _row(db_session, t, "MAA/AI/1", cj="j1")
    _row(db_session, t, "MAA/AI/2", step="BE Filed", jd=date(2026, 12, 16))                 # 7 days old
    _row(db_session, t, "MAA/AI/3", step="Delivery", seen=READ + timedelta(hours=7))         # same-day top-up read
    _row(db_session, t, "BLR/SE/4", branch="BLR", job_type="Export", step="Stuffing")
    _row(db_session, t, "HYD/SE/5", branch="HYD", job_type="Export", step="", seen=READ)
    _row(db_session, t, "MAA/AI/6", seen=READ - timedelta(days=2))                          # left the list: not counted
    _row(db_session, t, "MAA/AI/7", report="completed")                                    # never counted
    db_session.commit()

    d = bi_snapshots.pending_now(db_session, t.id)
    assert (d["total"], d["imports"], d["exports"], d["cargora"]) == (5, 3, 2, 1)
    assert d["import_steps"][0] == ("Delivery", 2) and ("Not given", 1) in d["export_steps"]
    assert d["aged"] == 1
    assert [b["name"] for b in d["by_branch"]] == ["MAA", "BLR", "HYD"]
    maa = d["by_branch"][0]
    assert (maa["total"], maa["top_step"], maa["top_n"], maa["pct"]) == (3, "Delivery", 2, 33)
    assert d["label"] == "As of 23 Dec 2026, 1:00 PM (ERP read)"   # the later top-up read, IST
    assert bi_snapshots.job_status_headline(d) == ("5 jobs are open in the ERP: 3 Import, 2 Export. "
                                                   "Most are waiting for Delivery (2).")
    assert "MAA has the most (3, mostly waiting for Delivery)" in bi_snapshots.branch_headline(d)

    for key in ("job_status", "branch_scorecard"):
        c = bi_snapshots.TEMPLATES[key]["card"](d)
        assert len(c["tiles"]) == 3 and len(c["panels"]) == 2 and c["actions"]
        page = bi_snapshots.card_html(title="x", tenant_name=t.name, period_label=d["label"], headline="h",
                                      tiles=c["tiles"], panels=c["panels"], actions=c["actions"], icon=c["icon"])
        assert "Delivery" in page


def test_no_read_means_nothing_to_send(db_session):
    t = make_tenant(db_session, name="No Read Co")
    d = bi_snapshots.pending_now(db_session, t.id)
    assert d["total"] == 0
    assert bi_snapshots.job_status_headline(d) == "No open jobs in the latest ERP read."


def test_long_step_lists_fold_into_others():
    rows = [(f"S{i}", 10 - i) for i in range(9)]
    top = bi_snapshots._top(rows)
    assert len(top) == 6 and top[-1] == ("Others", sum(10 - i for i in range(5, 9)))
