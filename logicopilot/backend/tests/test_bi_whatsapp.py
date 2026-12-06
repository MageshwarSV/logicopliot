"""WhatsApp BI Snapshots, Batch 1: the SaaS Admin's switch, connect / groups / test send rules,
the worker's events, and the worker-only session API (encrypted at rest)."""
import json
import uuid

import pytest

from app.core import bi_queue
from app.core.config import get_settings
from app.models.bi_whatsapp import BiChannel, BiDestination, BiSend
from app.models.user import SUPER_ADMIN, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user


class FakeRedis:
    """Just the Redis commands bi_queue uses."""

    def __init__(self):
        self.sets, self.lists, self.hashes, self.strs = {}, {}, {}, {}

    def ping(self): return True
    def sadd(self, k, v): self.sets.setdefault(k, set()).add(v)
    def srem(self, k, v): self.sets.setdefault(k, set()).discard(v)
    def lpush(self, k, v): self.lists.setdefault(k, []).insert(0, v)
    def llen(self, k): return len(self.lists.get(k, []))
    def hgetall(self, k): return dict(self.hashes.get(k, {}))
    def get(self, k): return self.strs.get(k)

    def rpoplpush(self, src, dst):
        lst = self.lists.get(src) or []
        if not lst:
            return None
        v = lst.pop()
        self.lists.setdefault(dst, []).insert(0, v)
        return v

    def brpoplpush(self, src, dst, timeout=0): return self.rpoplpush(src, dst)

    def lrem(self, k, n, v):
        if v in self.lists.get(k, []):
            self.lists[k].remove(v)


@pytest.fixture()
def fake(monkeypatch, tmp_path):
    r = FakeRedis()
    bi_queue.set_client(r)
    st = get_settings()
    monkeypatch.setattr(st, "whatsapp_worker_secret", "s3cret")
    monkeypatch.setattr(st, "whatsapp_test_groups", "")
    monkeypatch.setattr(st, "uploads_dir", str(tmp_path))
    yield r
    bi_queue.set_client(None)


def _setup(client, db_session, *, role=TENANT_ADMIN):
    t = make_tenant(db_session, name=f"W-{uuid.uuid4().hex[:5]}")
    u = make_user(db_session, role=role, tenant=t if role == TENANT_ADMIN else None,
                  email=f"{role}-{uuid.uuid4().hex[:6]}@x.com", full_name="Asha")
    assert login(client, u.email).status_code == 200
    return t


def _allow(client, db_session, t):
    sa = make_user(db_session, role=SUPER_ADMIN, email=f"sa-{uuid.uuid4().hex[:6]}@x.com")
    assert login(client, sa.email).status_code == 200
    r = client.put("/api/v1/bi/whatsapp/settings/allowed", json={"tenant_id": t.id, "allowed": True})
    assert r.status_code == 200 and r.json()["allowed"] is True


def _event(db_session, ev):
    from app.core import bi_whatsapp

    bi_whatsapp.handle_event(db_session, ev)


def test_off_by_default_and_only_the_saas_admin_allows(client, db_session, fake):
    t = _setup(client, db_session)
    s = client.get("/api/v1/bi/whatsapp/settings").json()
    assert s["allowed"] is False and s["status"] == "off" and s["ready"] is True
    assert client.post("/api/v1/bi/whatsapp/connect", json={}).status_code == 409
    assert client.put("/api/v1/bi/whatsapp/settings/allowed",
                      json={"tenant_id": t.id, "allowed": True}).status_code == 403


