"""My Skills (2026-12-04, approval flow 2026-12-05): a customer works on its OWN skills - operators
create and send to their Tenant Admin, the Tenant Admin sends on to Cargora - and the SaaS Admin
gives every final approval. A stop takes effect at once and is reviewed. Never another company's
skills or jobs."""
import uuid

from app.core import erp_learning_suggest as sg
from app.models.skill import SkillRequest, SkillRule
from app.models.tenant import Tenant
from app.models.user import MANAGER, OPERATOR, SUPER_ADMIN, TENANT_ADMIN
from tests.conftest import login, make_user
from tests.test_erp_learning_suggest import NOKIA, _job, _template


def _email(p):
    return f"{p}-{uuid.uuid4().hex[:6]}@x.com"


def _setup(db, *, on=True):
    t, g = _template(db)
    for i in range(3):
        _job(db, t, g, f"BLR/AI/{i}", NOKIA, "0.018", sent="1.125")
    rid = sg.suggest_skills(db, tenant_id=t.id)["created"][0]["rule_id"]
    users = {}
    for role in (TENANT_ADMIN, OPERATOR, MANAGER):
        users[role] = _email(role)
        make_user(db, role=role, tenant=t, email=users[role])
    users[SUPER_ADMIN] = _email("sa")
    make_user(db, role=SUPER_ADMIN, email=users[SUPER_ADMIN])
    db.get(Tenant, t.id).skills_customer_access = on
    db.commit()
    return t, g, rid, users


def _decide(client, users, rule_id, *, kind=None, approve=True):
    login(client, users[SUPER_ADMIN])
    reqs = client.get("/api/v1/skills/requests").json()["requests"]
    req = next(x for x in reqs if (x["kind"] == kind if kind else x["rule_id"] == rule_id))
    return client.post(f"/api/v1/skills/requests/{req['id']}/decide", json={"approve": approve, "answer": "ok"}).json()


def test_nothing_until_the_saas_admin_switches_it_on(client, db_session):
    t, _g, rid, users = _setup(db_session, on=False)
    login(client, users[TENANT_ADMIN])
    assert client.get("/api/v1/my-skills").json() == {"allowed": False}
    assert client.get("/api/v1/my-skills/allowed").json() == {"allowed": False, "to_check": 0, "news": 0, "checklist": False}
    assert client.post(f"/api/v1/my-skills/{rid}/test").status_code == 403
    assert client.get("/api/v1/skills/rules").status_code == 403                 # Skill Studio stays Cargora's
    login(client, users[SUPER_ADMIN])
    assert client.put(f"/api/v1/skills/apply/{t.id}", json={"kind": "customer", "enabled": True}).json()["enabled"] is True
    login(client, users[TENANT_ADMIN])
    assert client.get("/api/v1/my-skills/allowed").json() == {"allowed": True, "to_check": 0, "news": 0, "checklist": False}   # drafts are not counted


def test_tenant_admin_tests_and_sends_cargora_approves(client, db_session):
    t, _g, rid, users = _setup(db_session)
    login(client, users[TENANT_ADMIN])
    assert client.post(f"/api/v1/my-skills/{rid}/submit", json={}).status_code == 400            # test first
    assert client.post(f"/api/v1/my-skills/{rid}/test").json()["result"]["testable"]
    out = client.post(f"/api/v1/my-skills/{rid}/submit", json={"note": "seen on every Nokia job"}).json()
    assert out["status"] == "draft" and out["waiting"]["kind"] == "approve" and out["waiting"]["stage"] == "cargora"
    assert client.post(f"/api/v1/my-skills/{rid}/submit", json={}).status_code == 400            # already waiting
    # asking to apply changes nothing until Cargora says yes
    assert client.put("/api/v1/my-skills/apply", json={"kind": "learned", "enabled": True}).json() == {"created": False, "learned": False}
    assert _decide(client, users, rid)["status"] == "approved"
    db_session.expire_all()
    assert db_session.get(SkillRule, rid).status == "approved"
    assert _decide(client, users, None, kind="apply")["status"] == "approved"
    db_session.expire_all()
    assert db_session.get(Tenant, t.id).skills_apply_learned_enabled is True


