"""Every new job starts Unassigned, even one pulled from a mailbox explicitly assigned to one
template (ConnectedMailbox.group_id - see forced_group_id in _pull_one_mailbox) - assignment
is now always a deliberate action from the Jobs list' own dropdown, never an automatic side
effect of WHICH MAILBOX it arrived in or the template's pull_operator_id. The one exception:
the message's own SENDER is themselves a real, already-registered operator (their own LOGIN
email) - there the job already has an unambiguous owner the moment it lands, and leaving it
Unassigned just made that operator hunt through the shared list for what they had just sent
in."""

import email
import io
from email.message import EmailMessage
from unittest.mock import MagicMock, patch

import fitz

from app.core.email_puller import _operator_matching_sender, _pull_one_mailbox
from app.models.custom_field import CustomField
from app.models.job import Job
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant, make_user


def _pdf_bytes() -> bytes:
    doc = fitz.open()
    doc.new_page()
    data = doc.tobytes()
    doc.close()
    return data


def _fake_message(message_id: str, sender: str = "customer@example.com") -> bytes:
    msg = EmailMessage()
    msg["Message-ID"] = message_id
    msg["From"] = sender
    msg["Subject"] = "Shipment docs"
    msg.set_content("Please find attached.")
    msg.add_attachment(_pdf_bytes(), maintype="application", subtype="pdf", filename="bl.pdf")
    return msg.as_bytes()


def _mock_conn_with_one_message(raw_bytes: bytes):
    conn = MagicMock()
    conn.search.return_value = ("OK", [b"1"])
    conn.fetch.return_value = ("OK", [(b"1 (BODY.PEEK[] {n}", raw_bytes)])
    return conn


def test_job_from_personal_mailbox_starts_unassigned_regardless_of_pull_operator_id(db_session):
    tenant = make_tenant(db_session)
    mailbox_owner = make_user(db_session, role="operator", tenant=tenant, email="owner@example.com")
    someone_else = make_user(db_session, role="operator", tenant=tenant, email="else@example.com")

    # The template's pull_operator_id names a different operator entirely - it no longer
    # matters, since every new job starts unassigned either way.
    group = TemplateGroup(tenant_id=tenant.id, name="Sea Import", status="ready",
                          pull_operator_id=someone_else.id)
    db_session.add(group)
    db_session.flush()
    doc = TemplateDocument(tenant_id=tenant.id, group_id=group.id, name="BL", doc_type="BL", order_index=0)
    db_session.add(doc)
    db_session.add(CustomField(tenant_id=tenant.id, group_id=group.id, label_name="consignee",
                               kind="hardcoded", hardcoded_value="Test Consignee Co"))
    db_session.commit()

    raw = _fake_message("<abc123@example.com>")
    conn = _mock_conn_with_one_message(raw)

    with patch("app.core.email_puller._connect", return_value=conn), \
         patch("app.core.docai.ocr_page_image", return_value={"text": "consignee: Test Consignee Co", "tokens": []}), \
         patch("app.core.classifier_common.identify_customer",
               return_value={"keys": [group.id], "reason": "matched", "evidence": "Test Consignee Co"}), \
         patch("app.core.classifier_sea_import.assign_documents_detailed",
               return_value=[[{"key": doc.id, "pages": [1], "evidence": "bill of lading"}]]):
        result = _pull_one_mailbox(db_session, tenant_id=tenant.id, forced_group_id=group.id,
                                   mail_email=mailbox_owner.mail_email or "owner@zoho.com",
                                   mail_app_password="whatever", mail_host="imap.zoho.com")

    assert result["ok"] is True, result
    jobs = db_session.query(Job).filter(Job.group_id == group.id).all()
    assert len(jobs) == 1
    assert jobs[0].assigned_operator_id is None

    # A successfully processed message is left UNREAD on purpose (removes \Seen, never
    # adds it) - re-processing is prevented separately, by EmailSeen, not by this flag.
    conn.store.assert_called_once_with(b"1", "-FLAGS", "\\Seen")


