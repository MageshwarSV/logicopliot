"""OOC Copy Automation: the BE number + date from the ICEGATE mail's subject (port from the file name), the ERP
job by BE number (date, then port; two left = held), the job's quotation name + branch from the register
(filled only by the quotation read robot), the emails set for that pair, watch / test / on, never twice,
waiting copies matched again (sent by themselves only when they came in On), send from Cargora AI, one
charge per copy sent; OOC mailboxes are its own (Mail intake untouched). Fake mailbox and SMTP."""
import re
from datetime import date
from email.message import EmailMessage

import fitz
import pytest

from app.core import ooc_copies as oc
from app.core.mail_crypto import encrypt_secret
from app.models.erp_job_register import ErpJobRegister
from app.models.mail_intake import MailIntakeLog, MailIntakeSource
from app.models.ooc_copies import OocCopy, OocMailbox, OocQuotationEmail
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
    db_session.add(ErpJobRegister(tenant_id=t.id, erp_job_no="MAA/SI/00001/26-27", trans_mode="Sea",
                                  party_name="FOXCONN", be_sb_no="5670933", be_sb_date=date(2026, 12, 12),
                                  hbl_no="JUSDA250801234", quotation="FOXCONN TECHNOLOGY", quotation_branch="Chennai"))
    db_session.add(OocQuotationEmail(tenant_id=t.id, quotation="FOXCONN TECHNOLOGY", quotation_key="FOXCONN TECHNOLOGY",
                                     branch="CHENNAI", branch_key="CHENNAI", emails="a@fox.com, b@fox.com"))
    mb = OocMailbox(tenant_id=t.id, email="imp1@4s.com", provider="zoho", host="imap.zoho.in",
                    app_password_encrypted=encrypt_secret("pw"), mode="watch", last_uid=10)
    db_session.add(mb)
    db_session.commit()
    return t, mb, mb


def test_subject_and_file_name_are_read():
    from app.core import icegate_copies as ic

    assert ic.number_and_date("Electronic Final OOC copy of BoE for Bill of Entry No5587711Dt09122026") == ("5587711", "09-12-2026")
    assert oc.from_filename("545115302122026INCJS6BE1151220261057.pdf") == {
        "be_no": "5451153", "be_date": "02-12-2026", "port_code": "INCJS6"}
    assert oc.mode_from_port("INBLR4") == "Air" and oc.mode_from_port("INMAA1") == "Sea"
    assert not hasattr(oc, "read_pdf") and not hasattr(oc, "hbl_differs")       # the PDF is not read


def test_watch_records_who_it_would_send_to_and_sends_nothing(db_session, world):
    t, src, st = world
    imap = FakeImap({11: _mail(), 12: b"Subject: OTP for email verification\nMessage-ID: <x>\n\nhi"})
    counts = oc.check(db_session, st, connect=lambda *a: imap, smtp_factory=FakeSmtp)
    assert counts == {"would_send": 1} and FakeSmtp.sent == []
    row = db_session.query(OocCopy).one()
    assert (row.be_no, row.be_date, row.port_code, row.mode) == ("5670933", "12-12-2026", "INMAA1", "Sea")
    assert (row.mawb, row.hawb, row.erp_job_no, row.received_mode) == ("", "", "MAA/SI/00001/26-27", "watch")
    assert (row.quotation, row.quotation_branch, row.quotation_from) == ("FOXCONN TECHNOLOGY", "Chennai", "register")
    assert row.emails == "a@fox.com, b@fox.com"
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
    ("no_job", "no_job"), ("no_quotation", "no_quotation"), ("no_branch", "no_quotation"), ("no_email", "no_email"),
    ("hbl", "sent"), ("no_pdf", "no_pdf"), ("two_jobs", "two_jobs"),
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
    elif change == "no_branch":
        job.quotation_branch = ""
    elif change == "two_jobs":                    # same BE, same date, same port: never guessed
        db_session.add(ErpJobRegister(tenant_id=t.id, erp_job_no="MAA/SI/00002/26-27", be_sb_no="5670933",
                                      be_sb_date=date(2026, 12, 12), quotation="X", quotation_branch="Y"))
    elif change == "no_email":
        job.quotation_branch = "Bangalore"        # a branch with no email set
    elif change == "hbl":                         # the HBL check is gone: a different HAWB still sends
        kw["hawb"] = "OTHER999"
    elif change == "no_pdf":
        kw["pdf"] = False
    db_session.commit()
    oc.check(db_session, st, connect=lambda *a: FakeImap({11: _mail(**kw)}), smtp_factory=FakeSmtp)
    row = db_session.query(OocCopy).one()
    assert row.status == status and row.reason
    assert (FakeSmtp.sent != []) == (status == "sent")


