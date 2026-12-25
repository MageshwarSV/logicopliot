"""Cargora Brain: what a person changes after Cargora (app/core/cargora_brain.py)."""
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.db.base  # noqa: F401 - all models
from app.core import cargora_brain as b
from app.models.cargora_brain import BrainJobCheck, BrainSetting
from app.models.erp_job_register import ErpJobRegister
from app.models.job import Job, JobFieldValue
from app.models.job_event import JobEvent
from app.models.template_group import TemplateGroup

WHEN = datetime(2026, 12, 16, 6, 0, tzinfo=timezone.utc)


@pytest.fixture()
def db():
    eng = create_engine("sqlite://", poolclass=StaticPool)
    for m in (TemplateGroup, Job, JobEvent, JobFieldValue, ErpJobRegister, BrainJobCheck, BrainSetting):
        m.__table__.create(eng)
    with Session(eng) as s:
        yield s


def test_only_real_differences():
    assert not b.differs("12", "12.00") and not b.differs("", "0") and not b.differs("ACME, LTD", "acme ltd")
    assert not b.differs("NOS", "NUMBERS")                      # the ERP's own word for it
    assert b.differs("", "MAWB 1") and b.differs("5", "6") and b.differs("X", "")


def test_compare_counts_values_and_pairs_moved_lines():
    sent = {"job": {"mawb": "1", "marks": ""}, "lines": {"ITEMS": [{"part": "A", "qty": "1"}, {"part": "B", "qty": "2"}]}}
    final = {"job": {"mawb": "1", "marks": "M/H"}, "lines": {"ITEMS": [{"part": "B", "qty": "2"}, {"part": "A", "qty": "9"},
                                                                        {"part": "C", "qty": "3"}]}}
    got = b.compare(sent, final)
    f = got["fields"]
    assert f["mawb"] == {"n": 1, "c": 0} and f["marks"]["c"] == 1 and f["marks"]["to"] == "M/H"
    assert f["part"] == {"n": 2, "c": 0} and f["qty"]["c"] == 1            # A's quantity only
    assert (got["added"], got["removed"]) == (1, 0)


def test_newest_download_of_a_job(tmp_path):
    d = tmp_path / "202612"
    d.mkdir()
    for n in ("MAA_AI_1_26-27_20261203-232608.xlsx", "MAA_AI_1_26-27_20261204-010000-w2.xlsx", "notes.xlsx"):
        (d / n).write_text("x")
    got = b.final_files(tmp_path)
    assert list(got) == ["MAA/AI/1/26-27"] and got["MAA/AI/1/26-27"].name.endswith("-w2.xlsx")


def add_job(db, n, *, typed=0, person=False, mode="Air Import", when=WHEN, **kw):
    g = db.query(TemplateGroup).filter_by(mode=mode).first()
    if g is None:
        g = TemplateGroup(tenant_id="t", name=mode, mode=mode)
        db.add(g)
        db.flush()
    j = Job(**{"tenant_id": "t", "group_id": g.id, "reference": n, "gk2_status": "submitted", "created_at": when,
               "erp_first_submitted_at": when + timedelta(minutes=10), "erp_submitted_by_id": "u" if person else None, **kw})
    db.add(j)
    db.flush()
    for i in range(4):
        db.add(JobFieldValue(tenant_id="t", job_id=j.id, label_name=f"F{i}", extracted_value="read",
                             corrected_value="typed" if i < typed else ("read" if i == 3 else None)))
    db.add(JobFieldValue(tenant_id="t", job_id=j.id, label_name="Blank", extracted_value=""))
    db.flush()
    return j


def test_before_the_erp(db):
    add_job(db, "A")
    add_job(db, "B", typed=1, person=True)
    add_job(db, "C", mode="Sea Import")
    add_job(db, "failed", gk2_status="failed")
    add_job(db, "old", when=WHEN - timedelta(days=60))
    add_job(db, "set aside", archived_at=WHEN)
    got = b.before_erp(db, "t", date(2026, 12, 1), date(2026, 12, 31))
    t = got["total"]
    assert (t["jobs"], t["values"], t["changed"], t["accuracy"]) == (3, 12, 1, 91.7)
    assert (t["clean_jobs"], t["by_itself"], t["minutes"]) == (2, 2, 10)
    assert got["fields"] == [{"field": "F0", "jobs": 1, "values": 1, "pct": 33.3}]
    assert [s["stream"] for s in got["streams"]] == ["Air Import", "Sea Import"]
    assert got["weeks"][0]["week"] == "2026-12-14"
    assert b.before_erp(db, "t", date(2026, 12, 1), date(2026, 12, 31), "Sea Import")["total"]["jobs"] == 1
    assert b.before_erp(db, "other", date(2026, 12, 1), date(2026, 12, 31))["total"]["jobs"] == 0


def test_after_the_erp_leaves_out_the_erps_own_fields(db):
    db.add(BrainJobCheck(tenant_id="t", job_id="1", erp_job_no="MAA/AI/1", stream="Air Import", branch="MAA",
                         submitted_at=WHEN, fields={"marks": {"n": 1, "c": 1, "from": "", "to": "M"},
                                                    "mawb": {"n": 3, "c": 0}, "IGM No": {"n": 1, "c": 1}}))
    db.flush()
    days = date(2026, 12, 1), date(2026, 12, 31)
    got = b.after_erp(db, "t", *days)
    assert (got["total"]["values"], got["total"]["changed"], got["total"]["changed_pct"]) == (4, 1, 25.0)
    assert [(f["field"], f["erp_own"]) for f in got["fields"]] == [("marks", False), ("IGM No", True)]
    db.add(BrainSetting(tenant_id="t", erp_own={"marks": True, "IGM No": False}))
    db.flush()
    got = b.after_erp(db, "t", *days)
    assert (got["total"]["values"], got["total"]["changed"]) == (4, 1)
    assert [(f["field"], f["erp_own"]) for f in got["fields"]] == [("IGM No", False), ("marks", True)]


def test_customer_page_shows_erp_numbers_only_when_switched_on(db, monkeypatch):
    from types import SimpleNamespace

    from app.api.v1 import brain as api

    monkeypatch.setattr(api, "_tenant", lambda _db, _id: SimpleNamespace(name="ACME"))
    add_job(db, "B", typed=1)
    ask = lambda: api.customer("t", date(2026, 12, 1), date(2026, 12, 31), "", db, None)       # noqa: E731
    out = ask()
    assert out["after"] is None and "fields" not in out["before"]
    me = SimpleNamespace(full_name="Person", email="")
    api.save_setting(api.SettingIn(tenant_id="t", show_erp=True), db, me)
    assert set(ask()["after"]) == {"total", "weeks"}
    assert api.save_setting(api.SettingIn(tenant_id="t", field="marks", erp_own=True), db, me) == {
        "erp_own": {"marks": True}, "show_erp": True}