def test_operator_sends_to_the_tenant_admin_first(client, db_session):
    t, g, rid, users = _setup(db_session)
    login(client, users[OPERATOR])
    fields = client.get(f"/api/v1/my-skills/job-fields?template_id={g.id}").json()["fields"]
    assert any(f["label"] == "insurance_percentage" for f in fields)
    mine = client.post("/api/v1/my-skills/rules", json={"title": "Nokia insurance", "template_id": g.id,
                                                         "job_field": "insurance_percentage", "value": "0.018",
                                                         "party_name": NOKIA}).json()
    assert mine["status"] == "draft" and mine["mine"] and mine["tenant_id"] == t.id
    assert client.post(f"/api/v1/my-skills/{mine['id']}/test").json()["result"]["testable"]
    out = client.post(f"/api/v1/my-skills/{mine['id']}/submit", json={}).json()
    assert out["waiting"]["stage"] == "company"
    login(client, users[SUPER_ADMIN])
    assert all(x["rule_id"] != mine["id"] for x in client.get("/api/v1/skills/requests").json()["requests"])  # not yet
    login(client, users[TENANT_ADMIN])
    assert client.get("/api/v1/my-skills/allowed").json()["to_check"] == 1       # the team's request (drafts are not counted)
    req = out["waiting"]["id"]
    assert client.post(f"/api/v1/my-skills/requests/{req}/forward", json={"note": "agreed"}).json()["stage"] == "cargora"
    assert _decide(client, users, mine["id"], approve=False)["status"] == "rejected"
    db_session.expire_all()
    assert db_session.get(SkillRule, mine["id"]).status == "draft"
    # the operator cannot stop, switch apply, or work on another person's skill
    login(client, users[OPERATOR])
    assert client.post(f"/api/v1/my-skills/{mine['id']}/stop", json={}).status_code == 403
    assert client.put("/api/v1/my-skills/apply", json={"kind": "created", "enabled": True}).status_code == 403
    assert client.post(f"/api/v1/my-skills/{rid}/test").status_code == 403
    # the manager only reads
    login(client, users[MANAGER])
    assert client.get("/api/v1/my-skills").json()["allowed"] is True
    assert client.post(f"/api/v1/my-skills/{mine['id']}/test").status_code == 403


def test_a_stop_is_immediate_and_reviewed(client, db_session):
    from app.models.erp_learning import ErpSkipField

    t, _g, rid, users = _setup(db_session)
    r = db_session.get(SkillRule, rid)
    r.status, r.active = "approved", True
    db_session.get(Tenant, t.id).skills_apply_learned_enabled = True
    db_session.commit()
    login(client, users[TENANT_ADMIN])
    out = client.post(f"/api/v1/my-skills/{rid}/stop", json={"note": "wrong on Juniper"}).json()
    assert out["active"] is False and out["waiting"]["kind"] == "stop"
    assert client.put("/api/v1/my-skills/apply", json={"kind": "learned", "enabled": False}).json()["learned"] is False
    assert client.post(f"/api/v1/my-skills/requests/{out['waiting']['id']}/withdraw").status_code == 400
    # Cargora: the stop is undone (no) - the applying OFF is kept (yes)
    assert _decide(client, users, rid, approve=False)["status"] == "rejected"
    assert _decide(client, users, None, kind="apply")["status"] == "approved"
    db_session.expire_all()
    assert db_session.get(SkillRule, rid).active is True
    assert db_session.get(Tenant, t.id).skills_apply_learned_enabled is False
    # never a skill: only after Cargora's yes
    login(client, users[TENANT_ADMIN])
    client.post(f"/api/v1/my-skills/{rid}/not-for-skills", json={"note": "from tracking"})
    assert db_session.query(ErpSkipField).filter(ErpSkipField.tenant_id == t.id).count() == 0
    _decide(client, users, rid)
    assert db_session.query(ErpSkipField).filter(ErpSkipField.tenant_id == t.id).count() == 1
    db_session.query(ErpSkipField).filter(ErpSkipField.tenant_id == t.id).delete()
    db_session.query(SkillRequest).filter(SkillRequest.tenant_id == t.id).delete()
    db_session.commit()


