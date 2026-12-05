"""Phase 7: approved skills on jobs - preview (checked against the ERP's final values), apply in the
ERP Excel only for a customer switched on, and the watch that pauses a skill that is often wrong."""
import uuid

from app.core import skill_apply as sa
from app.models.skill import SkillJobCheck, SkillRule
from tests.conftest import login, make_tenant, make_user

NOKIA = "NOKIA SOLUTIONS AND NETWORKS INDIA PVT LTD"


def _setup(db, *, on=False):
    from app.models.job import Job, JobFieldValue
    from app.models.template_group import TemplateGroup

    t = make_tenant(db, name=f"4S {uuid.uuid4().hex[:6]}")
    t.skills_apply_enabled = on
    g = TemplateGroup(tenant_id=t.id, name="Air import", mode="Air Import", entry_mode="excel", status="approved")
    db.add(g)
    db.commit()
    j = Job(tenant_id=t.id, group_id=g.id, reference="BLR/AI/1", status="extracted")
    db.add(j)
    db.commit()
    db.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="Consignee", extracted_value=NOKIA))
    db.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="insurance_percentage", extracted_value="1.125"))
    db.commit()
    return t, g, j


def _skill(db, t, g, *, value="0.018", party=NOKIA, status="approved", field="insurance_percentage", **kw):
    r = SkillRule(skill_id="s", rule_type="default_value", title="x", plain="x", when=[], then={"field": field, "value": value},
                  scope_kind="customer" if t else "universal", tenant_id=t.id if t else None, applies_in="cargora",
                  stream="Air Import", party_name=party, job_field=field, template_id=g.id if g else None,
                  status=status, **kw)
    db.add(r)
    db.commit()
    return r


def test_off_by_default_nothing_changes(db_session):
    t, g, j = _setup(db_session)
    _skill(db_session, t, g)
    values = {"insurance_percentage": "1.125"}
    assert sa.apply_to_values(db_session, j, values) == [] and values["insurance_percentage"] == "1.125"
    assert db_session.query(SkillJobCheck).count() == 0


def test_switched_on_sets_the_workbook_value_only(db_session):
    from app.models.job import JobFieldValue

    t, g, j = _setup(db_session, on=True)
    r = _skill(db_session, t, g, job_field_display="Insurance Rate (%)")
    _skill(db_session, t, g, value="9.99", party="", status="draft")          # a draft is never applied
    values = {"insurance_percentage": "1.125"}
    done = sa.apply_to_values(db_session, j, values)
    assert values["insurance_percentage"] == "0.018" and done == ["Insurance Rate (%): 1.125 -> 0.018"]
    fv = db_session.query(JobFieldValue).filter_by(job_id=j.id, label_name="insurance_percentage").one()
    assert fv.value == "1.125"                                                 # the job keeps what was read
    use = db_session.query(SkillJobCheck).filter_by(rule_id=r.id).one()
    assert use.applied and use.before_value == "1.125" and use.skill_value == "0.018"


def test_a_value_corrected_by_hand_wins(db_session):
    from app.models.job import JobFieldValue

    t, g, j = _setup(db_session, on=True)
    _skill(db_session, t, g)
    fv = db_session.query(JobFieldValue).filter_by(job_id=j.id, label_name="insurance_percentage").one()
    fv.corrected_value = "0.5"
    db_session.commit()
    values = {"insurance_percentage": "0.5"}
    assert sa.apply_to_values(db_session, j, values) == [] and values["insurance_percentage"] == "0.5"


def test_the_most_specific_skill_wins_and_other_importers_are_left_alone(db_session):
    t, g, j = _setup(db_session, on=True)
    _skill(db_session, t, g, value="1.0", party="")                            # every importer of the tenant
    imp = _skill(db_session, t, g, value="0.018")                               # Nokia only
    assert sa.skills_for_job(db_session, j)["insurance_percentage"].id == imp.id
    _skill(db_session, t, g, value="7", party="JUNIPER NETWORKS INDIA", field="other_field")
    assert "other_field" not in sa.skills_for_job(db_session, j)


