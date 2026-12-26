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


def test_compare_by_sheet_and_column_and_pairs_moved_lines():
    def e(sheet, scope, header, field="", kind="field"):
        return {"sheet": sheet, "scope": scope, "header": header, "field": field, "kind": kind}
    fmap = [e("SHIPMENT", "job", "Marks_&_Nos", "marks"), e("ITEMS", "line", "ItemSrNo", "#row", "serial"),
            e("ITEMS", "line", "Part", "part"), e("ITEMS", "line", "QTY", "qty"), e("ITEMS", "line", "Basic_Notn", "", "unmapped")]

    def item(n, part, qty, notn=""):
        return {"ItemSrNo": n, "Part": part, "QTY": qty, "Basic_Notn": notn}
    sent = {"SHIPMENT": [{"Marks_&_Nos": ""}], "ITEMS": [item("1", "A", "1"), item("2", "B", "2")]}
    final = {"SHIPMENT": [{"Marks_&_Nos": "M/H"}], "SUPPORTING_DOCS": [{"Doc_Type": "1"}], "LICENSE": [{"License_No": "9"}],
             "ITEMS": [item("1", "B", "2"), item("2", "A", "9", "057/2017"), item("3", "C", "3")]}
    got = b.compare(sent, final, fmap)
    f = got["fields"]
    assert f["SHIPMENT|Marks_&_Nos"]["changes"] == [["", "", "M/H"]]
    assert (f["ITEMS|Part"]["n"], f["ITEMS|Part"]["c"]) == (2, 0)
    assert f["ITEMS|QTY"]["changes"] == [["2", "1", "9"]]      # A's quantity only
    assert f["ITEMS|Basic_Notn"]["changes"] == [["2", "", "057/2017"]]
    assert f["LICENSE|License_No"]["c"] == f["SUPPORTING_DOCS|Doc_Type"]["c"] == 1
    assert (got["added"], got["removed"]) == (1, 0)


def test_a_line_split_in_two_takes_no_other_lines_place():
    def item(n, desc, qty, price, cth, origin):
        return {"#n": n, "desc": desc, "qty": qty, "price": price, "cth": cth, "origin": origin}
    sent = [item("1", "(AAA-1) blue widget with a long name", "100", "1.5", "11111111", "CN"),
            item("2", "(BBB-2) small round gadget", "7", "20.5", "22222222", "PH")]
    final = [item("1/1", "(AAA-1) WIDGET-blue widget with a long name", "40", "1.500000", "11111111", "PH"),
             item("1/2", "(AAA-1) WIDGET-blue widget with a long name", "60", "1.500000", "11111111", "CN"),
             item("2/1", "(BBB-2) GADGET-small round gadget", "7", "20.500000", "22222222", "PH")]
    pairs, added, removed = b.pair_lines(sent, final)
    assert [(x["#n"], y["#n"]) for x, y in pairs] == [("1", "1/2"), ("2", "2/1")] and (added, removed) == (1, 0)


def test_newest_download_of_a_job(tmp_path):
    d = tmp_path / "202612"
    d.mkdir()
    for n in ("MAA_AI_1_26-27_20261203-232608.xlsx", "MAA_AI_1_26-27_20261204-010000-w2.xlsx",
              "MAA_AI_2_26-27_20261225-174126-MAA.xlsx", "notes.xlsx"):
        (d / n).write_text("x")
    got = b.final_files(tmp_path)
    assert sorted(got) == ["MAA/AI/1/26-27", "MAA/AI/2/26-27"] and got["MAA/AI/1/26-27"].name.endswith("-w2.xlsx")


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


