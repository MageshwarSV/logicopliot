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


def test_importer_list_job_fields_and_example_job(client, db_session):
    from app.models.custom_field import CustomField
    from app.models.custom_field_reference import CustomFieldReferenceValue
    from app.models.field_mark import FieldMark
    from app.models.job import Job, JobFieldValue
    from app.models.template_document import TemplateDocument
    from app.models.template_group import TemplateGroup

    t = make_tenant(db_session, name="4S Logistics")
    other = make_tenant(db_session, name="Other CHA")
    g = TemplateGroup(tenant_id=t.id, name="Sea Import BLR", status="approved", mode="Sea Import")
    db_session.add(g)
    db_session.commit()
    name_cf = CustomField(tenant_id=t.id, group_id=g.id, label_name="ERP Consignee Name", kind="hardcoded")
    ins_cf = CustomField(tenant_id=t.id, group_id=g.id, label_name="insurance_percentage", kind="hardcoded",
                         display_label="Insurance Rate (%)")
    doc = TemplateDocument(tenant_id=t.id, group_id=g.id, name="Invoice")
    db_session.add_all([name_cf, ins_cf, doc])
    db_session.commit()
    db_session.add(FieldMark(tenant_id=t.id, document_id=doc.id, label_name="Invoice No", x=0, y=0, width=1, height=1))
    for n in ("NOKIA SOLUTIONS AND NETWORKS INDIA PRIVATE LIMITED", "NOKIA SOLUTIONS AND NETWORKS OY", "A NOKIA GROUP COMPANY"):
        db_session.add(CustomFieldReferenceValue(custom_field_id=name_cf.id, match_value_1=n, resolved_value=n))
    job = Job(tenant_id=t.id, group_id=g.id, reference="JOB-D5EE5A", status="extracted")
    db_session.add(job)
    db_session.commit()
    db_session.add(JobFieldValue(tenant_id=t.id, job_id=job.id, label_name="insurance_percentage", extracted_value="1.125"))
    db_session.commit()
    make_user(db_session, role=SUPER_ADMIN, email="sa4@x.com")
    login(client, "sa4@x.com")

    names = client.get("/api/v1/skills/parties", params={"customer_id": t.id, "q": "nokia"}).json()["names"]
    assert names[0].startswith("NOKIA") and names[-1] == "A NOKIA GROUP COMPANY"     # starts-with first
    assert client.get("/api/v1/skills/parties", params={"customer_id": other.id, "q": "nokia"}).json()["names"] == []
    fields = client.get("/api/v1/skills/job-fields", params={"customer_id": t.id, "stream": "Sea Import"}).json()["fields"]
    assert {"label": "insurance_percentage", "display": "Insurance Rate (%)", "where": "Job details"} in fields
    assert any(f["label"] == "Invoice No" and f["where"] == "Invoice" for f in fields)
    assert client.get("/api/v1/skills/job-fields", params={"customer_id": t.id, "stream": "Air Import"}).json()["fields"] == []
    jobs = client.get("/api/v1/skills/jobs", params={"customer_id": t.id, "q": "D5EE"}).json()["jobs"]
    assert jobs[0]["reference"] == "JOB-D5EE5A"

    card = {"skill_id": None, "proposed_skill": {"set_key": "deciding", "name": "Insurance"}, "rule_type": "default_value",
            "title": "Nokia insurance", "plain": "Nokia insurance rate is 0.018.", "when": [], "then": {"value": "0.018"},
            "scope_kind": "customer", "tenant_id": t.id, "applies_in": "cargora",
            "party_name": names[0], "job_field": "insurance_percentage", "job_field_display": "Insurance Rate (%)",
            "example_job_id": job.id}
    saved = client.post("/api/v1/skills/rules", json={"cards": [card]}).json()["rules"][0]
    assert saved["job_field_display"] == "Insurance Rate (%)" and saved["example_job_id"] == job.id
    listed = client.get("/api/v1/skills/rules").json()["rules"][0]
    assert listed["example"] == {"job_id": job.id, "reference": "JOB-D5EE5A", "value": "1.125"}
    # an ERP rule has no job-screen field; another customer's job cannot be the example
    erp = client.patch(f"/api/v1/skills/rules/{saved['id']}", json={"applies_in": "erp"}).json()
    assert erp["job_field"] == ""
    other_job = Job(tenant_id=other.id, group_id=g.id, reference="JOB-OTHER", status="extracted")
    db_session.add(other_job)
    db_session.commit()
    assert client.patch(f"/api/v1/skills/rules/{saved['id']}", json={"example_job_id": other_job.id}).status_code == 400


