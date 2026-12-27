"""Portal intake (app/core/portal_intake.py): made-up requests on a made-up portal."""
import email
import io
import zipfile
from datetime import datetime, timedelta, timezone

import pytest

from app.core import portal_intake as pi
from app.core.mail_crypto import encrypt_secret
from app.models.connected_mailbox import ConnectedMailbox
from app.models.portal_intake import PortalRoute, PortalShipment, PortalSource
from app.models.template_group import TemplateGroup
from app.models.tenant import Tenant
from app.models.user import SUPER_ADMIN, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user

START = datetime(2026, 12, 24, 12, 0, tzinfo=pi.IST).astimezone(timezone.utc)      # SQLite keeps no zone


def entry(no, day="24-12-2026", **kw):
    return {"demandNo": no, "createdDate": day, "transMode": "S", "cusHouseCode": "INXXX1", "beNo": "", "checkListPath": "", **kw}


class FakePortal:
    def __init__(self, entries, applied=None, files=None, fail=(), exports=()):
        self.exports = list(exports)
        self.entries, self.applied, self._files, self.fail = entries, applied or {}, files, set(fail)
        self.downloads, self.pages = [], 0

    def requests(self, doc, page_no, custom_house):
        self.pages += 1
        return (self.exports if doc == "sb" else self.entries)[(page_no - 1) * pi.PAGE_SIZE:page_no * pi.PAGE_SIZE]

    def detail(self, doc, no):
        if no in self.fail:
            raise RuntimeError("the portal answered 500")
        return {"applyTime": self.applied.get(no, "24-12-2026 17:46:17"), "hblNo": f"HBL{no}001", "vendorName": "Sample Supplier",
                "cusHouseCode": "INXXX1", "grossWeight": 12.5}

    def invoices(self, doc, no):
        return [{"invoiceNo": f"INV-{no}", "invoiceDate": "21-12-2026", "invoiceValue": 100, "invoiceCurrency": "USD"}]

    def files(self, no):
        return self._files if self._files is not None else [{"attachName": "invoice.xls", "path": "a"}, {"attachName": "bl.pdf", "path": "b"}]

    def download(self, f):
        self.downloads.append(f["path"])
        return b"data-" + f["path"].encode()


@pytest.fixture()
def src(db_session):
    t = make_tenant(db_session, name="Sample Broker")
    g = TemplateGroup(tenant_id=t.id, name="Sea", mode="Sea Import")
    db_session.add(g)
    db_session.commit()
    box = ConnectedMailbox(provider="zoho", email="sea@example.com", host="imap.example.com", app_password_encrypted=encrypt_secret("x"),
                           tenant_id=t.id, group_id=g.id)
    db_session.add(box)
    db_session.commit()
    s = PortalSource(tenant_id=t.id, name="Sample Portal", kind="foxconn", url="https://portal.example.com/#/login", username="u",
                     password_encrypted=encrypt_secret("p"), status="live")
    db_session.add(s)
    db_session.flush()
    db_session.add(PortalRoute(source_id=s.id, shipment_type="Sea Import", custom_house="INXXX1", destination_mailbox_id=box.id,
                               mode="on", start_from=START))
    db_session.commit()
    return s


def route(db, src, shipment_type="Sea Import"):
    return db.query(PortalRoute).filter_by(source_id=src.id, shipment_type=shipment_type).one()


def add_route(db, src, shipment_type, custom_house, mode="watch"):
    g = TemplateGroup(tenant_id=src.tenant_id, name=shipment_type, mode=shipment_type)
    db.add(g)
    db.flush()
    box = ConnectedMailbox(provider="zoho", email=f"{shipment_type.replace(' ', '').lower()}@example.com", host="imap.example.com",
                           app_password_encrypted=encrypt_secret("x"), tenant_id=src.tenant_id, group_id=g.id)
    db.add(box)
    db.flush()
    r = PortalRoute(source_id=src.id, shipment_type=shipment_type, custom_house=custom_house, destination_mailbox_id=box.id,
                    mode=mode, start_from=START)
    db.add(r)
    db.commit()
    return r