def test_preview_verdicts_and_the_watch_pauses_a_skill_that_is_often_wrong(db_session):
    from app.models.job import Job, JobFieldValue

    t, g, j = _setup(db_session)
    r = _skill(db_session, t, g)
    out = sa.check_job(db_session, j, {"insurance_percentage": "1.125"}, {"insurance_percentage": "0.0180"})
    assert out["right"] == 1
    row = db_session.query(SkillJobCheck).filter_by(rule_id=r.id).one()
    assert (row.verdict, row.applied, row.before_value) == ("right", False, "1.125")
    for i in range(5):                                                          # five more, the ERP disagrees
        jj = Job(tenant_id=t.id, group_id=g.id, reference=f"BLR/AI/{i + 2}", status="extracted")
        db_session.add(jj)
        db_session.commit()
        db_session.add(JobFieldValue(tenant_id=t.id, job_id=jj.id, label_name="Consignee", extracted_value=NOKIA))
        db_session.commit()
        sa.check_job(db_session, jj, {}, {"insurance_percentage": "1.125"})
    db_session.commit()
    db_session.refresh(r)
    assert r.status == "paused"                                                 # 1 of 6 right
    values = {"insurance_percentage": "1.125"}
    t.skills_apply_enabled = True
    db_session.commit()
    assert sa.apply_to_values(db_session, j, values) == []                      # a paused skill is not applied
    st = sa.stats(db_session, [r.id])[r.id]
    assert {k: st[k] for k in ("right", "wrong", "waiting", "applied", "jobs")} == {"right": 1, "wrong": 5, "waiting": 0, "applied": 0, "jobs": 6}
    assert st["last_at"]                                                        # when it was last used


def test_apply_api_lists_customers_and_switches_one(client, db_session):
    from app.models.user import SUPER_ADMIN

    t, g, j = _setup(db_session)
    _skill(db_session, t, g)
    make_user(db_session, role=SUPER_ADMIN, email="sa-apply@x.com")
    login(client, "sa-apply@x.com")
    rows = client.get("/api/v1/skills/apply").json()["customers"]
    me = next(c for c in rows if c["id"] == t.id)
    assert me["created"]["enabled"] is False and me["created"]["approved"] == 1 and me["learned"]["approved"] == 0
    assert client.put(f"/api/v1/skills/apply/{t.id}", json={"enabled": True}).json()["enabled"] is True
    assert client.put(f"/api/v1/skills/apply/{t.id}", json={"enabled": True, "kind": "bad"}).status_code == 400
    listed = client.get("/api/v1/skills/rules").json()["rules"]
    mine = next(x for x in listed if x["tenant_id"] == t.id)
    assert mine["customer_applying"] is True and mine["use"]["right"] == 0


def test_created_and_learned_skills_have_separate_switches(db_session):
    from app.core.erp_learning_suggest import LEARNED_BY

    t, g, j = _setup(db_session)
    created = _skill(db_session, t, g, value="1.0", party="")                     # taught by a person
    learned = _skill(db_session, t, g, value="0.018", taught_by_name=LEARNED_BY)  # Cargora, from ERP corrections
    assert sa.origin(created) == "created" and sa.origin(learned) == "learned"

    t.skills_apply_enabled = True                                                  # created skills only
    db_session.commit()
    values = {"insurance_percentage": "1.125"}
    sa.apply_to_values(db_session, j, values)
    assert values["insurance_percentage"] == "1.0"                                 # the learned one is not used

    t.skills_apply_enabled, t.skills_apply_learned_enabled = False, True           # learned skills only
    db_session.commit()
    values = {"insurance_percentage": "1.125"}
    sa.apply_to_values(db_session, j, values)
    assert values["insurance_percentage"] == "0.018"

    t.skills_apply_enabled = True                                                  # both: the most specific wins
    db_session.commit()
    values = {"insurance_percentage": "1.125"}
    sa.apply_to_values(db_session, j, values)
    assert values["insurance_percentage"] == "0.018"


def test_a_skill_switched_off_is_not_applied_nor_checked(db_session):
    t, g, j = _setup(db_session, on=True)
    r = _skill(db_session, t, g)
    r.active = False
    db_session.commit()
    values = {"insurance_percentage": "1.125"}
    assert sa.apply_to_values(db_session, j, values) == [] and values["insurance_percentage"] == "1.125"
    assert sa.check_job(db_session, j, {}, {"insurance_percentage": "0.018"})["right"] == 0
    r.active = True
    db_session.commit()
    assert sa.apply_to_values(db_session, j, values) and values["insurance_percentage"] == "0.018"


