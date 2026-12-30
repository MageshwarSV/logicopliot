"""2026-12-05: sales portal phone notifications. The encrypted message really decrypts on the phone side
(RFC 8291) and the VAPID token verifies (RFC 8292); a phone is turned on / tested / off; a meeting booked
for someone else and a lead given to someone else reach that person; the schedule sends each message once
and never to someone without a phone."""
import base64
import json
import os
import struct
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core import sales_push, web_push
from app.core.config import get_settings
from app.models.sales import SalesAppointment, SalesFollowUp, SalesLead, SalesPushLog, SalesPushSubscription
from app.models.user import SALES, SUPER_ADMIN
from tests.conftest import login, make_user


class Phone:
    """A browser's push keys, and the decryption it would do."""

    def __init__(self, n: int = 1):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.secret = os.urandom(16)
        self.endpoint = f"https://fcm.googleapis.com/fcm/send/phone-{n}"

    @property
    def sub(self) -> dict:
        raw = self.key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        return {"endpoint": self.endpoint, "keys": {"p256dh": web_push.b64u(raw), "auth": web_push.b64u(self.secret)}}

    def decrypt(self, body: bytes) -> dict:
        salt, rs, idlen = body[:16], struct.unpack("!I", body[16:20])[0], body[20]
        sender_pub = body[21:21 + idlen]
        assert rs == 4096 and idlen == 65
        receiver = self.key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        shared = self.key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), sender_pub))
        hk = lambda s, k, i, n: HKDF(algorithm=hashes.SHA256(), length=n, salt=s, info=i).derive(k)   # noqa: E731
        ikm = hk(self.secret, shared, b"WebPush: info\x00" + receiver + sender_pub, 32)
        plain = AESGCM(hk(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)).decrypt(
            hk(salt, ikm, b"Content-Encoding: nonce\x00", 12), body[21 + idlen:], None)
        assert plain.endswith(b"\x02")
        return json.loads(plain[:-1])


@pytest.fixture()
def keys(monkeypatch):
    pub, priv = web_push.generate_keys()
    st = get_settings()
    monkeypatch.setattr(st, "sales_push_vapid_public", pub)
    monkeypatch.setattr(st, "sales_push_vapid_private", priv)
    return pub


@pytest.fixture()
def pushes(monkeypatch, keys):
    """The push services: every request is kept; endpoints ending in -gone answer 410."""
    got: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        got.append(req)
        return httpx.Response(410 if str(req.url).endswith("-gone") else 201)

    monkeypatch.setattr(sales_push, "new_client", lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    return got


def test_the_message_decrypts_and_the_vapid_token_verifies(keys):
    phone = Phone()
    got = []
    client = httpx.Client(transport=httpx.MockTransport(lambda r: got.append(r) or httpx.Response(201)))
    st = get_settings()
    code = web_push.send(client, phone.endpoint, phone.sub["keys"]["p256dh"], phone.sub["keys"]["auth"],
                         {"title": "Hi", "body": "Café ₹"}, public_b64=st.sales_push_vapid_public,
                         private_b64=st.sales_push_vapid_private, subject="https://axioralabs.ai")
    assert code == 201
    req = got[0]
    assert req.headers["Content-Encoding"] == "aes128gcm" and req.headers["TTL"] == "86400"
    assert phone.decrypt(req.content) == {"title": "Hi", "body": "Café ₹"}

    auth = req.headers["Authorization"]
    token, k = auth.removeprefix("vapid t=").split(", k=")
    assert k == keys
    head, claims, sig = token.split(".")
    c = json.loads(web_push.b64u_dec(claims))
    assert c["aud"] == "https://fcm.googleapis.com" and c["sub"] == "https://axioralabs.ai" and c["exp"] > datetime.now().timestamp()
    raw = web_push.b64u_dec(sig)
    pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), web_push.b64u_dec(keys))
    pub.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
               f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))       # raises if wrong


