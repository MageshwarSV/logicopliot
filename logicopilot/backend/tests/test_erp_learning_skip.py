"""2026-12-04: fields that are never a skill. IGM Date / IGM No are filled later from tracking - a
value of one shipment, not a pattern. Marked "Not for skills", learning never suggests them again and
the learned drafts already waiting are retired. A fixed date, or jobs of one shipment, never make a
skill either."""
from datetime import datetime, timedelta, timezone

from app.core import erp_learning_suggest as sg
from app.models.erp_learning import ErpSkipField
from app.models.job import Job
from app.models.skill import SkillRule
from tests.test_erp_learning_suggest import JUNIPER, NOKIA, _job, _template


def test_dates_are_recognised():
    for v in ("20-Nov-2026", "20/11/2026", "2026-11-20", "20.11.26", "20-November-2026", "2026-11-20 10:30"):
        assert sg.looks_like_date(v), v
    for v in ("0.018", "3195038", "N", "Y", "BLR/AI/4136/26-27", "", "1.125"):
        assert not sg.looks_like_date(v), v


def test_which_mark_covers_a_field():
    every = ErpSkipField(tenant_id="", template_id="", job_field="IGM Date", standard_field="")
    one = ErpSkipField(tenant_id="t1", template_id="", job_field="igm_no", standard_field="")
    tpl = ErpSkipField(tenant_id="t1", template_id="g1", job_field="", standard_field="bond_flag")
    marks = [every, one, tpl]
    assert sg.skipped_by(marks, tenant_id="t9", template_id="g9", job_field="igm date ") is every
    assert sg.skipped_by(marks, tenant_id="t1", template_id="g2", job_field="IGM_NO") is one
    assert sg.skipped_by(marks, tenant_id="t2", template_id="g2", job_field="igm_no") is None   # other customer
    assert sg.skipped_by(marks, tenant_id="t1", template_id="g1", job_field="x", standard_field="BOND_FLAG") is tpl
    assert sg.skipped_by(marks, tenant_id="t1", template_id="g2", job_field="x", standard_field="bond_flag") is None
    assert sg.skipped_by(marks, tenant_id="t1", template_id="g1", job_field="x") is None


def _sent(db, jobs, days_apart):
    start = datetime.now(timezone.utc) - timedelta(days=20)
    for i, j in enumerate(jobs):
        db.get(Job, j.id).erp_submitted_at = start + timedelta(days=i * days_apart)
    db.commit()


def test_a_marked_field_is_never_suggested_again(db_session):
    t, g = _template(db_session)
    for i in range(3):
        _job(db_session, t, g, f"BLR/AI/{i}", NOKIA, "0.018", sent="1.125")
    db_session.add(ErpSkipField(tenant_id=t.id, template_id="", job_field="insurance_percentage"))
    db_session.commit()
    try:
        out = sg.suggest_skills(db_session, tenant_id=t.id)
        assert out["created"] == [] and out["not_for_skills"] == 1
    finally:
        db_session.query(ErpSkipField).filter(ErpSkipField.tenant_id == t.id).delete()
        db_session.commit()


def test_a_fixed_date_and_one_shipment_are_no_skill(db_session):
    t, g = _template(db_session)
    for i in range(3):
        _job(db_session, t, g, f"BLR/AI/{i}", NOKIA, "20-Nov-2026", sent="")
    out = sg.suggest_skills(db_session, tenant_id=t.id)
    assert out["created"] == [] and out["fixed_date"] == 1

    t2, g2 = _template(db_session)
    jobs = [_job(db_session, t2, g2, f"BLR/AI/{i}", JUNIPER, "3195038", sent="") for i in range(3)]
    _sent(db_session, jobs, 0)                                               # all sent the same day
    out = sg.suggest_skills(db_session, tenant_id=t2.id)
    assert out["created"] == [] and out["one_shipment"] == 1
    _sent(db_session, jobs, 3)                                               # sent on different days
    assert len(sg.suggest_skills(db_session, tenant_id=t2.id)["created"]) == 1


def test_marking_from_a_skill_card_retires_the_waiting_drafts(client, db_session):
    from app.models.user import SUPER_ADMIN
    from tests.conftest import login, make_user

    t, g = _template(db_session)
    for i in range(3):
        _job(db_session, t, g, f"BLR/AI/{i}", NOKIA, "0.018", sent="1.125")
    rid = sg.suggest_skills(db_session, tenant_id=t.id)["created"][0]["rule_id"]
    make_user(db_session, role=SUPER_ADMIN, email="sa-skip@x.com")
    login(client, "sa-skip@x.com")
    assert client.post("/api/v1/skills/not-for-skills", json={"job_field": ""}).status_code == 400
    assert client.post("/api/v1/skills/not-for-skills", json={"rule_id": rid, "scope": "week"}).status_code == 400
    assert client.post("/api/v1/skills/not-for-skills", json={"job_field": "x", "scope": "customer"}).status_code == 400
    out = client.post("/api/v1/skills/not-for-skills", json={"rule_id": rid, "scope": "customer",
                                                              "reason": "filled from tracking"}).json()
    try:
        assert out["retired"] == 1 and out["scope"] == "customer" and out["job_field"] == "insurance_percentage"
        db_session.expire_all()
        assert db_session.get(SkillRule, rid).status == "retired"
        assert any(m["id"] == out["id"] for m in client.get("/api/v1/skills/not-for-skills").json())
        again = sg.suggest_skills(db_session, tenant_id=t.id)
        assert again["created"] == [] and again["not_for_skills"] == 1
    finally:
        assert client.delete(f"/api/v1/skills/not-for-skills/{out['id']}").status_code == 200
    assert client.delete(f"/api/v1/skills/not-for-skills/{out['id']}").status_code == 404
    assert all(m["id"] != out["id"] for m in client.get("/api/v1/skills/not-for-skills").json())


