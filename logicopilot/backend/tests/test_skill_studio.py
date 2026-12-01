"""Skill Studio (app/core/skill_library.py, api/v1/skills.py): teach by voice or text, keep the
rules as drafts in the Skill Library, approve or retire them. Capture and store only."""
import json
from types import SimpleNamespace
from unittest.mock import patch

from app.core import skill_library as sl
from app.models.skill import Skill, SkillNote, SkillRule, SkillSet
from app.models.user import SUPER_ADMIN, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user

AI_ANSWER = {
    "english": "If the Nokia address says SEZ, use the SEZ unit at Oragadam. Nolato invoices are FCA.",
    "questions": ["Only Nokia, or every importer that has an SEZ branch?"],
    "rules": [
        {"skill_key": "importer_branch", "rule_type": "match_preference", "title": "Nokia SEZ unit",
         "plain": "When the importer is Nokia and the address mentions SEZ, the location is the SEZ unit, Oragadam.",
         "when": [{"field": "importer.name", "op": "contains", "value": "Nokia"},
                  {"field": "importer.address", "op": "contains", "value": "SEZ"}],
         "then": {"field": "importer.location", "value": "Nokia SEZ unit, Oragadam"},
         "scope_kind": "customer", "applies_in": "cargora", "stream": "sea import",
         "party": "Nokia Solutions and Networks India", "confidence": 0.9},
        {"skill_key": "terms_of_invoice", "rule_type": "default_value", "title": "Nolato is FCA",
         "plain": "Nolato invoices are FCA.", "when": [{"field": "supplier.name", "op": "contains", "value": "Nolato"}],
         "then": {"field": "invoice.terms", "value": "FCA"}, "scope_kind": "customer", "applies_in": "erp",
         "erp_name": "Live IMPEX", "stream": "Rail Cargo", "confidence": 0.8},
        {"skill_key": "no_such_skill", "rule_type": "weird", "title": "Finland shipments",
         "plain": "Nokia Finland shipments usually come with two invoices.", "when": [{"field": "x.y", "op": "equals", "value": 1}],
         "then": {"field": "z", "value": 1}, "scope_kind": "universal"},
    ],
}


def _ai(content):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(content)))])


def test_catalog_is_created_once_with_all_eight_sets(db_session):
    sl.ensure_catalog(db_session)
    sl.ensure_catalog(db_session)
    assert db_session.query(SkillSet).count() == 8
    assert db_session.query(Skill).count() == sum(len(items) for *_x, items in sl.CATALOG)


def test_understand_cleans_the_ai_cards(db_session):
    with patch("app.core.llm.create_chat_completion_with_retry", return_value=_ai(AI_ANSWER)):
        out = sl.understand(db_session, "Nokia address-la SEZ vandha SEZ ORAGADAM. Nolato FCA.")
    a, b, c = out["rules"]
    assert a["skill_key"] == "importer_branch" and a["rule_type"] == "match_preference" and a["unknown_fields"] == []
    assert b["then"] == {"field": "invoice.terms", "value": "FCA"}
    # the four answers: in Cargora / ERP (named), stream (known modes only), party
    assert (a["applies_in"], a["erp_name"], a["stream"], a["party_name"]) == \
        ("cargora", None, "Sea Import", "Nokia Solutions and Networks India")
    assert (b["applies_in"], b["erp_name"], b["stream"]) == ("erp", "Live IMPEX", "")
    # unknown skill + unknown type: a knowledge note on a PROPOSED skill, with no structure
    assert c["skill_key"] == "" and c["rule_type"] == "knowledge_note" and c["when"] == [] and c["then"] == {}
    assert c["proposed_skill"]["name"] == "Finland shipments"
    assert out["questions"] == AI_ANSWER["questions"]


