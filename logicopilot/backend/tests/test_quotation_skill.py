"""Quotation skill: learn which quotation names work per branch, stop early, suggest the spelling."""
from app.core import quotation_skill as qs
from app.models.erp_script import ErpScript
from app.models.job import Job, JobFieldValue
from app.models.template_group import TemplateGroup
from app.models.value_fix import ValueFix
from tests.conftest import make_tenant


def _template(db, on=True):
    t = make_tenant(db)
    g = TemplateGroup(tenant_id=t.id, name="Air import", status="approved", entry_mode="excel",
                      excel_config={"sheet": "GENERAL", "columns": []},
                      erp_column_rules={qs.SWITCH_KEY: True} if on else None)
    db.add(g)
    db.commit()
    db.add(ErpScript(tenant_id=t.id, name="AI", url="https://erp.example/", status="ready", template_ids=[g.id], branch_field="Branch",
                     steps=[{"type": "type", "field_label": "Quotation Name"}]))
    db.commit()
    return t, g


def _job(db, t, g, ref, quot, branch, *, worked=False, failed=False):
    j = Job(tenant_id=t.id, group_id=g.id, reference=ref, status="extracted",
            erp_captured={"ERP_Job_No": f"BLR/AI/{ref[-3:]}/26-27"} if worked else None,
            failure_code="quotation_not_found" if failed else None)
    db.add(j)
    db.commit()
    for label, v in (("Quotation Name", quot), ("Branch", branch)):
        db.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name=label, extracted_value=v))
    db.commit()
    return j


def test_learns_per_branch_and_stops_a_name_that_never_worked_there(db_session):
    t, g = _template(db_session)
    _job(db_session, t, g, "J-001", "FedEx", "Bangalore", worked=True)
    _job(db_session, t, g, "J-002", "Federal Express", "Bangalore", failed=True)
    _job(db_session, t, g, "J-003", "FedEx", "Chennai", failed=True)
    qs._cache.clear()
    new = Job(tenant_id=t.id, group_id=g.id, reference="J-NEW", status="extracted")
    db_session.add(new)
    db_session.commit()
    assert qs.check(db_session, new, g, {"Quotation Name": "FedEx", "Branch": "Bangalore"}) is None   # works there
    p = qs.check(db_session, new, g, {"Quotation Name": "Federal Express", "Branch": "Bangalore"})
    assert p and "'FedEx' works at Bangalore" in p["message"] and p["suggest"] == "FedEx"
    p = qs.check(db_session, new, g, {"Quotation Name": "FedEx", "Branch": "Chennai"})
    assert p and "check / approve the quotation in the ERP" in p["message"] and not p["suggest"]
    assert "empty" in qs.check(db_session, new, g, {"Quotation Name": "", "Branch": "Chennai"})["message"]
    assert qs.check(db_session, new, g, {"Quotation Name": "DHL", "Branch": "Chennai"}) is None      # no history


def test_switched_off_template_is_never_checked(db_session):
    t, g = _template(db_session, on=False)
    _job(db_session, t, g, "J-011", "FedEx", "Chennai", failed=True)
    qs._cache.clear()
    assert qs.check(db_session, Job(tenant_id=t.id, group_id=g.id, reference="X"), g, {"Quotation Name": "", "Branch": "Chennai"}) is None


def test_failed_spelling_becomes_a_suggested_value_fix(db_session):
    t, g = _template(db_session)
    _job(db_session, t, g, "J-021", "FedEx", "Bangalore", worked=True)
    _job(db_session, t, g, "J-022", "Federal Express", "Bangalore", failed=True)
    assert qs.suggest(db_session) == 1
    fix = db_session.query(ValueFix).one()
    assert (fix.field_label, fix.from_value, fix.to_value, fix.status, fix.source) == (
        "Quotation Name", "Federal Express", "FedEx", "suggested", "quotation")
    assert qs.suggest(db_session) == 0                                                      # not twice