def test_never_another_companys_skills(client, db_session):
    t, _g, rid, users = _setup(db_session)
    other, og = _template(db_session)
    for i in range(3):
        _job(db_session, other, og, f"MAA/AI/{i}", NOKIA, "0.5", sent="1.125")
    other_rid = sg.suggest_skills(db_session, tenant_id=other.id)["created"][0]["rule_id"]
    trade = SkillRule(skill_id=db_session.get(SkillRule, rid).skill_id, rule_type="default_value", title="everyone",
                      plain="x", when=[], then={"value": "1"}, applies_in="cargora", status="approved",
                      test_result={"lines": [{"reference": "SECRET/1"}]})
    db_session.add(trade)
    db_session.commit()
    login(client, users[TENANT_ADMIN])
    try:
        rules = {r["id"]: r for r in client.get("/api/v1/my-skills").json()["rules"]}
        assert rid in rules and trade.id in rules and other_rid not in rules
        assert rules[trade.id]["own"] is False and rules[trade.id]["test_result"] is None
        assert client.post(f"/api/v1/my-skills/{other_rid}/test").status_code == 404
        assert client.post(f"/api/v1/my-skills/{trade.id}/stop", json={}).status_code == 404
        assert client.get(f"/api/v1/my-skills/job-fields?template_id={og.id}").status_code == 404
        bad = {"title": "x", "template_id": og.id, "job_field": "insurance_percentage", "value": "1"}
        assert client.post("/api/v1/my-skills/rules", json=bad).status_code == 400
    finally:
        db_session.delete(trade)
        db_session.commit()


def test_who_is_told(client, db_session, monkeypatch):
    """Email (when SMTP is set) to the Cargora team for a request, to the asker and the company's
    Tenant Admins for a decision; and the Skills menu counts decisions not seen yet."""
    import threading

    from app.core import support_alerts

    sent = []
    monkeypatch.setattr(support_alerts, "email_configured", lambda: True)
    monkeypatch.setattr(support_alerts, "send_email", lambda to, subject, body: sent.append((to, subject)))

    class Now:
        def __init__(self, target, **kw):
            self.target = target

        def start(self):
            self.target()
    monkeypatch.setattr(threading, "Thread", Now)

    t, g, rid, users = _setup(db_session)
    login(client, users[OPERATOR])
    mine = client.post("/api/v1/my-skills/rules", json={"title": "Nokia insurance", "template_id": g.id,
                                                         "job_field": "insurance_percentage", "value": "0.018"}).json()
    client.post(f"/api/v1/my-skills/{mine['id']}/test")
    out = client.post(f"/api/v1/my-skills/{mine['id']}/submit", json={}).json()
    assert sent[-1][0] == [users[TENANT_ADMIN]] and "sent you a skill" in sent[-1][1]
    login(client, users[TENANT_ADMIN])
    client.post(f"/api/v1/my-skills/requests/{out['waiting']['id']}/forward", json={})
    assert users[SUPER_ADMIN] in sent[-1][0] and t.name in sent[-1][1]
    _decide(client, users, mine["id"])
    assert set(sent[-1][0]) == {users[TENANT_ADMIN], users[OPERATOR]} and sent[-1][1].startswith("[Cargora Skills] Yes")
    # the menu: one decision not seen by the operator, nor by the Tenant Admin
    for who in (OPERATOR, TENANT_ADMIN):
        login(client, users[who])
        assert client.get("/api/v1/my-skills/allowed").json()["news"] == 1
        assert client.post("/api/v1/my-skills/requests/seen").json()["seen"] == 1
        assert client.get("/api/v1/my-skills/allowed").json()["news"] == 0


