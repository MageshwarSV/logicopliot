"""Fixed value skills: the most specific live skill sets a job's field (client + branch > client >
branch > Shipment Type), a person's value wins, a stopped skill gives the reading back, Excel-only
columns are set in the workbook, approval by a Tenant Admin / Manager is live at once and the SaaS
Admin confirms after, and the Excel upload creates / changes skills."""
import io
from datetime import datetime, timezone

from app.core import fixed_value_skills as fvs
from app.models.custom_field import CustomField
from app.models.fixed_value_skill import FixedValueSkill, FixedValueSkillChange
from app.models.job import Job, JobFieldValue
from app.models.template_group import TemplateGroup
from app.models.user import GK2, MANAGER, OPERATOR, SUPER_ADMIN, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user

INS = "insurance_percentage"


def _world(db):
    tenant = make_tenant(db)
    group = TemplateGroup(tenant_id=tenant.id, name="Air import", status="approved", mode="Air Import",
                          entry_mode="excel",
                          excel_config={"sheets": [{"sheet": "GENERAL", "scope": "job", "columns": [
                              {"header": "InsPer", "field": INS},
                              {"header": "IGST_LevyNotn", "value": ""},
                              {"header": "Mode", "field": "mode_field", "value": "AIR"}]}]})
    db.add(group)
    db.commit()
    db.add(CustomField(tenant_id=tenant.id, group_id=group.id, label_name=INS, kind="hardcoded",
                       hardcoded_value="1.125", display_label="Insurance Rate (%)"))
    db.commit()
    return tenant, group


def _job(db, tenant, group, ref, client, branch, ins="1.125"):
    job = Job(tenant_id=tenant.id, group_id=group.id, reference=ref, status="extracted",
              erp_captured={"ERP_Job_No": f"{branch}/AI/1"})
    db.add(job)
    db.commit()
    db.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name=INS, extracted_value=ins))
    db.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name="Consignee", extracted_value=client))
    db.commit()
    return job


def _skill(db, tenant, group=None, value="0", live=True, **kw):
    s = FixedValueSkill(tenant_id=tenant.id if tenant else None, group_id=group.id if group else None,
                        field=kw.pop("field", INS), value=value, status="live" if live else "draft",
                        approved_at=datetime.now(timezone.utc), **kw)
    db.add(s)
    db.commit()
    return s


def _ins(db, job):
    return db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.label_name == INS).one()


def test_the_most_specific_live_skill_sets_the_field(db_session):
    db = db_session
    tenant, group = _world(db)
    _skill(db, tenant, group, "0.5")                                                        # whole Shipment Type
    _skill(db, tenant, group, "0.03", client="NOKIA SOLUTIONS", client_key=fvs_key("NOKIA SOLUTIONS"))
    _skill(db, tenant, group, "0.02", client="Nokia Solutions", client_key=fvs_key("NOKIA SOLUTIONS"), branch="BLR")
    _skill(db, tenant, group, "9", branch="MAA", live=False)                                 # a draft never applies
    blr = _job(db, tenant, group, "J1", "Nokia Solutions Pvt Ltd", "BLR")
    maa = _job(db, tenant, group, "J2", "NOKIA SOLUTIONS PRIVATE LIMITED", "MAA")
    other = _job(db, tenant, group, "J3", "Juniper", "MAA")
    for j in (blr, maa, other):
        fvs.apply_to_job(db, j)
    db.commit()
    assert [_ins(db, j).value for j in (blr, maa, other)] == ["0.02", "0.03", "0.5"]
    fv = _ins(db, blr)
    assert fv.value_source == "skill" and "Fixed value skill" in fv.source_note


def fvs_key(name):
    from app.core.skill_party import client_key

    return client_key(name)


