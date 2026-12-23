"""Cargora BI Snapshots (2026-12-23): the SaaS Admin's Snapshot Library (request -> approved per
customer) and people who get snapshots from the official number. No Meta call: the official
number's send is replaced by a fake."""
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core import bi_people, bi_queue, bi_snapshots, bi_whatsapp, wa_cloud
from app.core.config import get_settings
from app.models.bi_whatsapp import BiSend
from app.models.user import SUPER_ADMIN, TENANT_ADMIN
from app.models.wa_cloud import WaCloudMessage
from tests.conftest import login, make_tenant, make_user
from tests.test_bi_whatsapp import FakeRedis

DATA = {"total": 10, "cargora": 4, "hand": 6, "pct": 40, "hand_pct": 60, "clients_never": 2, "clients_total": 5,
        "reached": 5, "by_branch": [], "by_stream": []}


@pytest.fixture()
def env(monkeypatch, tmp_path, db_session):
    bi_queue.set_client(FakeRedis())
    st = get_settings()
    monkeypatch.setattr(st, "uploads_dir", str(tmp_path))
    monkeypatch.setitem(bi_snapshots.TEMPLATES["erp_coverage"], "data", lambda db, t, lo, hi: dict(DATA))
    monkeypatch.setattr(bi_snapshots, "render_png", lambda html_, out: Path(out).write_bytes(b"png") and out)
    sent = []

    def fake_send(db, *, to, template, image_path, body_values, language="en", tenant_id=None, purpose="",
                  dedupe_key=None, **_kw):
        if to.endswith("0000"):
            raise wa_cloud.WaCloudBlocked("Test mode: this number is not in WHATSAPP_TEST_RECIPIENTS")
        m = WaCloudMessage(tenant_id=tenant_id, to_phone=to, template_name=template, purpose=purpose,
                           dedupe_key=dedupe_key, wamid=f"wamid.{uuid.uuid4().hex}", status="accepted")
        db.add(m)
        db.flush()
        sent.append(SimpleNamespace(to=to, values=body_values, template=template))
        return m

    monkeypatch.setattr(wa_cloud, "send_image_template", fake_send)
    yield sent
    bi_queue.set_client(None)


def _sa(client, db_session):
    sa = make_user(db_session, role=SUPER_ADMIN, email=f"sa-{uuid.uuid4().hex[:6]}@x.com")
    assert login(client, sa.email).status_code == 200
    return sa


def _customer(client, db_session):
    t = make_tenant(db_session, name=f"C-{uuid.uuid4().hex[:5]}")
    _sa(client, db_session)
    client.put("/api/v1/bi/whatsapp/settings/allowed", json={"tenant_id": t.id, "allowed": True, "max_people": 2})
    return t


def _library_item(client, key="erp_coverage"):
    items = client.get("/api/v1/bi/whatsapp/library").json()["items"]
    return next((i for i in items if i["template_key"] == key), None)


def _approve_for(client, t):
    """As the SaaS Admin: the ERP coverage item approved for this customer (keeping the others)."""
    it = _library_item(client)
    body = {"name": "ERP coverage", "template_key": "erp_coverage", "status": "approved",
            "tenant_ids": [*(it["tenant_ids"] if it else []), t.id]}
    r = (client.put(f"/api/v1/bi/whatsapp/library/{it['id']}", json=body) if it
         else client.post("/api/v1/bi/whatsapp/library", json=body))
    assert r.status_code == 200, r.text


def _tenant_admin(client, db_session, t):
    ta = make_user(db_session, role=TENANT_ADMIN, tenant=t, email=f"ta-{uuid.uuid4().hex[:6]}@x.com", full_name="Asha")
    assert login(client, ta.email).status_code == 200


def test_library_request_to_approved(client, db_session, env):
    t = _customer(client, db_session)
    r = client.post("/api/v1/bi/whatsapp/library", json={"name": "Shipment delay", "request": "MD wants delays daily",
                                                          "requested_tenant_id": t.id})
    assert r.status_code == 200
    item = next(i for i in r.json()["items"] if i["name"] == "Shipment delay")
    assert item["status"] == "requested" and item["requested_tenant_name"] == t.name
    # a draft needs a built template; approval needs a customer
    bad = client.put(f"/api/v1/bi/whatsapp/library/{item['id']}", json={"name": "Shipment delay", "status": "draft"})
    assert bad.status_code == 422 and "template" in bad.json()["detail"]
    # the customer sees nothing until it is approved for them
    _tenant_admin(client, db_session, t)
    assert client.get("/api/v1/bi/whatsapp/templates").json() == []
    assert client.get("/api/v1/bi/whatsapp/library").status_code == 403
    _sa(client, db_session)
    _approve_for(client, t)
    _tenant_admin(client, db_session, t)
    assert [x["key"] for x in client.get("/api/v1/bi/whatsapp/templates").json()] == ["erp_coverage"]


