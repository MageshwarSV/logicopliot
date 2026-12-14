"""WhatsApp Cloud API: connection check, webhook handshake + signature, idempotent status updates
with pricing, and template sends with retries and the test-number safety. Meta is faked with
httpx.MockTransport - nothing leaves the machine."""
import hashlib
import hmac
import json

import httpx
import pytest

from app.core import wa_cloud
from app.core.config import get_settings
from app.models.user import SUPER_ADMIN, TENANT_ADMIN
from app.models.wa_cloud import WaCloudMessage, WaCloudStatusEvent
from tests.conftest import login, make_tenant, make_user

SECRET = "app-secret-for-tests"
VERIFY = "verify-token-for-tests"
TOKEN = "access-token-for-tests"


@pytest.fixture()
def cfg(monkeypatch):
    st = get_settings()
    for k, v in {"whatsapp_access_token": TOKEN, "whatsapp_phone_number_id": "111222",
                 "whatsapp_app_secret": SECRET, "whatsapp_webhook_verify_token": VERIFY,
                 "whatsapp_graph_api_version": "v27.0", "whatsapp_cloud_live": False,
                 "whatsapp_test_recipients": "+91 98400 00001"}.items():
        monkeypatch.setattr(st, k, v)
    return st


def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def _signed(body: dict) -> tuple[bytes, str]:
    raw = json.dumps(body).encode()
    return raw, "sha256=" + hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest()


def _status_body(wamid, status, ts="1765700000", pricing=None, errors=None):
    st = {"id": wamid, "status": status, "timestamp": ts, "recipient_id": "919840000001"}
    if pricing:
        st["pricing"] = pricing
    if errors:
        st["errors"] = errors
    return {"object": "whatsapp_business_account",
            "entry": [{"id": "waba", "changes": [{"field": "messages", "value": {"statuses": [st]}}]}]}


# --- connection check -----------------------------------------------------------------------

def test_status_not_set_up(monkeypatch):
    monkeypatch.setattr(get_settings(), "whatsapp_access_token", "")
    assert wa_cloud.connection_status()["configured"] is False


def test_status_shows_only_name_number_and_quality(cfg):
    seen = {}

    def handler(req):
        seen["url"], seen["auth"] = str(req.url), req.headers["authorization"]
        return httpx.Response(200, json={"id": "111222", "verified_name": "Cargora AI",
                                         "display_phone_number": "+91 99442 72404",
                                         "quality_rating": "GREEN", "status": "CONNECTED"})

    out = wa_cloud.connection_status(_client(handler))
    assert "/v27.0/111222" in seen["url"] and seen["auth"] == f"Bearer {TOKEN}"
    assert out["connected"] and out["display_name"] == "Cargora AI" and out["quality"] == "GREEN"
    assert TOKEN not in json.dumps(out) and "111222" not in json.dumps(out)


def test_status_error_is_reported_without_token(cfg):
    out = wa_cloud.connection_status(_client(lambda r: httpx.Response(
        401, json={"error": {"message": "Invalid OAuth access token", "code": 190}})))
    assert out["connected"] is False and "190" in out["error"] and TOKEN not in out["error"]


# --- webhook --------------------------------------------------------------------------------

