"""LEO copies (export) beside OOC copies: ICEGATE's final LEO copy of a Shipping Bill from a LEO mailbox, matched to
the export job only, sent to the LEO customer emails only, charged like an OOC copy; OOC and LEO never mix."""
from datetime import date, datetime, timezone

from app.core import dsr
from app.core import ooc_copies as oc
from app.core.mail_crypto import encrypt_secret
from app.models.erp_job_register import ErpJobRegister
from app.models.ooc_copies import OocCharge, OocCopy, OocMailbox, OocQuotationEmail, OocSendLog
from app.models.user import SUPER_ADMIN
from tests.conftest import login, make_user
from tests.test_ooc_automation import H, FakeImap, FakeSmtp, _mail, world  # noqa: F401


def _leo(number="5670933", msgid="<leo1@icegate>") -> bytes:
    return (_mail(msgid=msgid).replace(b"Electronic Final OOC copy of BoE for  Bill of Entry  No5670933",
                                       b"Electronic Final LEO copy of SB for  Shipping Bill  No" + number.encode())
            .replace(b"INMAA1BE", b"INMAA1SB"))


def _leo_world(db, t, *, emails="x@export.com", mode="on"):
    # the import job of `world` has the SAME number and date as this export job's Shipping Bill
    db.add(ErpJobRegister(tenant_id=t.id, erp_job_no="MAA/SE/00009/26-27", job_type="Export", trans_mode="Sea",
                          party_name="EXPORTER", be_sb_no="5670933", be_sb_date=date(2026, 12, 12),
                          load_port="(INMAA1) Chennai", quotation="FOXCONN TECHNOLOGY", quotation_branch="Chennai"))
    if emails:
        db.add(OocQuotationEmail(tenant_id=t.id, copy_kind="leo", quotation="FOXCONN TECHNOLOGY",
                                 quotation_key="FOXCONN TECHNOLOGY", branch="CHENNAI", branch_key="CHENNAI", emails=emails))
    mb = OocMailbox(tenant_id=t.id, copy_kind="leo", email="imp1@4s.com", provider="zoho", host="imap.zoho.in",
                    app_password_encrypted=encrypt_secret("pw"), mode=mode, last_uid=10)
    db.add(mb)
    db.commit()
    return mb


def test_a_leo_copy_goes_to_the_export_jobs_leo_emails_and_is_charged_like_an_ooc_copy(db_session, world):  # noqa: F811
    t, ooc_box, _ = world
    mb = _leo_world(db_session, t)
    imap = FakeImap({11: _mail(), 12: _leo(), 13: _leo(msgid="<leo2@icegate>")})    # the OOC mail is left alone here
    assert oc.check(db_session, mb, connect=lambda *a: imap, smtp_factory=FakeSmtp) == {"sent": 1, "duplicate": 1}
    row = db_session.query(OocCopy).filter_by(status="sent").one()
    assert (row.copy_kind, row.be_no, row.be_date, row.port_code) == ("leo", "5670933", "12-12-2026", "INMAA1")
    assert (row.erp_job_no, row.emails) == ("MAA/SE/00009/26-27", "x@export.com")
    (_, _, msg), = FakeSmtp.sent
    assert msg["To"] == "x@export.com" and "Let Export Order" in msg.get_body().get_content()
    assert [p.get_filename() for p in msg.iter_attachments()] == ["567093312122026INMAA1SB1151220261057.pdf"]
    assert db_session.query(OocCharge).one().rate == 1.0
    assert db_session.query(OocSendLog).one().copy_kind == "leo"
    # a Daily Status Report never takes a LEO copy for the import job's OOC
    jobs = db_session.query(ErpJobRegister).filter_by(erp_job_no="MAA/SI/00001/26-27").all()
    assert dsr.ooc_dates(db_session, t.id, jobs) == {}


def test_the_ooc_mailbox_leaves_leo_copies_alone(db_session, world):  # noqa: F811
    t, ooc_box, _ = world
    _leo_world(db_session, t)
    db_session.query(ErpJobRegister).filter_by(job_type="Export").delete()
    imap = FakeImap({11: _leo(), 12: _mail()})
    assert oc.check(db_session, ooc_box, connect=lambda *a: imap, smtp_factory=FakeSmtp) == {"would_send": 1}
    assert db_session.query(OocCopy).one().emails == "a@fox.com, b@fox.com"