def test_volume_counts_jobs_and_time_never_accuracy(db):
    add_job(db, "A")
    add_job(db, "B", typed=1, person=True)
    add_job(db, "C", mode="Sea Import")
    add_job(db, "failed", gk2_status="failed")
    add_job(db, "old", when=WHEN - timedelta(days=60))
    add_job(db, "set aside", archived_at=WHEN)
    days = date(2026, 12, 1), date(2026, 12, 31)
    got = b.volume(db, "t", *days)
    assert got["total"] == {"jobs": 3, "by_itself": 2, "by_itself_pct": 66.7, "minutes": 10}
    assert [s["stream"] for s in got["streams"]] == ["Air Import", "Sea Import"]
    assert b.volume(db, "t", *days, "Sea Import")["total"]["jobs"] == 1
    assert b.volume(db, "other", *days)["total"]["jobs"] == 0


def test_excluded_columns_and_sheets_are_not_counted(db):
    one = {"n": 1, "c": 1, "changes": [["1", "", "x"]]}
    db.add(BrainJobCheck(tenant_id="t", job_id="1", erp_job_no="MAA/AI/1", stream="Air Import", branch="MAA", submitted_at=WHEN,
                         fields={"SHIPMENT|Marks": one, "SHIPMENT|MAWB": {"n": 3, "c": 0}, "SHIPMENT|IGM_No": {**one, "field": "IGM No"},
                                 "EXCHANGE_RATE|RATE": one, "EXCHANGE_RATE|CODE": one}))
    me = BrainSetting(tenant_id="t", erp_own={})
    db.add(me)
    db.flush()

    def ask():
        got = b.after_erp(db, "t", date(2026, 12, 1), date(2026, 12, 31))
        return got["total"]["values"], got["total"]["changed"], {f["key"] for f in got["fields"] if f["excluded"]}
    assert ask() == (6, 3, {"SHIPMENT|IGM_No"})                                  # known as the ERP's own
    me.erp_own = {"SHIPMENT|Marks": True, "SHIPMENT|IGM_No": False}
    assert ask() == (6, 3, {"SHIPMENT|Marks"})
    me.erp_own = {"EXCHANGE_RATE|*": True}
    assert ask() == (4, 1, {"SHIPMENT|IGM_No", "EXCHANGE_RATE|RATE", "EXCHANGE_RATE|CODE"})
    me.erp_own = {"EXCHANGE_RATE|*": True, "EXCHANGE_RATE|RATE": False}          # one column of it back
    assert ask() == (5, 2, {"SHIPMENT|IGM_No", "EXCHANGE_RATE|CODE"})


def test_customer_page_shows_the_modified_share_without_field_names(db, monkeypatch):
    from types import SimpleNamespace

    from app.api.v1 import brain as api

    monkeypatch.setattr(api, "_tenant", lambda _db, _id: SimpleNamespace(name="ACME"))
    add_job(db, "B", typed=1)
    db.add(BrainJobCheck(tenant_id="t", job_id="1", erp_job_no="MAA/AI/1", stream="Air Import", branch="MAA", submitted_at=WHEN,
                         fields={"SHIPMENT|Marks": {"n": 4, "c": 1, "changes": [["", "", "M"]]}}))
    db.flush()
    out = api.customer("t", date(2026, 12, 1), date(2026, 12, 31), "", "", db, None)
    assert "importers" in out["volume"] and set(out["after"]) == {"total", "weeks", "streams", "jobs"}
    assert out["after"]["total"]["changed_pct"] == 25.0 and "Marks" not in str(out)
    me = SimpleNamespace(full_name="Person", email="")
    assert api.save_setting(api.SettingIn(tenant_id="t", field="marks", erp_own=True), db, me) == {
        "erp_own": {"marks": True}}


