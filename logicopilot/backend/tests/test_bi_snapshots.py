"""WhatsApp BI Snapshots, Batch 2: when a schedule is due (each cycle once, catch-up once), the
snapshot -> sends to its ticked groups, retries, the SaaS Admin's limits and Production Support."""
import json
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core import bi_queue, bi_snapshots, bi_whatsapp
from app.core.config import get_settings
from app.models.bi_whatsapp import BiDestination, BiSchedule, BiSend
from app.models.user import SUPER_ADMIN, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user
from tests.test_bi_whatsapp import FakeRedis

def _sch(**kw):
    base = dict(active=True, timezone="Asia/Kolkata", send_time="09:00", frequency="daily", weekday=None,
                monthday=None, last_period="")
    base.update(kw)
    return SimpleNamespace(**base)


def _utc(y, m, d, hh, mm):
    return datetime(y, m, d, hh, mm, tzinfo=timezone.utc)


def test_due_once_per_cycle_and_catch_up_once():
    s = _sch()
    assert bi_snapshots.is_due(s, _utc(2026, 12, 7, 3, 0)) is None            # 08:30 IST: not yet
    key = bi_snapshots.is_due(s, _utc(2026, 12, 7, 3, 31))                     # 09:01 IST
    assert key == "D2026-12-07"
    s.last_period = key
    assert bi_snapshots.is_due(s, _utc(2026, 12, 7, 10, 0)) is None            # never twice
    assert bi_snapshots.is_due(s, _utc(2026, 12, 8, 12, 0)) == "D2026-12-08"   # missed 09:00: caught up once
    w = _sch(frequency="weekly", weekday=0)
    assert bi_snapshots.is_due(w, _utc(2026, 12, 7, 4, 0)) == "W2026-50"       # Monday
    m = _sch(frequency="monthly", monthday=1)
    assert bi_snapshots.is_due(m, _utc(2026, 12, 1, 4, 0)) == "M2026-12"
    new = _sch()
    bi_snapshots.mark_started_cycle(new, _utc(2026, 12, 7, 6, 0))              # created at 11:30 IST
    assert bi_snapshots.is_due(new, _utc(2026, 12, 7, 7, 0)) is None           # does not fire at once


def test_report_ranges():
    assert bi_snapshots.report_range("daily", date(2026, 12, 7))[:2] == (date(2026, 12, 6), date(2026, 12, 6))
    assert bi_snapshots.report_range("weekly", date(2026, 12, 7))[:2] == (date(2026, 11, 30), date(2026, 12, 6))
    assert bi_snapshots.report_range("monthly", date(2026, 12, 7))[:2] == (date(2026, 11, 1), date(2026, 11, 30))
    d = {"total": 204, "cargora": 47, "hand": 157, "pct": 23}
    assert bi_snapshots.coverage_headline(d) == "Cargora created 47 of 204 jobs in the ERP (23%); 157 were typed by hand."


DATA = {"total": 10, "cargora": 4, "hand": 6, "pct": 40, "hand_pct": 60, "clients_never": 1, "clients_total": 3,
        "reached": 5, "by_branch": [{"name": "MAA", "cargora": 4, "hand": 6, "total": 10}], "by_stream": []}


@pytest.fixture()
def env(monkeypatch, tmp_path):
    r = FakeRedis()
    bi_queue.set_client(r)
    st = get_settings()
    monkeypatch.setattr(st, "whatsapp_worker_secret", "s3cret")
    monkeypatch.setattr(st, "whatsapp_test_groups", "")
    monkeypatch.setattr(st, "uploads_dir", str(tmp_path))
    monkeypatch.setitem(bi_snapshots.TEMPLATES["erp_coverage"], "data", lambda db, t, lo, hi: dict(DATA))
    monkeypatch.setattr(bi_snapshots, "render_png", lambda html_, out: Path(out).write_bytes(b"png") and out)
    yield r
    bi_queue.set_client(None)