def test_turn_on_test_and_off(client, db_session, pushes):
    make_user(db_session, role=SALES, email="visha-push@x.com", full_name="Visha")
    login(client, "visha-push@x.com")
    phone = Phone()
    st = client.get("/api/v1/sales/push", params={"endpoint": phone.endpoint}).json()
    assert st["configured"] and st["public_key"] and not st["this_phone"]

    assert client.post("/api/v1/sales/push", json={"action": "test", "subscription": phone.sub}).status_code == 400
    assert client.post("/api/v1/sales/push", json={"action": "subscribe", "subscription": phone.sub}).json()["on"]
    assert client.post("/api/v1/sales/push", json={"action": "subscribe", "subscription": phone.sub}).status_code == 200
    assert db_session.query(SalesPushSubscription).count() == 1          # same phone twice = one row
    assert client.get("/api/v1/sales/push", params={"endpoint": phone.endpoint}).json()["this_phone"]

    r = client.post("/api/v1/sales/push", json={"action": "test", "subscription": phone.sub})
    assert r.status_code == 200, r.text
    msg = phone.decrypt(pushes[-1].content)
    assert msg["url"] == "/sales/demos" and msg["title"] == "Notifications work"   # opens another page

    client.post("/api/v1/sales/push", json={"action": "unsubscribe", "subscription": phone.sub})
    db_session.expire_all()
    assert db_session.query(SalesPushSubscription).count() == 0


def test_not_set_up_says_so(client, db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "sales_push_vapid_private", "")
    make_user(db_session, role=SALES, email="nokeys@x.com")
    login(client, "nokeys@x.com")
    assert client.get("/api/v1/sales/push").json()["configured"] is False
    assert client.post("/api/v1/sales/push", json={"action": "subscribe", "subscription": Phone().sub}).status_code == 400


def _subscribe(db, user, phone):
    db.add(SalesPushSubscription(user_id=user.id, user_name=user.full_name or "", endpoint=phone.endpoint,
                                 endpoint_hash=sales_push.endpoint_hash(phone.endpoint),
                                 p256dh=phone.sub["keys"]["p256dh"], auth=phone.sub["keys"]["auth"]))
    db.commit()


def test_meeting_booked_and_lead_given_reach_that_person(client, db_session, pushes):
    make_user(db_session, role=SUPER_ADMIN, email="boss-push@x.com", full_name="Founder")
    pandian = make_user(db_session, role=SALES, email="pandian-push@x.com", full_name="Pandian")
    phone = Phone()
    _subscribe(db_session, pandian, phone)
    login(client, "boss-push@x.com")
    lead = client.post("/api/v1/sales/leads", json={"company": "Bay Customs Brokers", "phone": "044 2522 1234 5"}).json()

    at = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    assert client.post(f"/api/v1/sales/leads/{lead['id']}/demos", json={"at": at, "with_id": pandian.id,
                                                                        "place": "Parrys"}).status_code == 200
    msg = phone.decrypt(pushes[-1].content)
    assert msg["title"] == "Demo booked for you" and "Bay Customs Brokers" in msg["body"]
    assert msg["url"] == f"/sales/lead/{lead['id']}"

    client.patch(f"/api/v1/sales/leads/{lead['id']}", json={"owner_id": pandian.id})
    msg = phone.decrypt(pushes[-1].content)
    assert msg["title"] == "A lead for you" and "Founder gave you" in msg["body"]
    n = len(pushes)
    client.patch(f"/api/v1/sales/leads/{lead['id']}", json={"notes": "x"})        # owner unchanged: nothing
    assert len(pushes) == n