def test_a_person_wins_only_if_empty_keeps_the_document_and_a_stopped_skill_gives_the_reading_back(db_session):
    db = db_session
    tenant, group = _world(db)
    s = _skill(db, tenant, group, "0.03")
    typed = _job(db, tenant, group, "J1", "A", "BLR")
    _ins(db, typed).corrected_value = "0.07"
    plain = _job(db, tenant, group, "J2", "A", "BLR")
    db.commit()
    fvs.apply_to_job(db, typed)
    fvs.apply_to_job(db, plain)
    db.commit()
    assert _ins(db, typed).value == "0.07" and _ins(db, plain).value == "0.03"

    s.status = "stopped"
    db.commit()
    assert fvs.refresh_open_jobs(db, s) == 1
    db.commit()
    fv = _ins(db, plain)
    assert fv.value == "1.125" and fv.value_source is None                  # the reading it replaced

    s2 = _skill(db, tenant, group, "0.09", mode="if_empty")
    fvs.apply_to_job(db, plain)
    db.commit()
    assert _ins(db, plain).value == "1.125"                                 # the document gave a value
    empty = _job(db, tenant, group, "J3", "A", "BLR", ins="")
    fvs.apply_to_job(db, empty)
    db.commit()
    assert _ins(db, empty).value == "0.09" and s2.id


def test_a_sent_job_is_left_alone_unless_its_excel_is_being_built(db_session):
    db = db_session
    tenant, group = _world(db)
    _skill(db, tenant, group, "0.03")
    job = _job(db, tenant, group, "J1", "A", "BLR")
    job.erp_submitted_at = datetime.now(timezone.utc)
    db.commit()
    assert fvs.apply_to_job(db, job) == []
    assert fvs.apply_to_job(db, job, force=True)


def test_excel_columns_are_set_in_the_workbook_config(db_session):
    db = db_session
    tenant, group = _world(db)
    _skill(db, tenant, group, "56/2018", target="excel", excel_sheet="GENERAL", excel_column="IGST_LevyNotn", field="")
    _skill(db, tenant, group, "SEA", target="excel", excel_sheet="general", excel_column="mode", field="", mode="if_empty")
    job = _job(db, tenant, group, "J1", "A", "BLR")
    cfg, done = fvs.apply_to_config(db, job, group.excel_config)
    cols = {c["header"]: c for c in cfg["sheets"][0]["columns"]}
    assert cols["IGST_LevyNotn"]["value"] == "56/2018"
    assert cols["Mode"] == {"header": "Mode", "field": "mode_field", "value": "SEA"}   # the field first, then this
    assert group.excel_config["sheets"][0]["columns"][1]["value"] == ""                # the template is untouched
    assert len(done) == 2


def test_the_workbook_build_carries_the_skill_values(db_session, monkeypatch):
    db = db_session
    tenant, group = _world(db)
    _skill(db, tenant, group, "0.03")
    _skill(db, tenant, group, "56/2018", target="excel", excel_sheet="GENERAL", excel_column="IGST_LevyNotn", field="")
    job = _job(db, tenant, group, "J1", "A", "BLR")
    seen = {}

    def fake_build(cfg, values, rows, target_dir, tpl, name_as=None):
        seen.update(cfg=cfg, values=dict(values))
        return target_dir / "x.xlsx"

    monkeypatch.setattr("app.core.excel_entry.build_for_job", fake_build)
    from app.api.v1.jobs import _build_job_excel

    _build_job_excel(db, job, out_dir="/tmp/fvs-test-excel")
    assert seen["values"][INS] == "0.03"
    assert seen["cfg"]["sheets"][0]["columns"][1]["value"] == "56/2018"


def test_manager_approves_live_at_once_with_no_cargora_approval_and_history_is_kept(client, db_session):
    db = db_session
    tenant, group = _world(db)
    job = _job(db, tenant, group, "J1", "Nokia", "BLR")
    make_user(db, role=TENANT_ADMIN, tenant=tenant, email="ta@example.com")       # a Manager needs one to log in
    make_user(db, role=MANAGER, tenant=tenant, email="m@example.com", full_name="Manager M")
    login(client, "m@example.com")
    r = client.post("/api/v1/fixed-value-skills", json={
        "group_id": group.id, "client": "Nokia", "field": INS, "field_display": "Insurance Rate (%)",
        "value": "0.03", "approve": True})
    assert r.status_code == 200, r.text
    assert r.json()["jobs_updated"] == 1
    sid = r.json()["id"]
    db.expire_all()
    s = db.get(FixedValueSkill, sid)
    assert (s.status, s.review, s.approved_by_name) == ("live", "", "Manager M")        # nothing waits for Cargora
    assert _ins(db, job).value == "0.03"

    r = client.put(f"/api/v1/fixed-value-skills/{sid}", json={
        "group_id": group.id, "client": "Nokia", "field": INS, "value": "0.04"})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert _ins(db, job).value == "0.04"
    assert db.get(FixedValueSkill, sid).review == ""
    assert client.post(f"/api/v1/fixed-value-skills/{sid}/confirm").status_code in (404, 405)   # no final approval step
    actions = [c.action for c in db.query(FixedValueSkillChange).filter(FixedValueSkillChange.skill_id == sid)
               .order_by(FixedValueSkillChange.created_at)]
    assert actions == ["created", "approved", "edited"]