def _linked(client, db_session, groups=("Management", "Chennai Ops")):
    t = make_tenant(db_session, name=f"S-{uuid.uuid4().hex[:5]}")
    sa = make_user(db_session, role=SUPER_ADMIN, email=f"sa-{uuid.uuid4().hex[:6]}@x.com")
    assert login(client, sa.email).status_code == 200
    client.put("/api/v1/bi/whatsapp/settings/allowed", json={"tenant_id": t.id, "allowed": True})
    ta = make_user(db_session, role=TENANT_ADMIN, tenant=t, email=f"ta-{uuid.uuid4().hex[:6]}@x.com", full_name="Asha")
    assert login(client, ta.email).status_code == 200
    client.post("/api/v1/bi/whatsapp/connect", json={})
    bi_whatsapp.handle_event(db_session, {"type": "connected", "tenant_id": t.id, "phone": "91"})
    bi_whatsapp.handle_event(db_session, {"type": "groups", "tenant_id": t.id, "groups": [
        {"id": f"{i}@g.us", "name": n, "participants": 3} for i, n in enumerate(groups, 1)]})
    approve(db_session, t.id)
    return t


def approve(db, tenant_id, key="erp_coverage"):
    """The SaaS Admin approved this snapshot for the customer (Snapshot Library)."""
    from app.models.bi_whatsapp import BiLibraryItem

    it = db.query(BiLibraryItem).filter(BiLibraryItem.template_key == key).first()
    if it is None:
        it = BiLibraryItem(template_key=key, name="ERP coverage", status="approved", tenant_ids=[])
        db.add(it)
    it.status = "approved"
    it.tenant_ids = [*(it.tenant_ids or []), tenant_id]
    db.commit()


def test_schedule_sends_only_to_its_ticked_groups_and_never_twice(client, db_session, env):
    t = _linked(client, db_session)
    gs = {g["name"]: g for g in client.get("/api/v1/bi/whatsapp/groups").json()}
    client.put(f"/api/v1/bi/whatsapp/groups/{gs['Management']['id']}", json={"ticked": True})
    # an unticked group cannot be chosen
    r = client.post("/api/v1/bi/whatsapp/schedules", json={"destination_ids": [gs["Chennai Ops"]["id"]]})
    assert r.status_code == 422
    r = client.post("/api/v1/bi/whatsapp/schedules", json={"title": "Daily snapshot", "send_time": "09:00",
                                                           "destination_ids": [gs["Management"]["id"]]})
    assert r.status_code == 200
    sid = r.json()["id"]
    msg = bi_whatsapp.run_schedule(db_session, sid, "D2026-12-07")
    assert msg.startswith("Sent to 1 group(s)")
    [raw] = env.lists[bi_queue.k_send(t.id)]
    job = json.loads(raw)
    assert job["jid"] == "1@g.us" and "Cargora created 4 of 10" in job["caption"]
    assert bi_whatsapp.run_schedule(db_session, sid, "D2026-12-07").startswith("Already sent")
    assert len(env.lists[bi_queue.k_send(t.id)]) == 1
    # preview builds a picture, sends nothing
    p = client.post(f"/api/v1/bi/whatsapp/schedules/{sid}/preview").json()
    assert p["render_id"] and client.get(f"/api/v1/bi/whatsapp/renders/{p['render_id']}").status_code == 200
    assert len(env.lists[bi_queue.k_send(t.id)]) == 1


def test_nothing_sent_without_jobs_and_test_mode(client, db_session, env, monkeypatch):
    t = _linked(client, db_session)
    g = client.get("/api/v1/bi/whatsapp/groups").json()[0]
    client.put(f"/api/v1/bi/whatsapp/groups/{g['id']}", json={"ticked": True})
    sid = client.post("/api/v1/bi/whatsapp/schedules", json={"destination_ids": [g["id"]]}).json()["id"]
    monkeypatch.setattr(get_settings(), "whatsapp_test_groups", "999@g.us")
    assert "test mode" in bi_whatsapp.run_schedule(db_session, sid, "c1")
    monkeypatch.setattr(get_settings(), "whatsapp_test_groups", "")
    monkeypatch.setitem(bi_snapshots.TEMPLATES["erp_coverage"], "data", lambda db, t_, lo, hi: {**DATA, "total": 0})
    assert bi_whatsapp.run_schedule(db_session, sid, "c2").startswith("Nothing to send")
    assert not env.lists.get(bi_queue.k_send(t.id))