def test_the_report_reads_never_fill_or_clear_the_quotation(db_session, world):
    from app.core.erp_job_register import read_report, save_rows

    t, _, _ = world
    csv = ("Job No,Party Name,BE No,Quotation,Quotation Branch,Customer\n"
           "MAA/SI/00001/26-27,FOXCONN,5670933,OTHER NAME,Mumbai,JUSDA\n").encode()
    rows = read_report(csv, "pending.csv")
    assert "quotation" not in rows[0] and "quotation_branch" not in rows[0] and rows[0]["customer"] == "JUSDA"
    save_rows(db_session, t.id, rows, report="pending")
    job = db_session.query(ErpJobRegister).one()
    assert (job.quotation, job.quotation_branch) == ("FOXCONN TECHNOLOGY", "Chennai")


def test_the_job_is_chosen_by_be_date_then_port_else_held(db_session, world):
    t, _, _ = world
    db_session.add(ErpJobRegister(tenant_id=t.id, erp_job_no="BLR/AI/00009/26-27", be_sb_no="5670933",
                                  be_sb_date=date(2026, 11, 2), dest_port="(INBLR4) Bengaluru Air Cargo"))
    db_session.commit()
    assert [j.erp_job_no for j in oc.find_jobs(db_session, t.id, "5670933", "12-12-2026")] == ["MAA/SI/00001/26-27"]
    first = db_session.query(ErpJobRegister).filter_by(erp_job_no="MAA/SI/00001/26-27").one()
    first.be_sb_date, first.dest_port = date(2026, 11, 2), "(INMAA1) Chennai Sea"
    db_session.commit()
    assert [j.erp_job_no for j in oc.find_jobs(db_session, t.id, "5670933", "02-11-2026", "INBLR4")] == ["BLR/AI/00009/26-27"]
    assert len(oc.find_jobs(db_session, t.id, "5670933", "02-11-2026", "INCJS6")) == 2
    assert oc.decide_be(db_session, t.id, "5670933", "02-11-2026", "")["status"] == "two_jobs"


def test_quotation_only_from_the_register_and_the_branch_number_is_ignored(db_session, world):
    t, mb, _ = world
    assert oc.emails_for(db_session, t.id, "Foxconn Technology", "")[0] == []          # no branch: never guessed
    assert oc.emails_for(db_session, t.id, "Foxconn Technology", "chennai (8)")[0] == ["a@fox.com", "b@fox.com"]
    job = db_session.query(ErpJobRegister).one()
    job.quotation, job.quotation_branch = "", ""
    db_session.commit()
    d = oc.decide_be(db_session, t.id, "5670933", "12-12-2026")
    assert d["status"] == "no_quotation" and "quotation read robot" in d["reason"]


