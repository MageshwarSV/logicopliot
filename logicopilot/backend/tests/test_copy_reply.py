"""LEO copies as a reply-all (app/core/copy_reply.py): the conversation where the checklist was sent, else the
pre-alert; internal mails never reach the customer; nothing is sent in Watch; charged like an OOC copy."""
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

import pytest

from app.core import copy_reply as cr
from app.core import ooc_copies as oc
from app.core import support_alerts, support_reminders
from app.core.mail_crypto import encrypt_secret
from app.models.connected_mailbox import ConnectedMailbox
from app.models.erp_job_register import ErpJobRegister
from app.models.mail_intake import MailIntakeLog, MailIntakeSource
from app.models.ooc_copies import OocCharge, OocCopy, OocSendLog
from app.models.support_activity import SupportActivity
from app.models.user import SUPER_ADMIN
from tests.conftest import login, make_user
from tests.test_leo_copies import _leo, _leo_world
from tests.test_ooc_automation import H, FakeImap, FakeSmtp, world  # noqa: F401

T0 = datetime(2026, 12, 14, 5, tzinfo=timezone.utc)
CUST, ARUN, BOSS = "ship@exporter.com", "arun@4s.com", "boss@4s.com"


class Box:
    """The Mail intake mailbox: its log rows and its mails."""

    def __init__(self, db, t):
        self.db, self.t, self.mails = db, t, {}
        self.src = MailIntakeSource(tenant_id=t.id, email=ARUN, provider="zoho", host="h", mode="on", folder="INBOX",
                                    app_password_encrypted=encrypt_secret("x"))
        db.add(self.src)
        db.commit()

    def add(self, subject, frm, to, cc=(), text="Hello", file="", mid=None):
        uid = len(self.mails) + 1
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = frm, ", ".join(to), subject
        if cc:
            m["Cc"] = ", ".join(cc)
        m["Message-ID"] = mid or f"<m{uid}@x>"
        m["Date"] = "Mon, 14 Dec 2026 10:00:00 +0530"
        m.set_content(text)
        if file:
            m.add_attachment(b"%PDF", maintype="application", subtype="pdf", filename=file)
        self.mails[uid] = m.as_bytes()
        self.db.add(MailIntakeLog(tenant_id=self.t.id, source_id=self.src.id, message_id=f"<m{uid}@x>", uid=uid, sender=frm,
                                  subject=subject, decision="skipped", created_at=T0 + timedelta(hours=uid)))
        self.db.commit()

    def reader(self):
        return cr.Reader(self.db, connect=lambda *a: FakeImap(self.mails))


@pytest.fixture()
def leo(db_session, world):  # noqa: F811
    t, *_ = world
    mb = _leo_world(db_session, t, emails="", mode="on")
    mb.send_how, mb.branch_how, mb.email = "off", {"MAA": "reply"}, "leo@4s.com"
    job = db_session.query(ErpJobRegister).filter_by(job_type="Export").one()
    job.branch = "MAA"
    job.invoice_no, job.quotation, job.quotation_branch = "INV-2026-778", "", ""
    db_session.add(ConnectedMailbox(email="cargora@axiora.ai", provider="zoho", encrypted_app_password=encrypt_secret("x"))
                   if hasattr(ConnectedMailbox, "encrypted_app_password") else _connected())
    db_session.commit()
    return t, mb, Box(db_session, t)


def _connected():
    need = {c.name: "x" for c in ConnectedMailbox.__table__.columns
            if not c.nullable and c.default is None and c.server_default is None and c.name != "id"}
    return ConnectedMailbox(**{**need, "email": "cargora@axiora.ai"})


def _run(db, mb, box):
    with_ = box.reader()
    oc.check(db, mb, connect=lambda *a: FakeImap({11: _leo()}), smtp_factory=FakeSmtp, reader=with_)
    return db.query(OocCopy).filter_by(copy_kind="leo").one()


def test_reply_goes_to_the_checklist_conversation_and_skips_the_internal_mail(db_session, leo):
    t, mb, box = leo
    box.add("Pre alert INV-2026-778", CUST, [ARUN])                                               # the pre-alert
    box.add("Docs INV-2026-778", ARUN, [CUST], cc=[BOSS, "ops@exporter.com", "cargora@axiora.ai"],
            text="Please find attached the check list for approval.")
    box.add("RE: Docs INV-2026-778", CUST, [ARUN], cc=["ops@exporter.com", "no-reply@exporter.com"], text="Approved")
    box.add("RE: Docs INV-2026-778", ARUN, [BOSS], text="Internal: customer has not paid")        # never the target
    row = _run(db_session, mb, box)
    assert row.status == "sent" and row.reply["chain"] == "DOCS INV-2026-778"
    msg = FakeSmtp.sent[0][2]
    assert msg["To"] == CUST and msg["Cc"] == f"{ARUN}, ops@exporter.com"
    assert msg["Subject"] == "RE: Docs INV-2026-778" and msg["In-Reply-To"] == "<m3@x>"
    body = msg.get_body(("plain",)).get_content()
    assert "Shipping Bill No: 5670933" in body and "Invoice No: INV-2026-778" in body and "not paid" not in body
    assert "<table" in msg.get_body(("html",)).get_content()
    assert [p.get_filename() for p in msg.iter_attachments()] == ["567093312122026INMAA1SB1151220261057.pdf"]
    assert db_session.query(OocCharge).one().rate == 1.0                                          # like an OOC copy
    assert db_session.query(OocSendLog).one().copy_kind == "leo"