def test_what_changed_greys_a_marked_field_and_leaves_it_out_of_the_totals(client, db_session):
    from app.models.user import SUPER_ADMIN
    from tests.conftest import login, make_user

    t, g = _template(db_session)
    for i in range(3):
        _job(db_session, t, g, f"BLR/AI/{i}", NOKIA, "0.018", sent="1.125")
    make_user(db_session, role=SUPER_ADMIN, email="sa-whatchanged@x.com")
    login(client, "sa-whatchanged@x.com")
    before = client.get("/api/v1/erp-learning/summary", params={"template_id": g.id}).json()
    assert before["business"] == 3 and before["not_for_skills"] == 0
    m = ErpSkipField(tenant_id=t.id, template_id="", job_field="insurance_percentage")
    db_session.add(m)
    db_session.commit()
    try:
        after = client.get("/api/v1/erp-learning/summary", params={"template_id": g.id}).json()
        assert after["business"] == 0 and after["corrections"] == 0 and after["not_for_skills"] == 3
        row = next(f for f in after["fields"] if f["job_field"] == "insurance_percentage")
        assert row["not_for_skills"] is True
        rows = client.get("/api/v1/erp-learning/corrections", params={"template_id": g.id}).json()
        assert rows and all(r["not_for_skills"] for r in rows)
    finally:
        db_session.delete(m)
        db_session.commit()


def test_not_sure_differences_wait_for_a_person(client, db_session):
    """2026-12-05: a difference that may be the ERP's spelling ("3" -> "3 (3)", "NOS" -> "NUMBERS") is
    "Not sure": nothing is learned from it until a person sorts it; "format" can remember the pair."""
    from app.core import erp_learning as el
    from app.models.erp_learning import ErpCorrection, ErpValueMap
    from app.models.user import SUPER_ADMIN
    from tests.conftest import login, make_user

    kw = {"erp_name": "Live IMPEX Pro", "tenant_id": "tX"}
    assert el.sort_difference(db_session, {"sent": "3", "final": "3 (3)", "kind": "changed"}, **kw) == "unsure"
    assert el.sort_difference(db_session, {"sent": "NOS", "final": "NUMBERS", "kind": "changed"}, **kw) == "unsure"
    assert el.sort_difference(db_session, {"sent": "12", "final": "15", "kind": "changed"}, **kw) == "business"
    assert el.sort_difference(db_session, {"sent": "CIF", "final": "FOB", "kind": "changed"}, **kw) == "business"

    t, g = _template(db_session)
    jobs = [_job(db_session, t, g, f"BLR/AI/{i}", NOKIA, "0.018") for i in range(3)]
    for j in jobs:
        db_session.add(ErpCorrection(tenant_id=t.id, job_id=j.id, job_reference=j.reference, template_id=g.id, importer=NOKIA,
                                     stream="Air Import", erp_name="Live IMPEX Pro", job_field="unit", sent_value="NOS",
                                     final_value="NUMBERS", kind="changed", nature="unsure"))
    db_session.commit()
    assert sg.find_patterns(db_session, tenant_id=t.id) == []                     # never learned while unsure
    make_user(db_session, role=SUPER_ADMIN, email="sa-unsure@x.com")
    login(client, "sa-unsure@x.com")
    assert client.get("/api/v1/erp-learning/summary", params={"template_id": g.id}).json()["unsure"] == 3
    pile = client.get("/api/v1/erp-learning/unsure", params={"template_id": g.id}).json()
    assert len(pile) == 1 and pile[0]["jobs"] == 3 and pile[0]["customer"] == t.name
    out = client.post("/api/v1/erp-learning/unsure/decide", json={"correction_id": pile[0]["id"], "nature": "format"}).json()
    assert out == {"sorted": 3, "nature": "format", "map_saved": True}
    m = db_session.query(ErpValueMap).filter(ErpValueMap.tenant_id == t.id, ErpValueMap.cargora_value == "NOS").one()
    assert m.status == "confirmed" and m.erp_value == "NUMBERS"
    assert el.sort_difference(db_session, {"sent": "NOS", "final": "NUMBERS", "kind": "changed"},
                              erp_name="Live IMPEX Pro", tenant_id=t.id) == "format"     # sorts itself next time
    assert client.get("/api/v1/erp-learning/unsure", params={"template_id": g.id}).json() == []
    db_session.delete(m)
    db_session.commit()