def test_skill_switch_and_delete_api(client, db_session):
    from app.models.user import SUPER_ADMIN

    t, g, j = _setup(db_session, on=True)
    r = _skill(db_session, t, g)
    sa.apply_to_values(db_session, j, {"insurance_percentage": "1.125"})
    make_user(db_session, role=SUPER_ADMIN, email="sa-del@x.com")
    login(client, "sa-del@x.com")
    assert client.put(f"/api/v1/skills/rules/{r.id}/active", json={"active": False}).json()["active"] is False
    mine = next(x for x in client.get("/api/v1/skills/rules").json()["rules"] if x["id"] == r.id)
    assert mine["active"] is False
    rid = r.id
    out = client.delete(f"/api/v1/skills/rules/{rid}").json()
    assert out == {"deleted": rid, "checks": 1, "applied_jobs": 1}
    db_session.expire_all()
    assert db_session.get(SkillRule, rid) is None and db_session.query(SkillJobCheck).filter_by(rule_id=rid).count() == 0
    assert client.delete(f"/api/v1/skills/rules/{rid}").status_code == 404


def test_set_by_skill_marks_on_the_job_screen(client, db_session):
    """GET /jobs/{id}/skill-marks lists what skills set in the job's ERP Excel, and why."""
    from app.models.user import TENANT_ADMIN

    t, g, j = _setup(db_session, on=True)
    r = _skill(db_session, t, g, job_field_display="Insurance Rate (%)")
    r.plain = "Nokia insurance is 0.018"
    db_session.commit()
    sa.apply_to_values(db_session, j, {"insurance_percentage": "1.125"})
    db_session.commit()
    u = make_user(db_session, role=TENANT_ADMIN, email=f"ta-{uuid.uuid4().hex[:5]}@x.com", tenant=t)
    login(client, u.email)
    resp = client.get(f"/api/v1/jobs/{j.id}/skill-marks")
    assert resp.status_code == 200, resp.text
    marks = resp.json()["marks"]
    assert marks == [{"field": "insurance_percentage", "field_display": "Insurance Rate (%)", "before": "1.125", "value": "0.018",
                      "rule_id": r.id, "title": "x", "plain": "Nokia insurance is 0.018", "origin": marks[0]["origin"],
                      "party_name": NOKIA, "verdict": "", "final": ""}]


def test_only_when_empty_keeps_the_documents_value(db_session):
    """2026-12-05: "only when the documents leave it empty" - a value read from the documents is
    kept (and that job is not judged); an empty field is filled. Without it the skill is used always."""
    t, g, j = _setup(db_session, on=True)
    r = _skill(db_session, t, g)
    r.then = {**r.then, "only_if_empty": True}
    db_session.commit()
    values = {"insurance_percentage": "1.125"}
    assert sa.apply_to_values(db_session, j, values) == [] and values["insurance_percentage"] == "1.125"
    empty = {"insurance_percentage": ""}
    assert sa.apply_to_values(db_session, j, empty) == ["insurance_percentage: (empty) -> 0.018"]
    db_session.query(SkillJobCheck).delete()
    db_session.commit()
    out = sa.check_job(db_session, j, {"insurance_percentage": "1.125"}, {"insurance_percentage": "1.125"})
    assert out["right"] == 0 and out["wrong"] == 0                         # the documents' value: not judged


def test_an_export_skill_matches_the_exporter_not_the_buyer_abroad(db_session):
    from app.models.job import Job, JobFieldValue
    from app.models.template_group import TemplateGroup

    t = make_tenant(db_session, name=f"4S {uuid.uuid4().hex[:6]}")
    t.skills_apply_enabled = True
    g = TemplateGroup(tenant_id=t.id, name="Sea export", mode="Sea Export", entry_mode="excel", status="approved")
    db_session.add(g)
    db_session.commit()
    j = Job(tenant_id=t.id, group_id=g.id, reference="MAA/SE/1", status="extracted")
    db_session.add(j)
    db_session.commit()
    db_session.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="Consignee", extracted_value="GEHC UL MANUFACTURING"))
    db_session.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="Exporter Name", extracted_value="AUTO CNC MACHINING"))
    db_session.commit()
    r = SkillRule(skill_id="s", rule_type="default_value", title="x", plain="x", when=[], then={"field": "port", "value": "INMAA1"},
                  scope_kind="customer", tenant_id=t.id, applies_in="cargora", stream="Sea Export", party_name="Auto CNC Machining",
                  job_field="port", template_id=None, status="approved")
    db_session.add(r)
    db_session.commit()
    assert sa.skills_for_job(db_session, j)["port"].id == r.id                 # whole stream, the exporter
    r.party_name = "GEHC UL MANUFACTURING"
    db_session.commit()
    assert sa.skills_for_job(db_session, j) == {}
