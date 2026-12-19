"""Gap check (app/core/mail_gap_check.py, Super Admin > Mail Intake > Gap check): ERP jobs vs Cargora jobs,
and for each missing one, the mail that named it and why it was not made into a job. The subjects are real
4S Air Import Chennai ones (17-19 Dec 2026)."""
from datetime import date, datetime, timezone

import pytest

from app.core import mail_gap_check as gc
from app.core import mail_intake as mi
from app.core.mail_crypto import encrypt_secret
from app.models.connected_mailbox import ConnectedMailbox
from app.models.email_seen import EmailSeen
from app.models.erp_job_register import ErpJobRegister
from app.models.job import Job, JobFieldValue
from app.models.mail_intake import MailGapRun, MailIntakeLog, MailIntakeSource
from app.models.template_group import TemplateGroup
from app.models.user import SUPER_ADMIN, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user
from tests.test_mail_intake import FakeIMAP

DAY = date(2026, 12, 18)
AT = datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc)


def _job(db, t, g, ref, hbl=None):
    j = Job(tenant_id=t.id, group_id=g.id, reference=ref, status="extracted", created_at=AT)
    db.add(j)
    db.commit()
    if hbl:
        db.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="HBL No", extracted_value=hbl))
        db.commit()
    return j


def _erp(db, t, no, hbl="", mbl="", job_id=None, stream="Air Import", party="NOKIA SOLUTIONS"):
    db.add(ErpJobRegister(tenant_id=t.id, erp_job_no=no, job_date=DAY, branch="MAA", stream=stream, party_name=party,
                          hbl_no=hbl, mbl_no=mbl, cargora_job_id=job_id, matched_by="job_no" if job_id else ""))
    db.commit()


def _log(db, src, uid, subject, decision, reason="", sender="ops@dhl.com"):
    row = MailIntakeLog(tenant_id=src.tenant_id, source_id=src.id, message_id=f"<m{uid}@agent>", uid=uid, sender=sender,
                        subject=subject, decision=decision, reason=reason, created_at=AT)
    db.add(row)
    db.commit()
    return row


@pytest.fixture()
def world(db_session):
    db = db_session
    t = make_tenant(db, name="4S Logistics")
    g = TemplateGroup(tenant_id=t.id, name="Air Import", status="approved", mode="Air Import")
    box = ConnectedMailbox(provider="zoho", email="cargora.airimport@4s.com", host="imap.zoho.in",
                           app_password_encrypted=encrypt_secret("x"), tenant_id=t.id)
    db.add_all([g, box])
    db.commit()
    src = MailIntakeSource(tenant_id=t.id, email="kamatchi@4s.com", provider="zoho", host="imap.zoho.in",
                           app_password_encrypted=encrypt_secret("y"), mode="on", folder="INBOX", shipment_type="Air Import")
    db.add(src)
    db.commit()

    a = _job(db, t, g, "JOB-A")
    _erp(db, t, "MAA/AI/1/26-27", hbl="1078417951", job_id=a.id)                       # by ERP job number
    _job(db, t, g, "JOB-B", hbl="HEL-0172433")
    _erp(db, t, "MAA/AI/2/26-27", hbl="HEL0172433")                                      # by house bill
    _erp(db, t, "MAA/AI/3/26-27", hbl="7015926372")                                      # skipped by the rules
    _log(db, src, 3, "Today Landing - DHL AWB NO 7015926372 - NOKIA", "skipped", "never-word LANDING")
    _erp(db, t, "MAA/AI/4/26-27", hbl="5550001111")                                      # forwarded, no documents
    _log(db, src, 4, "MOOWR/DTA SHIPMENT Pre-Alert Notification 5550001111", "forwarded")
    db.add(EmailSeen(message_id="<m4@agent>", verdict="no_documents", note="nothing readable was attached"))
    e = _job(db, t, g, "JOB-E")                                                         # forwarded, made a job
    _erp(db, t, "MAA/AI/5/26-27", hbl="6660002222")
    _log(db, src, 5, "PRE ALERT // HAWB 6660002222 // NOKIA", "forwarded")
    db.add(EmailSeen(message_id="<m5@agent>", verdict="matched", job_id=e.id))
    db.commit()
    _erp(db, t, "MAA/AI/6/26-27")                                                        # no number at all
    _erp(db, t, "MAA/AI/7/26-27", hbl="FOX12345678", party="FOXCONN HON HAI")            # never in the mailbox
    _erp(db, t, "MAA/AI/8/26-27", hbl="NOTINSUBJ01", mbl="157-50008173")                 # found by its MAWB
    _log(db, src, 8, "ARRIVAL-ALERT MAWB 157-50008173", "watch")
    _erp(db, t, "MAA/SI/9/26-27", hbl="7015926372", stream="Sea Import")                 # another shipment type
    return t, box, src