def test_a_customer_cannot_make_a_trade_skill_or_touch_another_customers(client, db_session):
    db = db_session
    tenant, group = _world(db)
    other = make_tenant(db, name="Other")
    theirs = _skill(db, other, None, "1")
    make_user(db, role=TENANT_ADMIN, tenant=tenant, email="ta@example.com")
    login(client, "ta@example.com")
    assert client.post(f"/api/v1/fixed-value-skills/{theirs.id}/stop").status_code == 404
    r = client.post("/api/v1/fixed-value-skills", json={"tenant_id": other.id, "field": INS, "value": "1"})
    assert r.status_code == 200
    db.expire_all()
    assert db.get(FixedValueSkill, r.json()["id"]).tenant_id == tenant.id         # always their own


def test_excel_upload_creates_changes_and_reports_bad_rows(client, db_session):
    from openpyxl import Workbook

    db = db_session
    tenant, group = _world(db)
    old = _skill(db, tenant, group, "0.5", client="Nokia", client_key=fvs_key("Nokia"))
    make_user(db, role=TENANT_ADMIN, tenant=tenant, email="ta@example.com")
    login(client, "ta@example.com")
    from app.api.v1.fixed_value_skills import HEADERS

    wb = Workbook()
    ws = wb.active
    ws.append(HEADERS)
    ws.append(["Air import", "", "", "Nokia", "Cargora field", "Insurance Rate (%)", "", "", "0.03", "Always", "", ""])
    ws.append(["Air import", "", "BLR", "Terex", "Cargora field", INS, "", "", "0.0005", "Only if empty", "", ""])
    ws.append(["Air import", "", "", "", "Excel column", "", "GENERAL", "IGST_LevyNotn", "56/2018", "Always", "", ""])
    ws.append(["Sea import", "", "", "", "Cargora field", INS, "", "", "1", "Always", "", ""])
    ws.append(["Air import", "", "", "", "Cargora field", "No Such Field", "", "", "1", "Always", "", ""])
    buf = io.BytesIO()
    wb.save(buf)
    r = client.post("/api/v1/fixed-value-skills/import", files={"file": ("s.xlsx", buf.getvalue())},
                    data={"approve": "true"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["created"], out["changed"]) == (2, 1)
    assert [e["row"] for e in out["errors"]] == [5, 6]
    db.expire_all()
    assert db.get(FixedValueSkill, old.id).value == "0.03"
    terex = db.query(FixedValueSkill).filter(FixedValueSkill.client == "Terex").one()
    assert (terex.branch, terex.mode, terex.status) == ("BLR", "if_empty", "live")
    got = client.get("/api/v1/fixed-value-skills/export")
    assert got.status_code == 200 and got.content[:2] == b"PK"


# ---------------------------------------------------------------- P3-P5: suggestions, ERP-screen fields, item lines

COO = "Country of Origin"


def test_a_line_field_skill_sets_every_line_and_gives_each_line_its_own_value_back(db_session):
    db = db_session
    tenant, group = _world(db)
    db.add(CustomField(tenant_id=tenant.id, group_id=group.id, label_name=COO, kind="ai", per_row=True))
    db.commit()
    assert next(f for f in fvs.template_fields(db, group.id) if f["field"] == COO)["lines"] is True
    job = _job(db, tenant, group, "J1", "A", "BLR")
    for i, v in enumerate(["JP", "", "DE"]):
        db.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name=COO, row_index=i, extracted_value=v))
    db.commit()
    db.query(JobFieldValue).filter(JobFieldValue.label_name == COO, JobFieldValue.row_index == 2).one().corrected_value = "US"
    db.commit()
    s = _skill(db, tenant, group, "CN", field=COO)
    done = fvs.apply_to_job(db, job)
    db.commit()
    lines = lambda: [fv.value for fv in db.query(JobFieldValue).filter(JobFieldValue.label_name == COO)  # noqa: E731
                     .order_by(JobFieldValue.row_index)]
    assert lines() == ["CN", "CN", "US"]                                  # the person's line is kept
    assert any("(line 1)" in d for d in done)
    s.status = "stopped"
    db.commit()
    fvs.refresh_open_jobs(db, s)
    db.commit()
    assert lines() == ["JP", "", "US"]                                    # each line gets its own reading back