def test_people_rules(client, db_session, env):
    t = _customer(client, db_session)
    _tenant_admin(client, db_session, t)
    r = client.post("/api/v1/bi/whatsapp/people", json={"name": "Ravi", "role": "MD", "phone": "98765 43210"})
    assert r.status_code == 422 and "agreed" in r.json()["detail"]
    r = client.post("/api/v1/bi/whatsapp/people", json={"name": "Ravi", "role": "MD", "phone": "98765 43210", "agreed": True})
    assert r.status_code == 200
    p = r.json()
    assert p["phone"] == "919876543210" and p["agreed_by"] == "Asha" and p["active"]
    dup = client.post("/api/v1/bi/whatsapp/people", json={"name": "R2", "phone": "+91 98765 43210", "agreed": True})
    assert dup.status_code == 422 and "already added" in dup.json()["detail"]
    client.post("/api/v1/bi/whatsapp/people", json={"name": "Meena", "phone": "9876500001", "agreed": True})
    over = client.post("/api/v1/bi/whatsapp/people", json={"name": "X", "phone": "9876500002", "agreed": True})
    assert over.status_code == 422 and "At most 2" in over.json()["detail"]
    assert bi_people.normalize_phone("+44 7700 900123") == "447700900123"
    with pytest.raises(bi_people.PersonError):
        bi_people.normalize_phone("12345")


def test_schedule_to_a_person_sends_once_and_shows_in_the_log(client, db_session, env):
    t = _customer(client, db_session)
    _approve_for(client, t)
    _tenant_admin(client, db_session, t)
    p = client.post("/api/v1/bi/whatsapp/people", json={"name": "Ravi", "role": "MD", "phone": "9876543210",
                                                         "agreed": True}).json()
    sid = client.post("/api/v1/bi/whatsapp/schedules", json={"title": "ERP coverage",
                                                             "destination_ids": [p["id"]]}).json()["id"]
    msg = bi_whatsapp.run_schedule(db_session, sid, "D2026-12-23")
    assert msg.startswith("Sent to 1 people"), msg
    [one] = env
    assert one.to == "919876543210" and one.template == "cargora_bi_snapshot"
    assert one.values[1] == t.name and "Cargora created 4 of 10" in one.values[3]
    assert bi_whatsapp.run_schedule(db_session, sid, "D2026-12-23").startswith("Already sent")
    assert len(env) == 1
    # Meta's receipt (the webhook) shows in the Sent log and on the person
    m = db_session.query(WaCloudMessage).filter(WaCloudMessage.to_phone == "919876543210").one()
    m.status = "read"
    db_session.commit()
    log = client.get("/api/v1/bi/whatsapp/history").json()
    assert log[0]["to"] == "Ravi" and log[0]["to_kind"] == "person" and log[0]["status"] == "read"
    assert log[0]["snapshot"] == "ERP coverage"
    assert client.get("/api/v1/bi/whatsapp/people").json()[0]["last"]["status"] == "read"


def test_refused_number_is_kept_as_failed_and_test_send(client, db_session, env):
    t = _customer(client, db_session)
    _approve_for(client, t)
    _tenant_admin(client, db_session, t)
    p = client.post("/api/v1/bi/whatsapp/people", json={"name": "Off list", "phone": "9876540000", "agreed": True}).json()
    r = client.post(f"/api/v1/bi/whatsapp/people/{p['id']}/send-test", json={})
    assert r.status_code == 502 and "Test mode" in r.json()["detail"]
    s = db_session.query(BiSend).filter(BiSend.destination_id == p["id"]).one()
    assert s.status == "failed"
    ok = client.post("/api/v1/bi/whatsapp/people", json={"name": "Ok", "phone": "9876541111", "agreed": True}).json()
    assert client.post(f"/api/v1/bi/whatsapp/people/{ok['id']}/send-test", json={}).status_code == 200


def test_not_approved_is_never_sent_and_removing_a_person_leaves_schedules(client, db_session, env):
    t = _customer(client, db_session)
    _approve_for(client, t)
    _tenant_admin(client, db_session, t)
    p = client.post("/api/v1/bi/whatsapp/people", json={"name": "Ravi", "phone": "9876543210", "agreed": True}).json()
    sid = client.post("/api/v1/bi/whatsapp/schedules", json={"destination_ids": [p["id"]]}).json()["id"]
    _sa(client, db_session)
    it = _library_item(client)
    client.put(f"/api/v1/bi/whatsapp/library/{it['id']}", json={"name": it["name"], "template_key": "erp_coverage",
                                                                 "status": "off", "tenant_ids": it["tenant_ids"]})
    assert "not approved" in bi_whatsapp.run_schedule(db_session, sid, "c1")
    assert env == []
    _tenant_admin(client, db_session, t)
    assert client.delete(f"/api/v1/bi/whatsapp/people/{p['id']}").status_code == 200
    assert client.get("/api/v1/bi/whatsapp/schedules").json()[0]["destination_ids"] == []