def run(db, src, portal, shipment_type="Sea Import"):
    sent = []
    out = pi.check(db, src, route(db, src, shipment_type), portal, send=lambda db, s, r, no, d, inv, files: sent.append((no, files)))
    return out, sent


def rows(db):
    return {r.request_no: r for r in db.query(PortalShipment).all()}


def test_new_requests_are_sent_once_oldest_first(db_session, src):
    p = FakePortal([entry("R3"), entry("R2")])
    out, sent = run(db_session, src, p)
    assert out == {"sent": 2} and [n for n, _ in sent] == ["R2", "R3"]
    assert sent[0][1] == [("invoice.xls", b"data-a"), ("bl.pdf", b"data-b")]
    assert run(db_session, src, p) == ({}, [])


def test_start_time_is_a_moment_not_a_day(db_session, src):
    p = FakePortal([entry("LATE"), entry("EARLY"), entry("DAYBEFORE", day="23-12-2026")],
                   applied={"LATE": "24-12-2026 12:00:01", "EARLY": "24-12-2026 11:59:59"})
    _, sent = run(db_session, src, p)
    assert [n for n, _ in sent] == ["LATE"]
    assert rows(db_session)["EARLY"].decision == "old" and "DAYBEFORE" not in rows(db_session)


def test_old_pages_are_not_walked(db_session, src):
    p = FakePortal([entry(f"O{i}", day="01-01-2025") for i in range(500)])
    run(db_session, src, p)
    assert p.pages == 1


def test_other_transport_or_custom_house_is_left_alone(db_session, src):
    p = FakePortal([entry("AIR", transMode="A"), entry("OTHER", cusHouseCode="INYYY1")])
    assert run(db_session, src, p) == ({}, []) and rows(db_session) == {}


@pytest.mark.parametrize("done", [{"beNo": "123"}, {"checkListPath": "x/y.pdf"}])
def test_one_done_by_hand_is_not_sent(db_session, src, done):
    out, sent = run(db_session, src, FakePortal([entry("R1", **done)]))
    assert out == {"by_hand": 1} and not sent


def test_watch_only_downloads_nothing_and_send_sends_that_one(db_session, src):
    route(db_session, src).mode = "watch"
    db_session.commit()
    p = FakePortal([entry("R1"), entry("R2")])
    out, sent = run(db_session, src, p)
    assert out == {"watch": 2} and not sent and not p.downloads
    rows(db_session)["R1"].decision = "queued"
    db_session.commit()
    out, sent = run(db_session, src, p)
    assert [n for n, _ in sent] == ["R1"] and rows(db_session)["R2"].decision == "watch"


def test_no_files_yet_is_looked_at_again(db_session, src):
    now = datetime.now(pi.IST)
    p = FakePortal([entry("R1", day=now.strftime("%d-%m-%Y"))], applied={"R1": now.strftime("%d-%m-%Y %H:%M:%S")}, files=[])
    assert run(db_session, src, p)[0] == {"no_files": 1}
    p._files = [{"attachName": "bl.pdf", "path": "b"}]
    assert run(db_session, src, p)[0] == {"sent": 1}


def test_one_failing_request_does_not_stop_the_rest_and_gives_up(db_session, src):
    p = FakePortal([entry("BAD"), entry("OK")], fail=["BAD"])
    out, sent = run(db_session, src, p)
    assert out == {"sent": 1, "error": 1}
    for _ in range(10):
        run(db_session, src, p)
    assert rows(db_session)["BAD"].attempts == pi.MAX_ATTEMPTS


def test_a_failed_copy_is_not_marked_sent(db_session, src):
    def boom(*a):
        raise OSError("mailbox is down")
    assert pi.check(db_session, src, route(db_session, src), FakePortal([entry("R1")]), send=boom) == {"error": 1}
    assert rows(db_session)["R1"].sent_at is None