def test_say_a_skill(client, db_session, monkeypatch, tmp_path):
    """Spoken (or typed) in any language: the words come back to check, then Cargora reads them."""
    from app.core import skill_library as sl
    from app.models.skill import SkillNote

    monkeypatch.setattr(sl, "audio_folder", lambda: tmp_path)
    monkeypatch.setattr(sl, "transcribe", lambda data, name, ctype: "நோக்கியா insurance 0.018")
    monkeypatch.setattr(sl, "translate", lambda text: {"english": "Nokia insurance is 0.018", "language": "Tamil"})
    monkeypatch.setattr(sl, "understand", lambda db, text, customer_name=None: {"english": text, "questions": [], "rules": [
        {"skill_key": "", "rule_type": "default_value", "title": "Nokia insurance", "plain": text,
         "then": {"field": "insurance_percentage", "value": "0.018"}, "party_name": NOKIA, "stream": "Air Import"}]})
    _t, _g, _rid, users = _setup(db_session)
    login(client, users[OPERATOR])
    said = client.post("/api/v1/my-skills/teach/voice", files={"file": ("note.webm", b"abc", "audio/webm")}).json()
    assert said["text"].startswith("நோக்கியா") and (tmp_path / f"{said['note_id']}.webm").exists()
    out = client.post("/api/v1/my-skills/teach", json={"text": said["text"], "note_id": said["note_id"]}).json()
    assert out["note_id"] == said["note_id"] and out["english"] == "Nokia insurance is 0.018"
    assert out["cards"][0]["then"]["value"] == "0.018" and out["cards"][0]["party_name"] == NOKIA
    note = db_session.get(SkillNote, said["note_id"])
    db_session.refresh(note)
    assert note.source == "voice" and note.english == "Nokia insurance is 0.018"
    login(client, users[MANAGER])
    assert client.post("/api/v1/my-skills/teach/voice", files={"file": ("n.webm", b"abc", "audio/webm")}).status_code == 403


def test_teach_by_stream_then_client(client, db_session, monkeypatch):
    """2026-12-05 teach flow: the work (stream) first, then the client picked from the company's own
    jobs, then the sentence; the skill covers every template of the stream; "always" vs "only when
    the documents leave it empty"; tested on the stream's jobs."""
    from app.core import skill_library as sl
    from app.models.job import Job, JobFieldValue
    from app.models.template_group import TemplateGroup

    t, g, _rid, users = _setup(db_session)
    g2 = TemplateGroup(tenant_id=t.id, name="Air import (copy)", mode="Air Import", entry_mode="excel", status="approved")
    sea = TemplateGroup(tenant_id=t.id, name="Sea import", mode="Sea Import", entry_mode="excel", status="approved")
    db_session.add_all([g2, sea])
    db_session.commit()
    j = Job(tenant_id=t.id, group_id=g2.id, reference="BLR/AI/77", status="extracted")
    db_session.add(j)
    db_session.commit()
    db_session.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="Consignee", extracted_value="Nokia Solutions & Networks India Pvt. Ltd."))
    db_session.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="insurance_percentage", extracted_value="1.125"))
    db_session.commit()

    login(client, users[TENANT_ADMIN])
    streams = client.get("/api/v1/my-skills/streams").json()["streams"]
    assert streams[0] == {"stream": "Air Import", "jobs": 4, "templates": 2}
    assert {"stream": "Sea Import", "jobs": 0, "templates": 1} in streams
    got = client.get("/api/v1/my-skills/clients", params={"stream": "Air Import"}).json()
    assert got["party"] == "importer" and got["clients"] == [{"name": NOKIA, "jobs": 4}]        # spellings counted as one
    assert client.get("/api/v1/my-skills/clients", params={"stream": "Air Import", "q": "juniper"}).json()["clients"] == []
    fields = client.get("/api/v1/my-skills/job-fields", params={"stream": "Air Import"}).json()["fields"]
    assert {"label": "insurance_percentage", "display": "Insurance Rate (%)"} in fields

    seen = {}
    monkeypatch.setattr(sl, "translate", lambda text: {"english": text})
    monkeypatch.setattr(sl, "understand", lambda db, text, customer_name=None: seen.setdefault("said", text) and {"questions": [], "rules": []})
    out = client.post("/api/v1/my-skills/teach", json={"text": "insurance is always 0.018", "stream": "Air Import", "party_name": NOKIA}).json()
    assert seen["said"] == f"On Air Import jobs for {NOKIA}: insurance is always 0.018" and out["said_always"] is True

    form = {"title": "Nokia insurance", "stream": "Air Import", "job_field": "insurance_percentage", "value": "0.018",
            "party_name": NOKIA, "only_if_empty": True}
    r = client.post("/api/v1/my-skills/rules", json=form).json()
    assert r["template_id"] is None and r["stream"] == "Air Import" and r["then"] == {"field": "insurance_percentage", "value": "0.018", "only_if_empty": True}
    res = client.post(f"/api/v1/my-skills/{r['id']}/test").json()["result"]
    assert res["testable"] and res["whole_stream"] and res["matched"] == 4 and res["keeps"] == 1   # the copy template's job keeps 1.125
    assert client.post("/api/v1/my-skills/rules", json={**form, "stream": "Road Import"}).status_code == 400
    r2 = client.patch(f"/api/v1/my-skills/{r['id']}", json={**form, "only_if_empty": False}).json()
    assert r2["then"] == {"field": "insurance_percentage", "value": "0.018"}
    res = client.post(f"/api/v1/my-skills/{r['id']}/test").json()["result"]
    assert res["differs"] == 1 and res["keeps"] == 0


