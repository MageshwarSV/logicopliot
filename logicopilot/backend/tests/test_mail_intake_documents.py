"""A reply in a thread already sent is held as "Same shipment" - unless it carries the documents and the earlier
mail made no job (15-16 Dec 2026: Flex 6283102512 / Geodis HKGA26557555 never reached Cargora). And the Gap check
links forwarded mails that had no Message-ID (Expeditors "Arrival-Alert") to the job the puller made from them."""
from datetime import date, datetime, timedelta, timezone

from app.core import mail_gap_check as gc
from app.models.email_seen import EmailSeen
from app.models.erp_job_register import ErpJobRegister
from app.models.job import Job, JobFieldValue
from app.models.mail_intake import MailIntakeLog
from app.models.template_group import TemplateGroup
from tests.test_mail_intake import FakeIMAP, _allow_replies, _check, setup  # noqa: F401 - the fixture

SENDER = "x@dsv.com"
SUBJECT = "PRE ALERT // HAWB No : HEL0172433 // 17-12-2026 // NOKIA"


def _raw(uid, sender, subject, refs="", files=()):
    ref = f"References: {refs}\r\n" if refs else ""
    head = (f"From: Agent <{sender}>\r\nTo: airimport@4s.com\r\nSubject: {subject}\r\n"
            f"Message-ID: <m{uid}@agent>\r\n{ref}Date: Tue, 16 Dec 2026 10:00:00 +0530\r\n")
    if not files:
        return (head + f"\r\nbody {uid}\r\n").encode()
    parts = "".join(f"--B\r\nContent-Type: application/octet-stream\r\nContent-Disposition: attachment; "
                    f"filename=\"{f}\"\r\n\r\nxx\r\n" for f in files)
    return (head + "MIME-Version: 1.0\r\nContent-Type: multipart/mixed; boundary=\"B\"\r\n\r\n"
            f"--B\r\nContent-Type: text/plain\r\n\r\nbody {uid}\r\n{parts}--B--\r\n").encode()


class DocIMAP(FakeIMAP):
    """FakeIMAP whose mails can carry attachments: {uid: (sender, subject, refs, [file names])}."""

    def uid(self, cmd, *args):
        if cmd.upper() == "FETCH":
            out = []
            for u in [int(x) for x in args[0].split(",")]:
                if u in self.mails:
                    out.append((f"{u} (UID {u} BODY[] {{1}}".encode(), _raw(u, *self.mails[u])))
                    out.append(b")")
            return "OK", out
        return super().uid(cmd, *args)


def _thread(db, src, *, verdict="no_documents", files=("HEL0172433.pdf",), read=True):
    """Mail 1 (no documents) is forwarded; the puller then records `verdict` for it; mail 2 - a reply with the
    same subject carrying `files` - is checked."""
    src.mode, src.last_uid, src.uid_validity = "on", 0, "77"
    _allow_replies(db, src)
    db.commit()
    mails = {1: (SENDER, SUBJECT, "", ())}
    dest = FakeIMAP({})
    _check(db, src, connect=lambda s: DocIMAP(mails), connect_dest=lambda b: dest)
    if read:
        db.add(EmailSeen(message_id="<m1@agent>", sender=SENDER, subject=SUBJECT, verdict=verdict))
        db.commit()
    mails[2] = (SENDER, "RE: " + SUBJECT, "<m1@agent>", tuple(files))
    _check(db, src, connect=lambda s: DocIMAP(mails), connect_dest=lambda b: dest)
    return db.query(MailIntakeLog).filter(MailIntakeLog.uid == 2).one(), dest


def test_the_reply_with_the_documents_goes_through_when_the_first_mail_made_no_job(db_session, setup):
    row, dest = _thread(db_session, setup[2])
    assert row.decision == "forwarded" and len(dest.appended) == 2
    assert "carries documents (hel0172433.pdf)" in row.reason and "made no job (no documents)" in row.reason


def test_a_reply_to_a_mail_that_made_a_job_is_still_held(db_session, setup):
    row, dest = _thread(db_session, setup[2], verdict="duplicate_bl")
    assert row.decision == "repeat" and len(dest.appended) == 1


def test_a_reply_to_a_mail_not_read_yet_is_still_held(db_session, setup):
    row, _ = _thread(db_session, setup[2], read=False)
    assert row.decision == "repeat"


def test_a_picture_is_not_a_document(db_session, setup):
    row, _ = _thread(db_session, setup[2], files=("image001.png",))
    assert row.decision == "repeat"


def test_held_when_a_job_already_has_the_number(db_session, setup):
    t, _, src = setup
    g = TemplateGroup(tenant_id=t.id, name="Air Import", status="approved", mode="Air Import")
    db_session.add(g)
    db_session.commit()
    j = Job(tenant_id=t.id, group_id=g.id, reference="JOB-HEL", status="extracted")
    db_session.add(j)
    db_session.commit()
    db_session.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="HBL No", extracted_value="HEL0172433"))
    db_session.commit()
    row, _ = _thread(db_session, src)
    assert row.decision == "repeat"


def test_gap_check_links_a_mail_without_message_id(db_session, setup):
    t, _, src = setup
    src.shipment_type = "Air Import"
    g = TemplateGroup(tenant_id=t.id, name="Air Import", status="approved", mode="Air Import")
    db_session.add(g)
    db_session.commit()
    at = datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc)
    j = Job(tenant_id=t.id, group_id=g.id, reference="JOB-EXP", status="extracted", created_at=at)
    db_session.add(j)
    db_session.commit()
    subject = "Arrival-Alert | 22G0589830 / 41P0086875 / IND / MAA / Allison"
    db_session.add(ErpJobRegister(tenant_id=t.id, erp_job_no="MAA/AI/1/26-27", job_date=date(2026, 12, 18),
                                  branch="MAA", stream="Air Import", party_name="ALLISON", hbl_no="41P0086875"))
    db_session.add(MailIntakeLog(tenant_id=t.id, source_id=src.id, message_id="<no-message-id uid 359093 77>",
                                 uid=359093, sender="maa-shipment-update@expeditors.com", subject=subject,
                                 decision="forwarded", created_at=at))
    db_session.add(EmailSeen(message_id="synthetic:abc", sender="MAA-Shipment-Update@expeditors.com", subject=subject,
                             verdict="matched", job_id=j.id, created_at=at + timedelta(minutes=2)))
    db_session.commit()
    run = gc.run(db_session, t.id, "Air Import", date(2026, 12, 18), date(2026, 12, 18), save=False)
    (r,) = run.rows
    assert r["in_cargora"] and r["matched_by"] == "mail" and r["job"]["reference"] == "JOB-EXP"
