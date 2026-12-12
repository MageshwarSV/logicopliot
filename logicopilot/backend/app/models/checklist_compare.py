"""Acquire skills from checklist comparison (Dec 2026, 4S) - manual: a person picks the jobs, uploads the
latest Live IMPEX checklists, and Cargora compares them with what it sent, so repeated corrections can
become skills (approved through the normal Skills flow). Nothing here runs by itself.

  ChecklistBatch     one comparison: the filters used (shipment type, client, branch, dates) and who made it.
  ChecklistBatchJob  one selected job in it: where its "Before" comes from (the checklist saved with Get
                     checklist at submission, else what Cargora sent to the ERP) and its uploaded "After".
  ChecklistUpload    one uploaded checklist PDF: matched to a job of the batch by the ERP job number printed
                     on it (or picked by hand), or still waiting to be matched.
"""
from datetime import date, datetime

from sqlalchemy import JSON, Date, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class ChecklistBatch(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "checklist_batches"

    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    stream: Mapped[str] = mapped_column(String(50), nullable=False, default="")          # shipment type (template mode)
    client: Mapped[str] = mapped_column(String(255), nullable=False, default="")         # "" = every client
    branch: Mapped[str] = mapped_column(String(100), nullable=False, default="")         # "" = every branch
    date_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    date_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="uploading")  # uploading | compared
    created_by_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")


class ChecklistBatchJob(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "checklist_batch_jobs"

    batch_id: Mapped[str] = mapped_column(String(36), ForeignKey("checklist_batches.id", ondelete="CASCADE"), nullable=False, index=True)
    job_id: Mapped[str] = mapped_column(String(36), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    erp_job_no: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    # "checklist" = the PDF saved with Get checklist (its path under the job's ERP files); "sent" = what
    # Cargora sent to the ERP (the job's own values)
    before_source: Mapped[str] = mapped_column(String(12), nullable=False, default="sent")
    before_file: Mapped[str | None] = mapped_column(String(500), nullable=True)
    upload_id: Mapped[str | None] = mapped_column(String(36), nullable=True)            # the "After" checklist (by hand)
    # The "After" checklist the robot downloads (app/core/checklist_latest.py, 2026-12-12): its own queue on the
    # branch's existing ERP login, only while that branch is idle. "" (never asked) | waiting | running | done | failed.
    latest_status: Mapped[str] = mapped_column(String(10), nullable=False, default="", server_default="", index=True)
    latest_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    latest_file: Mapped[str | None] = mapped_column(String(500), nullable=True)        # under the job's ERP files
    latest_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)      # downloaded
    latest_tries: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    latest_queued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    latest_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # read and compared (part A step 3): the two sides as fields + lines, and the differences
    before_data: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    after_data: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    diff: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    compare_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    compared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ChecklistUpload(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "checklist_uploads"

    batch_id: Mapped[str] = mapped_column(String(36), ForeignKey("checklist_batches.id", ondelete="CASCADE"), nullable=False, index=True)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    path: Mapped[str] = mapped_column(String(500), nullable=False)                     # relative to uploads_dir
    erp_job_no: Mapped[str] = mapped_column(String(100), nullable=False, default="")   # read off the PDF
    batch_job_id: Mapped[str | None] = mapped_column(String(36), nullable=True)        # matched job (None = waiting)
    matched_by: Mapped[str] = mapped_column(String(10), nullable=False, default="")    # auto | hand
    uploaded_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