def test_template_pages_fields_and_erp_screens(client, db_session):
    from app.models.custom_field import CustomField
    from app.models.erp_script import ErpScript
    from app.models.field_mark import FieldMark
    from app.models.template_document import TemplateDocument
    from app.models.template_group import TemplateGroup

    t = make_tenant(db_session, name="4S Logistics")
    g = TemplateGroup(tenant_id=t.id, name="Air import", status="approved", mode="Air Import")
    db_session.add(g)
    db_session.commit()
    inv = TemplateDocument(tenant_id=t.id, group_id=g.id, name="Invoice", order_index=1)
    db_session.add(inv)
    db_session.commit()
    db_session.add_all([
        FieldMark(tenant_id=t.id, document_id=inv.id, label_name="Invoice No", x=0, y=0, width=1, height=1),
        CustomField(tenant_id=t.id, group_id=g.id, label_name="insurance_percentage", kind="hardcoded",
                    display_label="Insurance Rate (%)", ask_operator=True),
        CustomField(tenant_id=t.id, group_id=g.id, label_name="IGST_LevyNotn", kind="hardcoded"),
        ErpScript(tenant_id=t.id, name="Live IMPEX", url="https://erp", status="ready", template_ids=[g.id],
                  steps=[{"action": "navigate", "value": "https://erp/be/create", "description": "Bill of Entry"},
                         {"action": "click", "selector": "#x"}]),
    ])
    db_session.commit()
    make_user(db_session, role=SUPER_ADMIN, email="sa5@x.com")
    login(client, "sa5@x.com")

    tl = client.get("/api/v1/skills/templates", params={"customer_id": t.id}).json()["templates"]
    assert tl == [{"id": g.id, "name": "Air import", "stream": "Air Import", "status": "approved",
                   "documents": 1, "custom_fields": 2, "erp_scripts": ["Live IMPEX"]}]
    d = client.get(f"/api/v1/skills/templates/{g.id}").json()
    assert [p["name"] for p in d["pages"]] == ["Invoice", "Additional Details", "Other job values"]
    assert d["pages"][1]["fields"] == [{"label": "insurance_percentage", "display": "Insurance Rate (%)", "code": "", "asked": True}]
    # not on the job screen: its own page, the code name made readable
    assert d["pages"][2]["fields"] == [{"label": "IGST_LevyNotn", "display": "IGST Levy Notn", "code": "IGST_LevyNotn", "asked": False}]
    assert d["erp_screens"] == [{"name": "Bill of Entry", "script": "Live IMPEX"}]

    card = {"skill_id": None, "proposed_skill": {"set_key": "deciding", "name": "Insurance"}, "rule_type": "default_value",
            "title": "Nokia insurance", "plain": "x", "then": {"value": "0.018"}, "scope_kind": "customer", "tenant_id": t.id,
            "applies_in": "cargora", "template_id": g.id, "page_key": "additional", "page_name": "Additional Details",
            "job_field": "insurance_percentage", "job_field_display": "Insurance Rate (%)"}
    r = client.post("/api/v1/skills/rules", json={"cards": [card]}).json()["rules"][0]
    assert (r["template_name"], r["stream"], r["page_name"], r["job_field_display"]) == \
        ("Air import", "Air Import", "Additional Details", "Insurance Rate (%)")
    e = client.patch(f"/api/v1/skills/rules/{r['id']}", json={"applies_in": "erp", "erp_screen": "Bill of Entry"}).json()
    assert e["erp_screen"] == "Bill of Entry" and e["page_name"] == "" and e["job_field"] == ""
    other = make_tenant(db_session, name="Other CHA")
    bad = dict(card, tenant_id=other.id)
    assert client.post("/api/v1/skills/rules", json={"cards": [bad]}).status_code == 400


