"""Self-healing level 3: a person's correction to a refused box becomes a suggested fix; only an
approved fix is applied, to the exact value, in the ERP Excel."""
from app.core import value_fixes as vf
from app.core.erp_rules import effective_config
from app.models.job import Job, JobFieldValue
from app.models.template_group import TemplateGroup
from app.models.value_fix import ValueFix, ValueFixWatch
from tests.conftest import make_tenant


def _refused_job(db):
    t = make_tenant(db)
    g = TemplateGroup(tenant_id=t.id, name="Air import", status="approved", entry_mode="excel",
                      excel_config={"sheet": "ITEMS", "columns": [{"header": "COO", "field": "Country of Origin"}]})
    db.add(g)
    db.commit()
    j = Job(tenant_id=t.id, group_id=g.id, reference="JOB-VF1", status="extracted", gk2_status="failed")
    db.add(j)
    db.commit()
    fv = JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="Country of Origin", extracted_value="GERMANY")
    db.add(fv)
    db.commit()
    j.erp_help = {"kind": "rejection", "items": [{"field": "Country of Origin", "fixable": True, "field_value_ids": [fv.id]}]}
    db.commit()
    return t, g, j, fv


def test_correction_becomes_a_suggestion_only_after_it_went_in(db_session):
    t, g, j, fv = _refused_job(db_session)
    assert vf.capture(db_session, j) == 1
    db_session.commit()
    fv.corrected_value = "DE"
    db_session.commit()
    assert vf.learn(db_session) == 0                       # not in the ERP yet: wait
    assert db_session.query(ValueFixWatch).count() == 1
    j.erp_captured = {"ERP_Job_No": "MAA/AI/9/26-27"}
    db_session.commit()
    assert vf.learn(db_session) == 1
    fix = db_session.query(ValueFix).one()
    assert (fix.field_label, fix.from_value, fix.to_value, fix.status) == ("Country of Origin", "GERMANY", "DE", "suggested")
    assert db_session.query(ValueFixWatch).count() == 0


def test_only_approved_fixes_reach_the_excel_columns(db_session):
    t, g, j, fv = _refused_job(db_session)
    db_session.add(ValueFix(tenant_id=t.id, group_id=g.id, field_label="Country of Origin", from_value="Germany ",
                            from_norm=vf.norm("Germany "), to_value="DE"))
    db_session.commit()
    assert "value_fix" not in effective_config(g)["columns"][0]       # suggested: not used
    db_session.query(ValueFix).update({"status": "approved"})
    db_session.commit()
    col = effective_config(g)["columns"][0]
    assert vf.apply_value("  GERMANY", col["value_fix"]) == "DE"
    assert vf.apply_value("GERMANY EAST", col["value_fix"]) == "GERMANY EAST"   # exact value only
    note = vf.applied_note(db_session, j, {"Country of Origin": "Germany"}, {})
    assert note and "Country of Origin: Germany -> DE" in note