def test_job_auto_assigns_when_the_sender_is_themselves_a_registered_operator(db_session):
    tenant = make_tenant(db_session)
    mailbox_owner = make_user(db_session, role="operator", tenant=tenant, email="owner@example.com")
    # The actual sender - a DIFFERENT operator than whoever's mailbox pulled the message,
    # e.g. forwarded into a shared inbox, or CC'd on their own submission.
    real_sender = make_user(db_session, role="operator", tenant=tenant, email="muthu@4slogistics.com")

    group = TemplateGroup(tenant_id=tenant.id, name="Sea Import", status="ready")
    db_session.add(group)
    db_session.flush()
    doc = TemplateDocument(tenant_id=tenant.id, group_id=group.id, name="BL", doc_type="BL", order_index=0)
    db_session.add(doc)
    db_session.add(CustomField(tenant_id=tenant.id, group_id=group.id, label_name="consignee",
                               kind="hardcoded", hardcoded_value="Test Consignee Co"))
    db_session.commit()

    raw = _fake_message("<sender-match@example.com>", sender=real_sender.email)
    conn = _mock_conn_with_one_message(raw)

    with patch("app.core.email_puller._connect", return_value=conn), \
         patch("app.core.docai.ocr_page_image", return_value={"text": "consignee: Test Consignee Co", "tokens": []}), \
         patch("app.core.classifier_common.identify_customer",
               return_value={"keys": [group.id], "reason": "matched", "evidence": "Test Consignee Co"}), \
         patch("app.core.classifier_sea_import.assign_documents_detailed",
               return_value=[[{"key": doc.id, "pages": [1], "evidence": "bill of lading"}]]):
        result = _pull_one_mailbox(db_session, tenant_id=tenant.id,
                                   mail_email=mailbox_owner.mail_email or "owner@zoho.com",
                                   mail_app_password="whatever", mail_host="imap.zoho.com")

    assert result["ok"] is True, result
    jobs = db_session.query(Job).filter(Job.group_id == group.id).all()
    assert len(jobs) == 1
    assert jobs[0].assigned_operator_id == real_sender.id


def test_single_template_mailbox_routes_without_any_customer_identifier_configured(db_session):
    # The real case that prompted this: a mailbox assigned to exactly ONE template
    # (ConnectedMailbox.group_id, i.e. forced_group_id here), with NO consignee/IEC/GSTIN
    # configured on it at all - previously this would have been rejected outright ("no
    # candidates"). A dedicated single-template mailbox has nowhere else the mail could
    # belong, so it must still route successfully.
    tenant = make_tenant(db_session)
    owner = make_user(db_session, role="operator", tenant=tenant, email="solo-owner@example.com")
    group = TemplateGroup(tenant_id=tenant.id, name="Sea Import", status="ready")
    db_session.add(group)
    db_session.flush()
    doc = TemplateDocument(tenant_id=tenant.id, group_id=group.id, name="BL", doc_type="BL", order_index=0)
    db_session.add(doc)
    # Deliberately NO CustomField / no identifying field mark example anywhere.
    db_session.commit()

    raw = _fake_message("<solo-route@example.com>")
    conn = _mock_conn_with_one_message(raw)

    with patch("app.core.email_puller._connect", return_value=conn), \
         patch("app.core.docai.ocr_page_image", return_value={"text": "some shipment text", "tokens": []}), \
         patch("app.core.classifier_common.identify_customer") as mock_identify, \
         patch("app.core.classifier_sea_import.assign_documents_detailed",
               return_value=[[{"key": doc.id, "pages": [1], "evidence": "bill of lading"}]]):
        result = _pull_one_mailbox(db_session, tenant_id=tenant.id, forced_group_id=group.id,
                                   mail_email="solo-owner@zoho.com", mail_app_password="whatever",
                                   mail_host="imap.zoho.com")

    assert result["ok"] is True, result
    # identify_customer was never even called - there was nothing to disambiguate.
    mock_identify.assert_not_called()
    jobs = db_session.query(Job).filter(Job.group_id == group.id).all()
    assert len(jobs) == 1
    assert jobs[0].assigned_operator_id is None