def test_the_schedule_sends_once_and_only_to_people_with_a_phone(db_session, pushes):
    visha = make_user(db_session, role=SALES, email="visha-sched@x.com", full_name="Visha")
    nophone = make_user(db_session, role=SALES, email="nophone@x.com", full_name="No Phone")
    gone = make_user(db_session, role=SALES, email="gone@x.com", full_name="Gone")
    phone = Phone()
    _subscribe(db_session, visha, phone)
    old = Phone(9)
    old.endpoint += "-gone"
    _subscribe(db_session, gone, old)

    now = datetime(2026, 12, 7, 4, 0, tzinfo=timezone.utc)          # 09:30 IST
    due = SalesLead(company="Sri Murugan Clearing", owner_id=visha.id, stage="discussion")
    late = SalesLead(company="Old Lead", owner_id=visha.id, stage="discussion")
    theirs = SalesLead(company="Not Sent", owner_id=nophone.id, stage="discussion")
    gone_lead = SalesLead(company="Gone Lead", owner_id=gone.id, stage="discussion")
    db_session.add_all([due, late, theirs, gone_lead])
    db_session.flush()
    db_session.add_all([
        SalesFollowUp(lead_id=due.id, kind="call", due_at=now - timedelta(minutes=2), owner_id=visha.id, note="asked for rates"),
        SalesFollowUp(lead_id=late.id, kind="call", due_at=now - timedelta(days=2), owner_id=visha.id),
        SalesFollowUp(lead_id=theirs.id, kind="call", due_at=now - timedelta(minutes=1), owner_id=nophone.id),
        SalesFollowUp(lead_id=gone_lead.id, kind="call", due_at=now - timedelta(days=1), owner_id=gone.id),
    ])
    db_session.add(SalesAppointment(lead_id=late.id, at=now + timedelta(minutes=20), with_id=visha.id, place="Parrys"))
    db_session.commit()

    sent = sales_push.check_once(db_session, now)
    msgs = [phone.decrypt(r.content) for r in pushes if str(r.url) == phone.endpoint]
    titles = sorted(m["title"] for m in msgs)
    assert titles == ["1 demo today", "Call due now", "Demo in 20 minutes", "Good morning - your day"]
    digest = next(m for m in msgs if m["tag"] == "digest")
    assert "2 follow-ups due (1 late)" in digest["body"]
    assert all(m["badge"] == 2 for m in msgs)          # her two follow-ups due (one late)
    assert sent == 4
    assert not any("Not Sent" in json.dumps(m) for m in msgs)
    db_session.expire_all()
    assert db_session.query(SalesPushSubscription).filter_by(user_id=gone.id).count() == 0   # 410: forgotten
    assert not db_session.query(SalesPushLog).filter(SalesPushLog.ref_key.like(f"%{nophone.id}%")).count()

    n = len(pushes)
    assert sales_push.check_once(db_session, now + timedelta(minutes=5)) == 0       # nothing twice
    assert len(pushes) == n


def test_before_nine_no_morning_summary(db_session, pushes):
    visha = make_user(db_session, role=SALES, email="early@x.com")
    phone = Phone()
    _subscribe(db_session, visha, phone)
    later = SalesLead(company="Later", owner_id=visha.id, stage="discussion")
    db_session.add(later)
    db_session.flush()
    db_session.add(SalesFollowUp(lead_id=later.id, kind="call", owner_id=visha.id,
                                 due_at=datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)))
    db_session.commit()
    assert sales_push.check_once(db_session, datetime(2026, 12, 7, 2, 0, tzinfo=timezone.utc)) == 0   # 07:30 IST
    assert sales_push.check_once(db_session, datetime(2026, 12, 7, 3, 31, tzinfo=timezone.utc)) == 1  # 09:01 IST


def test_support_phone_app_gets_the_sales_reminders_without_web_push_keys(client, db_session, monkeypatch):
    """2026-12-21: a sales login in the Cargora Support phone app gets their own reminders through the
    app's Expo push - also with no web-push keys - and never the desk's "every support phone" alerts."""
    from app.core import support_app
    from app.models.support_app import SupportDevice
    from app.models.user import SUPPORT

    monkeypatch.setattr(get_settings(), "sales_push_vapid_private", "")
    sent: list[list[dict]] = []
    monkeypatch.setattr(support_app, "_post", lambda msgs: (sent.append(msgs), [{"status": "ok"} for _ in msgs])[1])
    seller = make_user(db_session, role=SALES, email="app-seller@x.com", full_name="Kavi")
    desk = make_user(db_session, role=SUPPORT, email="app-desk@x.com", full_name="Desk")
    login(client, "app-seller@x.com")
    r = client.post("/api/v1/support/app/devices", json={"token": "ExponentPushToken[seller]", "platform": "android"})
    assert r.status_code == 200, r.text
    db_session.add(SupportDevice(user_id=desk.id, push_token="ExponentPushToken[desk]"))
    lead = SalesLead(company="Sri Murugan Clearing", owner_id=seller.id, stage="discussion")
    db_session.add(lead)
    db_session.flush()
    now = datetime(2026, 12, 7, 4, 0, tzinfo=timezone.utc)
    db_session.add(SalesFollowUp(lead_id=lead.id, kind="call", due_at=now - timedelta(minutes=2), owner_id=seller.id))
    db_session.commit()

    assert sales_push.check_once(db_session, now) == 2                      # morning summary + call due now
    msgs = [m for batch in sent for m in batch]
    assert {m["to"] for m in msgs} == {"ExponentPushToken[seller]"}
    due = next(m for m in msgs if m["title"] == "Call due now")
    assert due["data"] == {"sales_url": f"/sales/lead/{lead.id}"}

    sent.clear()
    support_app.send_push(db_session, "ERP failed", "JOB-1")               # the desk's alert to every support phone
    assert {m["to"] for batch in sent for m in batch} == {"ExponentPushToken[desk]"}