def test_no_checklist_mail_means_the_pre_alert(db_session, leo):
    t, mb, box = leo
    mb.mode = "watch"
    box.add("Pre alert INV-2026-778", CUST, [ARUN])
    box.add("Truck for INV-2026-778", "driver@trucks.com", [ARUN])
    row = _run(db_session, mb, box)
    assert row.status == "would_send" and row.reply["chain"] == "PRE ALERT INV-2026-778" and row.emails == f"{CUST}, {ARUN}"
    assert "pre-alert" in row.reason and FakeSmtp.sent == [] and db_session.query(OocCharge).count() == 0


def test_a_checklist_quoted_or_sent_only_inside_is_no_proof(db_session, leo):
    t, mb, box = leo
    mb.mode = "watch"
    box.add("Pre alert INV-2026-778", CUST, [ARUN])
    box.add("Truck INV-2026-778", ARUN, ["driver@trucks.com"], text="Come at 5\n\nFrom: x\nSubject: checklist")
    box.add("Check INV-2026-778", ARUN, [BOSS], file="Checklist.pdf")
    assert _run(db_session, mb, box).reply["chain"] == "PRE ALERT INV-2026-778"


def test_checklists_to_different_companies_wait_for_a_person(client, db_session, leo):
    t, mb, box = leo
    box.add("Docs A INV-2026-778", ARUN, [CUST], file="Checklist-1.pdf")
    box.add("Docs B INV-2026-778", ARUN, ["x@agent.com"], file="Checklist-1.pdf")
    row = _run(db_session, mb, box)
    assert row.status == "pick_chain" and FakeSmtp.sent == [] and len(row.reply["chains"]) == 2
    sa = make_user(db_session, role=SUPER_ADMIN, email="sa-pick@x.com")
    assert login(client, sa.email).status_code == 200
    url = f"/api/v1/ooc-copies/copies/{row.id}/pick-chain"
    assert client.post(url, json={"chain": "nope"}, headers=H).status_code == 400
    got = client.post(url, json={"chain": "DOCS A INV-2026-778"}, headers=H).json()
    assert got["status"] == "would_send" and got["emails"] == f"{CUST}, {ARUN}" and FakeSmtp.sent == []
    db_session.refresh(row)
    box.add("RE: Docs A INV-2026-778", CUST, [ARUN], text="ok")                     # newer mail: the pick stays
    oc.resend(db_session, row, connect=lambda *a: FakeImap({11: _leo()}), smtp_factory=FakeSmtp, reader=box.reader())
    assert row.status == "sent" and FakeSmtp.sent[0][2]["In-Reply-To"] == "<m3@x>"


def test_nothing_found_or_a_mailbox_that_does_not_open_waits(db_session, leo):
    t, mb, box = leo
    row = _run(db_session, mb, box)
    assert row.status == "no_chain" and FakeSmtp.sent == []
    box.add("Pre alert INV-2026-778", CUST, [ARUN])

    def broken(*a):
        raise OSError("down")
    kw = {"connect": lambda *a: FakeImap({11: _leo()}), "smtp_factory": FakeSmtp}
    oc.rematch(db_session, t.id, reader=cr.Reader(db_session, connect=broken), **kw)
    assert row.status == "no_chain" and "could not be read" in row.reason
    row.received_at = datetime.now(timezone.utc)
    oc.rematch(db_session, t.id, reader=box.reader(), **kw)
    assert row.status == "sent" and len(FakeSmtp.sent) == 1


def test_another_mail_under_the_same_number_is_not_used(db_session, leo):
    t, mb, box = leo
    box.add("Pre alert INV-2026-778", CUST, [ARUN], mid="<other@x>")
    assert _run(db_session, mb, box).status == "no_chain"


def test_a_test_mail_goes_to_the_test_email_only(db_session, leo):
    t, mb, box = leo
    mb.mode, mb.test_email = "test", "me@axiora.ai"
    box.add("Pre alert INV-2026-778", CUST, [ARUN])
    row = _run(db_session, mb, box)
    msg = FakeSmtp.sent[0][2]
    assert row.status == "test_sent" and msg["To"] == "me@axiora.ai" and msg["Cc"] is None and msg["In-Reply-To"] is None
    assert CUST in msg.get_body(("plain",)).get_content() and db_session.query(OocCharge).count() == 0