def test_the_mail(db_session, src):
    from app.core.email_bl import extract_bl_number

    p = FakePortal([])
    files = [("invoice.xls", b"x"), ("bl.pdf", b"%PDF")]
    raw = pi.build_mail(src, "Sea Import", "R1", p.detail("be", "R1"), p.invoices("be", "R1"), files, to="sea@example.com", excel_as_is=False)
    m = email.message_from_bytes(raw)
    assert extract_bl_number(m["Subject"]) == "HBLR1001" and m["Message-ID"] == pi.message_id(src, "R1")
    att = {x.get_filename(): x.get_payload(decode=True) for x in m.walk() if x.get_filename()}
    assert set(att) == {"bl.pdf", "R1_excel.zip"}
    assert zipfile.ZipFile(io.BytesIO(att["R1_excel.zip"])).read("invoice.xls") == b"x"
    m = email.message_from_bytes(pi.build_mail(src, "Sea Import", "R1", p.detail("be", "R1"), [], files, to="s@example.com", excel_as_is=True))
    assert {x.get_filename() for x in m.walk() if x.get_filename()} == {"bl.pdf", "invoice.xls"}


def test_the_puller_reads_every_file_of_the_mail(src):
    """An Excel invoice reaches an ordinary template too: attached directly the puller would leave it out."""
    from app.core import office_convert
    from app.core.attachment_unpack import unpack_attachments
    from app.core.email_puller import ATTACH_EXTS, CLASSIFY_EXTS, _extract_attachments

    raw = pi.build_mail(src, "Sea Import", "R1", {}, [], [("invoice.xls", b"x" * 50), ("bl.pdf", b"%PDF-1.4 x")], to="s@example.com", excel_as_is=False)
    got = unpack_attachments(_extract_attachments(email.message_from_bytes(raw), ATTACH_EXTS), CLASSIFY_EXTS | office_convert.OFFICE_EXTS)
    names = [str(f[0] if isinstance(f, tuple) else getattr(f, "name", f)) for f in got.files]
    assert len(names) == 2 and any("invoice.xls" in n for n in names) and any("bl.pdf" in n for n in names)


def test_names_from_the_portal_are_harmless(src):
    assert pi.safe_name("../../etc/pa:ss.pdf") == "pa_ss.pdf" and pi.safe_name("") == "document"
    raw = pi.build_mail(src, "Sea Import", "R1", {"hblNo": "H1\r\nBcc: someone@example.com"}, [], [], to="s@example.com", excel_as_is=True)
    assert email.message_from_bytes(raw)["Bcc"] is None


# ------------------------------------------------------------------------------------------------ login

class FakeBrowser:
    def __init__(self, captcha=("code", ""), code=("in", "")):
        self.captcha, self.code, self.typed, self._pages, self.portal_error = captcha, code, [], {}, None

    def has(self, i): return i in self._pages
    def forget(self, i): self._pages.pop(i, None)
    def idle(self): return not self._pages
    def close(self): pass
    def start_login(self, s): self._pages[s.id] = 1; return "cGlj"
    def fill_login(self, s): return "bmV3"
    def session(self, s): return "{}"
    def answer_captcha(self, s, t): self.typed.append(t); return self.captcha
    def answer_code(self, s, t): self.typed.append(t); return self.code

    def portal(self, s):
        self._pages[s.id] = 1
        if self.portal_error:
            raise self.portal_error
        return FakePortal([])


def test_login_by_a_person(db_session, src, client):
    make_user(db_session, email="root@example.com", role=SUPER_ADMIN)
    login(client, "root@example.com")
    b, url = FakeBrowser(), f"/api/v1/portal-intake/{src.id}"
    assert client.post(f"{url}/login").json()["login_step"] == "start"
    db_session.expire_all()
    pi.tick(db_session, b)
    assert client.get("/api/v1/portal-intake").json()[0]["captcha_png"] == "cGlj"
    client.post(f"{url}/answer", json={"text": "1234"})
    db_session.expire_all()
    pi.tick(db_session, b)
    assert client.get("/api/v1/portal-intake").json()[0]["login_step"] == "code"
    client.post(f"{url}/answer", json={"text": "5678"})
    db_session.expire_all()
    pi.tick(db_session, b)
    out = client.get("/api/v1/portal-intake").json()[0]
    assert out["status"] == "live" and out["login_step"] == "" and out["captcha_png"] is None and b.typed == ["1234", "5678"]
    db_session.expire_all()
    assert src.answer_encrypted is None and src.session_encrypted


