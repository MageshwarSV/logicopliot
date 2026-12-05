"""Self-learning ERP, phase 1: learning map, connectors, difference + sorting, skill scope,
settings and cleanup. Nothing here touches the job flow or an ERP."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from openpyxl import Workbook

from app.core import erp_learning as el
from app.core import skill_scope as ss
from app.core.config import get_settings
from app.core.erp_connectors import NotSupported, get_connector, known_erps
from app.core.erp_learning_map import column_for_field, field_for_column, field_map, read_as_fields
from app.models.erp_learning import ErpCorrection, ErpJobSnapshot, ErpLearningRun, ErpValueMap

CONFIG = {"sheets": [
    {"sheet": "GENERAL", "header_row": 1, "scope": "job", "columns": [
        {"header": "Invoice No", "field": "Invoice Number"},
        {"header": "Terms", "field": "Incoterm"},
        {"header": "BE Type", "value": "H"},
        {"header": "Supplier", "field": "shipper",
         "pick_by": {"field": "Supplier Source", "options": {"shipper": "shipper"}}}]},
    {"sheet": "ITEMS", "header_row": 2, "scope": "line", "columns": [
        {"header": "ItemSrNo", "field": "#row"},
        {"header": "CTH", "field": "Product CTH"},
        {"header": "Qty", "field": "Quantity"}]},
]}


def _book(path, general_headers, general_row, items):
    wb = Workbook()
    g = wb.active
    g.title = "GENERAL"
    g.append(general_headers)
    g.append(general_row)
    it = wb.create_sheet("ITEMS")
    it.append(["Item details"])                      # a title row above the header row
    it.append(["Qty", "ItemSrNo", "CTH"])            # columns in another order than the config
    for r in items:
        it.append(r)
    it.append([None, None, None])
    it.append([99, 99, "junk after a blank row"])
    wb.save(path)


def test_field_map_kinds_and_both_directions():
    fmap = field_map(CONFIG)
    kinds = {(e["sheet"], e["header"]): e["kind"] for e in fmap}
    assert kinds[("GENERAL", "Invoice No")] == "field"
    assert kinds[("GENERAL", "BE Type")] == "literal"
    assert kinds[("GENERAL", "Supplier")] == "pick"
    assert kinds[("ITEMS", "ItemSrNo")] == "serial"
    assert column_for_field(fmap, "Product CTH")[0]["sheet"] == "ITEMS"
    assert field_for_column(fmap, "items", " cth ")["field"] == "Product CTH"
    assert field_for_column(fmap, "GENERAL", "Nope") is None


def test_read_back_by_header_not_position(tmp_path):
    p = tmp_path / "JobData_1.xlsx"
    _book(p, ["Terms", "Invoice No", "BE Type"], ["CIF", "INV-22", "H"],
          [[10.0, 1, "84733099"], [2, 2, datetime(2026, 1, 5)]])
    got = read_as_fields(p, CONFIG)
    assert got["job"] == {"Invoice Number": "INV-22", "Incoterm": "CIF"}
    assert got["lines"]["ITEMS"] == [
        {"#row": "1", "Product CTH": "84733099", "Quantity": "10"},
        {"#row": "2", "Product CTH": "2026-01-05", "Quantity": "2"}]


def test_erp_only_columns_and_sheets_are_kept(tmp_path):
    p = tmp_path / "JobData_2.xlsx"
    _book(p, ["Invoice No", "Terms", "BE Type", "AD_Code"], ["INV-22", "CIF", "H", "6390005"], [[1, 1, "8471"]])
    from openpyxl import load_workbook
    wb = load_workbook(p)
    lic = wb.create_sheet("LICENSE")
    lic.append(["LicNo", "LicDate"])
    lic.append(["0310001234", "2026-11-01"])
    wb.create_sheet("SW_CONTROL").append(["Code"])     # header only: left out
    wb.save(p)
    got = read_as_fields(p, CONFIG)
    assert got["erp_only"]["GENERAL"] == [{"BE Type": "H", "AD_Code": "6390005"}]
    assert got["erp_only"]["LICENSE"] == [{"LicNo": "0310001234", "LicDate": "2026-11-01"}]
    assert "SW_CONTROL" not in got["erp_only"] and "ITEMS" not in got["erp_only"]
    assert "AD_Code" not in got["job"]


def test_diff_includes_erp_only_work():
    sent = {"job": {}, "lines": {}, "erp_only": {"GENERAL": [{"BE Type": "H", "AD_Code": ""}]}}
    final = {"job": {}, "lines": {}, "erp_only": {"GENERAL": [{"BE Type": "H", "AD_Code": "6390005"}],
                                                  "LICENSE": [{"LicNo": "1"}, {"LicNo": "2"}]}}
    d = {(x["job_field"], x["line_key"]): x["kind"] for x in el.diff_fields(sent, final)}
    assert d == {("GENERAL|AD_Code", ""): "added", ("LICENSE|LicNo", "LICENSE#1"): "added",
                 ("LICENSE|LicNo", "LICENSE#2"): "added"}


def test_missing_sheet_reads_empty(tmp_path):
    p = tmp_path / "x.xlsx"
    wb = Workbook()
    wb.active.title = "OTHER"
    wb.save(p)
    assert read_as_fields(p, CONFIG) == {"job": {}, "lines": {"ITEMS": []}, "erp_only": {}}


def test_connectors():
    c = get_connector("liveimpex")
    assert c.name == "Live IMPEX Pro" and c.can("pull") and c.capabilities["pull"] == "excel_download"
    assert get_connector("Live IMPEX Pro").name == c.name
    assert "Live IMPEX Pro" in known_erps()
    with pytest.raises(NotSupported):
        c.pull_final("BLR/AI/1/26-27", "/tmp")
    with pytest.raises(KeyError):
        get_connector("Royal ERP")


def test_diff_fields_pairs_lines_by_serial():
    sent = {"job": {"Incoterm": "", "Invoice Number": "INV-1", "Port": "BLR"},
            "lines": {"ITEMS": [{"#row": "1", "Product CTH": "8471"}, {"#row": "2", "Product CTH": "8473"}]}}
    final = {"job": {"Incoterm": "CIF", "Invoice Number": "INV-1", "Port": ""},
             "lines": {"ITEMS": [{"#row": "2", "Product CTH": "84733099"}, {"#row": "1", "Product CTH": "8471"}]}}
    d = {(x["job_field"], x["line_key"]): x for x in el.diff_fields(sent, final)}
    assert d[("Incoterm", "")]["kind"] == "added"
    assert d[("Port", "")]["kind"] == "removed"
    assert d[("Product CTH", "ITEMS#2")] == {"job_field": "Product CTH", "sheet": "ITEMS", "line_key": "ITEMS#2",
                                             "sent": "8473", "final": "84733099", "kind": "changed"}
    assert len(d) == 3


def test_sort_business_or_format(db_session):
    def diff(s, f, kind="changed"):
        return {"sent": s, "final": f, "kind": kind}
    kw = {"erp_name": "Live IMPEX Pro", "tenant_id": "t1"}
    assert el.sort_difference(db_session, diff("abc pvt. ltd", "ABC PVT LTD"), **kw) == "format"
    assert el.sort_difference(db_session, diff("12", "12.00"), **kw) == "format"
    assert el.sort_difference(db_session, diff("12.5", "125"), **kw) == "business"
    assert el.sort_difference(db_session, diff("FOB", "CIF"), **kw) == "business"
    assert el.sort_difference(db_session, diff("", "CIF", "added"), **kw) == "business"
    assert el.sort_difference(db_session, diff("PCS", "NOS"), **kw) == "business"
    db_session.add_all([
        ErpValueMap(erp_name="Live IMPEX Pro", cargora_value="PCS", erp_value="NOS", status="confirmed"),
        ErpValueMap(erp_name="Live IMPEX Pro", tenant_id="t2", cargora_value="BLR", erp_value="INBLR4", status="confirmed"),
        ErpValueMap(erp_name="Live IMPEX Pro", cargora_value="KG", erp_value="KGS", status="suggested"),
    ])
    db_session.commit()
    assert el.sort_difference(db_session, diff("pcs", "NOS"), **kw) == "format"        # ERP product part
    assert el.sort_difference(db_session, diff("BLR", "INBLR4"), **kw) == "unsure"     # another broker's part: a person sorts it
    assert el.sort_difference(db_session, diff("BLR", "INBLR4"), erp_name="Live IMPEX Pro", tenant_id="t2") == "format"
    assert el.sort_difference(db_session, diff("KG", "KGS"), **kw) == "unsure"         # not confirmed: a person sorts it


def _rule(**kw):
    base = {"scope_kind": "universal", "tenant_id": None, "party_name": "", "stream": "",
            "direction": "", "mode": "", "priority": 100}
    base.update(kw)
    return SimpleNamespace(**base)


def test_skill_scope_matching_and_precedence():
    trade = _rule(name="trade")
    trade_imp = _rule(name="trade_imp", direction="Import")
    trade_air_imp = _rule(name="trade_air_imp", stream="Air Import")
    tenant = _rule(name="tenant", scope_kind="customer", tenant_id="4s")
    tenant_imp = _rule(name="tenant_imp", scope_kind="customer", tenant_id="4s", direction="import")
    tenant_stream = _rule(name="tenant_stream", scope_kind="customer", tenant_id="4s", stream="Air Import")
    importer = _rule(name="importer", scope_kind="customer", tenant_id="4s", party_name="ABC Pvt Ltd")
    other_tenant = _rule(name="other", scope_kind="customer", tenant_id="bhairav")
    export_only = _rule(name="exp", direction="Export")
    sea_only = _rule(name="sea", mode="Sea")
    rules = [trade, export_only, trade_imp, sea_only, tenant, other_tenant, trade_air_imp, tenant_stream,
             importer, tenant_imp]
    got = [r.name for r in ss.ordered(rules, tenant_id="4s", stream="Air Import", importer="abc pvt ltd")]
    assert got == ["importer", "tenant_stream", "tenant_imp", "tenant", "trade_air_imp", "trade_imp", "trade"]
    got = [r.name for r in ss.ordered(rules, tenant_id="4s", stream="Air Import", importer="XYZ")]
    assert "importer" not in got
    assert ss.split_stream("Sea Export") == ("Export", "Sea")


def test_settings_and_final_after(monkeypatch):
    st = get_settings()
    assert st.erp_learning_enabled is False
    assert el.wait_days() == {"Air Import": 2}
    sent = datetime(2026, 12, 1, 10, 0)
    assert el.final_after("Air Import", sent) == datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc)
    assert el.final_after("Sea Import", sent) is None
    monkeypatch.setattr(st, "erp_learning_wait_days", "not json")
    assert el.wait_days() == {}


def test_cleanup_removes_only_old_rows_and_files(db_session, tmp_path, monkeypatch):
    st = get_settings()
    monkeypatch.setattr(st, "uploads_dir", str(tmp_path))
    old_at = datetime.now(timezone.utc) - timedelta(days=200)
    old_file = tmp_path / "learning" / "old.xlsx"
    old_file.parent.mkdir()
    old_file.write_text("x")
    outside = tmp_path.parent / "outside_uploads.xlsx"
    outside.write_text("x")
    db_session.add_all([
        ErpJobSnapshot(tenant_id="t", job_id="j1", kind="final", file_path=str(old_file), created_at=old_at),
        ErpJobSnapshot(tenant_id="t", job_id="j2", kind="final", file_path=str(outside), created_at=old_at),
        ErpJobSnapshot(tenant_id="t", job_id="j3", kind="sent"),
        ErpCorrection(tenant_id="t", job_id="j1", created_at=old_at),
        ErpCorrection(tenant_id="t", job_id="j3"),
        ErpLearningRun(kind="compare", created_at=old_at),
    ])
    db_session.commit()
    dry = el.cleanup(db_session, dry_run=True)
    assert (dry["snapshots"], dry["corrections"], dry["runs"], dry["files"]) == (2, 1, 1, 1)
    assert db_session.query(ErpJobSnapshot).count() == 3
    el.cleanup(db_session)
    assert [s.job_id for s in db_session.query(ErpJobSnapshot).all()] == ["j3"]
    assert db_session.query(ErpCorrection).count() == 1
    assert db_session.query(ErpLearningRun).count() == 0
    assert not old_file.exists() and outside.exists()
    outside.unlink()


# ---- phase 3: the SENT side ----

def _sent_setup(db):
    from app.models.job import Job, JobFieldValue
    from app.models.template_group import TemplateGroup
    from tests.conftest import make_tenant
    import uuid
    t = make_tenant(db, name=f"Tenant {uuid.uuid4().hex[:6]}")
    g = TemplateGroup(tenant_id=t.id, name="Air import", mode="Air Import", entry_mode="excel",
                      excel_config={"source": "blank", "sheets": [
                          {"sheet": "GENERAL", "header_row": 1, "scope": "job", "columns": [
                              {"header": "Invoice No", "field": "Invoice Number"},
                              {"header": "BE Type", "value": "H"}]}]})
    db.add(g)
    db.commit()
    job = Job(tenant_id=t.id, group_id=g.id, reference="BLR/AI/4136/26-27",
              erp_captured={"ERP_Job_No": {"label": "ERP_Job_No", "value": "BLR/AI/4136/26-27"}})
    db.add(job)
    db.commit()
    db.add(JobFieldValue(tenant_id=t.id, job_id=job.id, label_name="Invoice Number", extracted_value="INV-77"))
    db.commit()
    return job


def test_record_sent_rebuilds_and_never_changes_the_job(db_session, session_factory, tmp_path, monkeypatch):
    from app.api.v1 import jobs as jobs_api
    from app.models.job import Job
    monkeypatch.setattr(get_settings(), "uploads_dir", str(tmp_path))
    job = _sent_setup(db_session)
    real_build = jobs_api._build_job_excel

    def build_that_touches_the_job(db, j, out_dir=None, **kw):
        j.auto_erp_note = "CHANGED BY THE BUILD"          # what an Auto ERP build may do
        db.flush()
        return real_build(db, j, out_dir, **kw)
    monkeypatch.setattr(jobs_api, "_build_job_excel", build_that_touches_the_job)
    out = el.record_sent(db_session, job.id, session_factory=session_factory)
    assert out["source"] == "rebuilt" and out["erp_job_ref"] == "BLR/AI/4136/26-27", out
    snap = db_session.get(ErpJobSnapshot, out["snapshot_id"])
    assert snap.kind == "sent" and snap.fields["job"] == {"Invoice Number": "INV-77"}
    assert snap.fields["erp_only"]["GENERAL"] == [{"BE Type": "H"}]
    assert snap.file_path.startswith(str(tmp_path / "erp_learning" / "sent"))
    fresh = session_factory()
    assert fresh.get(Job, job.id).auto_erp_note is None                # the build's change was thrown away
    fresh.close()
    again = el.record_sent(db_session, job.id, session_factory=session_factory)
    assert again["existing"] and again["snapshot_id"] == snap.id


def test_record_sent_uses_the_operators_edited_excel(db_session, session_factory, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "uploads_dir", str(tmp_path))
    job = _sent_setup(db_session)
    from app.core.erp_excel_edit import edited_dir
    d = edited_dir(job.id)
    d.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    wb.active.title = "GENERAL"
    wb.active.append(["Invoice No", "BE Type"])
    wb.active.append(["INV-EDITED", "H"])
    wb.save(d / "BLR_AI_4136_26-27.xlsx")
    out = el.record_sent(db_session, job.id, session_factory=session_factory)
    assert out["source"] == "edited"
    assert db_session.get(ErpJobSnapshot, out["snapshot_id"]).fields["job"] == {"Invoice Number": "INV-EDITED"}


def test_erp_job_ref_prefers_what_the_robot_read():
    j = SimpleNamespace(erp_captured={"ERP_Job_No": {"value": "BLR/AI/1/26-27"}}, reference="JOB-X")
    assert el.erp_job_ref(j) == "BLR/AI/1/26-27"
    assert el.erp_job_ref(SimpleNamespace(erp_captured=None, reference="BLR/AI/2/26-27")) == "BLR/AI/2/26-27"


# ---- phase 4: compare SENT with FINAL ----

def _pair(db):
    from app.models.erp_learning import ErpFieldLink
    from app.models.job import JobFieldValue
    job = _sent_setup(db)
    db.add(JobFieldValue(tenant_id=job.tenant_id, job_id=job.id, label_name="ERP Consignee Name",
                         extracted_value="ABC PVT LTD"))
    db.add(ErpFieldLink(tenant_id=job.tenant_id, template_id=job.group_id, job_field="Invoice Number",
                        standard_field="invoice.number", status="confirmed"))
    sent = {"job": {"Invoice Number": "INV-77"}, "lines": {},
            "erp_only": {"GENERAL": [{"BE Type": "H", "AD_Code": ""}]}}
    final = {"job": {"Invoice Number": "inv 77"}, "lines": {},
             "erp_only": {"GENERAL": [{"BE Type": "H", "AD_Code": "6390005"}],
                          "SUPPORTING_DOCS": [{"DocType": "INVOICE"}]}}
    db.add_all([ErpJobSnapshot(tenant_id=job.tenant_id, job_id=job.id, kind="sent", erp_name="Live IMPEX Pro", fields=sent),
                ErpJobSnapshot(tenant_id=job.tenant_id, job_id=job.id, kind="final", erp_name="Live IMPEX Pro", fields=final)])
    db.commit()
    return job


def test_compare_job_stores_sorted_corrections(db_session):
    job = _pair(db_session)
    out = el.compare_job(db_session, job.id)
    assert out["corrections"] == 3 and out["format"] == 1 and out["business"] == 2, out
    rows = {c.job_field: c for c in db_session.query(ErpCorrection).filter_by(job_id=job.id).all()}
    inv = rows["Invoice Number"]
    assert inv.nature == "format" and inv.standard_field == "invoice.number"           # INV-77 vs inv 77
    assert (inv.sheet, inv.column, inv.importer, inv.stream, inv.office) == ("GENERAL", "Invoice No", "ABC PVT LTD",
                                                                             "Air Import", "BLR")
    ad = rows["GENERAL|AD_Code"]
    assert ad.kind == "added" and ad.nature == "business" and (ad.sheet, ad.column) == ("GENERAL", "AD_Code")
    assert rows["SUPPORTING_DOCS|DocType"].final_value == "INVOICE"
    el.compare_job(db_session, job.id)                                                   # again: replaced, not doubled
    assert db_session.query(ErpCorrection).filter_by(job_id=job.id).count() == 3


def test_compare_needs_both_sides(db_session):
    job = _sent_setup(db_session)
    assert "needs both" in el.compare_job(db_session, job.id)["error"]
    out = el.compare_jobs(db_session, [job.id])
    assert out["jobs"] == 0 and out["skipped"] == 1
    assert db_session.get(ErpLearningRun, out["run_id"]).kind == "compare"


def test_learning_api_is_super_admin_only_and_summarises(client, db_session):
    from app.models.user import SUPER_ADMIN, TENANT_ADMIN
    from tests.conftest import login, make_user
    job = _pair(db_session)
    el.compare_jobs(db_session, [job.id])
    from tests.conftest import make_tenant
    ta = make_user(db_session, role=TENANT_ADMIN, tenant=make_tenant(db_session, name="Other"), email="ta-learn@example.com")
    login(client, ta.email)
    assert client.get("/api/v1/erp-learning/summary").status_code == 403
    sa = make_user(db_session, role=SUPER_ADMIN, email="sa-learn@example.com")
    assert login(client, sa.email).status_code == 200
    s = client.get("/api/v1/erp-learning/summary").json()
    assert (s["jobs_compared"], s["corrections"], s["business"], s["format"]) == (1, 3, 2, 1)
    top = {f["job_field"]: f for f in s["fields"]}
    assert top["GENERAL|AD_Code"]["example"]["final"] == "6390005" and s["templates"][0]["name"] == "Air import"
    assert s["runs"][0]["kind"] == "compare"
    rows = client.get("/api/v1/erp-learning/corrections", params={"nature": "format"}).json()
    assert [r["job_field"] for r in rows] == ["Invoice Number"]


# ---- phase 5: the shadow run ----

def _due_job(db, *, days_ago: float, ref="BLR/AI/4136/26-27"):
    job = _sent_setup(db)
    job.reference = ref
    job.erp_captured = {"ERP_Job_No": {"value": ref}}
    job.erp_submitted_at = datetime.now(timezone.utc) - timedelta(days=days_ago)
    job.erp_first_submitted_at = job.erp_submitted_at
    db.commit()
    return job


def _learning_on(db, on=True):
    from app.core.system_settings import get_system_settings

    get_system_settings(db).erp_learning_on = on
    db.commit()


def test_shadow_does_nothing_while_off_or_in_office_hours(db_session, monkeypatch):
    assert el.run_shadow(db_session)["skipped"].startswith("learning is switched off")
    _learning_on(db_session)
    noon_ist = datetime(2026, 12, 4, 6, 30, tzinfo=timezone.utc)          # 12:00 in India
    night_ist = datetime(2026, 12, 4, 17, 0, tzinfo=timezone.utc)         # 22:30 in India
    assert "outside" in el.run_shadow(db_session, now=noon_ist)["skipped"]
    assert el.in_erp_visiting_hours(night_ist) and not el.in_erp_visiting_hours(noon_ist)


def test_shadow_candidates_wait_two_days_and_skip_done_jobs(db_session):
    fresh = _due_job(db_session, days_ago=1)
    due = _due_job(db_session, days_ago=3, ref="BLR/AI/4100/26-27")
    old = _due_job(db_session, days_ago=30, ref="BLR/AI/3000/26-27")
    copy = _due_job(db_session, days_ago=3, ref="COPY-JOB-1")
    got = el.shadow_candidates(db_session, limit=5)
    assert [c["job_no"] for c in got] == ["BLR/AI/4100/26-27"], got
    assert got[0]["mode"] == "Air" and got[0]["age_days"] == 3
    db_session.add(ErpJobSnapshot(tenant_id=due.tenant_id, job_id=due.id, kind="final", fields={}))
    db_session.commit()
    assert el.shadow_candidates(db_session, limit=5) == []
    assert fresh and old and copy


def test_shadow_saves_sent_pulls_once_and_compares(db_session, session_factory, tmp_path, monkeypatch):
    st = get_settings()
    _learning_on(db_session)
    monkeypatch.setattr(st, "uploads_dir", str(tmp_path))
    job = _due_job(db_session, days_ago=3)
    real = el.record_sent
    monkeypatch.setattr(el, "record_sent", lambda db, jid, **kw: real(db, jid, session_factory=session_factory, **kw))
    calls = []

    def fake_pull(db, *, jobs, mode, discover, accept_portal_prompt, module="Customs - IMP", branch=""):
        calls.append((mode, [j["job_no"] for j in jobs], discover))
        snap = ErpJobSnapshot(tenant_id=job.tenant_id, job_id=job.id, kind="final", erp_name="Live IMPEX Pro",
                              fields={"job": {"Invoice Number": "INV-78"}, "lines": {}, "erp_only": {}})
        db.add(snap)
        db.commit()
        return {"run_id": "r1", "error": "", "jobs": [{"job_no": jobs[0]["job_no"], "error": "",
                                                       "final": {"snapshot_id": snap.id}}]}
    out = el.run_shadow(db_session, any_time=True, pull=fake_pull)
    assert calls == [("Air", ["BLR/AI/4136/26-27"], False)]                 # one login for the batch, download mode
    assert out["due"][0]["sent"] == "rebuilt" and out["compared"]["jobs"] == 1
    c = db_session.query(ErpCorrection).filter_by(job_id=job.id, job_field="Invoice Number").one()
    assert (c.job_field, c.sent_value, c.final_value, c.nature) == ("Invoice Number", "INV-77", "INV-78", "business")


def test_shadow_dry_run_lists_only(db_session, monkeypatch):
    _learning_on(db_session)
    _due_job(db_session, days_ago=3)
    out = el.run_shadow(db_session, any_time=True, dry_run=True, pull=lambda *a, **k: 1 / 0)
    assert out["dry_run"] and out["due"][0]["job_no"] == "BLR/AI/4136/26-27"
    assert db_session.query(ErpJobSnapshot).count() == 0


def test_learning_switch_and_apply_all_off_in_skill_studio(client, db_session):
    from app.models.user import SUPER_ADMIN
    from tests.conftest import login, make_tenant, make_user

    t = make_tenant(db_session, name="Switch Co")
    t.skills_apply_enabled = t.skills_apply_learned_enabled = True
    db_session.commit()
    make_user(db_session, role=SUPER_ADMIN, email="sa-switch@x.com")
    login(client, "sa-switch@x.com")
    assert client.get("/api/v1/skills/apply").json()["learning"]["on"] is False
    out = client.put("/api/v1/skills/learning", json={"on": True}).json()
    assert out["on"] is True and out["changed_by"]
    assert el.learning_enabled(db_session)
    lr = client.get("/api/v1/skills/apply").json()["learning"]
    assert lr["on"] and lr["changed_at"] and lr["hours"]
    assert client.post("/api/v1/skills/apply/all-off").json()["switched_off"] >= 1
    db_session.refresh(t)
    assert t.skills_apply_enabled is False and t.skills_apply_learned_enabled is False


def test_shadow_tells_its_progress_and_keeps_to_the_branch(db_session, session_factory, tmp_path, monkeypatch):
    from app.core.system_settings import get_system_settings

    st = get_settings()
    _learning_on(db_session)
    monkeypatch.setattr(st, "uploads_dir", str(tmp_path))
    _due_job(db_session, days_ago=3)                                          # BLR/AI/4136/26-27
    _due_job(db_session, days_ago=3, ref="MAA/AI/9000/26-27")
    real = el.record_sent
    monkeypatch.setattr(el, "record_sent", lambda db, jid, **kw: real(db, jid, session_factory=session_factory, **kw))
    get_system_settings(db_session).erp_learning_schedule = {"streams": {"Air Import": 2}, "branches": ["BLR"]}
    db_session.commit()
    seen, steps = [], []

    def fake_pull(db, *, jobs, mode, discover, accept_portal_prompt, progress, module="Customs - IMP", branch=""):
        seen.extend(j["job_no"] for j in jobs)
        progress({"step": "download", "job": jobs[0]["job_no"], "done": 0, "total": len(jobs)})
        return {"run_id": "r1", "error": "", "jobs": [{"job_no": jobs[0]["job_no"], "error": "not found", "final": {}}]}
    el.run_shadow(db_session, any_time=True, pull=fake_pull, progress=steps.append)
    assert seen == ["BLR/AI/4136/26-27"]                                      # MAA is not ticked
    assert [s["step"] for s in steps] == ["sent", "login", "download", "compare"]
    get_system_settings(db_session).erp_learning_schedule = None
    db_session.commit()


def test_a_big_manual_run_logs_in_ten_jobs_at_a_time(db_session, session_factory, tmp_path, monkeypatch):
    st = get_settings()
    _learning_on(db_session)
    monkeypatch.setattr(st, "uploads_dir", str(tmp_path))
    for i in range(12):
        _due_job(db_session, days_ago=3, ref=f"BLR/AI/{5000 + i}/26-27")
    real = el.record_sent
    monkeypatch.setattr(el, "record_sent", lambda db, jid, **kw: real(db, jid, session_factory=session_factory, **kw))
    logins = []

    def fake_pull(db, *, jobs, mode, discover, accept_portal_prompt, module="Customs - IMP", branch=""):
        logins.append(len(jobs))
        return {"run_id": "r", "error": "", "jobs": [{"job_no": j["job_no"], "error": "x", "final": {}} for j in jobs]}
    out = el.run_shadow(db_session, any_time=True, limit=12, pull=fake_pull)
    assert logins == [10, 2] and len(out["due"]) == 12
    assert el.run_shadow(db_session, any_time=True, limit=5, pull=fake_pull, stream="Sea Import")["due"] == []


def test_each_shipment_type_keeps_its_own_branches_and_export_reads_the_export_list(db_session, monkeypatch):
    """2026-12-05: export shipment types can be learned (Customs - EXP job list) and every shipment
    type has its own branches; a type with no list of its own falls back to the shared one."""
    from app.core.system_settings import get_system_settings

    imp = _due_job(db_session, days_ago=3, ref="BLR/AI/7001/26-27")
    _due_job(db_session, days_ago=3, ref="MAA/AI/7002/26-27")
    exp = _due_job(db_session, days_ago=3, ref="MAA/AE/7003/26-27")
    from app.models.template_group import TemplateGroup
    db_session.get(TemplateGroup, exp.group_id).mode = "Air Export"
    db_session.commit()
    get_system_settings(db_session).erp_learning_schedule = {
        "streams": {"Air Import": 2, "Air Export": 2}, "branches": [],
        "stream_branches": {"Air Import": ["blr"], "Air Export": ["MAA"]}}
    db_session.commit()

    sch = el.schedule(db_session)
    assert el.branches_for(sch, "Air Import") == {"BLR"} and el.branches_for(sch, "Sea Import") == set()
    got = {c["job_no"]: c for c in el.shadow_candidates(db_session, limit=50)}
    assert "BLR/AI/7001/26-27" in got and "MAA/AI/7002/26-27" not in got     # MAA not ticked for Air Import
    assert got["MAA/AE/7003/26-27"]["module"] == "Customs - EXP"
    assert got["BLR/AI/7001/26-27"]["module"] == "Customs - IMP"
    get_system_settings(db_session).erp_learning_schedule = None
    db_session.commit()


def test_a_resting_job_is_left_out_so_the_next_jobs_get_their_turn(db_session):
    """A job that failed rests (erp_learning_queue.resting): the next due job takes its place."""
    from app.core.system_settings import get_system_settings

    a = _due_job(db_session, days_ago=9, ref="MAA/AI/8001/26-27")
    b = _due_job(db_session, days_ago=3, ref="MAA/AI/8002/26-27")
    get_system_settings(db_session).erp_learning_schedule = {"streams": {"Air Import": 2}}
    db_session.commit()
    first = el.shadow_candidates(db_session, limit=1)
    assert [c["job_no"] for c in first] == ["MAA/AI/8001/26-27"]                     # oldest first
    nxt = el.shadow_candidates(db_session, limit=1, exclude={a.id})
    assert [c["job_no"] for c in nxt] == ["MAA/AI/8002/26-27"]                       # the resting one is skipped
    assert b.id == nxt[0]["job_id"]
    get_system_settings(db_session).erp_learning_schedule = None
    db_session.commit()


def test_continuous_is_on_by_default_and_the_window_end_is_the_next_to_hour(db_session):
    from zoneinfo import ZoneInfo

    from app.core.system_settings import get_system_settings

    get_system_settings(db_session).erp_learning_schedule = {"from_hour": 22, "to_hour": 6, "streams": {"Air Import": 2}}
    db_session.commit()
    assert el.schedule(db_session)["continuous"] is True
    ist = ZoneInfo("Asia/Kolkata")
    at = datetime(2026, 12, 5, 23, 30, tzinfo=ist)
    end = el.learning_window_end(at, db_session)
    assert end == datetime(2026, 12, 6, 6, 0, tzinfo=ist)
    assert el.learning_window_end(datetime(2026, 12, 6, 14, 0, tzinfo=ist), db_session) is None   # outside the hours
    get_system_settings(db_session).erp_learning_schedule = None
    db_session.commit()