def test_webhook_handshake(client, cfg):
    ok = client.get("/api/v1/whatsapp/cloud/webhook",
                    params={"hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "12345"})
    assert ok.status_code == 200 and ok.text == "12345"
    bad = client.get("/api/v1/whatsapp/cloud/webhook",
                     params={"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "1"})
    assert bad.status_code == 403


def test_webhook_rejects_bad_signature_and_needs_no_browser_header(client, cfg):
    raw, sig = _signed(_status_body("wamid.X", "sent"))
    assert client.post("/api/v1/whatsapp/cloud/webhook", content=raw,
                       headers={"X-Hub-Signature-256": "sha256=00"}).status_code == 401
    assert client.post("/api/v1/whatsapp/cloud/webhook", content=raw,
                       headers={"X-Hub-Signature-256": sig}).status_code == 200


def test_statuses_are_idempotent_and_carry_pricing(client, db_session, cfg):
    t = make_tenant(db_session, name="WA Co")
    db_session.add(WaCloudMessage(tenant_id=t.id, to_phone="919840000001", template_name="x",
                                  wamid="wamid.A", status="accepted"))
    db_session.commit()
    pricing = {"billable": True, "pricing_model": "PMP", "category": "utility", "type": "regular"}
    for body in (_status_body("wamid.A", "sent", "100", pricing),
                 _status_body("wamid.A", "sent", "100", pricing),        # Meta's retry: same event
                 _status_body("wamid.A", "read", "300"),
                 _status_body("wamid.A", "delivered", "200")):           # late: must not go backwards
        raw, sig = _signed(body)
        assert client.post("/api/v1/whatsapp/cloud/webhook", content=raw,
                           headers={"X-Hub-Signature-256": sig}).status_code == 200
    db_session.expire_all()
    m = db_session.query(WaCloudMessage).filter_by(wamid="wamid.A").one()
    assert m.status == "read" and m.billable is True and m.pricing_category == "utility"
    events = db_session.query(WaCloudStatusEvent).filter_by(wamid="wamid.A").all()
    assert len(events) == 3 and all(e.tenant_id == t.id for e in events)


def test_failed_status_records_error_and_late_sent_does_not_undo_it(db_session, cfg):
    db_session.add(WaCloudMessage(to_phone="919840000001", template_name="x", wamid="wamid.F", status="accepted"))
    db_session.commit()
    wa_cloud.process_webhook(db_session, _status_body("wamid.F", "failed", "200",
                                                      errors=[{"code": 131026, "title": "Message undeliverable"}]))
    wa_cloud.process_webhook(db_session, _status_body("wamid.F", "sent", "100"))
    m = db_session.query(WaCloudMessage).filter_by(wamid="wamid.F").one()
    assert m.status == "failed" and m.error_code == "131026"


# --- sending --------------------------------------------------------------------------------

def test_send_refuses_numbers_outside_the_test_list(db_session, cfg):
    with pytest.raises(wa_cloud.WaCloudBlocked):
        wa_cloud.send_template(db_session, to="+91 90000 00000", template="hello_world",
                               client=_client(lambda r: pytest.fail("must not call Meta")))
    assert db_session.query(WaCloudMessage).count() == 0


def test_send_retries_rate_limit_then_succeeds(db_session, cfg):
    calls, waits = [], []

    def handler(req):
        calls.append(json.loads(req.content))
        if len(calls) == 1:
            return httpx.Response(400, json={"error": {"message": "Rate limit hit", "code": 130429}})
        if len(calls) == 2:
            return httpx.Response(503, json={"error": {"message": "Unavailable", "code": 133004}},
                                  headers={"Retry-After": "7"})
        return httpx.Response(200, json={"messages": [{"id": "wamid.OK", "message_status": "accepted"}]})

    m = wa_cloud.send_template(db_session, to="919840000001", template="hello_world", language="en_US",
                               tenant_id="t1", client=_client(handler), sleep=waits.append)
    assert m.status == "accepted" and m.wamid == "wamid.OK" and m.attempts == 3
    assert waits == [10.0, 7.0]
    assert calls[0]["template"] == {"name": "hello_world", "language": {"code": "en_US"}}
    assert calls[0]["to"] == "919840000001" and calls[0]["type"] == "template"


def test_send_does_not_retry_a_permanent_error(db_session, cfg):
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(400, json={"error": {"message": "Template name does not exist", "code": 132001}})

    m = wa_cloud.send_template(db_session, to="919840000001", template="nope", client=_client(handler),
                               sleep=lambda s: None)
    assert m.status == "failed" and m.error_code == "132001" and len(calls) == 1


def test_send_gives_up_after_max_attempts_and_dedupes(db_session, cfg):
    calls = []

    def handler(req):
        calls.append(1)
        raise httpx.ConnectError("down")

    m = wa_cloud.send_template(db_session, to="919840000001", template="t", dedupe_key="k1",
                               client=_client(handler), sleep=lambda s: None)
    assert m.status == "failed" and len(calls) == wa_cloud.MAX_ATTEMPTS
    again = wa_cloud.send_template(db_session, to="919840000001", template="t", dedupe_key="k1",
                                   client=_client(lambda r: pytest.fail("must not resend")))
    assert again.id == m.id


def test_admin_endpoints_are_super_admin_only(client, db_session, cfg):
    t = make_tenant(db_session, name="WA T")
    u = make_user(db_session, role=TENANT_ADMIN, tenant=t, email="ta-wa@x.com")
    assert login(client, u.email).status_code == 200
    h = {"X-Requested-With": "XMLHttpRequest"}
    assert client.get("/api/v1/whatsapp/cloud/status").status_code == 403
    assert client.post("/api/v1/whatsapp/cloud/test-send", json={"to": "919840000001"}, headers=h).status_code == 403
    sa = make_user(db_session, role=SUPER_ADMIN, email="sa-wa@x.com")
    assert login(client, sa.email).status_code == 200
    r = client.post("/api/v1/whatsapp/cloud/test-send", json={"to": "919999999999"}, headers=h)
    assert r.status_code == 400 and "Test mode" in r.json()["detail"]


def test_failed_send_keeps_metas_details(db_session, cfg):
    def handler(req):
        return httpx.Response(400, json={"error": {"message": "(#131030) Recipient not in allowed list",
                                                   "code": 131030,
                                                   "error_data": {"details": "Add the number in API Setup"}}})

    m = wa_cloud.send_template(db_session, to="919840000001", template="hello_world", client=_client(handler),
                               sleep=lambda s: None)
    assert m.status == "failed" and "Add the number in API Setup" in m.error_title


def test_cli_send_prints_after_failure(db_session, cfg, monkeypatch, capsys):
    import app.db.session as session_mod

    monkeypatch.setattr(session_mod, "SessionLocal", lambda: db_session)
    monkeypatch.setattr(wa_cloud, "send_template", lambda db, **kw: WaCloudMessage(
        to_phone="919840000001", template_name="hello_world", status="failed", attempts=1,
        error_code="131032", error_title="Invalid Test Phone Number"))
    assert wa_cloud.main(["send", "919840000001"]) == 1
    assert "failed to …0001 after 1 attempt(s)" in capsys.readouterr().out
