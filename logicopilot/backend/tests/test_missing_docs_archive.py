"""Mail-made jobs without the invoice / waybill / packing list are archived, not kept under Missing
Documents, for the customers ticked in Production Support - app/core/missing_docs_archive.py."""
import uuid
from datetime import datetime, timezone

from app.core.missing_docs_archive import archive_if_incomplete, lacking_papers
from app.core.support_alerts import set_config
from app.models.email_seen import EmailSeen
from app.models.job import Job, JobDocument
from app.models.job_event import JobEvent
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from app.models.user import SUPPORT
from tests.conftest import login, make_tenant, make_user


def _air_import(db, *, on=True):
    """4S - Air Import as on production: Invoice mandatory; Air Waybill, Packing List, Freight optional."""
    t = make_tenant(db, name=f"4S-{uuid.uuid4().hex[:4]}")
    g = TemplateGroup(tenant_id=t.id, name="4S - Air Import", status="approved", mode="Air Import")
    db.add(g)
    db.flush()
    slots = {}
    for i, (name, kind, required) in enumerate((("Air Waybill", "BL", False), ("Invoice", "Invoice", True),
                                                ("Packing List", "PackingList", False),
                                                ("Fright Certificate", "Custom", False))):
        td = TemplateDocument(tenant_id=t.id, group_id=g.id, name=name, doc_type=kind, order_index=i,
                              is_required=required)
        db.add(td)
        slots[kind] = td
    db.commit()
    if on:
        set_config(db, None, None, archive_missing_docs_tenants=[t.id])
    return t, g, slots


def _job(db, t, g, slots, holds, *, from_mail=True, **kw):
    job = Job(tenant_id=t.id, group_id=g.id, reference=f"JOB-{uuid.uuid4().hex[:6].upper()}",
              status=kw.pop("status", "extracted"), **kw)
    db.add(job)
    db.flush()
    for kind in holds:
        db.add(JobDocument(tenant_id=t.id, job_id=job.id, template_document_id=slots[kind].id,
                           file_path=f"/x/{kind}.pdf", page_count=1))
    if from_mail:
        db.add(EmailSeen(message_id=f"<{uuid.uuid4().hex}@kn>", sender="pre-advice@kuehne-nagel.com",
                         subject="Pre Advice HAWB 1079662508", verdict="matched", job_id=job.id))
    db.commit()
    return job


def test_a_mail_job_with_only_the_waybill_is_archived(db_session):
    # JOB-00FCB6 (30 Dec 2026): K+N Pre Advice, only the Air Waybill - no invoice.
    t, g, slots = _air_import(db_session)
    job = _job(db_session, t, g, slots, ["BL"])
    assert lacking_papers(db_session, job) == ["invoice"]
    assert archive_if_incomplete(db_session, job) is True
    assert job.archived_at is not None
    assert job.archived_note.startswith("No invoice")
    notes = [e.note for e in db_session.query(JobEvent).filter(JobEvent.job_id == job.id)]
    assert any("Missing Documents" in n for n in notes)


def test_a_job_with_its_invoice_is_not_touched(db_session):
    # Optional slots (waybill, packing list) empty: not in Missing Documents, goes on as before.
    t, g, slots = _air_import(db_session)
    job = _job(db_session, t, g, slots, ["Invoice"])
    assert archive_if_incomplete(db_session, job) is False
    assert job.archived_at is None


def test_customer_not_ticked_keeps_its_missing_documents(db_session):
    t, g, slots = _air_import(db_session, on=False)
    job = _job(db_session, t, g, slots, ["BL"])
    assert archive_if_incomplete(db_session, job) is False
    assert job.archived_at is None


def test_left_alone_hand_made_rerun_password_or_sent(db_session):
    t, g, slots = _air_import(db_session)
    cases = [
        _job(db_session, t, g, slots, ["BL"], from_mail=False),                      # a person made it
        _job(db_session, t, g, slots, ["BL"], extraction_is_rerun=True),               # re-read
        _job(db_session, t, g, slots, [], stage_override="Waiting for Password"),      # zip password
        _job(db_session, t, g, slots, ["BL"], gk2_status="submitted"),                 # in the ERP
        _job(db_session, t, g, slots, ["BL"], ai_submitted_at=datetime.now(timezone.utc)),
        _job(db_session, t, g, slots, ["BL"], status="possible_duplicate"),            # Duplicate Jobs
    ]
    for job in cases:
        assert archive_if_incomplete(db_session, job) is False, job.reference
        assert job.archived_at is None


def test_a_required_slot_that_is_no_shipment_paper_does_not_archive(db_session):
    # Only the invoice / waybill / packing list count; another mandatory paper keeps the job waiting.
    t, g, slots = _air_import(db_session)
    slots["Custom"].is_required = True
    db_session.commit()
    job = _job(db_session, t, g, slots, ["Invoice", "BL"])
    assert archive_if_incomplete(db_session, job) is False
    assert job.archived_at is None


def test_support_setting_lists_the_customers(client, db_session):
    t, _g, _slots = _air_import(db_session, on=False)
    u = make_user(db_session, role=SUPPORT, email=f"sup-{uuid.uuid4().hex[:8]}@example.com")
    assert login(client, u.email).status_code == 200
    assert client.get("/api/v1/support/settings").json()["archive_missing_docs_tenants"] == []
    body = client.put("/api/v1/support/settings", json={"archive_missing_docs_tenants": [t.id]}).json()
    assert body["archive_missing_docs_tenants"] == [t.id]
    assert body["auto_archive_duplicates"] is True          # the other settings are kept