def test_connect_links_groups_and_test_send_only_to_ticked(client, db_session, fake):
    t = _setup(client, db_session)
    _allow(client, db_session, t)
    r = client.post("/api/v1/bi/whatsapp/connect", json={"tenant_id": t.id})
    assert r.status_code == 200 and r.json()["status"] == "starting"
    assert t.id in fake.sets[bi_queue.TENANTS]
    _event(db_session, {"type": "connected", "tenant_id": t.id, "phone": "919800000000", "name": "4S Ops"})
    _event(db_session, {"type": "groups", "tenant_id": t.id, "groups": [
        {"id": "111@g.us", "name": "Management", "participants": 5},
        {"id": "222@g.us", "name": "Chennai Ops", "participants": 18},
        {"id": "333@s.whatsapp.net", "name": "a person, not a group"}]})
    groups = client.get(f"/api/v1/bi/whatsapp/groups?tenant_id={t.id}").json()
    assert [g["name"] for g in groups] == ["Chennai Ops", "Management"]
    # nothing ticked -> refused
    assert client.post("/api/v1/bi/whatsapp/send-test", json={"tenant_id": t.id}).status_code == 409
    mg = next(g for g in groups if g["name"] == "Management")
    assert client.put(f"/api/v1/bi/whatsapp/groups/{mg['id']}", json={"ticked": True}).json()["ticked"] is True
    r = client.post("/api/v1/bi/whatsapp/send-test", json={"tenant_id": t.id})
    assert r.status_code == 200 and r.json()["queued"] == 1
    [raw] = fake.lists[bi_queue.k_send(t.id)]
    job = json.loads(raw)
    assert job["jid"] == "111@g.us" and job["render_id"]
    # the worker reports back; a re-sync that drops the group keeps its tick but never sends to it
    _event(db_session, {"type": "sent", "send_id": job["send_id"], "message_id": "ABC"})
    _event(db_session, {"type": "delivered", "send_id": job["send_id"]})
    db_session.expire_all()
    assert db_session.get(BiSend, job["send_id"]).status == "delivered"
    _event(db_session, {"type": "groups", "tenant_id": t.id, "groups": [{"id": "222@g.us", "name": "Chennai Ops"}]})
    db_session.expire_all()
    gone = db_session.query(BiDestination).filter(BiDestination.external_id == "111@g.us").one()
    assert gone.ticked is True and gone.present is False
    assert client.post("/api/v1/bi/whatsapp/send-test", json={"tenant_id": t.id}).status_code == 409


def test_test_mode_and_daily_cap(client, db_session, fake, monkeypatch):
    t = _setup(client, db_session)
    _allow(client, db_session, t)
    client.post("/api/v1/bi/whatsapp/connect", json={"tenant_id": t.id})
    _event(db_session, {"type": "connected", "tenant_id": t.id, "phone": "91"})
    _event(db_session, {"type": "groups", "tenant_id": t.id, "groups": [{"id": "111@g.us", "name": "Real customers"}]})
    d = db_session.query(BiDestination).filter(BiDestination.tenant_id == t.id).one()
    d.ticked = True
    db_session.commit()
    monkeypatch.setattr(get_settings(), "whatsapp_test_groups", "999@g.us")
    r = client.post("/api/v1/bi/whatsapp/send-test", json={"tenant_id": t.id})
    assert r.status_code == 409 and "Test mode" in r.json()["detail"]
    monkeypatch.setattr(get_settings(), "whatsapp_test_groups", "")
    client.put("/api/v1/bi/whatsapp/settings/allowed", json={"tenant_id": t.id, "allowed": True, "daily_cap": 1})
    assert client.post("/api/v1/bi/whatsapp/send-test", json={"tenant_id": t.id}).status_code == 200
    r = client.post("/api/v1/bi/whatsapp/send-test", json={"tenant_id": t.id})
    assert r.status_code == 409 and "limit" in r.json()["detail"]


def test_logout_from_phone_and_switch_off(client, db_session, fake):
    t = _setup(client, db_session)
    _allow(client, db_session, t)
    client.post("/api/v1/bi/whatsapp/connect", json={"tenant_id": t.id})
    _event(db_session, {"type": "connected", "tenant_id": t.id, "phone": "91"})
    _event(db_session, {"type": "logged_out", "tenant_id": t.id, "by": "phone"})
    db_session.expire_all()
    ch = db_session.query(BiChannel).filter(BiChannel.tenant_id == t.id).one()
    assert ch.status == "logged_out" and ch.session_enc is None and "scan" in ch.last_error
    assert t.id not in fake.sets[bi_queue.TENANTS]


def test_worker_session_api_needs_the_secret_and_stores_encrypted(client, db_session, fake):
    t = make_tenant(db_session, name=f"W-{uuid.uuid4().hex[:5]}")
    url = f"/api/v1/internal/wa/session/{t.id}"
    assert client.get(url).status_code == 401
    assert client.get(url, headers={"X-WA-Worker-Secret": "wrong"}).status_code == 401
    h = {"X-WA-Worker-Secret": "s3cret"}
    assert client.put(url, json={"state": '{"creds":{"me":"x"}}'}, headers=h).status_code == 200
    db_session.expire_all()
    ch = db_session.query(BiChannel).filter(BiChannel.tenant_id == t.id).one()
    assert ch.session_enc and "creds" not in ch.session_enc              # encrypted at rest
    assert client.get(url, headers=h).json()["state"] == '{"creds":{"me":"x"}}'
    assert client.delete(url, headers=h).status_code == 200
    assert client.get(url, headers=h).json()["state"] is None


def test_events_queue_is_durable(db_session, fake):
    fake.lists[bi_queue.EVENTS_PROCESSING] = [json.dumps({"type": "error", "tenant_id": "x", "error": "boom"})]
    assert bi_queue.requeue_orphans() == 1
    assert fake.llen(bi_queue.EVENTS) == 1
