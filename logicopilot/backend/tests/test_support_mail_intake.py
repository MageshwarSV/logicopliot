"""2026-12-18: the Production Support Dashboard's Mail intake card - failed mailboxes from the
last poll cycle, today's mails that did not become a job (with the reason), mails waiting to be
routed and mails held as duplicates."""
import json
from datetime import datetime, timezone

from app.core.system_settings import get_system_settings
from app.models.duplicate_email import DuplicateEmail
from app.models.email_seen import EmailSeen
from app.models.pending_email import PendingEmail
from app.models.user import SUPPORT
from tests.conftest import login, make_tenant, make_user


def test_mail_intake_card_shows_failed_mailboxes_and_mails_that_did_not_become_jobs(client, db_session):
    row = get_system_settings(db_session)
    row.last_email_cycle_status = json.dumps({
        "finished_at": datetime.now(timezone.utc).isoformat(), "mailboxes_total": 8, "mailboxes_ok": 7,
        "mailbox_errors": ["ops@4s.example: LOGIN failed"]})
    db_session.add_all([
        EmailSeen(message_id="<a@x>", verdict="matched"),
        EmailSeen(message_id="<b@x>", verdict="matched"),
        EmailSeen(message_id="<c@x>", verdict="no_documents", sender="dhl@x", subject="Pre-alert 123"),
        EmailSeen(message_id="<d@x>", verdict="error", note="IMAP timeout"),
        PendingEmail(message_id="<e@x>", status="pending"),
        PendingEmail(message_id="<f@x>", status="resolved"),
        DuplicateEmail(message_id="<g@x>", bl_number="BL1", status="pending"),
    ])
    db_session.commit()
    make_user(db_session, role=SUPPORT, email="desk-mail@x.com")
    login(client, "desk-mail@x.com")

    r = client.get("/api/v1/support/mail-intake")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "warn"
    assert out["mailboxes_total"] == 8 and out["mailboxes_ok"] == 7
    assert out["mailbox_errors"] == ["ops@4s.example: LOGIN failed"]
    assert out["today_received"] == 4 and out["today_jobs"] == 2
    assert {x["key"]: x["count"] for x in out["today_not_jobs"]} == {"no_documents": 1, "error": 1}
    assert {p["reason"] for p in out["recent_problems"]} == {"No readable attachment", "Error while reading the mail"}
    assert out["waiting_route"] == 1 and out["held_duplicates"] == 1


def test_mail_intake_card_is_for_the_support_desk_only(client, db_session):
    tenant = make_tenant(db_session, name="Cust")
    make_user(db_session, role="tenant_admin", tenant=tenant, email="ta-mail@cust.com")
    login(client, "ta-mail@cust.com")
    assert client.get("/api/v1/support/mail-intake").status_code == 403
