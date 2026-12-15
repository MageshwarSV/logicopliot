"""OOC Copy Automation: read the ICEGATE OOC mail + PDF, match the ERP job by BE number, find the
quotation's customer emails, watch vs on, never twice. Fake mailbox and fake SMTP - nothing leaves."""
import re
from datetime import date
from email.message import EmailMessage

import fitz
import pytest

from app.core import ooc_copies as oc
from app.core.mail_crypto import encrypt_secret
from app.models.erp_job_register import ErpJobRegister
from app.models.mail_intake import MailIntakeSource
from app.models.ooc_copies import OocCopy, OocQuotationEmail, OocSetting
from app.models.user import SUPER_ADMIN
from tests.conftest import login, make_tenant, make_user

H = {"X-Requested-With": "XMLHttpRequest"}


def _pdf(mawb="SHACB250451", hawb="JUSDA25080") -> bytes:
    """Page 1 laid out like ICEGATE's BE print: labels in one row, values in the next."""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    for x, t in ((40, "1.IGM NO"), (319, "6.MAWB NO"), (420, "8.HAWB NO")):
        page.insert_text((x, 305), t, fontsize=6)
    for x, t in ((40, "2345678"), (319, mawb), (380, "03/08/2025"), (420, hawb), (470, "03/08/2025")):
        page.insert_text((x, 316), t, fontsize=6)
    return doc.tobytes()


def _mail(be="5670933", dt="12122026", port="INMAA1", msgid="<m1@icegate>", pdf=True, **kw) -> bytes:
    m = EmailMessage()
    m["From"] = "noreply@icegate.gov.in"
    m["To"] = "imp1@4s.com"
    m["Subject"] = f"Electronic Final OOC copy of BoE for  Bill of Entry  No{be}Dt{dt}"
    m["Message-ID"] = msgid
    m["Date"] = "Tue, 15 Dec 2026 11:04:05 +0530"
    m.set_content("Please find attached the OOC copy.")
    if pdf:
        m.add_attachment(_pdf(**kw), maintype="application", subtype="octet-stream",
                         filename=f"{be}{dt}{port}BE1151220261057.pdf")
    return m.as_bytes()


class FakeImap:
    def __init__(self, mails: dict[int, bytes]):
        self.mails = mails

    def select(self, folder, readonly=False):
        assert readonly is True                    # the ICEGATE mailbox is never changed
        return "OK", [b"1"]

    def response(self, name):
        return "OK", [b"77"]

    def uid(self, cmd, *args):
        if cmd == "SEARCH":
            return "OK", [b" ".join(str(u).encode() for u in sorted(self.mails))]
        ids, what = args[0], args[1]
        out = []
        for u in [int(x) for x in ids.split(",")]:
            raw = self.mails[u]
            if "HEADER.FIELDS" in what:
                raw = raw.split(b"\n\n", 1)[0] + b"\n\n"
            out.append((f"{u} (UID {u} BODY[] {{{len(raw)}}}".encode(), raw))
        return "OK", out

    def logout(self):
        pass


class FakeSmtp:
    sent: list = []

    def __init__(self, host):
        self.host = host

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def login(self, user, pw):
        self.user = user

    def send_message(self, msg):
        FakeSmtp.sent.append((self.host, self.user, msg))


@pytest.fixture()
def world(db_session):
    FakeSmtp.sent = []
    t = make_tenant(db_session, name="4S")
    src = MailIntakeSource(tenant_id=t.id, email="imp1@4s.com", provider="zoho", host="imap.zoho.in",
                           app_password_encrypted=encrypt_secret("pw"), mode="watch", folder="INBOX")
    db_session.add(src)
    db_session.add(ErpJobRegister(tenant_id=t.id, erp_job_no="MAA/SI/00001/26-27", trans_mode="Sea",
                                  party_name="FOXCONN", be_sb_no="5670933", be_sb_date=date(2026, 12, 12),
                                  hbl_no="JUSDA250801234", quotation="FOXCONN SEA CHENNAI"))
    db_session.add(OocQuotationEmail(tenant_id=t.id, quotation="FOXCONN SEA CHENNAI",
                                     quotation_key="FOXCONN SEA CHENNAI", emails="a@fox.com, b@fox.com"))
    db_session.commit()
    st = OocSetting(tenant_id=t.id, source_id=src.id, mode="watch", last_uid=10)
    db_session.add(st)
    db_session.commit()
    return t, src, st


def test_pdf_and_file_name_are_read():
    assert oc.read_pdf(_pdf()) == {"mawb": "SHACB250451", "hawb": "JUSDA25080", "ok": True}
    assert oc.from_filename("545115302122026INCJS6BE1151220261057.pdf") == {
        "be_no": "5451153", "be_date": "02-12-2026", "port_code": "INCJS6"}
    assert oc.mode_from_port("INBLR4") == "Air" and oc.mode_from_port("INMAA1") == "Sea"
    assert oc.hbl_differs("JUSDA250801234", "JUSDA25080") is False      # the print cuts it short
    assert oc.hbl_differs("ABC123", "XYZ999") is True


