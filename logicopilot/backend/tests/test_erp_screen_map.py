"""ERP Screen Map (app/core/erp_screen_map.py, api/v1/erp_screen_map.py): the store for where things
are in a customer's ERP. Read-only by design: the safety check decides which actions an explorer
may press, and a later visit never overwrites a person's review."""
import copy

import pytest

from app.core import erp_screen_map as esm
from app.models.erp_screen_map import ErpMapElement, ErpMapLink, ErpMapScreen, ErpScreenMap
from app.models.user import SUPER_ADMIN, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user

SNAP = {
    "scope": "Import / Air Import",
    "screens": [
        {"key": "import>job", "module": "Import", "menu_path": ["Import", "Job"], "title": "Import Job",
         "screen_type": "list", "streams": ["Air Import"],
         "elements": [
             {"key": "btn-search", "kind": "button", "label": "Search"},
             {"key": "btn-new", "kind": "button", "label": "New Job"},
             {"key": "row-open", "kind": "link", "label": "View"},
         ]},
        {"key": "import>job>igm", "module": "Import", "menu_path": ["Import", "Job", "IGM"], "title": "IGM",
         "screen_type": "tab", "parent_key": "import>job", "needs_job_data": True,
         "elements": [
             {"key": "igm_no", "kind": "field", "label": "IGM No", "mandatory": True, "section": "IGM"},
             {"key": "port", "kind": "dropdown", "label": "Port", "options": ["INMAA4", "INBLR4"]},
             {"key": "btn-fetch", "kind": "button", "label": "Fetch IGM"},
             {"key": "btn-save", "kind": "button", "label": "Save"},
         ]},
    ],
    "links": [{"from": "import>job", "to": "import>job>igm", "action": "tab", "label": "IGM"}],
    "blocked_skipped": 2,
}


@pytest.mark.parametrize("label,kind,expected", [
    ("Save", "button", "blocked"), ("Submit to ICEGATE", "button", "blocked"), ("Delete", "button", "blocked"),
    ("Sign with DSC", "button", "blocked"), ("Send Checklist", "button", "blocked"), ("OK", "button", "blocked"),
    ("Fetch IGM", "button", "blocked"), ("Upload", "button", "blocked"), ("New Job", "menu", "blocked"),
    ("Close Job", "menu", "blocked"), ("File BE", "button", "blocked"),
    ("Search", "button", "safe"), ("View", "link", "safe"), ("Back", "button", "safe"),
    ("Import", "menu", "safe"), ("Air Import", "tab", "safe"), ("Export Jobs", "menu", "safe"),
    ("IGM", "tab", "safe"), ("Invoice Details", "tab", "safe"),
    ("Proceed", "button", "unknown"), ("", "button", "unknown"),
])
def test_classify_action(label, kind, expected):
    assert esm.classify_action(label, kind) == expected


def test_only_safe_actions_are_pressable():
    assert esm.is_pressable({"action_safety": "safe"})
    assert not esm.is_pressable({"action_safety": "unknown"})
    assert not esm.is_pressable({"action_safety": "blocked"})
    assert not esm.is_pressable({"action_safety": ""})


def _map(db):
    m = ErpScreenMap(erp_name="Live IMPEX Pro", site_label="Test site", streams=["Air Import"], modules=["Import"])
    db.add(m)
    db.commit()
    return m


def test_snapshot_builds_screens_elements_and_links(db_session):
    m = _map(db_session)
    run = esm.save_snapshot(db_session, m, copy.deepcopy(SNAP))
    assert run.status == "done" and run.blocked_skipped == 2
    assert run.counts["screens_added"] == 2 and run.counts["elements_added"] == 7
    assert run.counts["links_added"] == 1
    igm = db_session.query(ErpMapScreen).filter_by(key="import>job>igm").one()
    job = db_session.query(ErpMapScreen).filter_by(key="import>job").one()
    assert igm.parent_id == job.id and igm.needs_job_data and igm.status == "discovered"
    els = {e.key: e for e in db_session.query(ErpMapElement).filter_by(screen_id=igm.id)}
    assert els["igm_no"].mandatory and els["igm_no"].action_safety == ""
    assert els["port"].options == ["INMAA4", "INBLR4"]
    assert els["btn-save"].action_safety == "blocked" and els["btn-fetch"].action_safety == "blocked"
    assert db_session.query(ErpMapLink).count() == 1


