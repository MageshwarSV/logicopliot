"""A new pre-alert sent as a reply ("RE: ... BL <number>") goes through when its number has no job in Cargora and it
carries documents (24 Dec 2026: Jusda's BL SNLGSKONP00020 came only as "RE: SEA - Pre-alert : BL - SNLGSKONP00020",
was skipped on two mailboxes and entered in the ERP by hand). A real reply - its number already a job, a checklist
mail, no documents, our own staff - is still held."""
from app.models.job import Job, JobFieldValue
from app.models.mail_intake import MailIntakeLog
from app.models.template_group import TemplateGroup
from tests.test_mail_intake import FakeIMAP, _check, setup  # noqa: F401 - the fixture
from tests.test_mail_intake_documents import DocIMAP

AGENT = "chandru.s@jusda.com"
NEW = "RE: PRE-ALERT // BL - SNLGSKONP00020 //// NOKIA"


def _one(db, src, subject, *, sender=AGENT, files=("SNLGSKONP00020 BL.pdf", "INVOICE.pdf"), check="on"):
    """Check one mail (uid 1) on an "On" mailbox; return its log row and the Cargora mailbox."""
    src.mode, src.last_uid, src.uid_validity, src.shipment_check = "on", 0, "77", check
    db.commit()
    dest = FakeIMAP({})
    _check(db, src, connect=lambda s: DocIMAP({1: (sender, subject, "", tuple(files))}), connect_dest=lambda b: dest)
    return db.query(MailIntakeLog).filter(MailIntakeLog.uid == 1).one(), dest


def _job_with(db, tenant_id, hbl):
    g = TemplateGroup(tenant_id=tenant_id, name="Sea Import", status="approved", mode="Sea Import")
    db.add(g)
    db.commit()
    j = Job(tenant_id=tenant_id, group_id=g.id, reference="JOB-SNL", status="extracted")
    db.add(j)
    db.commit()
    db.add(JobFieldValue(tenant_id=tenant_id, job_id=j.id, label_name="HBL No", extracted_value=hbl))
    db.commit()


def test_a_reply_naming_a_bl_with_no_job_and_carrying_documents_is_sent(db_session, setup):
    row, dest = _one(db_session, setup[2], NEW)
    assert row.decision == "forwarded" and len(dest.appended) == 1
    assert row.rule_name == "Nokia air" and row.destination_email == "cargora.airimport@4s.com"
    assert "house bill SNLGSKONP00020 has no job" in row.reason and "snlgskonp00020 bl.pdf" in row.reason.lower()


def test_a_reply_whose_bl_is_already_a_job_is_still_skipped(db_session, setup):
    t, _, src = setup
    _job_with(db_session, t.id, "SNLGSKONP00020")
    row, dest = _one(db_session, src, NEW)
    assert row.decision != "forwarded" and dest.appended == []


def test_a_reply_without_documents_is_still_skipped(db_session, setup):
    row, dest = _one(db_session, setup[2], NEW, files=())
    assert row.decision == "skipped" and dest.appended == []


def test_a_picture_is_not_a_document(db_session, setup):
    row, _ = _one(db_session, setup[2], NEW, files=("image001.png",))
    assert row.decision == "skipped"


def test_a_skip_word_a_person_wrote_still_wins(db_session, setup):
    row, _ = _one(db_session, setup[2], "RE: CHECKLIST FOR APPROVAL // PRE-ALERT // BL - SNLGSKONP00020 // NOKIA")
    assert row.decision == "skipped"


def test_our_own_staff_replying_is_still_skipped(db_session, setup):
    row, _ = _one(db_session, setup[2], NEW, sender="muthu@4s.com")
    assert row.decision == "skipped"


def test_a_reply_no_rule_would_take_even_without_re_is_still_skipped(db_session, setup):
    row, _ = _one(db_session, setup[2], "RE: BL - SNLGSKONP00020 // NOKIA")     # no PRE-ALERT word
    assert row.decision == "skipped"


def test_a_reply_naming_no_shipment_number_is_still_skipped(db_session, setup):
    row, _ = _one(db_session, setup[2], "RE: PRE-ALERT 10-11-2026 -- NEED DOCS // NOKIA")
    assert row.decision == "skipped"


def test_a_number_without_a_bill_label_does_not_count(db_session, setup):
    """A PO, an invoice or a quote number is not a shipment: only a labelled house bill ("BL -", "HAWB:") is."""
    row, _ = _one(db_session, setup[2], "RE: PRE-ALERT // PO 846238 // INVOICE 501678371 // NOKIA")
    assert row.decision == "skipped"


def test_a_labelled_hawb_counts_and_the_master_does_not(db_session, setup):
    row, _ = _one(db_session, setup[2], "RE: PRE-ALERT // MAWB: 160-13139033 // HAWB: TPEA2673699 // NOKIA")
    assert row.decision == "forwarded" and "house bill TPEA2673699 has no job" in row.reason


def test_without_the_shipment_check_or_the_ai_check_it_cannot_be_checked(db_session, setup):
    row, _ = _one(db_session, setup[2], NEW, check="off")
    assert row.decision == "skipped"


def test_a_bl_already_sent_and_waiting_to_be_read_is_not_sent_twice(db_session, setup):
    """The new pre-alert itself was forwarded a minute ago and the email puller has not read it yet: its reply
    must not become a second job."""
    _, _, src = setup
    src.mode, src.last_uid, src.uid_validity, src.shipment_check = "on", 0, "77", "on"
    db_session.commit()
    dest = FakeIMAP({})
    mails = {1: (AGENT, "PRE-ALERT // BL - SNLGSKONP00020 //// NOKIA", "", ("BL.pdf",))}
    _check(db_session, src, connect=lambda s: DocIMAP(mails), connect_dest=lambda b: dest)
    mails[2] = (AGENT, "RE: PRE-ALERT // BL - SNLGSKONP00020 // CORRECTED INVOICE // NOKIA", "", ("INVOICE.pdf",))
    _check(db_session, src, connect=lambda s: DocIMAP(mails), connect_dest=lambda b: dest)
    rows = {r.uid: r for r in db_session.query(MailIntakeLog).all()}
    assert rows[1].decision == "forwarded" and rows[2].decision != "forwarded" and len(dest.appended) == 1
