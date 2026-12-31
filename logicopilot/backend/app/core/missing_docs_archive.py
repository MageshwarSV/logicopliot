"""Jobs without the invoice, waybill and packing list are not kept under Missing Documents (30 Dec 2026).

The owner's rule (4S, 30 Dec 2026): "if there is no invoice, bill of lading or airway bill, packing
list it should not be taken as missing document". A mail-made job that, after its first read, sits
in Missing Documents (a mandatory document slot is empty - see jobs._is_missing_documents) and lacks
one of the shipment papers (a template slot of type Invoice, BL or PackingList) is archived: hidden
from every Jobs list and badge, nothing deleted, billing not touched. 151 such jobs had piled up
under Missing Documents; none was going to get its paper from the same mail.

- Per customer: the Production Support setting "Archive jobs that would wait under Missing Documents"
  (support_config["archive_missing_docs_tenants"], a list of customer ids - none by default).
- Only a mail-made job (EmailSeen points at it), on its first read, not sent to the ERP, not
  archived already, not held for a zip password. A job a person made or re-read is left alone.
- Called at the end of jobs.after_extraction, after Auto ERP Submission (which never sends a job
  with a mandatory document missing, so nothing on its way to the ERP is hidden).
- A later mail for the same house bill is still held under Duplicate Jobs against this job
  (app/core/duplicate_hbl.py), as for any other job.
- Bring one back: POST /support/jobs/{job_id}/restore (the same as an archived duplicate).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

# The shipment papers, by the template slot's document type (TemplateDocument.doc_type).
SHIPMENT_PAPERS = {"Invoice": "invoice", "BL": "bill of lading / air waybill", "PackingList": "packing list"}


def tenants_on(db: Session) -> set[str]:
    from app.core.support_alerts import get_config

    return set(get_config(db).get("archive_missing_docs_tenants") or [])


def lacking_papers(db: Session, job) -> list[str]:
    """The shipment papers among the job's EMPTY MANDATORY slots ("invoice", "packing list" ...),
    in template order. Empty when the job is not waiting on one of them."""
    from app.models.job import JobDocument
    from app.models.template_document import TemplateDocument

    filled = {t for (t,) in db.query(JobDocument.template_document_id).filter(
        JobDocument.job_id == job.id, JobDocument.file_path.isnot(None)).all()}
    out: list[str] = []
    for td in (db.query(TemplateDocument).filter(TemplateDocument.group_id == job.group_id)
               .order_by(TemplateDocument.order_index).all()):
        label = SHIPMENT_PAPERS.get(td.doc_type)
        if label and td.is_required and td.id not in filled and label not in out:
            out.append(label)
    return out


def _made_from_mail(db: Session, job) -> bool:
    from app.models.email_seen import EmailSeen

    return db.query(EmailSeen.id).filter(EmailSeen.job_id == job.id).first() is not None


def archive_if_incomplete(db: Session, job) -> bool:
    """Archive the job if the rule above says so. Commits when it archives."""
    from app.api.v1.jobs import _is_missing_documents
    from app.models.job_event import JobEvent

    if job.tenant_id not in tenants_on(db):
        return False
    if (job.archived_at is not None or job.gk2_status is not None or job.stage_override is not None
            or job.ai_submitted_at or job.erp_submitted_at or job.erp_first_submitted_at
            or getattr(job, "extraction_is_rerun", False)):
        return False
    if not _is_missing_documents(db, job):
        return False
    lacking = lacking_papers(db, job)
    if not lacking or not _made_from_mail(db, job):
        return False
    what = ", ".join(lacking)
    job.archived_at = datetime.now(timezone.utc)
    job.archived_note = f"No {what} - not kept under Missing Documents"[:255]
    db.add(JobEvent(tenant_id=job.tenant_id, job_id=job.id, status=job.status,
                    note=(f"Archived: the mail brought no {what}, so the job is not kept under Missing "
                          "Documents (Production Support setting). Nothing deleted - Production Support "
                          "can bring it back.")[:1000]))
    db.commit()
    logger.info("job %s: archived - no %s (Missing Documents rule)", job.reference, what)
    return True


def safe_archive_if_incomplete(db: Session, job) -> bool:
    """Never fails the extraction it follows."""
    try:
        return archive_if_incomplete(db, job)
    except Exception:  # noqa: BLE001
        logger.exception("job %s: Missing Documents rule failed", getattr(job, "reference", "?"))
        db.rollback()
        return False