def test_screens_mailboxes_and_customer_emails_leave_mail_intake_alone(client, db_session, world, monkeypatch):
    import app.api.v1.users as users_api

    t, mb, _ = world
    src = MailIntakeSource(tenant_id=t.id, email="jose@4s.com", provider="zoho", host="imap.zoho.in",
                           app_password_encrypted=encrypt_secret("y"), mode="on", folder="INBOX")
    db_session.add(src)
    db_session.commit()
    before = (db_session.query(MailIntakeSource).count(), db_session.query(MailIntakeLog).count(), src.mode)

    monkeypatch.setattr(users_api, "_detect_and_verify_mailbox", lambda email, pw: ("zoho", "imap.zoho.in"))
    sa = make_user(db_session, role=SUPER_ADMIN, email="sa-ooc2@x.com")
    assert login(client, sa.email).status_code == 200
    r = client.post("/api/v1/ooc-copies/mailboxes", json={"tenant_id": t.id, "email": "imp2@4s.com",
                                                          "app_password": "abcd efgh"}, headers=H)
    assert r.status_code == 201 and r.json()["mode"] == "watch"
    new_id = r.json()["id"]
    r = client.patch(f"/api/v1/ooc-copies/mailboxes/{new_id}", json={"mode": "paused"}, headers=H)
    assert r.json()["mode"] == "paused"
    assert client.post(f"/api/v1/ooc-copies/mailboxes/{new_id}/check", headers=H).status_code == 400
    assert {m["email"] for m in client.get("/api/v1/ooc-copies/mailboxes").json()} == {"imp1@4s.com", "imp2@4s.com"}

    # customer emails: per quotation name + branch picked from the Quotation Master; empty clears
    monkeypatch.setattr(oc, "quotation_master", lambda db, tid: [{"quotation": "JUSDA", "branch": "Anna nagar"}])
    notin = client.put("/api/v1/ooc-copies/quotation-emails",
                       json={"tenant_id": t.id, "quotation": "NOKIA", "branch": "Chennai", "emails": "a@n.com"}, headers=H)
    assert notin.status_code == 400 and "Quotation Master" in notin.json()["detail"]
    bad = client.put("/api/v1/ooc-copies/quotation-emails",
                     json={"tenant_id": t.id, "quotation": "JUSDA", "branch": "Anna nagar", "emails": "ops@jusda"}, headers=H)
    assert bad.status_code == 400 and "ops@jusda" in bad.json()["detail"]
    ok = client.put("/api/v1/ooc-copies/quotation-emails",
                    json={"tenant_id": t.id, "quotation": "JUSDA", "branch": "Anna nagar", "emails": "Ops@Jusda.com; x@y.com"}, headers=H)
    assert ok.status_code == 200 and ok.json()["emails"] == "ops@jusda.com, x@y.com"
    got = client.get("/api/v1/ooc-copies/quotation-emails", params={"tenant_id": t.id}).json()
    # the saved pairs are active (FOXCONN is kept although no longer in the master)
    saved = {(r["quotation"], r["branch"], r["in_master"]) for r in got["rows"] if r["saved"]}
    assert saved == {("FOXCONN TECHNOLOGY", "CHENNAI", False), ("JUSDA", "Anna nagar", True)}
    assert all(r["active"] for r in got["rows"] if r["saved"])
    assert got["master"] == [{"quotation": "JUSDA", "branch": "Anna nagar", "added": True, "waiting": 0}]
    client.put("/api/v1/ooc-copies/quotation-emails",
               json={"tenant_id": t.id, "quotation": "JUSDA", "branch": "Anna nagar", "emails": ""}, headers=H)
    assert db_session.query(OocQuotationEmail).count() == 1

    # sending one by hand is refused unless the mailbox is On
    db_session.add(OocCopy(tenant_id=t.id, mailbox_id=mb.id, message_id="<z>", uid=11, status="would_send"))
    db_session.commit()
    cid = db_session.query(OocCopy).one().id
    r = client.post(f"/api/v1/ooc-copies/copies/{cid}/send", headers=H)
    assert r.status_code == 400 and "Switch the mailbox On" in r.json()["detail"]
    assert client.get("/api/v1/ooc-copies/copies", params={"mailbox_id": mb.id}).json()["counts"] == {"would_send": 1}

    # the list: several statuses at once, search, pages; the counts always cover the whole mailbox
    db_session.add_all([OocCopy(tenant_id=t.id, mailbox_id=mb.id, message_id="<n1>", uid=12, status="no_email", be_no="7654321", party_name="50% Foods"),
                        OocCopy(tenant_id=t.id, mailbox_id=mb.id, message_id="<n2>", uid=13, status="error", erp_job_no="MAA/AI/9"),
                        OocCopy(tenant_id=t.id, mailbox_id="other-mailbox", message_id="<n3>", uid=14, status="error")])
    db_session.commit()

    def listed(**params):
        d = client.get("/api/v1/ooc-copies/copies", params={"mailbox_id": mb.id, **params}).json()
        return d["total"], {r["status"] for r in d["rows"]}, d["counts"]

    counts = {"would_send": 1, "no_email": 1, "error": 1}
    assert listed() == (3, set(counts), counts)
    assert listed(status="error,no_email") == (2, {"error", "no_email"}, counts)
    assert listed(status="error") == (1, {"error"}, counts)
    assert listed(search="ai/9") == (1, {"error"}, counts)
    assert listed(search="50%") == (1, {"no_email"}, counts)
    assert listed(search="%")[0] == 1 and listed(search="765", status="error")[0] == 0
    pages = [client.get("/api/v1/ooc-copies/copies", params={"mailbox_id": mb.id, "limit": 2, "offset": o}).json()["rows"] for o in (0, 2)]
    assert [len(x) for x in pages] == [2, 1] and len({r["id"] for x in pages for r in x}) == 3

    db_session.expire_all()
    assert (db_session.query(MailIntakeSource).count(), db_session.query(MailIntakeLog).count(),
            db_session.get(MailIntakeSource, src.id).mode) == before