def test_a_wrong_code_shows_a_new_picture_and_is_not_tried_again(db_session, src):
    b = FakeBrowser(captcha=("", "Wrong code"))
    src.login_step = "start"
    pi.login_tick(db_session, src, b)
    src.answer_encrypted = encrypt_secret("0000")
    for _ in range(3):
        pi.login_tick(db_session, src, b)
    assert b.typed == ["0000"] and src.captcha_png == "bmV3" and "Wrong code" in src.status_note


def test_nobody_types_the_code(db_session, src):
    b = FakeBrowser()
    src.login_step = "start"
    pi.login_tick(db_session, src, b)
    src.login_step_at = pi._now() - timedelta(minutes=11)
    pi.login_tick(db_session, src, b)
    assert src.status == "login_needed" and not b.has(src.id)


def test_an_ended_session_asks_for_the_login_and_stops(db_session, src):
    b = FakeBrowser()
    b.portal_error = pi.LoginNeeded("The portal ended the session.")
    pi.tick(db_session, b)
    db_session.refresh(src)
    assert src.status == "login_needed" and src.session_encrypted is None
    b.portal_error = AssertionError("must not be opened")
    src.last_check_at = None
    pi.tick(db_session, b)
    assert src.last_error is None


def test_a_logged_out_portal_is_told(db_session, src, monkeypatch):
    from app.core import mail_intake, support_alerts as sa
    from app.models.support_activity import SupportActivity

    on = [True]
    monkeypatch.setattr(mail_intake, "is_on", lambda db: on[0])
    now = pi._now()
    assert sa._portal_alerts(db_session, now) == []              # added, never read yet
    src.last_check_at = now - timedelta(minutes=5)
    db_session.commit()
    assert sa._portal_alerts(db_session, now) == []              # live and read
    pi.end_login(src, "The portal asks for the login again. Press Log in.")
    db_session.commit()
    (key, text), = sa._portal_alerts(db_session, now)
    assert key.startswith("portal:") and len(key) <= 120 and "logged out since" in text and "Sample Portal" in text
    (again, _), = sa._portal_alerts(db_session, now + timedelta(hours=1))
    assert again == key                                          # the same logout: held back by the repeat time
    sa_row = SupportActivity(kind="alert", text=text, alert_key=key)
    db_session.add(sa_row)
    db_session.commit()
    assert sa._recent(db_session, key)
    sa_row.created_at = now - timedelta(hours=5)
    src.last_check_at = now
    db_session.commit()
    assert not sa._recent(db_session, key)
    (next_one, _), = sa._portal_alerts(db_session, now)
    assert next_one != key                                       # another logout is told at once
    src.status, src.last_check_at = "live", now - timedelta(hours=1)
    db_session.commit()
    assert "was not read since" in sa._portal_alerts(db_session, now)[0][1]
    on[0] = False
    assert sa._portal_alerts(db_session, now) == []
    on[0], route(db_session, src).mode = True, "paused"
    db_session.commit()
    assert sa._portal_alerts(db_session, now) == []


def test_paused_or_not_due_is_not_opened(db_session, src):
    b = FakeBrowser()
    src.last_check_at = pi._now() - timedelta(minutes=2)
    db_session.commit()
    pi.tick(db_session, b)
    src.last_check_at, route(db_session, src).mode = None, "paused"
    db_session.commit()
    pi.tick(db_session, b)
    assert not b._pages


# -------------------------------------------------------------------------------------------------- API

