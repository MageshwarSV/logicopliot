"""2026-12-05: every skill gets plain wording from the AI - display only. The technical title, `when`
and `then` never change; a doubtful answer is dropped; an admin's wording is kept."""
import json

import pytest

from app.core import skill_text
from app.models.skill import SkillRule
from tests.test_erp_learning_suggest import _template

FLOW = "FLOWSERVE INDIA CONTROLS PRIVATE LIMITED"
PLAIN = (f"For {FLOW} on 4S Logistics's Air Import, PriorNormal should be N. In the ERP the team ended with this "
         "value on 3 of 3 jobs (100%), correcting what Cargora sent on 3 of them (Cargora had sent: P).")


class _Resp:
    def __init__(self, data):
        self.choices = [type("C", (), {"message": type("M", (), {"content": json.dumps(data)})()})()]


@pytest.fixture()
def ai(monkeypatch):
    import app.core.llm as llm

    box = {"answer": None, "calls": 0}

    def fake(**kw):
        box["calls"] += 1
        box["facts"] = json.loads(kw["messages"][1]["content"])
        if isinstance(box["answer"], Exception):
            raise box["answer"]
        return _Resp(box["answer"])
    monkeypatch.setattr(llm, "create_chat_completion_with_retry", fake)
    return box


def _flowserve(db):
    from app.core import skill_library as sl
    from app.models.skill import Skill

    t, g = _template(db)
    sl.ensure_catalog(db)
    r = SkillRule(skill_id=db.query(Skill).first().id, rule_type="default_value", title=f"PriorNormal: N for {FLOW}",
                  plain=PLAIN, when=[], then={"field": "AdvancePriorNormal", "value": "N"}, scope_kind="customer",
                  tenant_id=t.id, applies_in="cargora", stream="Air Import", party_name=FLOW, template_id=g.id,
                  job_field="PriorNormal", job_field_display="PriorNormal", status="draft", taught_by_name="Cargora ERP learning")
    db.add(r)
    db.commit()
    return r


GOOD = {"title": "Set Prior Normal = N", "what": "For this importer, always enter N in the Prior Normal field.",
        "why": "The team changed this value to N in all 3 jobs. Cargora had entered P.", "evidence": "3 out of 3 jobs matched"}


def test_flowserve_gets_plain_wording_and_the_skill_itself_is_untouched(db_session, ai):
    r = _flowserve(db_session)
    ai["answer"] = GOOD
    out = skill_text.write(db_session, r)
    assert out["title"] == "Set Prior Normal = N" and out["evidence"] == "3 out of 3 jobs matched" and out["by"] == "ai"
    assert ai["facts"]["importer"] == FLOW and ai["facts"]["value"] == "N" and ai["facts"]["learned"] is True
    db_session.refresh(r)
    assert r.title == f"PriorNormal: N for {FLOW}" and r.then == {"field": "AdvancePriorNormal", "value": "N"} and r.plain == PLAIN
    assert skill_text.due(db_session) == []                                   # written once, not again
    r.then = {"field": "AdvancePriorNormal", "value": "P"}                    # the skill changes -> due again
    db_session.commit()
    assert skill_text.due(db_session) == [r.id]


@pytest.mark.parametrize("answer, reason", [
    ({**GOOD, "evidence": "5 out of 5 jobs matched"}, "a number the skill does not have"),
    ({**GOOD, "title": "Set Prior Normal", "what": "Fill the Prior Normal field."}, "the value is missing"),
    ({**GOOD, "title": ""}, "no heading"),
    (RuntimeError("AI down"), "the AI failed"),
])
def test_a_doubtful_or_failed_answer_keeps_the_skills_own_title(db_session, ai, answer, reason):
    r = _flowserve(db_session)
    ai["answer"] = answer
    assert skill_text.write(db_session, r) is None, reason
    db_session.refresh(r)
    assert r.simple_text is None and r.title.startswith("PriorNormal")


def test_a_taught_check_skill(db_session, ai):
    r = _flowserve(db_session)
    r.title, r.plain, r.then, r.taught_by_name = "CTH validation", "The CTH code must have 8 digits.", {"check": "cth_8_digits"}, "Mageshwar"
    r.job_field = r.job_field_display = ""
    db_session.commit()
    ai["answer"] = {"title": "Check 8-digit CTH Code", "what": "Check that every CTH code has 8 digits.", "why": "", "evidence": ""}
    assert skill_text.write(db_session, r)["title"] == "Check 8-digit CTH Code"
    assert ai["facts"]["learned"] is False and ai["facts"]["check"] == "cth_8_digits"


def test_admin_edits_the_wording_and_it_is_kept(client, db_session, ai):
    from app.models.user import SUPER_ADMIN
    from tests.conftest import login, make_user

    r = _flowserve(db_session)
    make_user(db_session, role=SUPER_ADMIN, email="sa-text@x.com")
    login(client, "sa-text@x.com")
    one = client.get(f"/api/v1/skills/rules/{r.id}").json()
    assert one["id"] == r.id and one["simple"] is None and one["title"].startswith("PriorNormal")
    out = client.put(f"/api/v1/skills/rules/{r.id}/wording", json={"title": "Prior Normal is N", "what": "Enter N.", "why": "x"}).json()
    assert out["simple"]["title"] == "Prior Normal is N" and out["simple"]["by"] == "admin" and "src" not in out["simple"]
    assert out["title"].startswith("PriorNormal") and out["then"]["value"] == "N"
    r.then = {"field": "AdvancePriorNormal", "value": "N", "x": 1}
    db_session.commit()
    assert skill_text.due(db_session) == []                                   # an admin's wording is not overwritten
    ai["answer"] = GOOD
    out = client.post(f"/api/v1/skills/rules/{r.id}/wording/ai").json()      # ... until "Rewrite with AI"
    assert out["simple"]["title"] == "Set Prior Normal = N" and out["simple"]["by"] == "ai"
    ai["answer"] = {**GOOD, "evidence": "9 of 9"}
    assert client.post(f"/api/v1/skills/rules/{r.id}/wording/ai").status_code == 502
    listed = next(x for x in client.get("/api/v1/skills/rules").json()["rules"] if x["id"] == r.id)
    assert listed["simple"]["title"] == "Set Prior Normal = N"


def test_built_in_skills_get_wording_too(client, db_session, ai):
    from app.core import builtin_skills
    from app.models.user import SUPER_ADMIN
    from tests.conftest import login, make_user

    item = builtin_skills.all_builtin(db_session)[0]
    ai["answer"] = {"title": "Send FOB when Terms of Invoice is not printed", "what": "If the invoice has no Terms of Invoice, send FOB.",
                    "why": "", "evidence": ""}
    assert skill_text.write_builtin(db_session, item)["by"] == "ai"
    assert ai["facts"]["built_in"] is True
    assert [b["id"] for b in skill_text.builtin_due(db_session, 500)].count(item["id"]) == 0
    make_user(db_session, role=SUPER_ADMIN, email="sa-bt@x.com")
    login(client, "sa-bt@x.com")
    listed = next(b for b in client.get("/api/v1/skills/builtin").json()["rules"] if b["id"] == item["id"])
    assert listed["simple"]["title"] == "Send FOB when Terms of Invoice is not printed" and listed["title"] == item["title"]
    out = client.put("/api/v1/skills/builtin/wording", json={"id": item["id"], "title": "Own words", "what": "x"}).json()
    assert out["by"] == "admin"