def test_tenant_assigned_mailbox_with_two_templates_still_requires_content_identification(db_session):
    # The safety behaviour this must NOT remove: a mailbox assigned to a TENANT but not one
    # specific template (forced_group_id left unset) still needs the documents to say which
    # one they belong to - there IS ambiguity to resolve here, unlike the single-template
    # case above.
    tenant = make_tenant(db_session)
    owner = make_user(db_session, role="operator", tenant=tenant, email="multi-owner@example.com")
    group_a = TemplateGroup(tenant_id=tenant.id, name="Sea Import", status="ready")
    group_b = TemplateGroup(tenant_id=tenant.id, name="Sea Export", status="ready")
    db_session.add_all([group_a, group_b])
    db_session.flush()
    db_session.add(CustomField(tenant_id=tenant.id, group_id=group_a.id, label_name="consignee",
                               kind="hardcoded", hardcoded_value="Consignee A"))
    db_session.add(CustomField(tenant_id=tenant.id, group_id=group_b.id, label_name="consignee",
                               kind="hardcoded", hardcoded_value="Consignee B"))
    db_session.commit()

    raw = _fake_message("<multi-route@example.com>")
    conn = _mock_conn_with_one_message(raw)

    with patch("app.core.email_puller._connect", return_value=conn), \
         patch("app.core.docai.ocr_page_image", return_value={"text": "some text", "tokens": []}), \
         patch("app.core.classifier_common.identify_customer",
               return_value={"keys": [], "reason": "no match", "evidence": ""}) as mock_identify, \
         patch("app.core.classifier_sea_import.assign_documents_detailed", return_value=[[]]):
        result = _pull_one_mailbox(db_session, tenant_id=tenant.id,
                                   mail_email="multi-owner@zoho.com", mail_app_password="whatever",
                                   mail_host="imap.zoho.com")

    assert result["ok"] is True, result
    mock_identify.assert_called_once()
    assert db_session.query(Job).filter(Job.group_id.in_([group_a.id, group_b.id])).count() == 0


def test_operator_matching_sender_matches_by_login_email(db_session):
    tenant = make_tenant(db_session)
    op = make_user(db_session, role="operator", tenant=tenant, email="malar@example.com")

    assert _operator_matching_sender(db_session, tenant.id, "MALAR@example.com") == op.id


def test_operator_matching_sender_returns_none_for_an_unregistered_address(db_session):
    tenant = make_tenant(db_session)
    make_user(db_session, role="operator", tenant=tenant, email="malar@example.com")

    assert _operator_matching_sender(db_session, tenant.id, "stranger@example.com") is None


def test_operator_matching_sender_does_not_cross_tenants(db_session):
    tenant_a = make_tenant(db_session, name="Tenant A")
    tenant_b = make_tenant(db_session, name="Tenant B")
    make_user(db_session, role="operator", tenant=tenant_a, email="shared-name@example.com")

    assert _operator_matching_sender(db_session, tenant_b.id, "shared-name@example.com") is None


def test_operator_matching_sender_ignores_an_inactive_operator(db_session):
    tenant = make_tenant(db_session)
    make_user(db_session, role="operator", tenant=tenant, email="left@example.com", is_active=False)

    assert _operator_matching_sender(db_session, tenant.id, "left@example.com") is None


def test_operator_matching_sender_ignores_non_operator_roles(db_session):
    tenant = make_tenant(db_session)
    make_user(db_session, role="tenant_admin", tenant=tenant, email="admin@example.com")

    assert _operator_matching_sender(db_session, tenant.id, "admin@example.com") is None


# ------------------- a mail copied in from an operator's OWN mailbox belongs to them

def _forwarded_by(db_session, tenant, mailbox_email, message_id):
    """Record, as Mail intake does, that `mailbox_email` copied this message into Cargora."""
    from app.core.mail_crypto import encrypt_secret
    from app.models.connected_mailbox import ConnectedMailbox
    from app.models.mail_intake import MailIntakeLog, MailIntakeSource
    from app.core.mail_intake import _now

    box = db_session.query(ConnectedMailbox).filter(
        ConnectedMailbox.email == "cargora.air@4s.com").one_or_none()
    if box is None:
        box = ConnectedMailbox(tenant_id=tenant.id, provider="zoho", email="cargora.air@4s.com",
                               host="imap.zoho.in", app_password_encrypted=encrypt_secret("x"))
        db_session.add(box)
    src = db_session.query(MailIntakeSource).filter(
        MailIntakeSource.email == mailbox_email).one_or_none()
    if src is None:
        src = MailIntakeSource(tenant_id=tenant.id, email=mailbox_email, provider="zoho",
                               host="imap.zoho.in", app_password_encrypted=encrypt_secret("y"),
                               mode="on", folder="INBOX")
        db_session.add(src)
    db_session.flush()
    db_session.add(MailIntakeLog(tenant_id=tenant.id, source_id=src.id, message_id=message_id,
                                 sender="agent@forwarder.com", subject="PRE-ALERT // HAWB 1",
                                 decision="forwarded", created_at=_now()))
    db_session.commit()
    return src