def _route(r, **kw):
    return {"shipment_type": r.shipment_type, "custom_house": r.custom_house, "destination_mailbox_id": r.destination_mailbox_id, **kw}


def _body(src, *routes, **kw):
    return {"tenant_id": src.tenant_id, "name": "P2", "url": "https://p.example.com/#/login", "username": "me", "password": "made-up-pw",
            "routes": list(routes), **kw}


def test_only_super_admin(db_session, src, client):
    make_user(db_session, email="admin@example.com", role=TENANT_ADMIN, tenant=db_session.get(Tenant, src.tenant_id))
    login(client, "admin@example.com")
    assert client.get("/api/v1/portal-intake").status_code == 403
    assert client.post("/api/v1/portal-intake", json=_body(src, _route(route(db_session, src)))).status_code == 403


def test_adding_and_changing(db_session, src, client):
    make_user(db_session, email="root@example.com", role=SUPER_ADMIN)
    login(client, "root@example.com")
    sea = _route(route(db_session, src), custom_house="inxxx1")
    r = client.post("/api/v1/portal-intake", json=_body(src, sea))
    out = r.json()
    assert r.status_code == 201 and [(x["mode"], x["custom_house"]) for x in out["routes"]] == [("watch", "INXXX1")] and out["routes"][0]["start_from"]
    assert "made-up-pw" not in r.text and "password" not in r.text
    assert client.post("/api/v1/portal-intake", json=_body(src, sea, url="http://p.example.com")).status_code == 422
    assert client.post("/api/v1/portal-intake", json=_body(src, {**sea, "shipment_type": "Air Import"})).status_code == 400      # a sea mailbox
    assert client.post("/api/v1/portal-intake", json=_body(src, sea, {**sea, "custom_house": "INXXX1 "})).status_code == 422       # twice
    assert client.post("/api/v1/portal-intake", json=_body(src)).status_code == 422                                              # none
    assert client.post("/api/v1/portal-intake", json=_body(src, sea, password=None)).status_code == 400
    assert db_session.query(PortalSource).count() == 2
    row = db_session.get(PortalSource, out["id"])
    row.status, row.session_encrypted = "live", encrypt_secret("{}")
    db_session.commit()
    url = f"/api/v1/portal-intake/{out['id']}"
    on = client.patch(f"{url}/routes/{out['routes'][0]['id']}", json={"mode": "on"}).json()
    assert on["status"] == "live" and on["routes"][0]["mode"] == "on"
    assert client.patch(f"{url}/routes/{route(db_session, src).id}", json={"mode": "on"}).status_code == 404     # another portal's
    assert client.patch(f"{url}/routes/{out['routes'][0]['id']}", json={"mode": "loud"}).status_code == 422
    assert client.patch(url, json={"password": "another"}).json()["status"] == "login_needed"
    db_session.refresh(row)
    assert row.session_encrypted is None


def test_a_sent_one_is_never_sent_again(db_session, src, client):
    make_user(db_session, email="root@example.com", role=SUPER_ADMIN)
    login(client, "root@example.com")
    run(db_session, src, FakePortal([entry("R1")]))
    row = rows(db_session)["R1"]
    assert client.post(f"/api/v1/portal-intake/{src.id}/shipments/{row.id}/send").status_code == 400
    assert [r["decision"] for r in client.get(f"/api/v1/portal-intake/{src.id}/shipments").json()] == ["sent"]


def test_an_earlier_start_time_looks_again(db_session, src, client):
    make_user(db_session, email="root@example.com", role=SUPER_ADMIN)
    login(client, "root@example.com")
    p = FakePortal([entry("R1")], applied={"R1": "24-12-2026 09:00:00"})
    assert run(db_session, src, p)[0] == {"old": 1}
    client.patch(f"/api/v1/portal-intake/{src.id}", json={"routes": [
        _route(route(db_session, src), id=route(db_session, src).id, start_from=datetime(2026, 12, 24, 1, tzinfo=timezone.utc).isoformat())]})
    db_session.expire_all()
    assert run(db_session, src, p)[0] == {"sent": 1}