def test_watch_records_who_it_would_send_to_and_sends_nothing(db_session, world):
    t, src, st = world
    imap = FakeImap({11: _mail(), 12: b"Subject: OTP for email verification\nMessage-ID: <x>\n\nhi"})
    counts = oc.check(db_session, st, connect=lambda *a: imap, smtp_factory=FakeSmtp)
    assert counts == {"would_send": 1} and FakeSmtp.sent == []
    row = db_session.query(OocCopy).one()
    assert (row.be_no, row.be_date, row.port_code, row.mode) == ("5670933", "12-12-2026", "INMAA1", "Sea")
    assert (row.mawb, row.hawb, row.erp_job_no) == ("SHACB250451", "JUSDA25080", "MAA/SI/00001/26-27")
    assert row.quotation == "FOXCONN SEA CHENNAI" and row.emails == "a@fox.com, b@fox.com"
    assert st.last_uid == 12
    # the same mail again (e.g. read again from an earlier start) is never handled twice
    st.last_uid = 10
    assert oc.check(db_session, st, connect=lambda *a: imap, smtp_factory=FakeSmtp) == {}
    assert db_session.query(OocCopy).count() == 1


def test_on_forwards_the_mail_with_its_pdf_from_the_icegate_mailbox(db_session, world):
    t, src, st = world
    st.mode = "on"
    db_session.commit()
    oc.check(db_session, st, connect=lambda *a: FakeImap({11: _mail()}), smtp_factory=FakeSmtp)
    row = db_session.query(OocCopy).one()
    assert row.status == "sent" and row.sent_at is not None
    host, user, msg = FakeSmtp.sent[0]
    assert host == "smtp.zoho.in" and user == "imp1@4s.com"
    assert msg["From"] == "imp1@4s.com" and msg["To"] == "a@fox.com, b@fox.com"
    assert msg["Subject"].startswith("Fwd: Electronic Final OOC copy")
    names = [p.get_filename() for p in msg.iter_attachments()]
    assert names == ["567093312122026INMAA1BE1151220261057.pdf"]


@pytest.mark.parametrize("change, status", [
    ("no_job", "no_job"), ("no_quotation", "no_quotation"), ("no_email", "no_email"),
    ("hbl", "hbl_differs"), ("no_pdf", "no_pdf"),
])
def test_anything_unmatched_is_only_listed(db_session, world, change, status):
    t, src, st = world
    st.mode = "on"
    job = db_session.query(ErpJobRegister).one()
    kw = {}
    if change == "no_job":
        job.be_sb_no = "1111111"
    elif change == "no_quotation":
        job.quotation = ""
    elif change == "no_email":
        db_session.query(OocQuotationEmail).delete()
    elif change == "hbl":
        kw["hawb"] = "OTHER999"
    elif change == "no_pdf":
        kw["pdf"] = False
    db_session.commit()
    oc.check(db_session, st, connect=lambda *a: FakeImap({11: _mail(**kw)}), smtp_factory=FakeSmtp)
    row = db_session.query(OocCopy).one()
    assert row.status == status and row.reason and FakeSmtp.sent == []


def test_register_report_quotation_column_is_read():
    from app.core.erp_job_register import read_report

    csv = ("Job No,Party Name,BE No,Quotation\nMAA/SI/00001/26-27,FOXCONN,5670933,  FOXCONN  SEA CHENNAI \n").encode()
    rows = read_report(csv, "pending.csv")
    assert rows[0]["quotation"] == "FOXCONN SEA CHENNAI"


def test_screens_settings_and_customer_emails(client, db_session, world):
    t, src, st = world
    sa = make_user(db_session, role=SUPER_ADMIN, email="sa-ooc2@x.com")
    assert login(client, sa.email).status_code == 200
    r = client.put("/api/v1/ooc-copies/settings", json={"source_id": src.id, "mode": "watch",
                                                         "check_every_minutes": 5}, headers=H)
    assert r.status_code == 200 and r.json()["setting"]["mode"] == "watch"
    bad = client.post("/api/v1/ooc-copies/quotation-emails",
                      json={"tenant_id": t.id, "quotation": "JUSDA AIR", "emails": "ops@jusda, x@y.com"}, headers=H)
    assert bad.status_code == 400 and "ops@jusda" in bad.json()["detail"]
    ok = client.post("/api/v1/ooc-copies/quotation-emails",
                     json={"tenant_id": t.id, "quotation": " jusda  air ", "emails": "Ops@Jusda.com; x@y.com"}, headers=H)
    assert ok.status_code == 200 and ok.json()["emails"] == "ops@jusda.com, x@y.com"
    dup = client.post("/api/v1/ooc-copies/quotation-emails",
                      json={"tenant_id": t.id, "quotation": "JUSDA AIR", "emails": "a@b.com"}, headers=H)
    assert dup.status_code == 409
    listed = client.get("/api/v1/ooc-copies/quotation-emails", params={"tenant_id": t.id}).json()
    assert [x["quotation"] for x in listed["rows"]] == ["FOXCONN SEA CHENNAI", "jusda air"]
    # sending one by hand is refused while the mailbox is Watch only
    db_session.add(OocCopy(tenant_id=t.id, source_id=src.id, message_id="<z>", uid=11, status="would_send"))
    db_session.commit()
    cid = db_session.query(OocCopy).one().id
    r = client.post(f"/api/v1/ooc-copies/copies/{cid}/send", headers=H)
    assert r.status_code == 400 and "Watch only" in r.json()["detail"]
    copies = client.get("/api/v1/ooc-copies/copies", params={"source_id": src.id}).json()
    assert copies["counts"] == {"would_send": 1}
