"""DSR - Daily Status Report (app/core/dsr.py): the daily Excel a CHA sends one paying customer, listing that
customer's open shipments and where each stands, in the customer's own layout.

DsrProfile     one DSR = one customer at one branch (or more): which jobs, when the night look at the ERP runs, its own
               columns and sheets (started from app/core/dsr_formats.py), and its mail. Many per company.
               Tenant Admin > Daily Status Report.
DsrCell        a value the staff typed on one job's row of one DSR. It wins over what is read and survives every
               rebuild of the report, until somebody empties it.
DsrSend        one mail of a DSR, or why it was not sent. `slot` (the India date) is set on the automatic one only and
               is unique per DSR, so a DSR never goes out twice by itself on one day.
ErpJobDetail   what was read from one ERP job's own screen (read only, app/core/job_details.py). One row per job, always
               the latest values. The Bond Documents first copy uses it too.
"""
from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

MATCH_BY = ("customer", "importer", "quotation")
MAIL_MODES = ("off", "review", "auto")
# sending: claimed, not known to have gone (a crash in between: never sent again by itself) / sent / review: ready,
# waits for a person / held: why in reason / no_jobs: nothing to report / error: the mail server refused it
SEND_STATUSES = ("sending", "sent", "review", "held", "no_jobs", "error")


class DsrProfile(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "dsr_profiles"

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, default="")          # "JUSDA" - the file name
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)       # its jobs are read in the ERP
    run_time: Mapped[str] = mapped_column(String(5), nullable=False, default="22:00")   # India time, HH:MM
    # Which jobs: the job list's customer / importer / quotation name starting with this text, this shipment type,
    # these branch codes
    match_by: Mapped[str] = mapped_column(String(20), nullable=False, default="customer", server_default="customer")
    customer: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    stream: Mapped[str] = mapped_column(String(40), nullable=False, default="Sea Import")
    branches: Mapped[list] = mapped_column(JSON, nullable=False, default=list)         # ["MAA"]
    jobs_from: Mapped[date | None] = mapped_column(Date, nullable=True)                 # job date on or after
    # CLEARED keeps only jobs cleared on or after this day (the DSR's history starts when it goes live)
    cleared_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    format: Mapped[str] = mapped_column(String(40), nullable=False, default="jusda", server_default="jusda")
    # [{key, label, value?}] - empty: the format's own (DSRs made before 29 Dec 2026)
    columns: Mapped[list | None] = mapped_column(JSON, nullable=True)
    cleared_columns: Mapped[list | None] = mapped_column(JSON, nullable=True)           # empty: as columns
    # [{name, importer_contains: [..], also_contains: [..], not_contains: [..], consignee, department, delivery_place,
    #   extra: [..], columns: [..], every_job: bool}]
    sheets: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # "" = no such sheet: a cleared job stays on its own
    cleared_sheet: Mapped[str] = mapped_column(String(60), nullable=False, default="CLEARED")
    # Also look for a job's MBL / containers in the customer's mailboxes (app/core/job_mail_lookup.py):
    # off / free (text and OCR on the server) / ai (the AI last, its pages billed on the job)
    mail_search: Mapped[str] = mapped_column(String(10), nullable=False, default="off", server_default="off")
    # The mail (app/core/dsr_mail.py)
    mail_mode: Mapped[str] = mapped_column(String(10), nullable=False, default="off", server_default="off")
    mailbox_id: Mapped[str] = mapped_column(String(36), nullable=False, default="", server_default="")   # OocMailbox
    mail_to: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    mail_cc: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    send_time: Mapped[str] = mapped_column(String(5), nullable=False, default="09:00", server_default="09:00")
    send_days: Mapped[list | None] = mapped_column(JSON, nullable=True)                 # 0 = Monday
    mail_subject: Mapped[str] = mapped_column(String(300), nullable=False, default="", server_default="")
    mail_body: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    # the mail is held when the ERP values are older than this
    hold_after_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=24, server_default="24")
    changed_by: Mapped[str] = mapped_column(String(255), nullable=False, default="")


class DsrCell(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "dsr_cells"
    __table_args__ = (UniqueConstraint("profile_id", "erp_job_no", "column_key", name="uq_dsr_cell"),)

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    profile_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    erp_job_no: Mapped[str] = mapped_column(String(60), nullable=False)
    column_key: Mapped[str] = mapped_column(String(60), nullable=False)
    value: Mapped[str] = mapped_column(Text, nullable=False, default="")
    changed_by: Mapped[str] = mapped_column(String(255), nullable=False, default="")


class DsrSend(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "dsr_sends"
    __table_args__ = (UniqueConstraint("profile_id", "slot", name="uq_dsr_send_slot"),)

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    profile_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    slot: Mapped[str | None] = mapped_column(String(10), nullable=True)                 # empty: sent by a person
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="sending")
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    mail_from: Mapped[str] = mapped_column(String(320), nullable=False, default="")
    mail_to: Mapped[str] = mapped_column(Text, nullable=False, default="")
    mail_cc: Mapped[str] = mapped_column(Text, nullable=False, default="")
    subject: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    file_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    message_id: Mapped[str] = mapped_column(String(998), nullable=False, default="")
    jobs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sent_by: Mapped[str] = mapped_column(String(255), nullable=False, default="")       # empty: by itself
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ErpJobDetail(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "erp_job_details"
    __table_args__ = (UniqueConstraint("tenant_id", "erp_job_no", name="uq_erp_job_detail"),)

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    erp_job_no: Mapped[str] = mapped_column(String(60), nullable=False)
    data: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)       # any tab
    full_read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # the whole job
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    tries: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