def test_test_mode_sends_only_to_the_test_email(db_session, world):
    t, mb, _ = world
    mb.mode, mb.test_email = "test", "me@cargora.ai"
    db_session.commit()
    counts = oc.check(db_session, mb, connect=lambda *a: FakeImap({11: _mail()}), smtp_factory=FakeSmtp)
    assert counts == {"test_sent": 1}
    (_, _, msg), = FakeSmtp.sent
    assert msg["To"] == "me@cargora.ai" and msg["Subject"].startswith("[TEST] ")
    body = msg.get_body(("plain",)).get_content()
    assert "would go to: a@fox.com, b@fox.com" in body and "Nothing was sent to the customer" in body
    row = db_session.query(OocCopy).one()
    assert row.status == "test_sent" and row.sent_at is None and row.test_sent_at is not None


def test_send_test_by_hand_and_test_mode_need_a_test_email(client, db_session, world, monkeypatch):
    t, mb, _ = world
    sa = make_user(db_session, role=SUPER_ADMIN, email="sa-ooc3@x.com")
    assert login(client, sa.email).status_code == 200
    r = client.patch(f"/api/v1/ooc-copies/mailboxes/{mb.id}", json={"mode": "test"}, headers=H)
    assert r.status_code == 400 and "test email" in r.json()["detail"]
    db_session.add(OocCopy(tenant_id=t.id, mailbox_id=mb.id, message_id="<z>", uid=11, status="would_send"))
    db_session.commit()
    cid = db_session.query(OocCopy).one().id
    assert client.post(f"/api/v1/ooc-copies/copies/{cid}/test", headers=H).status_code == 400

    r = client.patch(f"/api/v1/ooc-copies/mailboxes/{mb.id}", json={"test_email": "Me@Cargora.ai", "mode": "test"}, headers=H)
    assert r.status_code == 200 and (r.json()["mode"], r.json()["test_email"]) == ("test", "me@cargora.ai")

    from app.core import mail_intake
    monkeypatch.setattr(mail_intake, "_login", lambda *a: FakeImap({11: _mail()}))
    monkeypatch.setattr(oc.smtplib, "SMTP_SSL", lambda host, port, timeout=60: FakeSmtp(host))
    r = client.post(f"/api/v1/ooc-copies/copies/{cid}/test", headers=H)
    assert r.status_code == 200 and r.json()["status"] == "test_sent"
    assert [m["To"] for _, _, m in FakeSmtp.sent] == ["me@cargora.ai"]


def _waiting_copy(db_session, t, mb, *, status="no_quotation", received_mode="on", days_old=0, uid=11):
    from datetime import datetime, timedelta, timezone

    when = datetime.now(timezone.utc) - timedelta(days=days_old)
    row = OocCopy(tenant_id=t.id, mailbox_id=mb.id, message_id=f"<w{uid}>", uid=uid, subject="s", be_no="5670933",
                  be_date="12-12-2026", port_code="INMAA1", status=status, received_mode=received_mode, received_at=when)
    db_session.add(row)
    db_session.commit()
    return row


def test_a_waiting_copy_is_sent_by_itself_and_charged_once(db_session, world):
    from app.models.ooc_copies import OocCharge
    from app.models.tenant_billing_config import TenantBillingConfig

    t, mb, _ = world
    mb.mode = "on"
    job = db_session.query(ErpJobRegister).one()
    job.quotation_branch = ""                      # not read yet
    db_session.add(TenantBillingConfig(tenant_id=t.id, ooc_copy_rate=2.0))
    db_session.commit()
    row = _waiting_copy(db_session, t, mb)
    imap = FakeImap({11: _mail()})
    assert oc.rematch(db_session, t.id, connect=lambda *a: imap, smtp_factory=FakeSmtp) == {"no_quotation": 1}
    job.quotation_branch = "Chennai"               # the quotation read robot read it
    db_session.commit()
    assert oc.rematch(db_session, t.id, connect=lambda *a: imap, smtp_factory=FakeSmtp) == {"sent": 1}
    assert FakeSmtp.sent[0][2]["To"] == "a@fox.com, b@fox.com"
    (ch,) = db_session.query(OocCharge).all()
    assert (ch.ooc_copy_id, ch.rate) == (row.id, 2.0)
    # Send again never charges twice
    oc.resend(db_session, row, connect=lambda *a: imap, smtp_factory=FakeSmtp)
    assert db_session.query(OocCharge).count() == 1 and len(FakeSmtp.sent) == 2


