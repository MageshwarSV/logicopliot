"""2026-12-21: the Sales ERP list - a lead's typed ERP is filed under the list by name or alias (every
path: add, edit, Paste-a-list import), the "ERP fit" filter and counts, and only a Sales admin changes
the list (which re-files every lead; deleting keeps the text)."""
from app.models.sales import SalesErp, SalesLead
from tests.test_sales import _sales

BASE = "/api/v1/sales"


def _seed(db):
    live = SalesErp(name="Live IMPEX", aliases=["Logi-Sys", "Logi-Sys Pro", "Softlink"], fit="ready",
                    reference_customer="4S Logistic Solutions", golive_days=7, sort_order=1)
    royal = SalesErp(name="eRoyal Impex", aliases=["eRoyal"], fit="coming", sort_order=2)
    db.add_all([live, royal])
    db.commit()
    return live, royal


def _add(client, company, phone, erp):
    r = client.post(f"{BASE}/leads", json={"company": company, "phone": phone, "erp": erp})
    assert r.status_code == 200, r.text
    return r.json()


def test_typed_erp_is_filed_by_name_or_alias_on_every_path(client, db_session):
    live, _ = _seed(db_session)
    _sales(client, db_session, level="admin")
    a = _add(client, "Alpha Clearing", "9840000001", "logi-sys pro")
    assert (a["erp"], a["erp_id"], a["erp_fit"]) == ("Live IMPEX", live.id, "ready")
    b = _add(client, "Beta Shipping", "9840000002", "Focus")
    assert (b["erp"], b["erp_fit"]) == ("Focus", "other")                     # not in the list: kept as typed
    c = _add(client, "Gamma Cargo", "9840000003", "")
    assert c["erp_fit"] == "unknown"

    r = client.patch(f"{BASE}/leads/{c['id']}", json={"erp": "Royal ERP"})
    assert r.status_code == 200 and r.json()["erp_fit"] == "other"           # not a name or alias
    r = client.patch(f"{BASE}/leads/{c['id']}", json={"erp": "E ROYAL"})     # spaces / capitals ignored
    assert (r.json()["erp"], r.json()["erp_fit"]) == ("eRoyal Impex", "coming")

    r = client.post(f"{BASE}/leads/import", json={"source": "import", "leads": [
        {"company": "Delta Logistics", "phone": "9840000004", "erp": "Softlink"}]})
    assert r.status_code == 200, r.text
    d = db_session.query(SalesLead).filter_by(company="Delta Logistics").one()
    assert (d.erp, d.erp_fit) == ("Live IMPEX", "ready")


def test_erp_fit_filter_and_counts(client, db_session):
    _seed(db_session)
    _sales(client, db_session, level="admin")
    _add(client, "Alpha Clearing", "9840000001", "Logi-Sys")
    _add(client, "Beta Shipping", "9840000002", "Logi-Sys Pro")
    _add(client, "Gamma Cargo", "9840000003", "eRoyal")
    _add(client, "Delta Logistics", "9840000004", "")
    body = client.get(f"{BASE}/leads", params={"fit": "ready"}).json()
    assert sorted(l["company"] for l in body["leads"]) == ["Alpha Clearing", "Beta Shipping"]
    assert body["fits"] == {"ready": 2, "coming": 1, "other": 0, "unknown": 1}
    assert [l["company"] for l in client.get(f"{BASE}/leads", params={"fit": "unknown"}).json()["leads"]] == ["Delta Logistics"]
    assert len(client.get(f"{BASE}/leads").json()["leads"]) == 4               # no fit = every lead (the website)
    assert client.get(f"{BASE}/leads", params={"erp": "Live IMPEX"}).json()["total"] == 2   # the website's ERP filter


def test_only_an_admin_changes_the_list_and_leads_are_refiled(client, db_session):
    live, royal = _seed(db_session)
    _sales(client, db_session, level="admin")
    lead = _add(client, "Alpha Clearing", "9840000001", "ImpexCube")
    assert lead["erp_fit"] == "other"
    erps = client.get(f"{BASE}/erps").json()["erps"]
    assert [e["name"] for e in erps] == ["Live IMPEX", "eRoyal Impex"]

    r = client.put(f"{BASE}/erps/{royal.id}", json={"name": "eRoyal Impex", "aliases": ["eRoyal"], "fit": "ready"})
    assert r.status_code == 200
    r = client.post(f"{BASE}/erps", json={"name": "ImpexCube", "fit": "coming", "pitch": "Next on our list."})
    assert r.status_code == 200 and r.json()["leads_changed"] == 1 and r.json()["leads"] == 1
    db_session.expire_all()
    row = db_session.get(SalesLead, lead["id"])
    assert (row.erp, row.erp_fit) == ("ImpexCube", "coming")

    assert client.post(f"{BASE}/erps", json={"name": "Softlink ERP", "aliases": ["softlink"]}).status_code == 400   # alias taken
    r = client.delete(f"{BASE}/erps/{r.json()['id']}")
    assert r.status_code == 200
    db_session.expire_all()
    row = db_session.get(SalesLead, lead["id"])
    assert (row.erp, row.erp_id, row.erp_fit) == ("ImpexCube", None, "other")    # the name stays as text

    _sales(client, db_session, email="exec@axiora-sales.com", name="Exec")      # an executive reads, not changes
    assert client.get(f"{BASE}/erps").status_code == 200
    assert client.put(f"{BASE}/erps/{live.id}", json={"name": "Live IMPEX", "fit": "other"}).status_code == 403