def _script(db, tenant, group):
    from app.models.erp_script import ErpScript

    db.add(ErpScript(tenant_id=tenant.id, name="Live IMPEX import", url="https://erp.example", status="ready",
                     template_ids=[group.id], branch_field="ERP Branch",
                     steps=[{"action": "type", "field_label": "ERP Branch"},
                            {"action": "type", "value": "[[Quotation Ref]] / [[%s]]" % INS}]))
    db.commit()


def test_an_erp_screen_field_reaches_the_values_the_robot_reads(db_session):
    from app.api.v1.jobs import entry_values_and_rows

    db = db_session
    tenant, group = _world(db)
    _script(db, tenant, group)
    names = [f["field"] for f in fvs.erp_fields(db, group.id)]
    assert names == ["ERP Branch", "Quotation Ref"]                       # INS is an Excel column: not ERP-only
    job = _job(db, tenant, group, "J1", "A", "BLR")
    _skill(db, tenant, group, "QT-77", target="erp", field="Quotation Ref")
    values, _rows = entry_values_and_rows(db, job)                         # what the robot is given
    assert values.get("Quotation Ref") == "QT-77"
    fv = db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.label_name == "Quotation Ref").one()
    assert fv.value_source == "skill" and fv.row_index is None


def test_an_erp_screen_skill_needs_its_shipment_type(client, db_session):
    db = db_session
    tenant, group = _world(db)
    make_user(db, role=TENANT_ADMIN, tenant=tenant, email="ta@x.com")
    login(client, "ta@x.com")
    r = client.post("/api/v1/fixed-value-skills", json={"target": "erp", "field": "Quotation Ref", "value": "Q"})
    assert r.status_code == 400 and "ERP script" in r.json()["detail"]


def test_suggestions_come_from_the_checklist_comparisons_and_can_be_hidden(client, db_session, monkeypatch):
    from app.core import checklist_suggest
    from app.models.checklist_compare import ChecklistBatch

    db = db_session
    tenant, group = _world(db)
    jobs = [_job(db, tenant, group, f"N{i}", "Nokia Solutions", "BLR") for i in range(3)]
    db.add(ChecklistBatch(tenant_id=tenant.id, name="Nokia Nov", stream="Air Import", status="compared"))
    db.commit()

    def fake(_db, _batch):
        return {"suggested": [
            {"template_id": group.id, "party": "Nokia Solutions", "field": INS, "label": "Insurance Rate (%)",
             "value": "0.03", "job_ids": [j.id for j in jobs]},
            {"template_id": group.id, "party": "Juniper", "field": INS, "label": "Insurance Rate (%)",
             "value": "0.5", "job_ids": [jobs[0].id]}]}                    # one job: under the minimum
    monkeypatch.setattr(checklist_suggest, "suggestions", fake)
    got = fvs.suggestions(db, tenant.id)
    assert len(got) == 1
    s = got[0]
    assert (s["client"], s["field"], s["value"], s["jobs"]) == ("Nokia Solutions", INS, "0.03", 3)
    assert s["field_display"] == "Insurance Rate (%)" and s["sources"] == {"checklist": 3}
    assert s["examples"] == ["N0", "N1", "N2"]

    make_user(db, role=TENANT_ADMIN, tenant=tenant, email="ta@x.com")
    login(client, "ta@x.com")
    assert client.post("/api/v1/fixed-value-skills/suggestions/hide", json={"key": s["key"]}).status_code == 200
    assert client.get("/api/v1/fixed-value-skills/suggestions").json()["suggestions"] == []
    db.query(fvs_hide()).delete()
    db.commit()
    _skill(db, tenant, group, "0.03", client="Nokia Solutions", client_key=fvs_key("Nokia Solutions"), live=False)
    assert fvs.suggestions(db, tenant.id) == []                          # a draft already sets it


def fvs_hide():
    from app.models.fixed_value_skill import FixedValueSkillHide

    return FixedValueSkillHide


