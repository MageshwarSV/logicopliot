"""2026-12-05: a paused skill gets a proposed fix (code first, AI when the code finds no clear value),
and the Skills mailbox is set in Skill Studio (the password is stored encrypted, never shown)."""
import uuid
from datetime import datetime, timedelta, timezone

from app.core import skill_fix
from app.models.skill import SkillJobCheck, SkillRule
from tests.test_erp_learning_suggest import NOKIA, _job, _template


def _paused(db, finals):
    t, g = _template(db)
    from app.core import skill_library as sl

    sl.ensure_catalog(db)
    from app.models.skill import Skill

    r = SkillRule(skill_id=db.query(Skill).first().id, rule_type="default_value", title="Nokia insurance", plain="x",
                  when=[], then={"field": "insurance_percentage", "value": "1.125"}, scope_kind="customer", tenant_id=t.id,
                  applies_in="cargora", template_id=g.id, job_field="insurance_percentage", status="paused")
    db.add(r)
    db.commit()
    now = datetime.now(timezone.utc)
    for i, fin in enumerate(finals):
        j = _job(db, t, g, f"BLR/AI/{uuid.uuid4().hex[:5]}", NOKIA, fin)
        db.add(SkillJobCheck(tenant_id=t.id, rule_id=r.id, job_id=j.id, job_reference=j.reference, job_field="insurance_percentage",
                             skill_value="1.125", final_value=fin, verdict="right" if fin == "1.125" else "wrong",
                             checked_at=now - timedelta(minutes=i)))
    db.commit()
    return t, g, r


def test_one_clear_value_is_proposed_without_ai(db_session, monkeypatch):
    monkeypatch.setattr(skill_fix, "_by_ai", lambda rule, checks: (_ for _ in ()).throw(AssertionError("no AI")))
    _t, _g, r = _paused(db_session, ["0.018"] * 5 + ["1.125"])
    fix = skill_fix.propose(db_session, r)
    assert fix["by"] == "code" and fix["action"] == "change_value" and fix["value"] == "0.018" and fix["status"] == "open"
    skill_fix.use(db_session, r, by="Tester")
    db_session.refresh(r)
    assert r.then["value"] == "0.018" and r.status == "draft" and r.tested_at is None and r.proposal["status"] == "used"


def test_ai_only_when_the_code_finds_no_clear_value_and_never_a_new_value(db_session, monkeypatch):
    _t, _g, r = _paused(db_session, ["0.018", "0.5", "0.018", "0.7", "1.125"])

    class Resp:
        def __init__(self, text):
            self.choices = [type("C", (), {"message": type("M", (), {"content": text})()})()]
    import app.core.llm as llm

    monkeypatch.setattr(llm, "create_chat_completion_with_retry",
                        lambda **kw: Resp('{"action": "change_value", "value": "9.99", "reason": "made up"}'))
    assert skill_fix.propose(db_session, r) is None                       # 9.99 is on no job
    monkeypatch.setattr(llm, "create_chat_completion_with_retry",
                        lambda **kw: Resp(f'{{"action": "narrow", "value": "1.125", "party_name": "{NOKIA}", "plain": "Only Nokia", "reason": "r"}}'))
    fix = skill_fix.propose(db_session, r)
    assert fix["by"] == "ai" and fix["action"] == "narrow" and fix["party_name"] == NOKIA
    skill_fix.dismiss(db_session, r, by="Tester")
    db_session.refresh(r)
    assert r.status == "paused" and r.proposal["status"] == "dismissed"
    assert skill_fix.propose_for_paused(db_session) == 0                   # dismissed: left alone


def test_proposal_on_the_card_and_used_from_skill_studio(client, db_session, monkeypatch):
    from app.models.user import SUPER_ADMIN
    from tests.conftest import login, make_user

    _t, _g, r = _paused(db_session, ["0.018"] * 4)
    skill_fix.propose(db_session, r, use_ai=False)
    make_user(db_session, role=SUPER_ADMIN, email="sa-fix@x.com")
    login(client, "sa-fix@x.com")
    card = next(x for x in client.get("/api/v1/skills/rules").json()["rules"] if x["id"] == r.id)
    assert card["proposal"]["value"] == "0.018"
    out = client.post(f"/api/v1/skills/rules/{r.id}/proposal", json={"use": True}).json()
    assert out["status"] == "draft" and out["then"]["value"] == "0.018" and out["proposal"] is None
    assert client.post(f"/api/v1/skills/rules/{r.id}/proposal", json={"use": True}).status_code == 400


def test_the_skills_mailbox(client, db_session, monkeypatch):
    from app.core import skill_notify
    from app.core.system_settings import get_system_settings
    from app.models.user import SUPER_ADMIN
    from tests.conftest import login, make_user

    make_user(db_session, role=SUPER_ADMIN, email="sa-mail@x.com")
    login(client, "sa-mail@x.com")
    try:
        assert client.put("/api/v1/skills/mail", json={"on": True, "host": "", "port": 465}).status_code == 400
        out = client.put("/api/v1/skills/mail", json={"on": True, "host": "smtp.example.com", "port": 465, "user": "skills@x.com",
                                                       "password": "s3cret"}).json()
        assert out["password_saved"] is True and "s3cret" not in str(out) and out["from_addr"] == "skills@x.com"
        db_session.expire_all()
        stored = get_system_settings(db_session).notify_smtp_password_encrypted
        assert stored and "s3cret" not in stored
        assert skill_notify.mail_config(db_session)["password"] == "s3cret"
        # a save without a password keeps the saved one
        client.put("/api/v1/skills/mail", json={"on": True, "host": "smtp.example.com", "port": 587, "user": "skills@x.com"})
        db_session.expire_all()
        assert skill_notify.mail_config(db_session)["password"] == "s3cret" and skill_notify.mail_config(db_session)["port"] == 587
        sent = []
        monkeypatch.setattr(skill_notify, "send_with", lambda cfg, to, subject, body: sent.append((cfg["host"], to)))
        assert client.post("/api/v1/skills/mail/test").json()["sent_to"] == "sa-mail@x.com"
        assert sent == [("smtp.example.com", ["sa-mail@x.com"])]
    finally:
        ss = get_system_settings(db_session)
        ss.notify_smtp, ss.notify_smtp_password_encrypted = None, None
        db_session.commit()