def test_rule_test_then_approve(client, db_session):
    from app.models.custom_field import CustomField
    from app.models.job import Job, JobFieldValue
    from app.models.template_group import TemplateGroup

    t = make_tenant(db_session, name="4S Logistics")
    g = TemplateGroup(tenant_id=t.id, name="Air import", status="approved", mode="Air Import")
    db_session.add(g)
    db_session.commit()
    db_session.add(CustomField(tenant_id=t.id, group_id=g.id, label_name="insurance_percentage", kind="hardcoded", ask_operator=True))
    jobs = []
    for ref, importer, ins in (("J1", "NOKIA SOLUTIONS AND NETWORKS INDIA PVT LTD", "0.018"),
                               ("J2", "Nokia Solutions and Networks India Private Limited", "1.125"),
                               ("J3", "NOKIA SOLUTIONS AND NETWORKS INDIA PRIVATE LIMITED", ""),
                               ("J4", "JUNIPER NETWORKS INDIA", "0.5")):
        j = Job(tenant_id=t.id, group_id=g.id, reference=ref, status="extracted")
        db_session.add(j)
        db_session.commit()
        jobs.append(j)
        db_session.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="Consignee", extracted_value=importer))
        if ins:
            db_session.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="insurance_percentage", extracted_value=ins))
    db_session.commit()
    make_user(db_session, role=SUPER_ADMIN, email="sa6@x.com")
    login(client, "sa6@x.com")
    card = {"skill_id": None, "proposed_skill": {"set_key": "deciding", "name": "Insurance"}, "rule_type": "default_value",
            "title": "Nokia insurance", "plain": "x", "then": {"field": "invoice.insurance", "value": "0.018"},
            "scope_kind": "customer", "tenant_id": t.id, "applies_in": "cargora", "template_id": g.id,
            "page_key": "additional", "page_name": "Additional Details", "job_field": "insurance_percentage",
            "job_field_display": "Insurance Rate (%)", "party_name": "NOKIA SOLUTIONS AND NETWORKS INDIA PRIVATE LIMITED",
            "example_job_id": jobs[1].id}
    rule = client.post("/api/v1/skills/rules", json={"cards": [card]}).json()["rules"][0]
    assert rule["testable"] and rule["tested_at"] is None
    assert rule["level"] == "importer" and rule["updated_at"]           # Nokia: the importer level
    assert client.patch(f"/api/v1/skills/rules/{rule['id']}", json={"status": "approved"}).status_code == 400   # test first
    out = client.post(f"/api/v1/skills/rules/{rule['id']}/test").json()
    res = out["result"]
    assert (res["checked"], res["matched"], res["agrees"], res["differs"], res["fills"]) == (4, 3, 1, 1, 1)
    assert res["lines"][0]["reference"] == "J2" and res["lines"][0]["example"]          # the example job first
    assert out["rule"]["tested_at"]
    assert client.patch(f"/api/v1/skills/rules/{rule['id']}", json={"status": "approved"}).json()["status"] == "approved"
    # a knowledge note cannot be tested and needs no test to be approved
    note = client.post("/api/v1/skills/rules", json={"cards": [dict(card, rule_type="knowledge_note")]}).json()["rules"][0]
    assert not note["testable"] and client.post(f"/api/v1/skills/rules/{note['id']}/test").json()["result"]["testable"] is False
    assert client.patch(f"/api/v1/skills/rules/{note['id']}", json={"status": "approved"}).status_code == 200


def test_a_note_that_names_a_value_becomes_a_value_skill(db_session):
    sl.ensure_catalog(db_session)
    from app.models.skill import Skill as S
    keys = {k for (k,) in db_session.query(S.key).all()}
    card = sl._clean_card({"skill_key": "invoice_fields", "rule_type": "knowledge_note", "title": "Nokia insurance",
                           "then": {"field": "invoice.insurance", "value": "0.12"}}, keys, {"deciding"})
    assert card["rule_type"] == "default_value" and card["then"]["value"] == "0.12"
    note = sl._clean_card({"skill_key": "invoice_fields", "rule_type": "knowledge_note", "then": {}}, keys, {"deciding"})
    assert note["rule_type"] == "knowledge_note"


def test_a_rare_importer_is_found_beyond_the_newest_jobs(db_session, monkeypatch):
    from app.models.custom_field import CustomField
    from app.models.job import Job, JobFieldValue
    from app.models.skill import SkillRule
    from app.models.template_group import TemplateGroup

    monkeypatch.setattr(sl, "TEST_JOBS", 2)
    t = make_tenant(db_session, name="4S Logistics")
    g = TemplateGroup(tenant_id=t.id, name="Air import", status="approved", mode="Air Import")
    db_session.add(g)
    db_session.commit()
    from datetime import datetime, timedelta, timezone
    base = datetime(2026, 11, 1, tzinfo=timezone.utc)
    for i in range(6):                 # oldest two are Nokia, the newest four are not
        j = Job(tenant_id=t.id, group_id=g.id, reference=f"J{i}", status="extracted", created_at=base + timedelta(days=i))
        db_session.add(j)
        db_session.commit()
        db_session.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="Consignee",
                                     extracted_value="NOKIA SOLUTIONS AND NETWORKS INDIA PVT LTD" if i < 2 else "MASIMO MEDICAL"))
    db_session.commit()
    r = SkillRule(skill_id="x", rule_type="default_value", then={"value": "0.12"}, applies_in="cargora",
                  template_id=g.id, job_field="insurance_percentage", party_name="Nokia")
    res = sl.test_rule(db_session, r)
    assert res["checked"] == 6 and res["matched"] == 2 and [x["reference"] for x in res["lines"]] == ["J1", "J0"]


