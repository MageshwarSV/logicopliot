"""My Skills (2026-12-04): a customer's Tenant Admin sees, tests, approves and applies its OWN skills,
once the Cargora team allows it. Never another company's skills or jobs."""
import uuid

from app.core import erp_learning_suggest as sg
from app.models.skill import SkillRule
from app.models.tenant import Tenant
from app.models.user import SUPER_ADMIN, TENANT_ADMIN
from tests.conftest import login, make_user
from tests.test_erp_learning_suggest import NOKIA, _job, _template


def _setup(db):
    t, g = _template(db)
    for i in range(3):
        _job(db, t, g, f"BLR/AI/{i}", NOKIA, "0.018", sent="1.125")
    rid = sg.suggest_skills(db, tenant_id=t.id)["created"][0]["rule_id"]
    email = f"ta-{uuid.uuid4().hex[:6]}@x.com"
    make_user(db, role=TENANT_ADMIN, tenant=t, email=email)
    return t, g, rid, email


def test_nothing_until_the_cargora_team_allows_it(client, db_session):
    t, _g, rid, email = _setup(db_session)
    login(client, email)
    assert client.get("/api/v1/my-skills").json() == {"allowed": False}
    assert client.get("/api/v1/my-skills/allowed").json() == {"allowed": False, "to_check": 0}
    assert client.post(f"/api/v1/my-skills/{rid}/test").status_code == 403
    assert client.put("/api/v1/my-skills/apply", json={"kind": "learned", "enabled": True}).status_code == 403
    assert client.get("/api/v1/skills/rules").status_code == 403                 # Skill Studio stays Cargora's

    sa_email = f"sa-{uuid.uuid4().hex[:6]}@x.com"
    make_user(db_session, role=SUPER_ADMIN, email=sa_email)
    login(client, sa_email)
    assert client.put(f"/api/v1/skills/apply/{t.id}", json={"kind": "customer", "enabled": True}).json()["enabled"] is True
    row = next(c for c in client.get("/api/v1/skills/apply").json()["customers"] if c["id"] == t.id)
    assert row["customer_access"] is True
    login(client, email)
    assert client.get("/api/v1/my-skills/allowed").json() == {"allowed": True, "to_check": 1}
    out = client.get("/api/v1/my-skills").json()
    assert out["allowed"] is True and [r["id"] for r in out["rules"]] == [rid] and out["rules"][0]["own"] is True


def test_see_test_approve_apply(client, db_session):
    t, _g, rid, email = _setup(db_session)
    other, og = _template(db_session)                                           # another company's skill
    for i in range(3):
        _job(db_session, other, og, f"MAA/AI/{i}", NOKIA, "0.5", sent="1.125")
    other_rid = sg.suggest_skills(db_session, tenant_id=other.id)["created"][0]["rule_id"]
    trade = SkillRule(skill_id=db_session.get(SkillRule, rid).skill_id, rule_type="default_value", title="everyone",
                      plain="x", when=[], then={"value": "1"}, applies_in="cargora", status="approved",
                      test_result={"lines": [{"reference": "SECRET/1"}]})
    draft_trade = SkillRule(skill_id=trade.skill_id, rule_type="default_value", title="not yet", plain="x", when=[],
                            then={"value": "2"}, applies_in="cargora", status="draft")
    db_session.add_all([trade, draft_trade])
    db_session.get(Tenant, t.id).skills_customer_access = True
    db_session.commit()
    login(client, email)
    try:
        rules = {r["id"]: r for r in client.get("/api/v1/my-skills").json()["rules"]}
        assert rid in rules and trade.id in rules
        assert other_rid not in rules and draft_trade.id not in rules
        assert rules[trade.id]["own"] is False and rules[trade.id]["test_result"] is None
        # another company's skill or a Cargora one: hands off
        assert client.post(f"/api/v1/my-skills/{other_rid}/test").status_code == 404
        assert client.post(f"/api/v1/my-skills/{trade.id}/status", json={"status": "retired"}).status_code == 404
        # test first, then approve
        assert client.post(f"/api/v1/my-skills/{rid}/status", json={"status": "approved"}).status_code == 400
        tested = client.post(f"/api/v1/my-skills/{rid}/test").json()
        assert tested["result"]["testable"] and tested["rule"]["tested_at"]
        ok = client.post(f"/api/v1/my-skills/{rid}/status", json={"status": "approved"}).json()
        assert ok["status"] == "approved" and ok["approved_by_name"]
        assert client.put(f"/api/v1/my-skills/{rid}/active", json={"active": False}).json()["active"] is False
        assert client.put("/api/v1/my-skills/apply", json={"kind": "learned", "enabled": True}).json() == {"created": False, "learned": True}
        db_session.expire_all()
        assert db_session.get(Tenant, t.id).skills_apply_learned_enabled is True
        assert db_session.get(Tenant, other.id).skills_apply_learned_enabled is False
        # not for skills: only for this company
        out = client.post(f"/api/v1/my-skills/{rid}/not-for-skills", json={"reason": "tracking"}).json()
        assert out["scope"] == "customer" and out["customer"] == t.name
    finally:
        from app.models.erp_learning import ErpSkipField

        db_session.query(ErpSkipField).filter(ErpSkipField.tenant_id == t.id).delete()
        db_session.delete(trade)
        db_session.delete(draft_trade)
        db_session.commit()