def test_deleting_a_live_skill_gives_unsent_jobs_their_value_back_and_keeps_the_history(client, db_session):
    db = db_session
    tenant, group = _world(db)
    job = _job(db, tenant, group, "J1", "Nokia", "BLR", ins="1.125")
    s = _skill(db, tenant, group, "0.03")
    fvs.apply_to_job(db, job)
    db.commit()
    assert _ins(db, job).value == "0.03"
    other = make_tenant(db, name="Other")
    theirs = _skill(db, other, None, "1")
    make_user(db, role=TENANT_ADMIN, tenant=tenant, email="ta@example.com", full_name="Admin A")
    login(client, "ta@example.com")
    assert client.delete(f"/api/v1/fixed-value-skills/{theirs.id}").status_code == 404
    r = client.delete(f"/api/v1/fixed-value-skills/{s.id}")
    assert r.status_code == 200, r.text
    assert r.json()["jobs_updated"] == 1
    db.expire_all()
    sid = r.json()["id"]
    assert db.query(FixedValueSkill).filter(FixedValueSkill.id == sid).first() is None
    assert _ins(db, job).value == "1.125"
    last = db.query(FixedValueSkillChange).filter(FixedValueSkillChange.skill_id == sid).one()
    assert (last.action, last.by_name, last.before["value"]) == ("deleted", "Admin A", "0.03")


def test_a_live_taught_skill_moves_here_and_stays_live_a_stopped_one_comes_over_stopped(client, db_session):
    """One kind of skill in one place: a live "field = value" skill from Skills moves here live (open jobs follow it),
    a stopped one stopped; a stopped one may be set aside instead, a live one may not."""
    from app.core.erp_learning_suggest import _learned_skill
    from app.models.skill import SkillRule

    db = db_session
    tenant, group = _world(db)
    job = _job(db, tenant, group, "J1", "Nokia", "BLR")
    def rule(value, active, party="", field=INS):
        r = SkillRule(skill_id=_learned_skill(db).id, rule_type="default_value", title=f"Ins {value}", plain="p", when=[],
                      then={"field": field, "value": value}, scope_kind="customer", tenant_id=tenant.id, applies_in="cargora",
                      stream="Air Import", party_name=party, job_field=field, job_field_display="Insurance Rate (%)",
                      template_id=group.id, status="approved", active=active, approved_by_name="Cargora")
        db.add(r)
        db.commit()
        return r
    live, stopped, other = rule("0.0115", True), rule("0.01", False, "Hyundai"), rule("9", False, "Kia")
    make_user(db, role=TENANT_ADMIN, tenant=tenant, email="ta@example.com")
    login(client, "ta@example.com")
    got = {x["id"]: x["status"] for x in client.get("/api/v1/fixed-value-skills/to-move").json()["skills"]}
    assert got == {live.id: "live", stopped.id: "stopped", other.id: "stopped"}
    assert client.post(f"/api/v1/fixed-value-skills/to-move/{live.id}/set-aside").status_code == 400
    r = client.post(f"/api/v1/fixed-value-skills/to-move/{live.id}/move")
    assert r.status_code == 200, r.text
    db.expire_all()
    s = db.get(FixedValueSkill, r.json()["id"])
    assert (s.status, s.value, s.approved_by_name, s.group_id) == ("live", "0.0115", "Cargora", group.id)
    assert _ins(db, job).value == "0.0115"                                  # open jobs follow it at once
    assert (db.get(SkillRule, live.id).status, db.get(SkillRule, live.id).active) == ("retired", False)
    r = client.post(f"/api/v1/fixed-value-skills/to-move/{stopped.id}/move")
    db.expire_all()
    assert db.get(FixedValueSkill, r.json()["id"]).status == "stopped"
    assert client.post(f"/api/v1/fixed-value-skills/to-move/{other.id}/set-aside").status_code == 200
    db.expire_all()
    assert db.get(SkillRule, other.id).status == "retired"
    assert client.get("/api/v1/fixed-value-skills/to-move").json()["skills"] == []
    listed = client.get("/api/v1/fixed-value-skills").json()["skills"]
    assert [x["last_used_at"] is not None for x in listed if x["value"] == "0.0115"] == [True]