def test_teach_save_approve_retire_flow(client, db_session):
    tenant = make_tenant(db_session, name="4S Logistics")
    make_user(db_session, role=SUPER_ADMIN, email="sa@x.com")
    login(client, "sa@x.com")
    assert len(client.get("/api/v1/skills/library").json()["sets"]) == 8

    with patch("app.core.llm.create_chat_completion_with_retry", return_value=_ai(AI_ANSWER)):
        r = client.post("/api/v1/skills/teach/understand",
                        json={"text": "Nokia SEZ ... Nolato FCA ...", "customer_id": tenant.id})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["rules"][0]["tenant_id"] == tenant.id and out["rules"][0]["skill_id"]
    note = db_session.get(SkillNote, out["note_id"])
    assert note.source == "text" and note.english.startswith("If the Nokia")

    cards = [{k: v for k, v in c.items() if k not in ("skill_key", "skill_name", "confidence", "unknown_fields")}
             for c in out["rules"]]
    r = client.post("/api/v1/skills/rules", json={"note_id": out["note_id"], "cards": cards})
    assert r.status_code == 200, r.text
    saved = r.json()["rules"]
    assert [x["status"] for x in saved] == ["draft"] * 3
    assert saved[0]["tenant_name"] == "4S Logistics" and saved[0]["scope_kind"] == "customer"
    assert saved[0]["stream"] == "Sea Import" and saved[0]["party_name"].startswith("Nokia")
    assert saved[1]["applies_in"] == "erp" and saved[1]["erp_name"] == "Live IMPEX"
    proposed = db_session.query(Skill).filter(Skill.status == "proposed").one()
    assert proposed.name == "Finland shipments"

    rid = saved[0]["id"]
    assert client.patch(f"/api/v1/skills/rules/{rid}", json={"status": "approved"}).json()["approved_by_name"]
    assert client.patch(f"/api/v1/skills/rules/{rid}", json={"status": "retired"}).json()["status"] == "retired"
    assert db_session.query(SkillRule).count() == 3                   # retired, never deleted
    listed = client.get("/api/v1/skills/rules", params={"skill_id": saved[1]["skill_id"]}).json()["rules"]
    assert listed[0]["note"]["english"].startswith("If the Nokia")

    # a customer rule needs its customer; an ERP rule needs the ERP's name
    bad = dict(cards[1], tenant_id=None)
    assert client.post("/api/v1/skills/rules", json={"cards": [bad]}).status_code == 400
    assert client.patch(f"/api/v1/skills/rules/{rid}", json={"stream": "Rocket Import"}).status_code == 400
    ok = client.patch(f"/api/v1/skills/rules/{rid}", json={"scope_kind": "universal", "applies_in": "erp",
                                                            "erp_name": "", "stream": "Air Import"}).json()
    assert ok["tenant_id"] is None and ok["applies_in"] == "erp" and ok["erp_name"] is None   # any ERP
    assert ok["stream"] == "Air Import" and ok["party_name"].startswith("Nokia")             # party kept


def test_voice_note_is_kept_even_when_transcription_fails(client, db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(sl, "audio_folder", lambda: tmp_path)
    make_user(db_session, role=SUPER_ADMIN, email="sa2@x.com")
    login(client, "sa2@x.com")
    with patch("app.core.skill_library.transcribe", return_value="நோக்கியாக்கு இன்சூரன்ஸ் 0.018"), \
            patch("app.core.skill_library.translate", return_value={"english": "For Nokia, insurance is 0.018.", "language": "Tamil"}):
        r = client.post("/api/v1/skills/teach/voice", files={"file": ("n.webm", b"abc", "audio/webm")})
    assert r.status_code == 200 and r.json()["transcript"].startswith("நோக்கியா")
    assert r.json()["english"] == "For Nokia, insurance is 0.018." and r.json()["language"] == "Tamil"
    assert client.get(f"/api/v1/skills/notes/{r.json()['note_id']}/audio").content == b"abc"
    with patch("app.core.skill_library.transcribe", side_effect=RuntimeError("no key")):
        r = client.post("/api/v1/skills/teach/voice", files={"file": ("n.webm", b"xyz", "audio/webm")})
    assert r.status_code == 502 and "kept" in r.json()["detail"]
    assert db_session.query(SkillNote).count() == 2


def test_only_super_admin(client, db_session):
    t = make_tenant(db_session, name="T")
    make_user(db_session, role=TENANT_ADMIN, tenant=t, email="ta@x.com")
    login(client, "ta@x.com")
    assert client.get("/api/v1/skills/library").status_code == 403


def test_translate_and_understand_from_the_english_window(client, db_session):
    make_user(db_session, role=SUPER_ADMIN, email="sa3@x.com")
    login(client, "sa3@x.com")
    with patch("app.core.llm.create_chat_completion_with_retry",
               return_value=_ai({"english": "For Nokia, insurance is 0.018.", "language": "Tamil"})):
        r = client.post("/api/v1/skills/teach/translate", json={"text": "நோக்கியாக்கு இன்சூரன்ஸ் 0.018"})
    assert r.json() == {"english": "For Nokia, insurance is 0.018.", "language": "Tamil"}
    with patch("app.core.llm.create_chat_completion_with_retry", return_value=_ai({"english": "", "language": ""})):
        assert client.post("/api/v1/skills/teach/translate", json={"text": "x"}).status_code == 422

    with patch("app.core.llm.create_chat_completion_with_retry", return_value=_ai(AI_ANSWER)):
        r = client.post("/api/v1/skills/teach/understand", json={
            "text": "For Nokia, insurance is 0.018 percent.", "original": "நோக்கியாக்கு இன்சூரன்ஸ் 0.018"})
    note = db_session.get(SkillNote, r.json()["note_id"])
    assert note.transcript.startswith("நோக்கியா")                       # the words as said
    assert note.english == "For Nokia, insurance is 0.018 percent."    # the English checked by the teacher
