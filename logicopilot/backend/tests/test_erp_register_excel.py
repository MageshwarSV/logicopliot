"""The ERP job list as one Excel (31 Dec 2026): many days and branches at once, the old way when no Excel comes, and
a "Pending for" the ERP has emptied."""
from datetime import date
from types import SimpleNamespace as NS

import pytest

from app.core import dsr, erp_job_register as reg, erp_register_pull as pull, ooc_quotation_read as oq
from app.models.erp_job_register import ErpJobRegister
from tests.conftest import make_tenant

D = lambda n: date(2026, 12, n)  # noqa: E731


def row(n, day, **k):
    return {"erp_job_no": f"MAA/AI/{n:05d}/26-27", "job_date": D(day), "party_name": "A LTD", "job_type": "Import",
            "trans_mode": "Air", "stream": "Air Import", "branch": "MAA", **k}


def test_days_become_a_few_ranges():
    assert pull.spans(D(10), D(30)) == [(D(10), D(30))]
    assert pull.spans(D(1), D(20), {D(5), D(6)}) == [(D(1), D(20))]                          # a small gap is read again
    assert pull.spans(D(1), D(20), {D(n) for n in range(2, 19)}) == [(D(1), D(1)), (D(19), D(20))]
    assert pull.spans(date(2026, 11, 1), D(31)) == [(date(2026, 11, 1), D(1)), (D(2), D(31))]
    assert pull.spans(D(1), D(2), {D(1), D(2)}) == []


@pytest.fixture()
def screen(monkeypatch):
    """read_one_report without a browser: the report screen lists two branches."""
    page = NS(context=NS(pages=[]))
    fr = NS(evaluate=lambda *_a: ["Chennai", "Mumbai"], page=page)
    calls: list = []
    monkeypatch.setattr(pull, "_click_anywhere", lambda *_a: True)
    monkeypatch.setattr(pull, "_report_frame", lambda _p: fr)
    monkeypatch.setattr(pull.ex, "_settle", lambda *_a: None)
    monkeypatch.setattr(pull, "_set_date", lambda *_a: None)
    monkeypatch.setattr(pull, "_only_branch", lambda _f, b, *_a: calls.append(b))
    return page, calls


def test_the_excel_reads_every_day_and_branch_at_once(screen, monkeypatch, tmp_path):
    page, calls = screen
    asked, days, saved = [], [], []
    monkeypatch.setattr(pull, "_read_excel", lambda _f, _p, _g, _d, kind, lo, hi, br: asked.append((lo, hi, br)) or [row(1, 10), row(2, 12)])
    out = pull.read_one_report(page, None, "pending", D(10), D(12), tmp_path, skip_days=[D(11)],
                               on_rows=lambda k, r: saved.append(len(r)), on_day=lambda k, d: days.append(d))
    assert asked == [(D(10), D(12), ["Chennai", "Mumbai"])] and len(out) == 2 and saved == [2]
    assert days == [D(10), D(12)] and calls == []                       # the day read before is not marked again


def test_without_an_excel_the_days_are_read_the_old_way(screen, monkeypatch, tmp_path):
    page, calls = screen
    warnings, days = [], []

    def none(*_a):
        raise RuntimeError("no file came")
    monkeypatch.setattr(pull, "_read_excel", none)
    monkeypatch.setattr(pull, "_generate_and_read", lambda *_a: [row(len(calls), 10)])
    out = pull.read_one_report(page, None, "pending", D(10), D(11), tmp_path, warnings, on_day=lambda k, d: days.append(d))
    assert calls == ["Chennai", "Mumbai"] * 2 and len(out) == 4 and days == [D(10), D(11)]
    assert len(warnings) == 1 and "no file came" in warnings[0]


def test_an_excel_that_misses_a_job_or_may_be_cut_is_refused(monkeypatch, tmp_path):
    for name in ("_set_date", "_only_branches"):
        monkeypatch.setattr(pull, name, lambda *_a: None)
    shown, rows = [row(1, 10), row(2, 10)], [row(1, 10)]
    monkeypatch.setattr(pull, "_generate_and_read", lambda *_a: shown)
    monkeypatch.setattr(pull, "_export", lambda *_a: (b"x", "jobs.csv"))
    monkeypatch.setattr(reg, "read_report", lambda *_a: rows)
    ask = lambda: pull._read_excel(None, None, None, tmp_path, "pending", D(10), D(10), ["Chennai"])  # noqa: E731
    with pytest.raises(RuntimeError, match="not in the Excel"):
        ask()
    assert list(tmp_path.glob("*-excel.csv"))                           # kept to see why
    rows[:] = [row(n, 10) for n in range(pull.CAP)]
    with pytest.raises(RuntimeError, match="cut off"):
        ask()
    rows.append(row(999, 10))
    assert len(ask()) == pull.CAP + 1


def test_only_the_excel_post_passes_and_only_while_it_is_asked_for():
    def send(guard, url="https://erp.example/LIDBListPrinter.aspx", body="submitbutton=AutoPost&myhdn=x&act_type=e"):
        r = NS(request=NS(method="POST", url=url, post_data=body), done="")
        r.continue_, r.abort = (lambda: setattr(r, "done", "sent")), (lambda *_a: setattr(r, "done", "blocked"))
        guard.handle(r)
        return r.done
    g = pull.ReportGuard(logged_in=True)
    assert send(g) == "blocked"
    g.on_export = True
    assert send(g) == "sent"
    assert send(g, body="submitbutton=AutoPost&myhdn=x&act_type=d") == "blocked"
    assert send(g, body="submitbutton=AutoPost&myhdn=x&act_type=e&btnSave=1") == "blocked"
    assert send(g, url="https://erp.example/Job.aspx") == "blocked"


def test_a_stage_the_erp_emptied_is_cleared_and_the_job_stays_past_it(db_session):
    t = make_tenant(db_session)

    def save(source="robot", report="pending", **k):
        reg.save_rows(db_session, t.id, [row(1, 10, be_sb_no="123", **k)], report=report, source=source)
        return db_session.query(ErpJobRegister).filter(ErpJobRegister.tenant_id == t.id).one()
    assert save(pending_for="Delivery").pending_for == "Delivery"
    assert save(pending_for="", source="excel").pending_for == "Delivery"            # a file by hand may lack the column
    assert save(pending_for="", party_name="").pending_for == "Delivery"             # a row whose cells were not read
    r = save(pending_for="")
    assert (r.pending_for, r.pending_before) == ("", "Delivery")
    assert dsr.is_cleared(r, None) and oq.past_ooc(r)                                # as before for DSR and OOC
    r = save(pending_for="")
    assert r.pending_before == "Delivery"
    r = save(pending_for="Out of Charge")
    assert (r.pending_for, r.pending_before) == ("Out of Charge", "") and not dsr.is_cleared(r, None)