@pytest.mark.parametrize("received_mode, status, days_old, why", [
    ("watch", "no_quotation", 0, "arrived in watch mode"),        # a Watch copy never goes out when the mode changes
    ("test", "no_job", 0, "arrived in test mode"),
    ("on", "no_email", 5, "more than 3 days"),                     # its email was added too late: a person sends it
    ("on", "no_job", 5, "job was found more than 3 days"),         # its number was read late: likely sent by hand
    ("on", "no_quotation", 5, "quotation was read more than 3 days"),
])
def test_a_waiting_copy_is_not_sent_by_itself_when(db_session, world, received_mode, status, days_old, why):
    from app.models.ooc_copies import OocCharge

    t, mb, _ = world
    mb.mode = "on"
    db_session.commit()
    _waiting_copy(db_session, t, mb, status=status, received_mode=received_mode, days_old=days_old)
    assert oc.rematch(db_session, t.id, connect=lambda *a: FakeImap({11: _mail()}), smtp_factory=FakeSmtp) == {"would_send": 1}
    row = db_session.query(OocCopy).one()
    assert why in row.reason.lower() and FakeSmtp.sent == [] and db_session.query(OocCharge).count() == 0


def test_send_from_cargora_ai_with_reply_to_the_customer(db_session, world, monkeypatch):
    from app.core.config import get_settings

    t, mb, _ = world
    st = get_settings()
    for k, v in (("smtp_host", "smtp.cargora.test"), ("smtp_user", "u"), ("smtp_password", "p"), ("smtp_from", "noreply@cargora.ai")):
        monkeypatch.setattr(st, k, v)
    mb.mode, mb.send_from = "on", "cargora"
    db_session.commit()
    oc.check(db_session, mb, connect=lambda *a: FakeImap({11: _mail()}), smtp_factory=FakeSmtp)
    host, user, msg = FakeSmtp.sent[0]
    assert host == "smtp.cargora.test" and user == "u"
    assert msg["From"] == "4S via Cargora AI <noreply@cargora.ai>" and msg["Reply-To"] == "imp1@4s.com"
    monkeypatch.setattr(st, "smtp_host", "")
    assert oc.cargora_sender_ready() is False


def test_ooc_copies_on_the_bill_and_invoice(db_session, world):
    from datetime import datetime, timezone

    from app.core.billing import calculate_bill, default_billing_config, ooc_usage
    from app.models.ooc_copies import OocCharge

    t, _, _ = world
    for i, rate in enumerate((1.0, 1.0, 2.0)):
        db_session.add(OocCharge(tenant_id=t.id, ooc_copy_id=f"c{i}", rate=rate,
                                 sent_at=datetime(2026, 12, 3 + i, tzinfo=timezone.utc)))
    db_session.commit()
    assert ooc_usage(db_session, t.id, date(2026, 12, 1)) == (3, 4.0)
    assert ooc_usage(db_session, t.id, date(2026, 11, 1)) == (0, 0.0)
    cfg = default_billing_config(t.id)
    cfg.billing_start_date = "2026-01-01"
    bill = calculate_bill(cfg, 0, date(2026, 12, 1), 0, 3, 4.0)
    assert (bill.ooc_copies, bill.ooc_amount, bill.ooc_rate) == (3, 4.0, 1.33)
    assert bill.usage_charges == 4.0
    cfg.billing_start_date = None                  # not live: nothing billed
    assert calculate_bill(cfg, 0, date(2026, 12, 1), 0, 3, 4.0).ooc_amount == 0.0