# ------------------------------------------------------------------------------- several shipment types, one login

def test_each_type_takes_only_its_own(db_session, src):
    add_route(db_session, src, "Air Import", "INYYY4", "on")
    add_route(db_session, src, "Air Export", "INYYY4", "on")
    air = dict(transMode="A", cusHouseCode="INYYY4")
    p = FakePortal([entry("SEA"), entry("AIR", **air)], exports=[entry("EXP", **air), entry("SEAEXP")])
    got = {t: [n for n, _ in run(db_session, src, p, t)[1]] for t in ("Sea Import", "Air Import", "Air Export")}
    assert got == {"Sea Import": ["SEA"], "Air Import": ["AIR"], "Air Export": ["EXP"]}
    assert {r.request_no: r.shipment_type for r in rows(db_session).values()} == {"SEA": "Sea Import", "AIR": "Air Import", "EXP": "Air Export"}
    assert rows(db_session)["EXP"].subject.endswith("Air Export")


def test_an_export_with_a_shipping_bill_is_done(db_session, src):
    add_route(db_session, src, "Sea Export", "INXXX1", "on")
    out, sent = run(db_session, src, FakePortal([], exports=[entry("E1", sbNo="55"), entry("E2", sbPath="x.pdf")]), "Sea Export")
    assert out == {"by_hand": 2} and not sent


def test_the_export_mail(src):
    from app.core.email_bl import extract_bl_number

    d = {"corpName": "Sample Exporter", "vendorName": "C001", "consigneeAddressDetails": "Sample Buyer\nSome Road"}
    m = email.message_from_bytes(pi.build_mail(src, "Air Export", "INB520260000000001", d, [], [], to="s@example.com", excel_as_is=True))
    body = m.get_payload(decode=True).decode()
    assert "Exporter: Sample Exporter" in body and "Buyer: Sample Buyer\n" in body and "Importer" not in body and "Supplier" not in body
    assert extract_bl_number(m["Subject"]) is None                 # a request number is not a bill of lading


def test_one_type_failing_does_not_stop_the_others(db_session, src, monkeypatch):
    add_route(db_session, src, "Air Export", "INYYY4", "on")
    seen = []

    def check(db, s, r, portal):
        seen.append(r.shipment_type)
        if r.shipment_type == "Sea Import":
            raise RuntimeError("the portal answered 500")
        return {}
    monkeypatch.setattr(pi, "check", check)
    pi.tick(db_session, FakeBrowser())
    db_session.refresh(src)
    assert sorted(seen) == ["Air Export", "Sea Import"] and src.status == "live" and src.last_error.startswith("Sea Import INXXX1:")


def test_a_type_that_is_off_is_not_looked_at(db_session, src, monkeypatch):
    add_route(db_session, src, "Air Export", "INYYY4", "paused")
    seen = []
    monkeypatch.setattr(pi, "check", lambda db, s, r, portal: seen.append(r.shipment_type) or {})
    pi.tick(db_session, FakeBrowser())
    assert seen == ["Sea Import"]


def test_adding_changing_and_removing_types(db_session, src, client):
    make_user(db_session, email="root@example.com", role=SUPER_ADMIN)
    login(client, "root@example.com")
    air = add_route(db_session, src, "Air Import", "INYYY4", "on")
    url, sea = f"/api/v1/portal-intake/{src.id}", route(db_session, src)
    run(db_session, src, FakePortal([entry("R1")]))
    keep, gone = _route(sea, id=sea.id), _route(air, id=air.id)
    # one moved to another custom house watches first; the untouched one stays On, with its start time
    out = client.patch(url, json={"routes": [keep, {**gone, "custom_house": "INZZZ4"}]}).json()["routes"]
    assert {(r["shipment_type"], r["custom_house"], r["mode"]) for r in out} == {("Sea Import", "INXXX1", "on"), ("Air Import", "INZZZ4", "watch")}
    db_session.expire_all()
    assert pi._aware(route(db_session, src).start_from) == START
    # taken away and added again: watch only, and what was sent stays sent
    row = rows(db_session)["R1"]
    client.patch(url, json={"routes": [{**gone, "custom_house": "INZZZ4"}]})
    assert client.patch(url, json={"routes": [keep]}).status_code == 400              # its id is gone
    out = client.patch(url, json={"routes": [{k: v for k, v in keep.items() if k != "id"}]}).json()["routes"]
    assert [r["mode"] for r in out] == ["watch"]
    db_session.expire_all()
    assert run(db_session, src, FakePortal([entry("R1")])) == ({}, []) and row.decision == "sent"