def test_an_operator_creates_and_changes_live_at_once_but_cannot_delete_or_upload(client, db_session):
    """Operators (GK1) from their Settings menu (14 Dec 2026): what they save is live at once; delete, the Excel
    upload and the other company's skills are not theirs."""
    db = db_session
    tenant, group = _world(db)
    job = _job(db, tenant, group, "J1", "Nokia", "BLR")
    make_user(db, role=TENANT_ADMIN, tenant=tenant, email="ta-op@example.com")     # needed to log in, as above
    make_user(db, role=OPERATOR, tenant=tenant, email="op@example.com", full_name="Operator O")
    login(client, "op@example.com")
    assert client.get("/api/v1/fixed-value-skills").status_code == 200
    assert client.get("/api/v1/fixed-value-skills/choices", params={"group_id": group.id}).status_code == 200
    # approve not asked for: an operator's save is live anyway
    r = client.post("/api/v1/fixed-value-skills", json={
        "group_id": group.id, "client": "Nokia", "field": INS, "field_display": "Insurance Rate (%)", "value": "0.03"})
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    db.expire_all()
    s = db.get(FixedValueSkill, sid)
    assert (s.status, s.approved_by_name, s.created_by_name) == ("live", "Operator O", "Operator O")
    assert _ins(db, job).value == "0.03"
    # a draft someone else left: the operator's change makes it live
    d = _skill(db, tenant, group, value="0.05", live=False, client="Hyundai")
    assert client.put(f"/api/v1/fixed-value-skills/{d.id}", json={
        "group_id": group.id, "client": "Hyundai", "field": INS, "value": "0.06"}).status_code == 200
    db.expire_all()
    assert db.get(FixedValueSkill, d.id).status == "live"
    assert client.post(f"/api/v1/fixed-value-skills/{sid}/stop").status_code == 200
    assert client.delete(f"/api/v1/fixed-value-skills/{sid}").status_code == 403
    assert client.post("/api/v1/fixed-value-skills/import", files={"file": ("x.xlsx", b"x")}).status_code == 403
    assert client.get("/api/v1/fixed-value-skills/to-move").status_code == 403
    other = make_tenant(db, name="Other company")
    theirs = _skill(db, other, value="9")
    assert client.put(f"/api/v1/fixed-value-skills/{theirs.id}", json={"field": INS, "value": "1"}).status_code == 404
    # GK2 is not given this
    make_user(db, role=GK2, tenant=tenant, email="gk2@example.com")
    login(client, "gk2@example.com")
    assert client.get("/api/v1/fixed-value-skills").status_code == 403


def test_a_skill_for_the_printed_name_sets_the_party_and_keeps_covering_the_job(db_session):
    """23 Dec 2026: documents printing only "NOKIA CHENNAI" - a skill for that name sets the ERP Party
    (and its branch), and still covers the job once the Party it set is the client."""
    db = db_session
    tenant, group = _world(db)
    party, branch = "ERP Consignee Name", "ERP Importer Address / Branch Code"
    for label in (party, branch):
        db.add(CustomField(tenant_id=tenant.id, group_id=group.id, label_name=label, kind="text"))
    db.commit()
    ck = fvs_key("NOKIA CHENNAI")
    _skill(db, tenant, group, "NOKIA SOLUTIONS AND NETWORKS INDIA PRIVATE LIMITED", field=party,
           client="NOKIA CHENNAI", client_key=ck)
    _skill(db, tenant, group, "ORAGADAM", field=branch, client="NOKIA CHENNAI", client_key=ck)
    job = _job(db, tenant, group, "J1", "NOKIA CHENNAI", "MAA")
    db.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name=party, extracted_value="INABATA INDIA PVT LTD (CHENNAI)"))
    db.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name=branch, extracted_value="SRIPERUMBUDUR"))
    db.commit()

    def val(label):
        return db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.label_name == label).one().value

    for _ in range(2):                  # applied again (the ERP Excel build): still covered, nothing given back
        fvs.apply_to_job(db, job, force=True)
        db.commit()
        assert (val(party), val(branch)) == ("NOKIA SOLUTIONS AND NETWORKS INDIA PRIVATE LIMITED", "ORAGADAM")
    other = _job(db, tenant, group, "J2", "NOKIA BANGALORE", "BLR")
    db.add(JobFieldValue(tenant_id=tenant.id, job_id=other.id, label_name=party, extracted_value="X LTD"))
    db.commit()
    fvs.apply_to_job(db, other)
    db.commit()
    assert db.query(JobFieldValue).filter(JobFieldValue.job_id == other.id, JobFieldValue.label_name == party).one().value == "X LTD"