def test_test_from_date_sends_ready_copies_to_the_test_email_only(db_session, world):
    """"Test from date" (16 Dec 2026): paused mailbox, old copies - the ready one goes to the test email,
    the one whose quotation is not read yet is not even tried, and nothing is charged."""
    from datetime import datetime, timedelta, timezone

    from app.models.ooc_copies import OocCharge

    t, mb, _ = world
    mb.mode, mb.test_email = "paused", "me@cargora.ai"
    db_session.commit()
    ready = _waiting_copy(db_session, t, mb, received_mode="", days_old=2)
    ready.erp_job_no = db_session.query(ErpJobRegister).one().erp_job_no
    waiting = _waiting_copy(db_session, t, mb, received_mode="", days_old=1, uid=12)
    waiting.erp_job_no = "MAA/SI/99999/26-27"                     # its quotation is not read yet
    _waiting_copy(db_session, t, mb, received_mode="", days_old=20, uid=13)   # before the date
    db_session.commit()
    since = datetime.now(timezone.utc) - timedelta(days=10)
    out = oc.test_since(db_session, mb, since, connect=lambda *a: FakeImap({11: _mail()}), smtp_factory=FakeSmtp)
    assert out == {"done": {"test_sent": 1}, "left": 0}
    assert [m["To"] for _, _, m in FakeSmtp.sent] == ["me@cargora.ai"]
    assert db_session.get(OocCopy, ready.id).test_sent_at is not None
    assert db_session.get(OocCopy, waiting.id).status == "no_quotation" and db_session.query(OocCharge).count() == 0
    mb.test_email = ""
    with pytest.raises(ValueError):
        oc.test_since(db_session, mb, since)


def test_every_send_is_in_the_sent_log(client, db_session, world):
    """Sent log (16 Dec 2026): a test send and a live send each leave one line - to, from, Message-ID, result;
    a failed send leaves a failed line."""
    from app.models.ooc_copies import OocSendLog

    t, mb, _ = world
    mb.mode, mb.test_email = "test", "me@cargora.ai"
    db_session.commit()
    oc.check(db_session, mb, connect=lambda *a: FakeImap({11: _mail()}), smtp_factory=FakeSmtp)
    (log,) = db_session.query(OocSendLog).all()
    assert (log.kind, log.ok, log.to_emails, log.would_go_to) == ("test", True, "me@cargora.ai", "a@fox.com, b@fox.com")
    assert ".ooc@" in log.message_id and FakeSmtp.sent[0][2]["Message-ID"] == log.message_id
    assert log.be_no == "5670933" and log.attachments.endswith(".pdf")

    mb.mode = "on"
    db_session.commit()
    row = db_session.query(OocCopy).one()

    class Broken(FakeSmtp):
        def send_message(self, msg):
            raise OSError("relay refused")
    oc.resend(db_session, row, connect=lambda *a: FakeImap({11: _mail()}), smtp_factory=Broken)
    oc.resend(db_session, row, connect=lambda *a: FakeImap({11: _mail()}), smtp_factory=FakeSmtp)
    kinds = [(l.kind, l.ok) for l in db_session.query(OocSendLog).order_by(OocSendLog.sent_at)]
    assert kinds == [("test", True), ("live", False), ("live", True)]

    sa = make_user(db_session, role=SUPER_ADMIN, email="sa-ooclog@x.com")
    login(client, sa.email)
    r = client.get(f"/api/v1/ooc-copies/mailboxes/{mb.id}/send-log").json()
    assert r["summary"] == {"live": 1, "test": 1, "failed": 1, "all": 3, "ok": 2, "today": 3, "week": 3} and r["total"] == 3
    assert client.get(f"/api/v1/ooc-copies/mailboxes/{mb.id}/send-log", params={"result": "failed"}).json()["total"] == 1


def test_tenant_admin_keeps_their_own_ooc_customer_emails(client, db_session, world, monkeypatch):
    """16 Dec 2026: the customer's Tenant Admin adds / changes their own OOC customer emails - never another
    customer's; the mailbox itself stays Super Admin's."""
    from app.models.user import TENANT_ADMIN

    t, mb, _ = world
    other = make_tenant(db_session, name="Other")
    ta = make_user(db_session, role=TENANT_ADMIN, tenant=t, email="ta-ooc@4s.com")
    assert login(client, ta.email).status_code == 200
    monkeypatch.setattr(oc, "quotation_master", lambda db, tid: [{"quotation": "JUSDA", "branch": "Anna nagar"}])
    ok = client.put("/api/v1/ooc-copies/quotation-emails",
                    json={"tenant_id": t.id, "quotation": "JUSDA", "branch": "Anna nagar", "emails": "ops@jusda.com"}, headers=H)
    assert ok.status_code == 200
    assert any(r["quotation"] == "JUSDA" for r in
               client.get("/api/v1/ooc-copies/quotation-emails", params={"tenant_id": t.id}).json()["rows"])
    assert client.get("/api/v1/ooc-copies/quotation-emails", params={"tenant_id": other.id}).status_code == 403
    assert client.put("/api/v1/ooc-copies/quotation-emails", headers=H,
                      json={"tenant_id": other.id, "quotation": "JUSDA", "branch": "Anna nagar", "emails": "a@b.com"}).status_code == 403
    assert client.get("/api/v1/ooc-copies/mailboxes").status_code == 403