def test_ooc_emails_are_never_used_for_a_leo_copy(db_session, world):  # noqa: F811
    t, *_ = world
    mb = _leo_world(db_session, t, emails="")
    oc.check(db_session, mb, connect=lambda *a: FakeImap({11: _leo()}), smtp_factory=FakeSmtp)
    assert db_session.query(OocCopy).one().status == "no_email" and FakeSmtp.sent == []


def test_a_leo_copy_never_takes_an_import_job(db_session, world):  # noqa: F811
    t, *_ = world
    mb = _leo_world(db_session, t)
    db_session.query(ErpJobRegister).filter_by(job_type="Export").delete()
    db_session.commit()
    oc.check(db_session, mb, connect=lambda *a: FakeImap({11: _leo()}), smtp_factory=FakeSmtp)
    row = db_session.query(OocCopy).one()
    assert row.status == "no_job" and "Shipping Bill 5670933" in row.reason and FakeSmtp.sent == []


def test_a_waiting_leo_copy_goes_once_the_quotation_is_read(db_session, world):  # noqa: F811
    t, *_ = world
    mb = _leo_world(db_session, t)
    job = db_session.query(ErpJobRegister).filter_by(job_type="Export").one()
    job.quotation = job.quotation_branch = ""
    db_session.commit()
    imap = FakeImap({11: _leo()})
    oc.check(db_session, mb, connect=lambda *a: imap, smtp_factory=FakeSmtp)
    row = db_session.query(OocCopy).one()
    row.received_at = datetime.now(timezone.utc)
    assert row.status == "no_quotation"
    job.quotation, job.quotation_branch = "FOXCONN TECHNOLOGY", "Chennai"
    db_session.commit()
    assert oc.rematch(db_session, t.id, connect=lambda *a: imap, smtp_factory=FakeSmtp) == {"sent": 1}
    assert FakeSmtp.sent[0][2]["To"] == "x@export.com"


def test_the_screen_keeps_the_two_lists_apart(client, db_session, world, monkeypatch):  # noqa: F811
    import app.api.v1.users as users_api

    t, ooc_box, _ = world
    monkeypatch.setattr(users_api, "_detect_and_verify_mailbox", lambda email, pw: ("zoho", "imap.zoho.in"))
    monkeypatch.setattr(oc, "quotation_master", lambda db, tid: [{"quotation": "FOXCONN TECHNOLOGY", "branch": "Chennai"}])
    sa = make_user(db_session, role=SUPER_ADMIN, email="sa-leo@x.com")
    assert login(client, sa.email).status_code == 200
    url = "/api/v1/ooc-copies"
    body = {"tenant_id": t.id, "email": "imp1@4s.com", "app_password": "abcd efgh", "copy_kind": "leo"}
    r = client.post(f"{url}/mailboxes", json=body, headers=H)              # the same address as the OOC mailbox
    assert r.status_code == 201 and r.json()["copy_kind"] == "leo" and "Let Export Order" in r.json()["footer_preview"]
    assert client.post(f"{url}/mailboxes", json=body, headers=H).status_code == 409
    assert [m["id"] for m in client.get(f"{url}/mailboxes").json()] == [ooc_box.id]
    assert [m["id"] for m in client.get(f"{url}/mailboxes", params={"copy_kind": "leo"}).json()] == [r.json()["id"]]
    assert client.get(f"{url}/mailboxes", params={"copy_kind": "x"}).status_code == 422
    assert client.put(f"{url}/quotation-emails", headers=H, json={
        "tenant_id": t.id, "copy_kind": "leo", "quotation": "FOXCONN TECHNOLOGY", "branch": "Chennai", "emails": "x@export.com"}).status_code == 200

    def emails(**p):
        return [x["emails"] for x in client.get(f"{url}/quotation-emails", params={"tenant_id": t.id, **p}).json()["rows"]]
    assert emails() == ["a@fox.com, b@fox.com"] and emails(copy_kind="leo") == ["x@export.com"]
