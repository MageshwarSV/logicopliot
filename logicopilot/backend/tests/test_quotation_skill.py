"""Quotation skill: learn which ERP importer + branch code pairs go into the ERP, stop a job early
when its pair never did (with the branch that works), never change the job by itself."""
from app.core import quotation_skill as qs
from app.models.job import Job, JobFieldValue
from app.models.template_group import TemplateGroup
from app.models.value_fix import ValueFix
from tests.conftest import make_tenant

IMP, BR = "ERP Consignee Name", "ERP Importer Address / Branch Code"


def _template(db, on=True):
    t = make_tenant(db)
    g = TemplateGroup(tenant_id=t.id, name="Air import", status="approved", entry_mode="excel",
                      excel_config={"sheet": "GENERAL", "columns": []},
                      erp_column_rules={qs.SWITCH_KEY: True} if on else None)
    db.add(g)
    db.commit()
    return t, g


def _job(db, t, g, ref, importer, branch, *, worked=False, failed=False):
    j = Job(tenant_id=t.id, group_id=g.id, reference=ref, status="extracted",
            erp_captured={"ERP_Job_No": f"MAA/AI/{ref[-3:]}/26-27"} if worked else None,
            failure_code="quotation_not_found" if failed else None)
    db.add(j)
    db.commit()
    for label, v in ((IMP, importer), (BR, branch)):
        db.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name=label, extracted_value=v))
    db.commit()
    return j


def test_pair_that_never_went_in_is_stopped_with_the_working_branch(db_session):
    t, g = _template(db_session)
    for i in range(3):
        _job(db_session, t, g, f"J-00{i}", "MASIMO MEDICAL", "BRANCH 1", worked=True)
    _job(db_session, t, g, "J-010", "MASIMO MEDICAL", "Main Branch", failed=True)
    qs._cache.clear()
    new = Job(tenant_id=t.id, group_id=g.id, reference="J-NEW")
    assert qs.check(db_session, new, g, {IMP: "Masimo Medical", BR: "branch 1"}) is None          # goes in
    p = qs.check(db_session, new, g, {IMP: "MASIMO MEDICAL", BR: "Main Branch"})
    assert p and p["field"] == BR and "gone in with branch BRANCH 1" in p["message"] and p["suggest"] == "BRANCH 1"
    assert "importer is empty" in qs.check(db_session, new, g, {IMP: "", BR: "Main Branch"})["message"]
    p = qs.check(db_session, new, g, {IMP: "MASIMO MEDICAL", BR: ""})
    assert "branch code is empty" in p["message"] and p["suggest"] == "BRANCH 1"
    assert qs.check(db_session, new, g, {IMP: "NEW IMPORTER", BR: "X"}) is None                  # no history


def test_switched_off_template_is_never_checked(db_session):
    t, g = _template(db_session, on=False)
    _job(db_session, t, g, "J-021", "MASIMO MEDICAL", "Main Branch", failed=True)
    qs._cache.clear()
    assert qs.check(db_session, Job(tenant_id=t.id, group_id=g.id, reference="X"), g, {IMP: "", BR: ""}) is None


def test_no_automatic_fix_and_old_quotation_suggestions_cleared(db_session):
    t, g = _template(db_session)
    db_session.add(ValueFix(tenant_id=t.id, group_id=g.id, field_label="Quotation Name", from_value="Federal Express",
                            from_norm="federal express", to_value="FedEx", source="quotation"))
    db_session.commit()
    assert qs.suggest(db_session) == 0
    assert db_session.query(ValueFix).count() == 0