def test_mail_footer_names_the_customer_and_can_be_switched_off(db_session, world):
    """16 Dec 2026: every OOC mail ends with "Delivered by <customer> - ..." unless switched off."""
    t, mb, _ = world
    mb.mode, mb.test_email = "test", "me@cargora.ai"
    db_session.commit()
    oc.check(db_session, mb, connect=lambda *a: FakeImap({11: _mail()}), smtp_factory=FakeSmtp)
    body = FakeSmtp.sent[-1][2].get_body(("plain",)).get_content()
    assert "Delivered by 4S – your Out of Charge copy" in body and "OOC Copy Forwarding" in body
    mb.footer_on = False
    db_session.commit()
    assert oc.footer_for(mb) == ""
    mb.footer_on, mb.footer_text = True, "Sent for {company} by Cargora AI"
    assert oc.footer_for(mb) == "Sent for 4S by Cargora AI"


def test_every_quotation_pair_is_listed_not_active_until_switched_on(client, db_session, world, monkeypatch):
    """16 Dec 2026: Customer emails lists every quotation name + branch (Quotation Master + the ones the robot
    read on ERP jobs) as not active; fill the emails, switch it on - only then is it forwarded."""
    t, mb, _ = world
    sa = make_user(db_session, role=SUPER_ADMIN, email="sa-ooc-act@x.com")
    assert login(client, sa.email).status_code == 200
    monkeypatch.setattr(oc, "quotation_master", lambda db, tid: [{"quotation": "JUSDA", "branch": "Anna nagar"}])
    db_session.add(ErpJobRegister(tenant_id=t.id, erp_job_no="BLR/AI/1/26-27", party_name="TEREX", job_type="Import",
                                  quotation="EXPEDITORS INTERNATIONAL (INDIA) PVT LTD", quotation_branch="BANGALORE"))
    db_session.commit()
    url = "/api/v1/ooc-copies/quotation-emails"
    rows = {(r["quotation"], r["branch"]): r for r in client.get(url, params={"tenant_id": t.id}).json()["rows"]}
    for pair in [("JUSDA", "Anna nagar"), ("EXPEDITORS INTERNATIONAL (INDIA) PVT LTD", "BANGALORE")]:
        assert rows[pair]["active"] is False and rows[pair]["saved"] is False and rows[pair]["emails"] == ""

    exp = {"tenant_id": t.id, "quotation": "EXPEDITORS INTERNATIONAL (INDIA) PVT LTD", "branch": "BANGALORE"}
    assert client.put(url, json={**exp, "emails": "", "active": True}, headers=H).status_code == 400
    r = client.put(url, json={**exp, "emails": "ops@expd.com", "active": False}, headers=H)   # emails first, not on
    assert r.status_code == 200 and r.json()["active"] is False
    assert oc.emails_for(db_session, t.id, exp["quotation"], "BANGALORE")[0] == []
    r = client.put(url, json={**exp, "emails": "ops@expd.com", "active": True}, headers=H)
    assert r.json()["active"] is True
    assert oc.emails_for(db_session, t.id, exp["quotation"], "BANGALORE (3)")[0] == ["ops@expd.com"]
    top = client.get(url, params={"tenant_id": t.id}).json()
    assert top["rows"][0]["quotation"].startswith("EXPEDITORS") or top["rows"][0]["active"]
    assert top["active"] == sum(1 for x in top["rows"] if x["active"])


