"""Portal intake (app/core/portal_intake.py): made-up requests on a made-up portal."""
import email
import io
import zipfile
from datetime import datetime, timedelta, timezone

import pytest

from app.core import portal_intake as pi
from app.core.mail_crypto import encrypt_secret
from app.models.connected_mailbox import ConnectedMailbox
from app.models.portal_intake import PortalShipment, PortalSource
from app.models.template_group import TemplateGroup
from app.models.tenant import Tenant
from app.models.user import SUPER_ADMIN, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user

START = datetime(2026, 12, 24, 12, 0, tzinfo=pi.IST).astimezone(timezone.utc)      # SQLite keeps no zone


def entry(no, day="24-12-2026", **kw):
    return {"demandNo": no, "createdDate": day, "transMode": "S", "cusHouseCode": "INXXX1", "beNo": "", "checkListPath": "", **kw}


class FakePortal:
    def __init__(self, entries, applied=None, files=None, fail=()):
        self.entries, self.applied, self._files, self.fail = entries, applied or {}, files, set(fail)
        self.downloads, self.pages = [], 0

    def requests(self, page_no, custom_house):
        self.pages += 1
        return self.entries[(page_no - 1) * pi.PAGE_SIZE:page_no * pi.PAGE_SIZE]

    def detail(self, no):
        if no in self.fail:
            raise RuntimeError("the portal answered 500")
        return {"applyTime": self.applied.get(no, "24-12-2026 17:46:17"), "hblNo": f"HBL{no}001", "vendorName": "Sample Supplier",
                "cusHouseCode": "INXXX1", "grossWeight": 12.5}

    def invoices(self, no):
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
                     password_encrypted=encrypt_secret("p"), custom_house="INXXX1", transport="S", destination_mailbox_id=box.id,
                     mode="on", start_from=START, status="live")
    db_session.add(s)
    db_session.commit()
    return s


def run(db, src, portal):
    sent = []
    out = pi.check(db, src, portal, send=lambda db, s, no, d, inv, files: sent.append((no, files)))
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
    src.mode = "watch"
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
    assert pi.check(db_session, src, FakePortal([entry("R1")]), send=boom) == {"error": 1}
    assert rows(db_session)["R1"].sent_at is None


def test_the_mail(db_session, src):
    from app.core.email_bl import extract_bl_number

    p = FakePortal([])
    files = [("invoice.xls", b"x"), ("bl.pdf", b"%PDF")]
    raw = pi.build_mail(src, "R1", p.detail("R1"), p.invoices("R1"), files, to="sea@example.com", excel_as_is=False)
    m = email.message_from_bytes(raw)
    assert extract_bl_number(m["Subject"]) == "HBLR1001" and m["Message-ID"] == pi.message_id(src, "R1")
    att = {x.get_filename(): x.get_payload(decode=True) for x in m.walk() if x.get_filename()}
    assert set(att) == {"bl.pdf", "R1_excel.zip"}
    assert zipfile.ZipFile(io.BytesIO(att["R1_excel.zip"])).read("invoice.xls") == b"x"
    m = email.message_from_bytes(pi.build_mail(src, "R1", p.detail("R1"), [], files, to="s@example.com", excel_as_is=True))
    assert {x.get_filename() for x in m.walk() if x.get_filename()} == {"bl.pdf", "invoice.xls"}


def test_the_puller_reads_every_file_of_the_mail(src):
    """An Excel invoice reaches an ordinary template too: attached directly the puller would leave it out."""
    from app.core import office_convert
    from app.core.attachment_unpack import unpack_attachments
    from app.core.email_puller import ATTACH_EXTS, CLASSIFY_EXTS, _extract_attachments

    raw = pi.build_mail(src, "R1", {}, [], [("invoice.xls", b"x" * 50), ("bl.pdf", b"%PDF-1.4 x")], to="s@example.com", excel_as_is=False)
    got = unpack_attachments(_extract_attachments(email.message_from_bytes(raw), ATTACH_EXTS), CLASSIFY_EXTS | office_convert.OFFICE_EXTS)
    names = [str(f[0] if isinstance(f, tuple) else getattr(f, "name", f)) for f in got.files]
    assert len(names) == 2 and any("invoice.xls" in n for n in names) and any("bl.pdf" in n for n in names)


def test_names_from_the_portal_are_harmless(src):
    assert pi.safe_name("../../etc/pa:ss.pdf") == "pa_ss.pdf" and pi.safe_name("") == "document"
    raw = pi.build_mail(src, "R1", {"hblNo": "H1\r\nBcc: someone@example.com"}, [], [], to="s@example.com", excel_as_is=True)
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


def test_paused_or_not_due_is_not_opened(db_session, src):
    b = FakeBrowser()
    src.last_check_at = pi._now() - timedelta(minutes=2)
    db_session.commit()
    pi.tick(db_session, b)
    src.last_check_at, src.mode = None, "paused"
    db_session.commit()
    pi.tick(db_session, b)
    assert not b._pages


# -------------------------------------------------------------------------------------------------- API

def _body(src, **kw):
    return {"tenant_id": src.tenant_id, "name": "P2", "url": "https://p.example.com/#/login", "username": "me", "password": "made-up-pw",
            "custom_house": "inxxx1", "destination_mailbox_id": src.destination_mailbox_id, **kw}


def test_only_super_admin(db_session, src, client):
    make_user(db_session, email="admin@example.com", role=TENANT_ADMIN, tenant=db_session.get(Tenant, src.tenant_id))
    login(client, "admin@example.com")
    assert client.get("/api/v1/portal-intake").status_code == 403
    assert client.post("/api/v1/portal-intake", json=_body(src)).status_code == 403


def test_adding_and_changing(db_session, src, client):
    make_user(db_session, email="root@example.com", role=SUPER_ADMIN)
    login(client, "root@example.com")
    r = client.post("/api/v1/portal-intake", json=_body(src, mode="on"))
    out = r.json()
    assert r.status_code == 201 and out["mode"] == "watch" and out["custom_house"] == "INXXX1" and out["start_from"]
    assert "made-up-pw" not in r.text and "password" not in r.text
    assert client.post("/api/v1/portal-intake", json=_body(src, url="http://p.example.com")).status_code == 422
    assert client.post("/api/v1/portal-intake", json=_body(src, transport="A")).status_code == 400      # a sea mailbox
    assert client.post("/api/v1/portal-intake", json=_body(src, password=None)).status_code == 400
    row = db_session.get(PortalSource, out["id"])
    row.status, row.session_encrypted = "live", encrypt_secret("{}")
    db_session.commit()
    url = f"/api/v1/portal-intake/{out['id']}"
    assert client.patch(url, json={"mode": "on"}).json()["status"] == "live"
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
    client.patch(f"/api/v1/portal-intake/{src.id}", json={"start_from": datetime(2026, 12, 24, 1, tzinfo=timezone.utc).isoformat()})
    db_session.expire_all()
    assert run(db_session, src, p)[0] == {"sent": 1}