def test_our_group_is_told_once_and_again_when_it_works(db_session, leo, monkeypatch):
    t, mb, _ = leo
    said = []
    monkeypatch.setattr(support_reminders, "say", lambda db, text: said.append(text) or True)
    mb.last_error = "error: b'[AUTHENTICATIONFAILED] Invalid credentials(Failure)'"
    db_session.commit()
    assert [support_alerts._tell_group(db_session) for _ in range(3)] == [1, 0, 0]
    assert "leo@4s.com" in said[0] and "app password" in said[0]
    assert support_alerts._tell_group(db_session, datetime.now(timezone.utc) + timedelta(hours=25)) == 1
    mb.last_error = ""
    db_session.commit()
    assert [support_alerts._tell_group(db_session) for _ in range(2)] == [1, 0] and "works again" in said[-1]
    assert db_session.query(SupportActivity).count() == 3


def test_a_mailbox_that_does_not_open_never_falls_back_to_the_email_list(db_session, leo):
    t, mb, box = leo
    box.add("Pre alert INV-2026-778", CUST, [ARUN])
    row = _run(db_session, mb, box)
    ready = {"status": "ready", "reason": "", "erp_job_no": row.erp_job_no, "emails": ["list@exporter.com"]}

    def broken(*a):
        raise OSError("down")
    kw = {"received_at": row.received_at}
    assert oc._route(db_session, mb, dict(ready), reader=cr.Reader(db_session, connect=broken), **kw)["status"] == "no_chain"
    db_session.query(MailIntakeLog).delete()                      # really no mail: the customer emails that are set
    assert oc._route(db_session, mb, dict(ready), reader=box.reader(), **kw)["emails"] == ["list@exporter.com"]


def test_each_branch_sends_its_own_way(client, db_session, leo):
    t, mb, box = leo
    box.add("Pre alert INV-2026-778", CUST, [ARUN])
    job = db_session.query(ErpJobRegister).filter_by(job_type="Export").one()
    job.branch = "BLR"                                            # nobody chose for Bangalore: nothing goes
    db_session.commit()
    row = _run(db_session, mb, box)
    assert row.status == "branch_off" and "BLR" in row.reason and FakeSmtp.sent == []
    kw = {"connect": lambda *a: FakeImap({11: _leo()}), "smtp_factory": FakeSmtp, "reader": box.reader()}
    oc.resend(db_session, row, **kw)                              # not by the Send button either
    assert row.status == "branch_off" and FakeSmtp.sent == []
    sa = make_user(db_session, role=SUPER_ADMIN, email="sa-branch@x.com")
    assert login(client, sa.email).status_code == 200
    url = f"/api/v1/ooc-copies/mailboxes/{mb.id}"
    assert client.patch(url, json={"branch_how": {"BLR": "maybe"}}, headers=H).status_code == 422
    assert client.patch(url, json={"branch_how": {"XXX": "reply"}}, headers=H).status_code == 400
    got = client.patch(url, json={"branch_how": {"BLR": "emails"}}, headers=H).json()
    assert got["branch_how"] == {"MAA": "reply", "BLR": "emails"} and got["branches"] == ["BLR", "MAA"]
    db_session.refresh(mb)
    oc.rematch(db_session, t.id, **kw)                            # by quotation: none read yet, so it waits
    assert row.status == "no_quotation" and row.reply is None and FakeSmtp.sent == []
    client.patch(url, json={"branch_how": {"BLR": "reply"}}, headers=H)
    db_session.refresh(mb)
    row.received_at = datetime.now(timezone.utc) - timedelta(days=5)
    row.status = "branch_off"
    oc.rematch(db_session, t.id, **kw)                            # switched on later: an old copy waits for a person
    assert row.status == "would_send" and FakeSmtp.sent == []


def test_the_copy_mails_never_name_cargora():
    """29 Dec 2026: 4S's customers must not see which system sends the copies."""
    from types import SimpleNamespace

    from app.core import ooc_copies as oc

    mail = {"subject": "Copy", "from": "a@icegate.gov.in", "date": "", "text": "", "body": "", "pdfs": [("a.pdf", b"%PDF")]}
    for kind in ("ooc", "leo"):
        footer = oc.footer_default(kind).replace("{company}", "4S Logistics")
        msg = oc.build_forward("exports@4s.com", mail, ["a@b.com"], footer=footer, kind=kind)
        assert footer.startswith("Delivered by 4S Logistics") and "cargora" not in msg.as_string().lower()
        assert msg[oc.COPY_HEADER] == f"{kind}-copy"