def test_live_from_sends_the_copies_since_then_whatever_mode_they_came_in(db_session, world):
    """16 Dec 2026: "Live from" - with the mailbox On, a copy received since that time (also in Watch, also held
    as would-send) goes to its customer once ready; an older one waits for a person's Send."""
    from datetime import datetime, timedelta, timezone

    t, mb, _ = world
    mb.mode = "on"
    mb.live_from = datetime.now(timezone.utc) - timedelta(hours=6)
    db_session.commit()
    _waiting_copy(db_session, t, mb, status="would_send", received_mode="watch", uid=11)          # this morning
    old = _waiting_copy(db_session, t, mb, status="no_email", received_mode="watch", days_old=1, uid=12)
    imap = FakeImap({11: _mail(), 12: _mail()})
    assert oc.rematch(db_session, t.id, connect=lambda *a: imap, smtp_factory=FakeSmtp) == {"sent": 1, "would_send": 1}
    db_session.refresh(old)
    assert old.status == "would_send" and "watch mode" in old.reason and len(FakeSmtp.sent) == 1
    # matched again: the sent one is not sent twice
    assert oc.rematch(db_session, t.id, connect=lambda *a: imap, smtp_factory=FakeSmtp) == {}
    assert len(FakeSmtp.sent) == 1

    # a copy since Live from whose pair is set on only after 3 days waits for a person's Send
    old.status = "sent"                                            # (out of the way)
    late = _waiting_copy(db_session, t, mb, status="no_email", received_mode="watch", days_old=0, uid=13)
    mb.live_from = datetime.now(timezone.utc) - timedelta(days=5)
    late.received_at = datetime.now(timezone.utc) - timedelta(days=4)
    db_session.commit()
    for _ in range(2):
        oc.rematch(db_session, t.id, connect=lambda *a: FakeImap({13: _mail()}), smtp_factory=FakeSmtp)
    db_session.refresh(late)
    assert late.status == "would_send" and len(FakeSmtp.sent) == 1


def test_the_same_be_mailed_again_is_not_sent_twice(db_session, world):
    """16 Dec 2026: ICEGATE sometimes mails the same OOC twice - the second is "duplicate": not sent, not charged.
    Send by hand still sends it."""
    from app.models.ooc_copies import OocCharge

    t, mb, _ = world
    mb.mode = "on"
    db_session.commit()
    first = _waiting_copy(db_session, t, mb, status="no_email", uid=11)
    second = _waiting_copy(db_session, t, mb, status="no_email", uid=12)
    imap = FakeImap({11: _mail(), 12: _mail()})
    assert oc.rematch(db_session, t.id, connect=lambda *a: imap, smtp_factory=FakeSmtp) == {"sent": 1, "duplicate": 1}
    db_session.refresh(first)
    db_session.refresh(second)
    dup = second if second.status == "duplicate" else first
    assert "already sent" in dup.reason and len(FakeSmtp.sent) == 1 and db_session.query(OocCharge).count() == 1
    assert oc.rematch(db_session, t.id, connect=lambda *a: imap, smtp_factory=FakeSmtp) == {}     # not matched again
    oc.resend(db_session, dup, connect=lambda *a: imap, smtp_factory=FakeSmtp)                      # a person's Send
    assert dup.status == "sent" and len(FakeSmtp.sent) == 2


def test_tenant_admin_sees_their_own_sent_log(client, db_session, world):
    from datetime import datetime, timezone

    from app.models.ooc_copies import OocSendLog
    from app.models.user import TENANT_ADMIN

    t, mb, _ = world
    other = make_tenant(db_session, name="Other2")
    db_session.add(OocSendLog(tenant_id=t.id, mailbox_id=mb.id, ooc_copy_id="c1", kind="live", to_emails="a@b.com",
                              be_no="5670933", ok=True, sent_at=datetime.now(timezone.utc)))
    db_session.commit()
    ta = make_user(db_session, role=TENANT_ADMIN, tenant=t, email="ta-log@4s.com")
    assert login(client, ta.email).status_code == 200
    got = client.get("/api/v1/ooc-copies/send-log", params={"tenant_id": t.id}).json()
    assert got["total"] == 1 and got["rows"][0]["be_no"] == "5670933" and got["summary"]["live"] == 1
    assert (got["summary"]["all"], got["summary"]["today"], got["summary"]["week"]) == (1, 1, 1)
    x = client.get("/api/v1/ooc-copies/send-log", params={"tenant_id": t.id, "export": "true"})
    assert x.status_code == 200 and x.content[:2] == b"PK"
    assert client.get("/api/v1/ooc-copies/send-log", params={"tenant_id": other.id}).status_code == 403
    assert client.get(f"/api/v1/ooc-copies/mailboxes/{mb.id}/send-log").status_code == 403
