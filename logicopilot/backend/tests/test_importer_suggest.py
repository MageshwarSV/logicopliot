"""ERP importer suggested from the documents for manual review (app/core/importer_suggest.py):
name from the Consignee, branch = the one whose ERP address is nearest the Consignee Address."""
from unittest.mock import patch

from app.core.auto_erp import fill_operator_defaults
from app.core.importer_suggest import address_score, nearest_branch, suggest_importer
from app.models.custom_field import CustomField
from app.models.custom_field_reference import CustomFieldReferenceValue as Ref
from app.models.erp_script import ErpScript
from app.models.job import Job, JobFieldValue
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant

NOKIA = "NOKIA SOLUTIONS AND NETWORKS INDIA PRIVATE LIMITED"
DOC_ADDRESS = ("Nokia Solutions and Networks India Pvt Ltd.\nPlot no 0Z-8, 19, 20&21, SIPCOT\n"
               "Electronic hardware, Panrutti Villa\nORAGADAM 602105 - Tamil Nadu 33")
# The real ERP rows for this importer (JOB-BD76FB, prod, 1 Dec 2026), shortened.
BRANCHES = {
    "53": "4&5 FLOOR PACIFFICATECH PARK SURVEY, NO.23 RAJIV GANDHI SALAI NAVALUR, CHENNAI, Tamilnadu, 603103",
    "83": "Plot No 25, Electronic City,, Sector-18,, Udhyog Vihar ,Gurgaon,HARYANA,122015",
    "90": "Door Number 141, TVH Agnitio Park, Kandanchavady, Old Mahabalipuram Road, Chennai",
    "KANCHIPURAM": "Private Bonded Warehouse,Plot No OZ, Sipcot Industrial Park ,Oragadam, KANCHIPURAM, Tamilnadu",
    "ORAGADAM": "Plot No OZ-8,19,20,21,Sipcot, Industrial Park, Panrutti Village,, Oragadam, Sriperumbudur taluk",
    "SEZ ORAGADAM": "Plot No.:OZ-8, SIPCOT Industrial Growth, Electronic Hardware (Hi-Tech),Special, Economic Zone",
}


def test_nearest_address_picks_the_oragadam_plant_not_the_first_branch():
    assert nearest_branch(BRANCHES, DOC_ADDRESS, NOKIA)[0] == "ORAGADAM"


def test_same_pin_code_counts_strongly_and_unrelated_address_picks_nothing():
    assert address_score("12 MG Road, Bengaluru 560 001", "Some building, Bangalore 560001") >= 0.5
    assert nearest_branch(BRANCHES, "Somewhere Else Entirely, Kolkata", NOKIA) == (None, 0.0)
    assert nearest_branch(BRANCHES, "", NOKIA)[0] is None


def _setup(db, *, extra=(), name="Suggest Tenant"):
    tenant = make_tenant(db, name=name)
    group = TemplateGroup(tenant_id=tenant.id, name="Sea Import", status="approved", mode="Sea Import",
                          entry_mode="excel")
    db.add(group)
    db.commit()
    mk = lambda label, req: CustomField(tenant_id=tenant.id, group_id=group.id, label_name=label,  # noqa: E731
                                        kind="hardcoded", ask_operator=True, ask_operator_required=req,
                                        is_target_value=True)
    name, branch, addr = (mk("ERP Consignee Name", True), mk("ERP Importer Address / Branch Code", True),
                          mk("ERP Branch Address", False))
    db.add_all([name, branch, addr])
    db.commit()
    for n in (NOKIA, "NOKIA SOLUTIONS AND NETWORKS OY", "."):
        db.add(Ref(custom_field_id=name.id, match_value_1=n, match_value_2="INDIA", resolved_value=n))
    for b, a in BRANCHES.items():
        db.add(Ref(custom_field_id=branch.id, match_value_1=NOKIA, match_value_2=b, resolved_value=b))
        db.add(Ref(custom_field_id=addr.id, match_value_1=NOKIA, match_value_2=b, match_value_3="INDIA",
                   resolved_value=a))
    job = Job(tenant_id=tenant.id, group_id=group.id, reference="JOB-SUG1", status="extracted")
    db.add(job)
    db.commit()
    for label, v in (("Consignee", "NOKIA SOLUTIONS AND NETWORKS INDIA PVT LTD"),
                     ("Consignee Address", DOC_ADDRESS), ("ERP Consignee Country", "INDIA"), *extra):
        db.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name=label, extracted_value=v))
    db.commit()
    return tenant, group, job


def _values(db, job):
    return {fv.label_name: fv for fv in db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id)}


def test_manual_review_job_gets_name_branch_and_address_suggested_no_ai(db_session):
    _t, _g, job = _setup(db_session)
    with patch("app.core.auto_erp_match.ai_choose") as ai:
        filled = suggest_importer(db_session, job)
    ai.assert_not_called()
    v = _values(db_session, job)
    assert v["ERP Consignee Name"].value == NOKIA
    assert v["ERP Importer Address / Branch Code"].value == "ORAGADAM"
    assert v["ERP Branch Address"].value == BRANCHES["ORAGADAM"]
    # a suggestion, not a person's choice
    assert all(v[k].corrected_value is None for k in
               ("ERP Consignee Name", "ERP Importer Address / Branch Code", "ERP Branch Address"))
    assert len(filled) == 3


def test_a_value_already_there_or_emptied_on_purpose_is_never_touched(db_session):
    _t, _g, job = _setup(db_session, extra=(("ERP Importer Address / Branch Code", "53"),))
    suggest_importer(db_session, job)
    v = _values(db_session, job)
    assert v["ERP Importer Address / Branch Code"].value == "53"
    assert v["ERP Branch Address"].value == BRANCHES["53"]          # the address follows the branch there

    _t2, _g2, job2 = _setup(db_session, name="Second Tenant")
    fv = JobFieldValue(tenant_id=job2.tenant_id, job_id=job2.id, label_name="ERP Consignee Name",
                       extracted_value=NOKIA, corrected_value="")
    db_session.add(fv)
    db_session.commit()
    assert suggest_importer(db_session, job2) == []
    assert _values(db_session, job2)["ERP Consignee Name"].value == ""


def test_no_matching_importer_leaves_everything_empty(db_session):
    _t, _g, job = _setup(db_session)
    db_session.query(JobFieldValue).filter(JobFieldValue.job_id == job.id,
                                           JobFieldValue.label_name == "Consignee").update(
        {"extracted_value": "Totally Different Traders"})
    db_session.commit()
    with patch("app.core.auto_erp_match.ai_choose", return_value=None):
        assert suggest_importer(db_session, job) == []


def test_auto_erp_branch_also_uses_the_nearest_address_before_ai(db_session):
    tenant, group, job = _setup(db_session)
    db_session.add(ErpScript(tenant_id=tenant.id, name="ERP", url="https://erp.example", status="ready",
                             template_ids=[group.id]))
    db_session.commit()
    with patch("app.core.auto_erp_match.ai_choose") as ai:
        fill_operator_defaults(db_session, job)
    ai.assert_not_called()
    assert _values(db_session, job)["ERP Importer Address / Branch Code"].value == "ORAGADAM"
