"""ERP Screen Map step 4: AI field-meaning suggestions (the AI call is replaced)."""
from app.core import erp_field_meaning as fm
from app.core import erp_screen_map as esm
from app.models.erp_screen_map import ErpMapElement, ErpMapScreen, ErpScreenMap


def _map(db):
    m = ErpScreenMap(erp_name="Live IMPEX Pro", site_label="t", streams=["Air Import"], modules=["Import"])
    db.add(m)
    db.commit()
    snap = {"scope": "test", "screens": [
        {"key": "job:Customs - IMP", "module": "Customs - IMP", "menu_path": ["Customs - IMP", "Job"], "title": "Job",
         "elements": [{"key": "field:txtJobNo", "kind": "field", "label": "Job Number", "locator": {"name": "txtJobNo"}},
                      {"key": "field:txtPort", "kind": "field", "label": "Port of Shipment", "locator": {"name": "txtPort"}},
                      {"key": "button:Save", "kind": "button", "label": "Save"}]},
        {"key": "job:Customs - IMP/Invoice", "module": "Customs - IMP", "menu_path": ["Customs - IMP", "Job", "Invoice"],
         "title": "Invoice", "elements": [
             {"key": "field:txtJobNo", "kind": "field", "label": "Job Number", "locator": {"name": "txtJobNo"}},
             {"key": "field:dgInv$ctl02$txtAmt", "kind": "field", "label": "Amount", "locator": {"name": "dgInv$ctl02$txtAmt"}},
             {"key": "field:dgInv$ctl03$txtAmt", "kind": "field", "label": "Amount", "locator": {"name": "dgInv$ctl03$txtAmt"}}]},
        {"key": "home", "module": "Home", "menu_path": ["Home"], "elements": [
             {"key": "field:search", "kind": "field", "label": "search"}]},
    ]}
    esm.save_snapshot(db, m, snap, source="test", started_by_name="t")
    return m


def _fake(asked):
    def ai(screen, items, png, tenant_id):
        asked.append((screen.key, [i["label"] for i in items]))
        known = {"Job Number": ("The ERP's own job number", "erp.job_number"),
                 "Port of Shipment": ("Port where the goods were loaded", "no.such.field"),
                 "Amount": ("Invoice amount of the item", None)}
        return [{"id": i["id"], "meaning": known[i["label"]][0], "standard_field": known[i["label"]][1],
                 "confidence": 0.9} for i in items if i["label"] in known]
    return ai


def test_suggests_once_per_field_and_fills_every_copy(db_session):
    m = _map(db_session)
    asked = []
    out = fm.suggest_meanings(db_session, m, ai=_fake(asked))
    labels = [lab for _, labs in asked for lab in labs]
    assert labels.count("Job Number") == 1 and labels.count("Amount") == 1      # header + grid rows asked once
    assert "search" not in labels and "Save" not in labels                      # other screens, and buttons, left out
    els = db_session.query(ErpMapElement).filter(ErpMapElement.kind == "field").all()
    by = {}
    for e in els:
        by.setdefault(e.label, []).append(e)
    assert all(e.meaning == "The ERP's own job number" for e in by["Job Number"]) and len(by["Job Number"]) == 2
    assert all(e.meaning == "Invoice amount of the item" for e in by["Amount"]) and len(by["Amount"]) == 2
    port = by["Port of Shipment"][0]
    assert port.standard_field == "" and port.review_note.startswith(fm.AI_NOTE)  # unknown key never saved
    assert out["suggested"] == 3 and out["errors"] == [] and out["linked"] == 1
    assert all(e.standard_field == "erp.job_number" for e in by["Job Number"])


def test_never_overwrites_a_person(db_session):
    m = _map(db_session)
    scr = db_session.query(ErpMapScreen).filter_by(key="job:Customs - IMP").one()
    port = db_session.query(ErpMapElement).filter_by(screen_id=scr.id, label="Port of Shipment").one()
    port.meaning = "typed by Pandiyan"
    job = db_session.query(ErpMapElement).filter_by(screen_id=scr.id, label="Job Number").one()
    job.status, job.reviewed_by_name = "reviewed", "Pandiyan"
    db_session.commit()
    asked = []
    fm.suggest_meanings(db_session, m, ai=_fake(asked))
    assert port.meaning == "typed by Pandiyan" and job.meaning == ""
    # the other copy of Job Number (Invoice tab) is not reviewed: it still gets a suggestion
    other = db_session.query(ErpMapElement).filter(ErpMapElement.label == "Job Number", ErpMapElement.id != job.id).one()
    assert other.meaning == "The ERP's own job number"


def test_dry_run_saves_nothing_and_an_ai_error_is_reported(db_session):
    m = _map(db_session)
    out = fm.suggest_meanings(db_session, m, dry_run=True, ai=_fake([]))
    assert out["suggested"] == 3 and not db_session.query(ErpMapElement).filter(ErpMapElement.meaning != "").count()

    def broken(*a):
        raise RuntimeError("401")
    out = fm.suggest_meanings(db_session, m, ai=broken)
    assert out["suggested"] == 0 and len(out["errors"]) == 2


def test_field_group():
    assert fm.field_group("field:dgInv$ctl02$txtAmt") == fm.field_group("field:dgInv$ctl13$txtAmt")
    assert fm.field_group("field:dgInv_ctl02_dteDate") == "field:dgInv_ctlN_dteDate"
    assert fm.field_group("field:txtPort") == "field:txtPort"


def test_cli_loads_the_keys_saved_in_settings(monkeypatch):
    """A CLI command must use the OpenAI keys saved in Super Admin > Settings, as the backend does
    at startup - not the .env key (found live on SIT: .env key revoked, settings keys working)."""
    import app.cli as cli
    from app.core import openai_pool, system_settings

    called = []
    monkeypatch.setattr(system_settings, "apply_openai_api_key_override", lambda db: called.append("override"))
    monkeypatch.setattr(openai_pool, "refresh_pool", lambda db: called.append("pool"))
    monkeypatch.setattr(openai_pool, "refresh_tenant_modes", lambda db: called.append("modes"))
    cli._load_ai_keys(object())
    assert called == ["override", "pool", "modes"]
