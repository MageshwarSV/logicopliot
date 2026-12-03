"""Self-learning ERP, phase 6: repeated ERP corrections -> suggested (draft) skills. Nothing here
applies a skill to a job or touches an ERP."""
import uuid

from app.core import erp_learning_suggest as sg
from app.core.skill_scope import level
from app.models.erp_learning import ErpCorrection, ErpJobSnapshot, ErpLearningRun

NOKIA = "NOKIA SOLUTIONS AND NETWORKS INDIA PVT LTD"
JUNIPER = "JUNIPER NETWORKS INDIA"


def _template(db):
    from app.models.custom_field import CustomField
    from app.models.template_group import TemplateGroup
    from tests.conftest import make_tenant

    t = make_tenant(db, name=f"4S {uuid.uuid4().hex[:6]}")
    g = TemplateGroup(tenant_id=t.id, name="Air import", mode="Air Import", entry_mode="excel", status="approved")
    db.add(g)
    db.commit()
    db.add(CustomField(tenant_id=t.id, group_id=g.id, label_name="insurance_percentage", kind="hardcoded",
                       display_label="Insurance Rate (%)", ask_operator=True))
    db.commit()
    return t, g


def _job(db, t, g, ref, importer, final, sent=None):
    """A job with a FINAL snapshot; when `sent` differs, the business correction compare would store."""
    from app.models.job import Job, JobFieldValue

    j = Job(tenant_id=t.id, group_id=g.id, reference=ref, status="extracted")
    db.add(j)
    db.commit()
    db.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="Consignee", extracted_value=importer))
    db.add(ErpJobSnapshot(tenant_id=t.id, job_id=j.id, kind="final", erp_name="Live IMPEX Pro", erp_job_ref=ref,
                          source="pulled", fields={"job": {"insurance_percentage": final}, "lines": {}, "erp_only": {}}))
    if sent is not None and sent != final:
        db.add(ErpCorrection(tenant_id=t.id, job_id=j.id, job_reference=ref, template_id=g.id, importer=importer,
                             stream="Air Import", erp_name="Live IMPEX Pro", job_field="insurance_percentage",
                             sent_value=sent, final_value=final, kind="changed" if sent else "added", nature="business"))
    db.commit()
    return j


def test_an_importer_pattern_becomes_one_draft_skill_and_is_not_repeated(db_session):
    t, g = _template(db_session)
    for i in range(3):
        _job(db_session, t, g, f"BLR/AI/{i}", NOKIA, "0.018", sent="1.125")
    _job(db_session, t, g, "BLR/AI/9", NOKIA, "0.018", sent="0.018")          # Cargora was right here
    _job(db_session, t, g, "BLR/AI/8", JUNIPER, "0.5")

    pats = sg.find_patterns(db_session, tenant_id=t.id)
    assert len(pats) == 1
    p = pats[0]
    assert (p["importer"], p["value"], p["jobs_agree"], p["jobs_total"], len(p["corrected"])) == (NOKIA, "0.018", 4, 4, 3)

    assert sg.suggest_skills(db_session, tenant_id=t.id, dry_run=True)["created"]
    assert db_session.query(ErpLearningRun).filter(ErpLearningRun.kind == "suggest").count() == 0   # dry run saves nothing

    out = sg.suggest_skills(db_session, tenant_id=t.id)
    assert len(out["created"]) == 1
    from app.core import skill_library as sl
    from app.models.skill import Skill, SkillNote, SkillRule

    r = db_session.get(SkillRule, out["created"][0]["rule_id"])
    assert r.status == "draft" and r.taught_by_name == sg.LEARNED_BY and r.rule_type == "default_value"
    assert r.party_name == NOKIA and r.template_id == g.id and r.job_field == "insurance_percentage"
    assert r.job_field_display == "Insurance Rate (%)" and r.page_key == "additional"
    assert r.then["value"] == "0.018" and level(r) == "importer" and sl.testable(r) == ""
    assert db_session.get(Skill, r.skill_id).key == sg.LEARNED_SKILL_KEY
    note = db_session.get(SkillNote, r.note_id)
    assert note.source == "erp" and "BLR/AI/0: sent 1.125 -> ERP final 0.018" in note.transcript
    assert "4 of 4 jobs" in r.plain

    again = sg.suggest_skills(db_session, tenant_id=t.id)
    assert again["created"] == [] and again["already"] == 1

    r.status = "retired"                                                     # the team rejected it
    db_session.commit()
    third = sg.suggest_skills(db_session, tenant_id=t.id)
    assert third["created"] == [] and third["rejected_before"] == 1


def test_no_pattern_when_the_final_values_disagree_or_too_few_jobs(db_session):
    t, g = _template(db_session)
    for i, final in enumerate(["0.018", "0.018", "0.018", "1.0", "2.0"]):     # 3 of 5 = 60%
        _job(db_session, t, g, f"BLR/AI/{i}", NOKIA, final, sent="1.125")
    assert sg.find_patterns(db_session, tenant_id=t.id) == []

    t2, g2 = _template(db_session)
    for i in range(2):                                                       # only 2 corrected jobs
        _job(db_session, t2, g2, f"BLR/AI/{i}", NOKIA, "0.018", sent="1.125")
    assert sg.find_patterns(db_session, tenant_id=t2.id) == []


def test_corrections_from_several_importers_make_one_template_wide_skill(db_session):
    t, g = _template(db_session)
    for i, imp in enumerate([NOKIA, NOKIA, JUNIPER, JUNIPER]):
        _job(db_session, t, g, f"BLR/AI/{i}", imp, "1.125", sent="")
    pats = sg.find_patterns(db_session, tenant_id=t.id)
    assert len(pats) == 1 and pats[0]["importer"] == "" and pats[0]["value"] == "1.125"
    out = sg.suggest_skills(db_session, tenant_id=t.id)
    from app.models.skill import SkillRule

    r = db_session.get(SkillRule, out["created"][0]["rule_id"])
    assert r.party_name == "" and level(r) == "tenant" and r.stream == "Air Import"


def test_numbers_compare_as_numbers_and_format_corrections_are_left_out(db_session):
    t, g = _template(db_session)
    for i, final in enumerate(["0.018", "0.0180", ".018"]):
        _job(db_session, t, g, f"BLR/AI/{i}", NOKIA, final, sent="1.125")
    assert len(sg.find_patterns(db_session, tenant_id=t.id)) == 1

    t2, g2 = _template(db_session)
    for i in range(3):
        _job(db_session, t2, g2, f"BLR/AI/{i}", NOKIA, "0.018", sent="1.125")
    db_session.query(ErpCorrection).filter(ErpCorrection.template_id == g2.id).update({"nature": "format"})
    db_session.commit()
    assert sg.find_patterns(db_session, tenant_id=t2.id) == []