def test_each_erp_job_is_matched_or_given_a_reason(db_session, world):
    t, _, _ = world
    g = gc.run(db_session, t.id, "Air Import", DAY, DAY, by="Senthil")
    rows = {r["erp_job_no"]: r for r in g.rows}
    assert len(rows) == 8 and "MAA/SI/9/26-27" not in rows
    assert rows["MAA/AI/1/26-27"]["matched_by"] == "job_no"
    assert rows["MAA/AI/2/26-27"]["matched_by"] == "hawb" and rows["MAA/AI/2/26-27"]["job"]["reference"] == "JOB-B"
    r3 = rows["MAA/AI/3/26-27"]
    assert not r3["in_cargora"] and r3["reason"] == "skipped" and r3["found_by"] == "hawb"
    assert r3["mail"]["source_email"] == "kamatchi@4s.com" and "LANDING" in r3["mail"]["reason"]
    r4 = rows["MAA/AI/4/26-27"]
    assert r4["reason"] == "forwarded_no_job" and r4["puller"]["verdict"] == "no_documents"
    assert rows["MAA/AI/5/26-27"]["in_cargora"] and rows["MAA/AI/5/26-27"]["matched_by"] == "mail"
    assert rows["MAA/AI/6/26-27"]["reason"] == "no_number"
    assert rows["MAA/AI/7/26-27"]["reason"] == "not_in_mailbox"
    assert rows["MAA/AI/8/26-27"]["reason"] == "watch" and rows["MAA/AI/8/26-27"]["found_by"] == "mawb"
    tot = g.totals
    assert (tot["erp"], tot["in_cargora"], tot["missing"]) == (8, 3, 5)
    assert tot["reasons"] == {"skipped": 1, "forwarded_no_job": 1, "no_number": 1, "not_in_mailbox": 1, "watch": 1}
    assert tot["by_importer"][0]["name"] == "NOKIA SOLUTIONS" and tot["mailboxes"] == ["kamatchi@4s.com"]
    assert db_session.query(MailGapRun).count() == 1


def test_only_the_chosen_mailboxes_are_searched(db_session, world):
    t, box, src = world
    other = MailIntakeSource(tenant_id=t.id, email="airimport@4s.com", provider="zoho", host="imap.zoho.in",
                             app_password_encrypted=encrypt_secret("y"), mode="on", folder="INBOX")
    db_session.add(other)
    db_session.commit()
    g = gc.run(db_session, t.id, "Air Import", DAY, DAY, source_ids=[other.id], save=False)
    assert {r["reason"] for r in g.rows if not r["in_cargora"]} == {"not_in_mailbox", "no_number"}


def test_forward_now_copies_once_and_marks_the_gap_check(db_session, world):
    t, box, src = world
    g = gc.run(db_session, t.id, "Air Import", DAY, DAY)
    log_id = next(r["mail"]["log_id"] for r in g.rows if r["erp_job_no"] == "MAA/AI/3/26-27")
    row = db_session.get(MailIntakeLog, log_id)
    fake, dest = FakeIMAP({3: ("ops@dhl.com", row.subject)}), FakeIMAP({})
    res = mi.forward_late(db_session, src, row, box, "Senthil", connect=lambda s: fake, connect_dest=lambda b: dest)
    assert res["forwarded"] == 1 and len(dest.appended) == 1 and fake.changes == []
    assert row.decision == "forwarded" and "forwarded late from the Gap check by Senthil" in row.reason
    assert gc.mark_forwarded(db_session, log_id, box.email) == 1
    db_session.refresh(g)
    assert next(r for r in g.rows if r["erp_job_no"] == "MAA/AI/3/26-27")["reason"] == "forwarded_late"
    again = mi.forward_late(db_session, src, row, box, "Senthil", connect=lambda s: fake, connect_dest=lambda b: dest)
    assert again["forwarded"] == 0 and len(dest.appended) == 1


def test_suggested_rule_takes_the_senders_domain_and_subject_words():
    s = gc.suggested_rule("Panneer <panneer.selvam@dhl.com>", "RE: CARGO DHL AWB No - CARGO 7015926372 NOKIA")
    assert s["senders_allowed"] == ["@dhl.com"] and s["must_contain"] == ["CARGO", "DHL"]


def test_api_runs_lists_and_is_super_admin_only(client, db_session, world):
    t, box, src = world
    make_user(db_session, role=SUPER_ADMIN, email="sa@x.com")
    assert login(client, "sa@x.com").status_code == 200
    h: dict = {}
    opts = client.get(f"/api/v1/mail-intake/gap-check/options?tenant_id={t.id}", headers=h).json()
    assert opts["shipment_types"] == ["Air Import", "Sea Import"] and opts["mailboxes"][0]["email"] == "kamatchi@4s.com"
    body = {"tenant_id": t.id, "shipment_type": "Air Import", "date_from": "2026-12-18", "date_to": "2026-12-18"}
    r = client.post("/api/v1/mail-intake/gap-check", json=body, headers=h)
    assert r.status_code == 200 and r.json()["totals"]["missing"] == 5
    runs = client.get(f"/api/v1/mail-intake/gap-check/runs?tenant_id={t.id}", headers=h).json()
    assert len(runs) == 1 and "rows" not in runs[0]
    full = client.get(f"/api/v1/mail-intake/gap-check/runs/{runs[0]['id']}", headers=h).json()
    log_id = next(x["mail"]["log_id"] for x in full["rows"] if x["reason"] == "skipped")
    sug = client.get(f"/api/v1/mail-intake/log/{log_id}/suggest-rule", headers=h).json()
    assert sug["source_id"] == src.id and sug["senders_allowed"] == ["@dhl.com"]
    # a mail already forwarded is not forwarded again
    fwd_id = next(x["mail"]["log_id"] for x in full["rows"] if x["reason"] == "forwarded_no_job")
    assert client.post(f"/api/v1/mail-intake/log/{fwd_id}/forward", json={"destination_mailbox_id": box.id},
                       headers=h).status_code == 409
    assert client.post("/api/v1/mail-intake/gap-check", json={**body, "date_to": "2026-12-01"}, headers=h).status_code == 400

    make_user(db_session, role=TENANT_ADMIN, tenant=t, email="ta@x.com")
    login(client, "ta@x.com")
    assert client.post("/api/v1/mail-intake/gap-check", json=body).status_code == 403
