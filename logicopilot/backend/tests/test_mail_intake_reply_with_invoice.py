"""RD-0044: an export agent's "RE:" that brings the invoice of a shipment with no job is sent as a new pre-alert."""
from datetime import date

import pytest

from app.core import mail_intake as M
from app.models.email_seen import EmailSeen
from app.models.erp_job_register import ErpJobRegister
from app.models.job import Job
from app.models.mail_intake import MailIntakeLog
from tests.test_mail_intake import FakeIMAP, _check, setup  # noqa: F401 - the fixture
from tests.test_mail_intake_documents import DocIMAP
from tests.test_mail_intake_reply_new_shipment import _job_with

AGENT = "harini.m@kuehne-nagel.com"
SUBJECT = "RE: #TN#1079451679: PRE-ALERT // NEWALL ENGINEERING // NOKIA"
INVOICE = ("image001.png", "INV 2179 - BATAM (SEA).pdf")


def _run(db, src, mails, *, kind="Sea Export", check="on"):
    src.mode, src.last_uid, src.uid_validity, src.shipment_check, src.shipment_type = "on", 0, "77", check, kind
    db.commit()
    dest = FakeIMAP({})
    _check(db, src, connect=lambda s: DocIMAP(mails), connect_dest=lambda b: dest)
    return {r.uid: r for r in db.query(MailIntakeLog).all()}, dest


def _one(db, src, subject=SUBJECT, files=INVOICE, sender=AGENT, **kw):
    rows, dest = _run(db, src, {1: (sender, subject, "", tuple(files))}, **kw)
    return rows[1], dest


def test_the_invoice_in_a_reply_is_sent(db_session, setup):
    row, dest = _one(db_session, setup[2])
    assert row.decision == "forwarded" and len(dest.appended) == 1
    assert "brings the invoice (inv 2179 - batam (sea).pdf)" in row.reason


@pytest.mark.parametrize("change", [
    {"files": ("CUSTOMER BOOKING CONFIRMATION.pdf",)},
    {"files": ("BAL SWB Copy1829.pdf", "Export CheckList-MAASE0394826-27-INV.pdf")},
    {"files": ("Import invoice 10669612.pdf",)},
    {"files": ("DN  invoice No. list..xlsx",)},
    {"files": ("invoice.png",)},
    {"files": ("Scomet Declaration for INVOICE E262713788.pdf",)},
    {"files": ()},
    {"sender": "exports2@4s.com"},
    {"kind": "Sea Import"},
    {"check": "off"},
    {"subject": "RE: CHECKLIST FOR APPROVAL // PRE-ALERT // 1079451679 // NOKIA"},
    {"subject": "RE: PRE-ALERT // SEA FREIGHT QUOTE // 1079336766 // NOKIA"},
    {"subject": "RE: PRE-ALERT // NEED DOCS // NOKIA"},
])
def test_every_other_reply_stays_skipped(db_session, setup, change):
    row, dest = _one(db_session, setup[2], **change)
    assert row.decision == "skipped" and dest.appended == []


def test_a_number_that_is_a_job_stays_skipped(db_session, setup):
    t, _, src = setup
    _job_with(db_session, t.id, "1079451679")
    assert _one(db_session, src)[0].decision == "skipped"


def test_a_mail_forwarded_by_hand_that_became_a_job_counts(db_session, setup):
    t, _, src = setup
    _job_with(db_session, t.id, "OTHER12345")
    job = db_session.query(Job).one()
    db_session.add(EmailSeen(message_id="<hand@x>", subject="Fwd: #TN#1079451679: NEWALL", job_id=job.id,
                             verdict="job_created"))
    db_session.commit()
    assert _one(db_session, src)[0].decision == "skipped"


def test_an_invoice_already_typed_into_the_erp_stays_skipped(db_session, setup):
    t, _, src = setup
    db_session.add(ErpJobRegister(tenant_id=t.id, erp_job_no="MAA/SE/04124/26-27", job_date=date.today(),
                                  invoice_no="2629002543"))
    db_session.commit()
    row, _ = _one(db_session, src, files=("Exp Inv - 2629002543 - 15.12.2026.pdf",))
    assert row.decision == "skipped"


def test_only_the_first_reply_of_a_shipment_is_sent(db_session, setup):
    rows, dest = _run(db_session, setup[2], {1: (AGENT, SUBJECT, "", INVOICE), 2: (AGENT, SUBJECT, "", INVOICE)})
    assert rows[1].decision == "forwarded" and rows[2].decision != "forwarded" and len(dest.appended) == 1


@pytest.mark.parametrize("verdict,files,sent", [
    ("no_documents", ("20261229072323359.pdf", "E-Way Bill System.pdf"), True),
    ("no_documents", ("CUSTOMER BOOKING CONFIRMATION.pdf",), False),
    ("job_created", ("20261229072323359.pdf",), False),
])
def test_documents_after_a_first_mail_that_made_no_job(db_session, setup, verdict, files, sent):
    """Husky 1079714503: the first mail had nothing attached, the reply carried unnamed scans."""
    src = setup[2]
    mail = "1079714503 // HUSKY PJ 146678 // PRE-ALERT // NOKIA"
    rows, _ = _run(db_session, src, {1: (AGENT, mail, "", ())})
    assert rows[1].decision == "forwarded"
    db_session.add(EmailSeen(message_id=rows[1].message_id, subject=mail, verdict=verdict))
    db_session.commit()
    src.last_uid = 1
    db_session.commit()
    dest = FakeIMAP({})
    _check(db_session, src, connect=lambda s: DocIMAP({1: (AGENT, mail, "", ()), 2: (AGENT, "RE: " + mail, rows[1].message_id, files)}),
           connect_dest=lambda b: dest)
    row = db_session.query(MailIntakeLog).filter(MailIntakeLog.uid == 2).one()
    assert (row.decision == "forwarded") is sent


@pytest.mark.parametrize("name,yes", [
    ("scania_bq5260000661-inv.pdf", True), ("inv1007960411 (1).pdf", True), ("cat mexico ci-1059 msdui sea.pdf", True),
    ("tax invoice.pdf", True), ("inventory.xlsx", False), ("0929 - nic.einvoice.web.pdf", False), ("special.pdf", False),
])
def test_invoice_file_names(name, yes):
    assert bool(M._INVOICE_FILE.search(name.replace("_", " "))) is yes