def test_send_needs_its_type_switched_on(db_session, src, client, monkeypatch):
    monkeypatch.setattr("app.core.mail_intake.is_on", lambda db: True)
    make_user(db_session, email="root@example.com", role=SUPER_ADMIN)
    login(client, "root@example.com")
    r = route(db_session, src)
    r.mode = "watch"
    db_session.commit()
    run(db_session, src, FakePortal([entry("R1")]))
    url = f"/api/v1/portal-intake/{src.id}"
    send = f"{url}/shipments/{rows(db_session)['R1'].id}/send"
    assert client.post(send).json()["decision"] == "queued"
    client.patch(f"{url}/routes/{r.id}", json={"mode": "paused"})
    db_session.expire_all()
    assert rows(db_session)["R1"].decision == "watch" and client.post(send).status_code == 400
    assert client.post(f"{url}/login").status_code == 400


# --------------------------------------------------------------------------------- the login code from its mailbox

from app.core import portal_code_mail as pcm  # noqa: E402


@pytest.mark.parametrize("subject,text,want", [
    ("Login", "Your verification code is 482913. It is valid for 10 minutes.", "482913"),
    ("Login", "Verification code (valid for 10 minutes): 482913", "482913"),
    ("登录", "您的验证码为482913，请勿泄露。", "482913"),
    ("验证码", "发送时间 2026-12-26 13:40，验证码：0042", "0042"),
    ("482913 is your login code", "", "482913"),
    ("Pre alert", "Invoice 8200184525 of 24-12-2026, HS code: 85177910, 42000 PCS", None),
    ("Login", "Your code: 482913", "482913"),
    ("Pre alert", "Invoice 482913, 42000 PCS", None),
    ("Login code", "Sent in 2026年 by the portal", None),
])
def test_finding_the_code(subject, text, want):
    assert pcm.find_code(subject, text) == want


class FakeInbox:
    def __init__(self, *mails):
        self.mails, self.calls = dict(enumerate(mails, 1)), []

    def login(self, *a): self.calls.append("login")
    def logout(self): self.calls.append("logout")
    def select(self, box, readonly=False): assert readonly; return "OK", [b"1"]

    def uid(self, cmd, uid, *a):
        if cmd == "SEARCH":
            return "OK", [b" ".join(str(i).encode() for i in self.mails)]
        at, text = self.mails[int(uid)]
        if "BODY.PEEK[]" in a[0]:
            return "OK", [(b"1 (BODY[] {9}", f"Subject: Login\r\n\r\n{text}".encode()), b")"]
        return "OK", [b'1 (UID 1 INTERNALDATE ' + pcm.imaplib.Time2Internaldate(at.timestamp()).encode() + b" RFC822.SIZE 200)"]


def test_only_a_code_that_came_after_asking(db_session):
    asked = datetime.now(timezone.utc)
    old, new = (asked - timedelta(minutes=5), "Verification code: 111111"), (asked + timedelta(seconds=9), "Verification code: 222222")
    read = lambda *m: pcm.read_code("h", "a@example.com", "x", asked, connect=lambda: FakeInbox(*m))  # noqa: E731
    assert read(old) is None and read() is None
    assert read(old, new, (asked + timedelta(seconds=10), "Lunch at 1300?")) == "222222"