def test_second_visit_keeps_review_and_flags_changed_screens(db_session):
    m = _map(db_session)
    esm.save_snapshot(db_session, m, copy.deepcopy(SNAP))
    igm = db_session.query(ErpMapScreen).filter_by(key="import>job>igm").one()
    igm.meaning, igm.status = "Fetch IGM details for the job", "reviewed"
    gstin = db_session.query(ErpMapElement).filter_by(screen_id=igm.id, key="igm_no").one()
    gstin.standard_field, gstin.meaning = "shipment.igm_number", "IGM number"
    fetch = db_session.query(ErpMapElement).filter_by(screen_id=igm.id, key="btn-fetch").one()
    fetch.action_safety, fetch.reviewed_by_name = "safe", "Reviewer"   # a person's choice
    db_session.commit()

    # The same visit again: nothing changes, the review stays, no duplicate link.
    run = esm.save_snapshot(db_session, m, copy.deepcopy(SNAP))
    assert run.counts["screens_added"] == 0 and run.counts["screens_changed"] == 0 and run.counts["links_added"] == 0
    db_session.refresh(igm)
    assert igm.status == "reviewed" and igm.meaning == "Fetch IGM details for the job"

    # The vendor renames a field and drops the Save button: the screen is flagged, the dropped
    # button is marked missing, the person's safe choice and field mapping stay.
    snap = copy.deepcopy(SNAP)
    snap["screens"][1]["elements"] = [
        {"key": "igm_no", "kind": "field", "label": "IGM Number", "mandatory": True},
        {"key": "port", "kind": "dropdown", "label": "Port"},
        {"key": "btn-fetch", "kind": "button", "label": "Fetch IGM"},
    ]
    run = esm.save_snapshot(db_session, m, snap)
    assert run.counts["screens_changed"] == 1 and run.counts["elements_missing"] == 1
    db_session.refresh(igm)
    db_session.refresh(gstin)
    db_session.refresh(fetch)
    assert igm.status == "changed"
    assert gstin.standard_field == "shipment.igm_number" and gstin.label == "IGM Number"
    assert fetch.action_safety == "safe"
    save = db_session.query(ErpMapElement).filter_by(screen_id=igm.id, key="btn-save").one()
    assert save.status == "missing"


def test_complete_visit_marks_unseen_screens_missing(db_session):
    m = _map(db_session)
    esm.save_snapshot(db_session, m, copy.deepcopy(SNAP))
    snap = copy.deepcopy(SNAP)
    snap["screens"] = snap["screens"][:1]
    snap["links"] = []
    esm.save_snapshot(db_session, m, snap)                     # partial visit: nothing missing
    assert db_session.query(ErpMapScreen).filter_by(status="missing").count() == 0
    snap["complete"] = True
    run = esm.save_snapshot(db_session, m, snap)
    assert run.counts["screens_missing"] == 1
    assert db_session.query(ErpMapScreen).filter_by(key="import>job>igm").one().status == "missing"


def _sa(client, db_session):
    u = make_user(db_session, role=SUPER_ADMIN, email="sa-map@example.com")
    assert login(client, u.email).status_code == 200
    return u


def test_api_is_super_admin_only(client, db_session):
    t = make_tenant(db_session)
    u = make_user(db_session, role=TENANT_ADMIN, tenant=t, email="ta-map@example.com")
    login(client, u.email)
    assert client.get("/api/v1/erp-screen-map/maps").status_code == 403


def test_api_map_snapshot_and_review(client, db_session):
    _sa(client, db_session)
    t = make_tenant(db_session, name="4S Test")
    r = client.post("/api/v1/erp-screen-map/maps", json={
        "erp_name": "Live IMPEX Pro", "site_label": "4S", "tenant_id": t.id,
        "streams": ["Air Import", "Air Import", " "], "modules": ["Import"]})
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["streams"] == ["Air Import"] and m["tenant_name"] == "4S Test"

    r = client.post(f"/api/v1/erp-screen-map/maps/{m['id']}/snapshot", json=SNAP)
    assert r.status_code == 200 and r.json()["counts"]["screens_added"] == 2
    assert client.post(f"/api/v1/erp-screen-map/maps/{m['id']}/snapshot", json={"x": 1}).status_code == 400

    detail = client.get(f"/api/v1/erp-screen-map/maps/{m['id']}").json()
    igm = next(s for s in detail["screen_list"] if s["key"] == "import>job>igm")
    assert igm["fields"] == 2 and igm["mandatory"] == 1 and igm["actions"] == 2 and igm["blocked"] == 2
    assert detail["runs"][0]["source"] == "snapshot"

    screen = client.get(f"/api/v1/erp-screen-map/screens/{igm['id']}").json()
    assert screen["parent_title"] == "Import Job" and screen["comes_from"][0]["title"] == "Import Job"
    field = next(e for e in screen["elements"] if e["key"] == "igm_no")
    button = next(e for e in screen["elements"] if e["key"] == "btn-save")

    r = client.patch(f"/api/v1/erp-screen-map/elements/{field['id']}", json={"standard_field": "importer.gstin", "reviewed": True})
    assert r.status_code == 200 and r.json()["status"] == "reviewed"
    assert client.patch(f"/api/v1/erp-screen-map/elements/{field['id']}", json={"standard_field": "no.such"}).status_code == 400
    assert client.patch(f"/api/v1/erp-screen-map/elements/{field['id']}", json={"action_safety": "safe"}).status_code == 400
    assert client.patch(f"/api/v1/erp-screen-map/elements/{button['id']}", json={"action_safety": "maybe"}).status_code == 400

    # a person's edit of an AI suggestion makes it theirs (a later AI run leaves it alone)
    other = button
    db_session.query(ErpMapElement).filter_by(id=other["id"]).update({"review_note": "AI suggestion (80% sure) - not reviewed yet"})
    db_session.commit()
    r = client.patch(f"/api/v1/erp-screen-map/elements/{other['id']}", json={"meaning": "IGM number from the airline"})
    assert r.json()["review_note"].startswith("Changed by") and r.json()["status"] != "reviewed"

    r = client.patch(f"/api/v1/erp-screen-map/screens/{igm['id']}", json={"meaning": "IGM tab", "reviewed": True})
    assert r.status_code == 200 and r.json()["status"] == "reviewed" and r.json()["meaning"] == "IGM tab"

    maps = client.get("/api/v1/erp-screen-map/maps").json()["maps"]
    assert maps[0]["screens"] == 2 and maps[0]["last_visit_at"]