def test_picture_is_always_whatsapp_full_screen(tmp_path):
    """Every snapshot picture is exactly 1080 x 1920 (9:16); a taller one is scaled to fit, never cropped."""
    from PIL import Image

    for size in [(1080, 1860), (1080, 2600), (1080, 1920)]:
        p = tmp_path / f"{size[1]}.png"
        Image.new("RGB", size, (200, 0, 0)).save(p)
        bi_snapshots.fit_portrait(p)
        img = Image.open(p)
        assert img.size == (1080, 1920)
        # nothing cut off: the red card reaches the last row when it was taller, and is all there
        assert img.getpixel((540, 5)) == (200, 0, 0)


def test_send_now_from_your_snapshots_to_chosen_people_and_a_new_number(client, db_session, env):
    t = _customer(client, db_session)   # max_people 2
    _approve_for(client, t)
    _tenant_admin(client, db_session, t)
    url = "/api/v1/bi/whatsapp/templates/erp_coverage"
    [tpl] = client.get("/api/v1/bi/whatsapp/templates").json()
    assert tpl["description"]                            # the built template's text when the library's is blank
    a = client.post("/api/v1/bi/whatsapp/people", json={"name": "Ravi", "phone": "9876543210", "agreed": True}).json()
    # preview builds, sends nothing
    pv = client.post(f"{url}/preview", json={}).json()
    assert pv["render_id"] and not env
    # nobody chosen / a new number without agreement
    assert client.post(f"{url}/send-now", json={}).status_code == 422
    bad = client.post(f"{url}/send-now", json={"new_person": {"name": "New", "phone": "9876542222", "agreed": False}})
    assert bad.status_code == 422 and "agreed" in bad.json()["detail"]
    # Ravi + a new number: the new one is saved as a person, both get it once
    r = client.post(f"{url}/send-now", json={"person_ids": [a["id"]],
                                             "new_person": {"name": "Meena", "role": "GM", "phone": "9876542222", "agreed": True}})
    assert r.status_code == 200, r.text
    assert sorted(r.json()["sent"]) == ["Meena", "Ravi"] and r.json()["failed"] == []
    assert sorted(x.to for x in env) == ["919876542222", "919876543210"]
    assert sorted(p["name"] for p in client.get("/api/v1/bi/whatsapp/people").json()) == ["Meena", "Ravi"]
    # the people limit still holds for a new number
    full = client.post(f"{url}/send-now", json={"new_person": {"name": "Third", "phone": "9876543333", "agreed": True}})
    assert full.status_code == 422 and "At most 2" in full.json()["detail"]
    # a snapshot not approved for this company
    assert client.post("/api/v1/bi/whatsapp/templates/job_status/send-now",
                       json={"person_ids": [a["id"]]}).status_code == 404


def test_picture_only_template_sends_no_body_values(monkeypatch):
    from app.core import bi_cloud

    st = get_settings()
    assert bi_cloud.template() == "cargora_bi_snapshot"
    assert len(bi_cloud.body_values("ERP coverage", "4S", "22 Dec", "x")) == 4
    monkeypatch.setattr(st, "whatsapp_bi_template", "cargora_bi_snapshot_image")
    assert bi_cloud.template() == "cargora_bi_snapshot_image"
    assert bi_cloud.body_values("ERP coverage", "4S", "22 Dec", "x") == []


def test_picture_keeps_everything_in_the_chat_band():
    """Content sits between the SAFE top and bottom strips WhatsApp's chat view cuts off."""
    assert bi_snapshots.SAFE * 2 + bi_snapshots.BAND == bi_snapshots.CARD_HEIGHT
    assert round(bi_snapshots.BAND * bi_snapshots.PHONE_SCALE) <= 1500
    page = bi_snapshots.card_html(title="T", tenant_name="Co", period_label="P", tiles=[bi_snapshots.tile("A", 1234)],
                                  panels=[("H", bi_snapshots.bars([("x", 3), ("y", 1)]), "list")], actions=["**1 job** – x"])
    assert 'id="band"' in page and "1,234" in page and "75%" in page and "c.style.zoom" in page


def test_short_template_sends_the_report_and_its_date_only(monkeypatch):
    from app.core import bi_cloud

    monkeypatch.setattr(get_settings(), "whatsapp_bi_template", "cargora_bi_snapshot_short")
    assert bi_cloud.body_values("Job Status", "4S", "As of 23 Dec 2026, 8:00 PM (ERP read)", "long summary") == [
        "Job Status", "23 Dec 2026, 8:00 PM"]
    assert bi_cloud.body_values("ERP coverage", "4S", "22 Dec 2026 (yesterday)", "x") == ["ERP coverage", "22 Dec 2026 (yesterday)"]