def test_visiting_card_is_read_not_saved(client, db_session, monkeypatch):
    from app.core import sales_card

    make_user(db_session, role=SALES, email="card@x.com", full_name="Kavi")
    login(client, "card@x.com")
    monkeypatch.setattr(sales_card, "read_card", lambda data, mime: sales_card.clean(
        {"company": "Sri Murugan Clearing", "phone": "+91 98400 12345", "email": "not-an-email", "city": "Chennai"}))
    r = client.post("/api/v1/sales/leads/read-card", files={"file": ("card.jpg", b"jpeg", "image/jpeg")})
    assert r.status_code == 200, r.text
    f = r.json()["fields"]
    assert (f["company"], f["phone"], f["email"], f["city"]) == ("Sri Murugan Clearing", "9840012345", "", "Chennai")
    assert db_session.query(SalesLead).count() == 0

    monkeypatch.setattr(sales_card, "read_card", lambda data, mime: sales_card.clean({}))
    r = client.post("/api/v1/sales/leads/read-card", files={"file": ("card.jpg", b"jpeg", "image/jpeg")})
    assert r.status_code == 400


def test_demo_reminders_at_nine_in_one_message_and_an_hour_before(db_session, pushes):
    giver, booker = make_user(db_session, role=SALES, email="giver@x.com"), make_user(db_session, role=SALES, email="booker@x.com")
    phones = [Phone(1), Phone(2)]
    for u, p in zip((giver, booker), phones):
        _subscribe(db_session, u, p)
    sun, moon = SalesLead(company="Sun Cargo", stage="demo_scheduled"), SalesLead(company="Moon Cargo", stage="demo_scheduled")
    db_session.add_all([sun, moon])
    db_session.flush()
    at = datetime(2026, 12, 8, 9, 30, tzinfo=timezone.utc)                             # Tuesday 3:00 PM IST
    a = SalesAppointment(lead_id=sun.id, at=at, with_id=giver.id, with_name="Giver", booked_by_id=booker.id, place="https://meet.google.com/abc")
    b = SalesAppointment(lead_id=moon.id, at=at + timedelta(hours=2), with_id=giver.id, demo_type="in_person")
    db_session.add_all([a, b])
    db_session.commit()

    def run(now):
        n = len(pushes)
        sales_push.check_once(db_session, now)
        out = []
        for r in pushes[n:]:
            p = next(x for x in phones if x.endpoint == str(r.url))
            m = p.decrypt(r.content)
            assert m["url"] == "/sales/demo"
            out.append((phones.index(p), m["title"], m["body"]))
        return sorted(out)
    assert run(at - timedelta(hours=21)) == [] == run(at - timedelta(hours=7))         # the evening before; 8 AM
    assert run(at - timedelta(hours=6)) == [                                           # 9 AM: all of the day in one
        (0, "2 demos today", "3:00 PM Sun Cargo (online)\n5:00 PM Moon Cargo (at their office)"),
        (1, "1 demo today", "3:00 PM Sun Cargo (online), by Giver")]
    assert run(at - timedelta(minutes=90)) == []
    assert run(at - timedelta(minutes=60)) == [
        (0, "Demo in 1 hour", "3:00 PM Sun Cargo (online). Please be available."),
        (1, "Demo in 1 hour", "3:00 PM Sun Cargo (online), by Giver. Please be available.")]
    assert run(at - timedelta(minutes=10)) == []
    b.status = "cancelled"
    a.at = at + timedelta(days=1)                                                      # moved: reminded again
    db_session.commit()
    assert run(at + timedelta(hours=1)) == []
    assert [x[1] for x in run(at + timedelta(hours=18))] == ["1 demo today", "1 demo today"]
    assert [x[1] for x in run(at + timedelta(hours=23))] == ["Demo in 1 hour", "Demo in 1 hour"]