def test_built_in_skills_only_cargoras_and_this_companys(client, db_session, monkeypatch):
    from app.core import builtin_skills

    t, _g, _rid, users = _setup(db_session)
    fake = [{"id": "builtin:code1", "tenant_id": None, "title": "FOB default", "builtin": {"source": "code", "where": "backend/x.py:12"}},
            {"id": "builtin:tpl-mine", "tenant_id": t.id, "title": "Mine", "builtin": {"source": "template", "where": "Air import > Invoice"}},
            {"id": "builtin:tpl-other", "tenant_id": "someone-else", "title": "Other", "builtin": {"source": "template", "where": "x"}}]
    monkeypatch.setattr(builtin_skills, "all_builtin", lambda db: [dict(x) for x in fake])
    login(client, users[MANAGER])
    got = client.get("/api/v1/my-skills/builtin").json()["rules"]
    assert [r["id"] for r in got] == ["builtin:code1", "builtin:tpl-mine"]                 # never another company's
    assert all(r["builtin"]["where"] == "" and r["own"] is False and r["can_work"] is False for r in got)


def test_every_spelling_of_a_client_is_one_client_and_a_client_skill_follows_them_all():
    """6 Dec 2026: FLEXTRONICS ... (INDIA) PRIVATELIMITED, (I) PVT LTD. and INDIA PRIV LIMITED were three clients."""
    from app.core.skill_apply import _importer_matches
    from app.core.skill_party import client_key

    forms = ["FLEXTRONICS TECHNOLOGIES (INDIA) PRIVATELIMITED", "FLEXTRONICS TECHNOLOGIES (I) PVT LTD.",
             "FLEXTRONICS TECHNOLOGIES INDIA PRIV LIMITED"]
    assert len({client_key(f) for f in forms}) == 1
    assert client_key("JUNIPER NETWORKS SOLUTION INDIA PVT. LTD.") == client_key("JUNIPER NETWORKS SOLUTION INDIA PVT")
    assert _importer_matches(forms[0], forms[1]) and _importer_matches(forms[2], forms[0])
    assert not _importer_matches("JUNIPER NETWORKS SOLUTION INDIA PVT LTD", "FLEXTRONICS TECHNOLOGIES (I) PVT LTD.")
    assert client_key("NOKIA SOLUTIONS & NETWORKS INDIA PVT LTD") == client_key("NOKIA SOLUTIONS AND NETWORKS INDIA PRIVATE LIMITED")