def test_one_importer_and_one_job(db):
    a, c = add_job(db, "A"), add_job(db, "C")
    for j, no, party in ((a, "MAA/AI/1", "ACME"), (c, "MAA/AI/2", "BETA")):
        db.add(ErpJobRegister(tenant_id="t", erp_job_no=no, party_name=party, branch="MAA", cargora_job_id=j.id))
        db.add(BrainJobCheck(tenant_id="t", job_id=j.id, erp_job_no=no, importer=party, stream="Air Import", branch="MAA",
                             submitted_at=WHEN, fields={
                                 "SHIPMENT|Marks": {"n": 5, "c": 1, "changes": [["", "", "M"]]},
                                 "ITEMS|QTY": {"n": 20, "c": 4, "changes": [["1/1", "5", "6"], ["1/2", "5", "6"], ["1/3", "1", "2"]]},
                                 "ITEMS|Basic_Notn": {"n": 1, "c": 1, "changes": [["1/1", "", "057/2017"]]},
                                 "SHIPMENT|IGM_No": {"n": 1, "c": 1, "field": "IGM No", "changes": [["", "", "1"]]}}))
    db.flush()
    days = date(2026, 12, 1), date(2026, 12, 31)
    v = b.volume(db, "t", *days, "Air Import", "", "ACME")
    assert v["total"]["jobs"] == 1 and v["importers"] == [{"name": "ACME", "jobs": 1}, {"name": "BETA", "jobs": 1}]
    jobs = b.after_erp(db, "t", *days, "Air Import", "", "ACME")["jobs"]
    assert [(j["erp_job_no"], j["values"], j["changed"], j["changed_pct"]) for j in jobs] == [("MAA/AI/1", 26, 6, 23.1)]
    one = b.job_changes(db, "t", a.id)
    assert one["job"].pop("created_at").startswith(WHEN.date().isoformat())
    assert one["job"] == jobs[0]
    assert [(f["sheet"], f["column"], f["lines"], f["before"], f["after"], f["excluded"]) for f in one["changes"]] == [
        ("ITEMS", "QTY", ["1/1", "1/2"], "5", "6", False), ("ITEMS", "QTY", ["1/3"], "1", "2", False),
        ("ITEMS", "Basic_Notn", ["1/1"], "", "057/2017", False), ("SHIPMENT", "Marks", [], "", "M", False),
        ("SHIPMENT", "IGM_No", [], "", "1", True)]
    assert b.job_changes(db, "other", a.id) is None


def test_advice_says_what_usually_happens_to_a_column():
    rows = lambda *pairs: [["", x, y] for x, y in pairs]                         # noqa: E731
    assert b.advice(rows(*[("", "N")] * 9, ("", "Y"))) == {"advice": "same_filled", "common": "N", "common_pct": 90.0}
    assert b.advice(rows(*[("", str(i)) for i in range(9)]))["advice"] == "filled"
    assert b.advice(rows(*[("A", "")] * 6))["advice"] == "cleared"
    assert b.advice(rows(*[("A", "B")] * 6))["advice"] == "same_value"
    assert b.advice(rows(("A", "B"), ("A", "B")))["advice"] == "changed"         # too few to call it a default
    assert b.advice([])["advice"] == "changed"


def test_the_period_before_is_the_whole_month_or_as_many_days(db):
    d = date
    assert b.period_before(d(2026, 12, 1), d(2026, 12, 26)) == (d(2026, 11, 1), d(2026, 11, 30))
    assert b.period_before(d(2027, 1, 1), d(2027, 1, 31)) == (d(2026, 12, 1), d(2026, 12, 31))
    assert b.period_before(d(2026, 12, 21), d(2026, 12, 26)) == (d(2026, 12, 15), d(2026, 12, 20))
    db.add(BrainJobCheck(tenant_id="t", job_id="1", erp_job_no="MAA/AI/1", stream="Air Import", branch="MAA", submitted_at=WHEN,
                         fields={"SHIPMENT|Marks": {"n": 4, "c": 1, "changes": [["", "", "M"]]}}))
    db.flush()
    assert b.before(db, "t", d(2027, 1, 1), d(2027, 1, 5)) == {"from": "2026-12-01", "to": "2026-12-31", "jobs": 1, "kept_pct": 75.0}
    assert b.before(db, "t", d(2027, 1, 1), d(2027, 1, 5), "Sea Import")["jobs"] == 0