@pytest.fixture()
def with_mailbox(db_session, src, monkeypatch):
    src.code_email, src.code_host, src.code_password_encrypted = "codes@example.com", "h", encrypt_secret("x")
    db_session.commit()
    box = {"code": None, "reads": 0}

    def read_code(host, address, pw, since):
        box["reads"] += 1
        if isinstance(box["code"], Exception):
            raise box["code"]
        return box["code"]
    monkeypatch.setattr(pcm, "read_code", read_code)
    monkeypatch.setattr(pi, "CODE_LOOK_EVERY_S", 0)
    pi._looking.clear()
    return box


def to_code_step(db, src, b):
    src.login_step = "start"
    pi.login_tick(db, src, b)
    src.answer_encrypted = encrypt_secret("1234")
    pi.login_tick(db, src, b)
    assert src.login_step == "code"


def test_the_mailed_code_is_filled_in(db_session, src, with_mailbox):
    b = FakeBrowser()
    to_code_step(db_session, src, b)
    pi.login_tick(db_session, src, b)
    assert src.login_step == "code" and "Waiting for the code in codes@example.com" in src.status_note
    with_mailbox["code"] = "482913"
    pi.login_tick(db_session, src, b)
    assert src.status == "live" and b.typed == ["1234", "482913"] and src.answer_encrypted is None


def test_a_refused_mailed_code_is_not_tried_again(db_session, src, with_mailbox):
    b = FakeBrowser(code=("", "Expired"))
    to_code_step(db_session, src, b)
    with_mailbox["code"] = "482913"
    for _ in range(5):
        pi.login_tick(db_session, src, b)
    assert b.typed == ["1234", "482913"] and src.login_step == "code" and "Expired" in src.status_note
    src.answer_encrypted = encrypt_secret("555555")          # a person can still type one
    pi.login_tick(db_session, src, b)
    assert b.typed[-1] == "555555"


def test_the_picture_is_never_answered_from_mail(db_session, src, with_mailbox):
    b = FakeBrowser()
    with_mailbox["code"] = "482913"
    src.login_step = "start"
    for _ in range(4):
        pi.login_tick(db_session, src, b)
    assert src.login_step == "captcha" and not b.typed and not with_mailbox["reads"]


def test_a_code_mailbox_that_fails_leaves_it_to_a_person(db_session, src, with_mailbox):
    b = FakeBrowser()
    to_code_step(db_session, src, b)
    with_mailbox["code"] = OSError("down")
    pi.login_tick(db_session, src, b)
    assert src.login_step == "code" and "Could not read codes@example.com" in src.status_note
    src.answer_encrypted = encrypt_secret("555555")
    pi.login_tick(db_session, src, b)
    assert src.status == "live"


def test_saving_the_code_mailbox(db_session, src, client, monkeypatch):
    make_user(db_session, email="root@example.com", role=SUPER_ADMIN)
    login(client, "root@example.com")
    tried = []
    monkeypatch.setattr("app.api.v1.users._try_login", lambda host, address, pw: tried.append((address, pw)) or (None if pw == "goodpassword" else "refused"))
    url = f"/api/v1/portal-intake/{src.id}"
    assert client.patch(url, json={"code_email": "codes@example.com"}).status_code == 400
    assert client.patch(url, json={"code_email": "codes@example.com", "code_app_password": "badpassword"}).status_code == 400
    r = client.patch(url, json={"code_email": "Codes@example.com", "code_app_password": "goodpassword"})
    assert r.json()["code_email"] == "codes@example.com" and "goodpassword" not in r.text and r.json()["status"] == "live"
    n = len(tried)
    assert client.patch(url, json={"code_email": "codes@example.com", "name": "New name"}).status_code == 200 and len(tried) == n
    db_session.refresh(src)
    assert src.code_password_encrypted and "goodpassword" not in src.code_password_encrypted
    assert client.patch(url, json={"code_email": ""}).json()["code_email"] == ""
    db_session.refresh(src)
    assert src.code_password_encrypted is None