def test_import_importer_list_comes_from_the_dump_india_only(client, db_session):
    from app.models.custom_field import CustomField
    from app.models.custom_field_reference import CustomFieldReferenceValue
    from app.models.template_group import TemplateGroup

    t = make_tenant(db_session, name="4S Logistics")
    g = TemplateGroup(tenant_id=t.id, name="Air import", status="approved", mode="Air Import", importer_requires_gstin=True)
    db_session.add(g)
    db_session.commit()
    addr = CustomField(tenant_id=t.id, group_id=g.id, label_name="ERP Branch Address", kind="hardcoded")
    db_session.add(addr)
    db_session.commit()
    for name, branch, country, gstin in (
            ("NOKIA SOLUTIONS AND NETWORKS INDIA PRIVATE LIMITED", "ORAGADAM", "INDIA", "33AACCN3871F1ZN"),
            ("NOKIA SOLUTIONS AND NETWORKS INDIA PRIVATE LIMITED", "SEZ ORAGADAM", "INDIA", "33AACCN3871F1ZN"),
            ("NOKIA SOLUTIONS INDIA PRIVATE LIMITED", "0", "INDIA", None),          # no GSTIN
            ("NOKIA ARABIA LIMITED", "RIYADH", "SAUDI ARABIA", None)):              # not India
        db_session.add(CustomFieldReferenceValue(custom_field_id=addr.id, match_value_1=name, match_value_2=branch,
                                                 match_value_3=country, resolved_value="addr", gstin=gstin))
    db_session.commit()
    make_user(db_session, role=SUPER_ADMIN, email="sa7@x.com")
    login(client, "sa7@x.com")
    out = client.get("/api/v1/skills/parties", params={"customer_id": t.id, "q": "nokia", "template_id": g.id}).json()
    assert out["names"] == ["NOKIA SOLUTIONS AND NETWORKS INDIA PRIVATE LIMITED"]


def test_editing_a_skill_clears_its_test(client, db_session):
    from app.models.template_group import TemplateGroup

    t = make_tenant(db_session, name="4S Logistics")
    g = TemplateGroup(tenant_id=t.id, name="Air import", status="approved", mode="Air Import")
    db_session.add(g)
    db_session.commit()
    make_user(db_session, role=SUPER_ADMIN, email="sa8@x.com")
    login(client, "sa8@x.com")
    card = {"skill_id": None, "proposed_skill": {"set_key": "deciding", "name": "Insurance"}, "rule_type": "default_value",
            "title": "Nokia insurance", "plain": "x", "then": {"value": "0.12"}, "scope_kind": "customer", "tenant_id": t.id,
            "applies_in": "cargora", "template_id": g.id, "page_key": "additional", "job_field": "insurance_percentage"}
    rid = client.post("/api/v1/skills/rules", json={"cards": [card]}).json()["rules"][0]["id"]
    assert client.post(f"/api/v1/skills/rules/{rid}/test").json()["rule"]["tested_at"]
    out = client.patch(f"/api/v1/skills/rules/{rid}", json={"then": {"value": "0.018"}, "rule_type": "default_value"}).json()
    assert out["tested_at"] is None and out["then"]["value"] == "0.018"
    assert client.patch(f"/api/v1/skills/rules/{rid}", json={"rule_type": "bogus"}).status_code == 400


def test_skill_level_is_the_narrowest_part_of_its_scope():
    from types import SimpleNamespace as N

    from app.core.skill_scope import level

    base = dict(scope_kind="universal", tenant_id=None, party_name="", stream="", direction="", mode="")
    assert level(N(**base)) == "trade"
    assert level(N(**dict(base, direction="Import"))) == "import_export"
    assert level(N(**dict(base, stream="Sea Export"))) == "stream"
    assert level(N(**dict(base, scope_kind="customer", tenant_id="t1", stream="Air Import"))) == "tenant"
    assert level(N(**dict(base, scope_kind="customer", tenant_id="t1", party_name="Nokia"))) == "importer"
