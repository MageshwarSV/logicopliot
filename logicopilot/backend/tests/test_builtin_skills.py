"""Built-in skills: the rules already in the code and the template settings, shown read-only in
Skill Studio. They are built on the fly - never stored, never applied."""
import uuid

from app.core import builtin_skills as bs
from app.core import skill_apply as sa
from app.models.skill import SkillRule
from tests.conftest import login, make_tenant, make_user


def _template(db):
    from app.models.field_mark import FieldMark
    from app.models.template_document import TemplateDocument
    from app.models.template_group import TemplateGroup

    t = make_tenant(db, name=f"4S {uuid.uuid4().hex[:6]}")
    g = TemplateGroup(tenant_id=t.id, name=f"Air export {uuid.uuid4().hex[:4]}", mode="Air Export",
                      entry_mode="excel", status="approved",
                      excel_config={"sheets": [
                          {"sheet": "ITEMS", "scope": "line", "columns": [
                              {"header": "Reward_Item", "field": "Reward Item",
                               "default_by": {"field": "Scheme Code", "in": ["99"], "then": "N", "else": "Y"}},
                              {"header": "DBK_SrNo", "field": "DBK Sr No",
                               "required_if": {"field": "Scheme Code", "in": ["19"]}},
                              {"header": "Discharge_Port_Code", "field": "Discharge Port", "country_from": "Discharge Country"}]},
                          {"sheet": "DEEC", "scope": "line", "rows_only_if": {"field": "Scheme Code", "in": ["03"]},
                           "columns": [{"header": "Regn", "field": "DEEC_Regn_No"}]}]},
                      erp_column_rules={"ITEMS|DBK_SrNo": {"number": True}, "ITEMS|Off": {"off": True}})
    db.add(g)
    db.flush()
    d = TemplateDocument(tenant_id=t.id, group_id=g.id, name="INVOICE", doc_type="Invoice")
    db.add(d)
    db.flush()
    db.add(FieldMark(tenant_id=t.id, document_id=d.id, label_name="Marks & Nos", page_number=1, x=0, y=0, width=1,
                     height=1, show_if={"field": "Scheme Code", "in": ["19", "21", "RD"]}))
    db.commit()
    return t, g


def test_code_rules_name_where_they_live():
    rules = bs.code_rules({})
    assert len(rules) == len(bs.CODE_RULES) >= 15
    assert len({r["id"] for r in rules}) == len(rules)
    for r in rules:
        assert r["id"].startswith("builtin:code:") and r["origin"] == "builtin" and r["status"] == "builtin"
        assert r["testable"] is False and r["builtin"]["source"] == "code"
        # every anchor still matches the code - a moved rule must be noticed here
        assert ":" in r["builtin"]["where"], f"{r['title']}: text not found in {r['builtin']['where']}"
    sea = next(r for r in rules if r["id"].endswith("excel_sea_ports"))
    assert sea["level"] == "import_export" and sea["mode"] == "Sea"
    assert next(r for r in rules if r["id"].endswith("toi_fob_default"))["level"] == "trade"


def test_template_settings_become_builtin_skills(db_session):
    from app.core.skill_library import ensure_catalog

    ensure_catalog(db_session)
    t, g = _template(db_session)
    mine = [r for r in bs.all_builtin(db_session) if r["template_id"] == g.id]
    titles = {r["title"] for r in mine}
    assert "Reward Item: N when Scheme Code is 99, else Y" in titles
    assert "DBK_SrNo: required when Scheme Code is 19" in titles
    assert "Discharge_Port_Code: country from Discharge Country" in titles
    assert "DEEC: only lines where Scheme Code is 03" in titles
    assert "Marks & Nos: shown only when Scheme Code is 19, 21, RD" in titles
    assert any(r["title"].startswith("ITEMS > DBK_SrNo:") for r in mine)
    assert not any("Off" in r["title"] for r in mine)                 # a rule switched off is not shown
    for r in mine:
        assert r["level"] == "tenant" and r["tenant_id"] == t.id and r["stream"] == "Air Export"
        assert r["builtin"]["source"] == "template" and r["skill_id"]   # placed under a library skill


def test_builtin_skills_are_never_stored_nor_applied(db_session):
    from app.models.job import Job

    before = db_session.query(SkillRule).count()
    t, g = _template(db_session)
    t.skills_apply_enabled = True
    t.skills_apply_learned_enabled = True
    j = Job(tenant_id=t.id, group_id=g.id, reference="BLR/AE/1", status="extracted")
    db_session.add(j)
    db_session.commit()
    assert bs.all_builtin(db_session)
    assert db_session.query(SkillRule).count() == before
    assert sa.skills_for_job(db_session, j, statuses=("approved", "draft", "builtin")) == {}


def test_builtin_api(client, db_session):
    from app.models.user import SUPER_ADMIN

    _template(db_session)
    make_user(db_session, role=SUPER_ADMIN, email="sa-builtin@x.com")
    login(client, "sa-builtin@x.com")
    out = client.get("/api/v1/skills/builtin").json()
    assert "error" not in out and len(out["rules"]) > len(bs.CODE_RULES)
    assert all(r["origin"] == "builtin" for r in out["rules"])
    lib = client.get("/api/v1/skills/library").json()
    counted = sum(sk["rules"].get("builtin", 0) for s in lib["sets"] for sk in s["skills"])
    assert counted == len(out["rules"])