def test_a_job_copied_in_from_an_operators_own_mailbox_is_assigned_to_them(db_session):
    """Mail intake copies the mail UNCHANGED, so the sender stays the forwarding agent and the
    job landed Unassigned - Jose had to hunt for his own work in a shared list. One mailbox is
    one person (jose@, kamatchi@, muthu@ ... are each a registered operator), so whoever's box
    copied it in owns it."""
    tenant = make_tenant(db_session)
    jose = make_user(db_session, role="operator", tenant=tenant, email="jose@4slogistics.com")
    _forwarded_by(db_session, tenant, "jose@4slogistics.com", "<copied-in@agent>")

    assert _operator_matching_sender(db_session, tenant.id, "agent@forwarder.com",
                                     "<copied-in@agent>") == jose.id


def test_the_sender_still_wins_when_the_sender_is_an_operator(db_session):
    """The rule that was already there is unchanged; this only answers when it cannot."""
    tenant = make_tenant(db_session)
    make_user(db_session, role="operator", tenant=tenant, email="jose@4slogistics.com")
    sender_op = make_user(db_session, role="operator", tenant=tenant, email="muthu@4slogistics.com")
    _forwarded_by(db_session, tenant, "jose@4slogistics.com", "<both@agent>")

    assert _operator_matching_sender(db_session, tenant.id, "muthu@4slogistics.com",
                                     "<both@agent>") == sender_op.id


def test_a_mailbox_that_is_not_an_operator_assigns_nobody(db_session):
    """Several intake mailboxes are not a person - cdcimports@, 4sair.export@. Those jobs stay
    Unassigned exactly as before."""
    tenant = make_tenant(db_session)
    _forwarded_by(db_session, tenant, "cdcimports@4slogistics.com", "<shared@agent>")

    assert _operator_matching_sender(db_session, tenant.id, "agent@forwarder.com",
                                     "<shared@agent>") is None


def test_nothing_changes_for_a_mail_mail_intake_never_touched(db_session):
    """Smart Upload, and every mailbox pulled directly - no intake log, no owner."""
    tenant = make_tenant(db_session)
    make_user(db_session, role="operator", tenant=tenant, email="jose@4slogistics.com")

    assert _operator_matching_sender(db_session, tenant.id, "agent@forwarder.com",
                                     "<never-forwarded@agent>") is None
    assert _operator_matching_sender(db_session, tenant.id, "agent@forwarder.com") is None


def test_two_operators_mailboxes_forwarding_the_same_mail_assigns_nobody(db_session):
    """imports@ (Mruthanjayan) and muthu@ (Muthu) are both sent the same pre-alerts - 7 of 159
    forwarded mails in a month. There is no way to say whose job it is, and picking the newest
    log row would hand it to whichever mailbox the poller happened to reach second."""
    tenant = make_tenant(db_session)
    make_user(db_session, role="operator", tenant=tenant, email="imports@4slogistics.com")
    make_user(db_session, role="operator", tenant=tenant, email="muthu@4slogistics.com")
    _forwarded_by(db_session, tenant, "imports@4slogistics.com", "<both-boxes@agent>")
    _forwarded_by(db_session, tenant, "muthu@4slogistics.com", "<both-boxes@agent>")

    assert _operator_matching_sender(db_session, tenant.id, "agent@forwarder.com",
                                     "<both-boxes@agent>") is None


def test_the_same_operator_twice_is_not_ambiguous(db_session):
    """A mail logged twice for one mailbox - a re-check, a retried copy - still has one owner."""
    tenant = make_tenant(db_session)
    jose = make_user(db_session, role="operator", tenant=tenant, email="jose@4slogistics.com")
    _forwarded_by(db_session, tenant, "jose@4slogistics.com", "<twice@agent>")
    _forwarded_by(db_session, tenant, "cdcimports@4slogistics.com", "<twice@agent>")

    # cdcimports@ belongs to nobody, so it adds no second owner
    assert _operator_matching_sender(db_session, tenant.id, "agent@forwarder.com",
                                     "<twice@agent>") == jose.id