def test_failed_send_is_retried_but_not_a_refusal(client, db_session, env):
    t = _linked(client, db_session)
    g = client.get("/api/v1/bi/whatsapp/groups").json()[0]
    client.put(f"/api/v1/bi/whatsapp/groups/{g['id']}", json={"ticked": True})
    sid = client.post("/api/v1/bi/whatsapp/schedules", json={"destination_ids": [g["id"]]}).json()["id"]
    bi_whatsapp.run_schedule(db_session, sid, "c1")
    send_id = json.loads(env.lists[bi_queue.k_send(t.id)].pop())["send_id"]
    bi_whatsapp.handle_event(db_session, {"type": "failed", "send_id": send_id, "error": "timed out"})
    db_session.expire_all()
    s = db_session.get(BiSend, send_id)
    assert s.status == "queued" and s.attempts == 1 and len(env.lists[bi_queue.k_send(t.id)]) == 1
    env.lists[bi_queue.k_send(t.id)].clear()
    bi_whatsapp.handle_event(db_session, {"type": "failed", "send_id": send_id, "error": "Test mode: this group is not on the test list."})
    db_session.expire_all()
    assert db_session.get(BiSend, send_id).status == "failed" and not env.lists[bi_queue.k_send(t.id)]


def test_limits_and_support_overview(client, db_session, env):
    t = _linked(client, db_session, groups=("A", "B"))
    sa = make_user(db_session, role=SUPER_ADMIN, email=f"sa2-{uuid.uuid4().hex[:6]}@x.com")
    assert login(client, sa.email).status_code == 200
    client.put("/api/v1/bi/whatsapp/settings/allowed", json={"tenant_id": t.id, "allowed": True, "max_groups": 1, "max_schedules": 1})
    gs = client.get(f"/api/v1/bi/whatsapp/groups?tenant_id={t.id}").json()
    assert client.put(f"/api/v1/bi/whatsapp/groups/{gs[0]['id']}", json={"ticked": True}).status_code == 200
    r = client.put(f"/api/v1/bi/whatsapp/groups/{gs[1]['id']}", json={"ticked": True})
    assert r.status_code == 409 and "At most 1" in r.json()["detail"]
    body = {"tenant_id": t.id, "destination_ids": [gs[0]["id"]]}
    assert client.post("/api/v1/bi/whatsapp/schedules", json=body).status_code == 200
    assert client.post("/api/v1/bi/whatsapp/schedules", json=body).status_code == 409
    bi_whatsapp.handle_event(db_session, {"type": "logged_out", "tenant_id": t.id, "by": "phone"})
    ov = bi_whatsapp.support_overview(db_session)
    me = next(c for c in ov["customers"] if c["tenant_id"] == t.id)
    assert me["problem"] is True and me["status"] == "logged_out"
    from app.core.support_alerts import _whatsapp_alerts

    assert any("scan the QR again" in txt for _k, txt in _whatsapp_alerts(db_session, datetime.now(timezone.utc)))


def test_schedule_tick_queues_due_once(db_session, env, session_factory, monkeypatch):
    import app.db.session as dbs

    monkeypatch.setattr(dbs, "SessionLocal", session_factory)
    t = make_tenant(db_session, name=f"S-{uuid.uuid4().hex[:5]}")
    sch = BiSchedule(tenant_id=t.id, template="erp_coverage", send_time="00:00", destination_ids=[])
    db_session.add(sch)
    db_session.commit()
    assert bi_queue.schedule_tick() >= 1
    assert bi_queue.schedule_tick() == 0
    assert any(json.loads(x)["schedule_id"] == sch.id for x in env.lists[bi_queue.RENDER])
