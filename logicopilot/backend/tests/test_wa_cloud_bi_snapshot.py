"""A BI Snapshot through the WhatsApp Cloud API: picture upload, the template's header + body, the
test-number refusal before any upload, no data = nothing sent, dedupe, and Meta's errors.
Meta is faked with httpx.MockTransport and the picture is not rendered - nothing leaves the machine."""
import json
from types import SimpleNamespace

import httpx
import pytest

from app.core import bi_cloud, bi_snapshots, wa_cloud
from app.core.config import get_settings
from app.models.wa_cloud import WaCloudMessage
from tests.conftest import make_tenant

TEST_NUMBER = "+91 98400 00001"


@pytest.fixture()
def cfg(monkeypatch):
    st = get_settings()
    for k, v in {"whatsapp_access_token": "access-token-for-tests", "whatsapp_phone_number_id": "111222",
                 "whatsapp_graph_api_version": "v27.0", "whatsapp_cloud_live": False,
                 "whatsapp_test_recipients": TEST_NUMBER}.items():
        monkeypatch.setattr(st, k, v)
    return st


@pytest.fixture()
def png(tmp_path):
    p = tmp_path / "snap.png"
    p.write_bytes(b"\x89PNG\r\n\x1a\nfake")
    return p


def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def _meta(calls, *, upload=None, send=None):
    """Fake Meta: /media gives a media id, /messages a wamid - or the error given."""
    def handler(req: httpx.Request):
        calls.append(req)
        if req.url.path.endswith("/media"):
            return upload or httpx.Response(200, json={"id": "media-1"})
        return send or httpx.Response(200, json={"messages": [{"id": f"wamid.{len(calls)}"}]})
    return handler


def test_clean_param_one_line_within_limits():
    v = wa_cloud.clean_param("Cargora created 5 of 9\n\njobs\t\t in    the ERP", 300)
    assert v == "Cargora created 5 of 9 jobs in the ERP"
    long = wa_cloud.clean_param("word " * 200, 60)
    assert len(long) <= 60 and long.endswith("…") and "\n" not in long
    assert wa_cloud.clean_param("  ") == "-"


def test_upload_then_template_with_image_header_and_body(db_session, cfg, png):
    calls = []
    msg = wa_cloud.send_image_template(db_session, to=TEST_NUMBER, template="cargora_bi_snapshot", image_path=png,
                                       body_values=["ERP coverage", "4S\nLogistics", "22 Dec 2026", "Cargora created 5 of 9"],
                                       tenant_id="t1", purpose="bi_snapshot", dedupe_key="k1",
                                       client=_client(_meta(calls)), sleep=lambda s: None)
    assert msg.status == "accepted" and msg.wamid
    up, sent = calls
    assert up.url.path == "/v27.0/111222/media" and up.method == "POST"
    assert b'name="messaging_product"' in up.content and b"image/png" in up.content
    body = json.loads(sent.content)
    tpl = body["template"]
    assert body["to"] == "919840000001" and tpl["name"] == "cargora_bi_snapshot"
    header, main = tpl["components"]
    assert header == {"type": "header", "parameters": [{"type": "image", "image": {"id": "media-1"}}]}
    assert [p["text"] for p in main["parameters"]] == ["ERP coverage", "4S Logistics", "22 Dec 2026", "Cargora created 5 of 9"]
    assert msg.tenant_id == "t1" and msg.purpose == "bi_snapshot"


def test_test_mode_refuses_other_numbers_before_any_upload(db_session, cfg, png):
    calls = []
    with pytest.raises(wa_cloud.WaCloudBlocked):
        wa_cloud.send_image_template(db_session, to="+91 99999 88888", template="x", image_path=png,
                                     body_values=["a"], client=_client(_meta(calls)))
    assert calls == [] and db_session.query(WaCloudMessage).count() == 0


def test_dedupe_sends_once(db_session, cfg, png):
    calls = []
    kw = dict(to=TEST_NUMBER, template="x", image_path=png, body_values=["a"], dedupe_key="same",
              client=_client(_meta(calls)), sleep=lambda s: None)
    first = wa_cloud.send_image_template(db_session, **kw)
    second = wa_cloud.send_image_template(db_session, **kw)
    assert first.id == second.id and len(calls) == 2          # one upload + one send, nothing the second time


def test_meta_upload_error_is_recorded_and_nothing_sent(db_session, cfg, png):
    calls = []
    bad = httpx.Response(400, json={"error": {"code": 131053, "message": "Media upload error"}})
    msg = wa_cloud.send_image_template(db_session, to=TEST_NUMBER, template="x", image_path=png, body_values=["a"],
                                       dedupe_key="k", client=_client(_meta(calls, upload=bad)), sleep=lambda s: None)
    assert msg.status == "failed" and msg.error_code == "131053" and "upload" in msg.error_title.lower()
    assert len(calls) == 1 and msg.dedupe_key is None       # a later run may try again


def test_meta_send_error_is_recorded(db_session, cfg, png):
    calls = []
    bad = httpx.Response(400, json={"error": {"code": 132001, "message": "Template name does not exist in the translation"}})
    msg = wa_cloud.send_image_template(db_session, to=TEST_NUMBER, template="x", image_path=png, body_values=["a"],
                                       client=_client(_meta(calls, send=bad)), sleep=lambda s: None)
    assert msg.status == "failed" and msg.error_code == "132001" and len(calls) == 2


def test_no_data_means_no_picture_and_nothing_to_send(db_session, monkeypatch):
    t = make_tenant(db_session, name="BI Co")
    monkeypatch.setattr(bi_snapshots, "coverage_data", lambda *a, **k: {"total": 0})
    monkeypatch.setitem(bi_snapshots.TEMPLATES["erp_coverage"], "data", lambda *a, **k: {"total": 0, "cargora": 0})
    monkeypatch.setattr(bi_snapshots, "render_png", lambda *a, **k: pytest.fail("no picture without data"))
    snap = bi_cloud.make(db_session, tenant=t)
    assert not snap.has_data and snap.values == []


def test_snapshot_values_come_from_the_numbers(db_session, monkeypatch, tmp_path):
    t = make_tenant(db_session, name="BI Co")
    d = {"total": 9, "cargora": 5, "hand": 4, "pct": 56, "hand_pct": 44, "clients_never": 1, "clients_total": 3,
         "reached": 6, "by_branch": [], "by_stream": []}
    monkeypatch.setitem(bi_snapshots.TEMPLATES["erp_coverage"], "data", lambda *a, **k: d)
    monkeypatch.setattr(bi_snapshots, "render_png", lambda page, out: out.write_bytes(b"png") or out)
    monkeypatch.setattr(get_settings(), "uploads_dir", str(tmp_path))
    snap = bi_cloud.make(db_session, tenant=t)
    assert snap.has_data and snap.numbers["total"] == 9
    assert snap.values[1] == "BI Co" and "5 of 9" in snap.values[3]
    assert all("\n" not in v for v in snap.values)
    assert bi_cloud.dedupe_key(snap, TEST_NUMBER).endswith(":919840000001")
    assert bi_cloud.dedupe_key(snap, TEST_NUMBER, again=1) != bi_cloud.dedupe_key(snap, TEST_NUMBER)
