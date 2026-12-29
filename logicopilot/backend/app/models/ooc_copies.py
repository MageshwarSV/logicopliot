"""OOC Copy Automation (app/core/ooc_copies.py): ICEGATE's final OOC copy of a Bill of Entry, read from
the customer's ICEGATE mailbox, matched to the ERP job and forwarded to the customer.

OocMailbox         the customer's ICEGATE mailbox, connected here only (not in Mail intake): login,
                   watch / test (sends only to its test email) / on / paused, where reading has got to (last_uid), from when, how often.
OocQuotationEmail  the customer's email address(es) for one ERP quotation name + branch (picked from
                   the tenant's Quotation Master) - the OOC copy of a job with that quotation goes there.
OocCopy            one OOC mail: what was read from it (BE number + date from the subject, port from
                   the attachment's file name), the ERP job it matched, the quotation and addresses,
                   and what happened (status). One row per mail (mailbox + Message-ID), so a mail is
                   never handled twice.
copy_kind          on all of them but the charge: "ooc" = import, the final OOC copy of a Bill of Entry; "leo" =
                   export, the final LEO copy of a Shipping Bill (29 Dec 2026). For a LEO copy be_no / be_date
                   hold the Shipping Bill number and date.
OocCharge          one OOC copy SENT to the customer (billing): one row per copy, so a copy is never
                   charged twice - Send again, Test and Watch are never charged.
"""
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, Integer, String, Text, UniqueConstraint, true as sa_true
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

KINDS = ("ooc", "leo")
MODES = ("watch", "test", "on", "paused")
# would_send (watch, or ready but left for a person) / test_sent (test email only) / sent / no_pdf / no_job /
# two_jobs (more than one ERP job fits - held) / no_quotation (waiting for the quotation read) / no_email /
# error. hbl_differs: older rows only (the HBL check was removed 16 Dec 2026). duplicate: ICEGATE mailed the
# same BE again after it was already sent - not sent again by itself, not charged (16 Dec 2026).
STATUSES = ("would_send", "test_sent", "sent", "no_pdf", "no_job", "two_jobs", "no_quotation", "no_email", "error",
            "hbl_differs", "duplicate", "no_chain", "pick_chain", "branch_off")
# no_chain / pick_chain: a "reply" mailbox found no mail conversation of the job yet / more than one that can be it
# branch_off: the job's branch is set to "Don't send"
SEND_HOW = ("emails", "reply", "off")
# Waiting copies, matched again after every register read and quotation read (and every 30 minutes)
WAITING = ("no_job", "no_quotation", "no_email", "no_chain", "pick_chain", "branch_off")
SEND_FROM = ("own", "cargora")


class OocMailbox(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "ooc_mailboxes"
    __table_args__ = (UniqueConstraint("email", "copy_kind", name="uq_ooc_mailbox_email_kind"),)

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    copy_kind: Mapped[str] = mapped_column(String(5), nullable=False, default="ooc", server_default="ooc")
    name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    provider: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    host: Mapped[str] = mapped_column(String(255), nullable=False)
    folder: Mapped[str] = mapped_column(String(255), nullable=False, default="INBOX")
    app_password_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="watch")
    start_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # "Live from" (16 Dec 2026): while the mailbox is On, a copy received at or after this time goes to its
    # customer once its quotation name + branch is active - even one that arrived in Watch / Test. Older
    # copies never go by themselves. Empty: only copies that arrived while the mailbox was On.
    live_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    check_every_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    last_uid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    uid_validity: Mapped[str | None] = mapped_column(String(40), nullable=True)
    last_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    changed_by: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    # Test mode and "Send test" forward ONLY here (subject "[TEST]"), never to the customer
    test_email: Mapped[str] = mapped_column(String(320), nullable=False, default="", server_default="")
    # own = from this mailbox (its SMTP + app password); cargora = from Cargora's own sending account
    # as "<customer> via Cargora AI", Reply-To below (or this mailbox) - only once the customer agrees.
    send_from: Mapped[str] = mapped_column(String(10), nullable=False, default="own", server_default="own")
    reply_to: Mapped[str] = mapped_column(String(320), nullable=False, default="", server_default="")
    # emails = a new mail to the customer emails of the job's quotation; reply = reply-all in the job's own mail
    # conversation, where the checklist was sent (app/core/copy_reply.py); off = nothing is sent.
    # Chosen per branch of the ERP job in branch_how {"MAA": "reply"}; send_how is what every other branch gets
    # (LEO mailboxes: "off" - a branch sends nothing until somebody chooses).
    send_how: Mapped[str] = mapped_column(String(10), nullable=False, default="emails", server_default="emails")
    branch_how: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # A line at the end of every OOC mail sent (16 Dec 2026); {company} = the customer's name. Empty text = the
    # standard line (FOOTER_DEFAULT in app/core/ooc_copies.py).
    footer_on: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=sa_true())
    footer_text: Mapped[str] = mapped_column(String(500), nullable=False, default="", server_default="")
    # BoE first copy -> Bond Documents (29 Dec 2026, app/core/boe_first_copy.py): off / watch (record what would be
    # filled) / on (fill the job's pack). Separate from `mode` - it never sends anything to anybody.
    first_copy_mode: Mapped[str] = mapped_column(String(10), nullable=False, default="off", server_default="off")


class OocQuotationEmail(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "ooc_quotation_emails"
    __table_args__ = (UniqueConstraint("tenant_id", "copy_kind", "quotation_key", "branch_key", name="uq_ooc_quotation_email"),)

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    copy_kind: Mapped[str] = mapped_column(String(5), nullable=False, default="ooc", server_default="ooc")
    quotation: Mapped[str] = mapped_column(String(255), nullable=False)
    quotation_key: Mapped[str] = mapped_column(String(255), nullable=False)     # upper, single spaces
    branch: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    branch_key: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    emails: Mapped[str] = mapped_column(Text, nullable=False, default="")      # comma-separated
    note: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    # Only an active pair is forwarded (16 Dec 2026): every quotation name + branch is listed by default as
    # not active; the customer's emails can be filled in first and the pair switched on later.
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=sa_true())


class OocCopy(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "ooc_copies"
    __table_args__ = (UniqueConstraint("mailbox_id", "message_id", name="uq_ooc_copy_mailbox_msg"),)

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    mailbox_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    copy_kind: Mapped[str] = mapped_column(String(5), nullable=False, default="ooc", server_default="ooc")
    message_id: Mapped[str] = mapped_column(String(998), nullable=False)
    uid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    subject: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    be_no: Mapped[str] = mapped_column(String(20), nullable=False, default="", index=True)
    be_date: Mapped[str] = mapped_column(String(10), nullable=False, default="")    # dd-mm-yyyy
    port_code: Mapped[str] = mapped_column(String(10), nullable=False, default="")
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="")       # Air / Sea
    mawb: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    hawb: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    pdf_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    erp_job_no: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    party_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    quotation: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    quotation_branch: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    quotation_from: Mapped[str] = mapped_column(String(20), nullable=False, default="")   # register / cargora_job
    emails: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # A "reply" mailbox: what copy_reply.find() found - the conversations, the chosen one, its To / Cc and why
    reply: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    test_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The mailbox's mode when the mail was handled: a copy is sent by itself later (re-match) only when
    # it arrived while the mode was "on" - a Watch / Test copy never goes out when the mode changes.
    received_mode: Mapped[str] = mapped_column(String(10), nullable=False, default="", server_default="")
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OocCharge(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One OOC copy sent to the customer, at the customer's OOC copy rate at that moment (SaaS Finance >
    Pricing & Plans). Unique per copy: Send again never charges twice."""

    __tablename__ = "ooc_charges"
    __table_args__ = (UniqueConstraint("ooc_copy_id", name="uq_ooc_charge_copy"),)

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    ooc_copy_id: Mapped[str] = mapped_column(String(36), nullable=False)
    rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)


class OocSendLog(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Every OOC copy mail Cargora sent or tried to send (16 Dec 2026): live to the customer or test to the
    test email, with who it went to, from which address, its Message-ID and the result - the proof of what
    went out, kept even when the copy is sent again. Super Admin > OOC Copy Automation > Sent log."""

    __tablename__ = "ooc_send_logs"

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    mailbox_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    ooc_copy_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)                 # live | test
    copy_kind: Mapped[str] = mapped_column(String(5), nullable=False, default="ooc", server_default="ooc")
    from_email: Mapped[str] = mapped_column(String(320), nullable=False, default="")
    to_emails: Mapped[str] = mapped_column(Text, nullable=False, default="")
    would_go_to: Mapped[str] = mapped_column(Text, nullable=False, default="")    # a test: the customer emails
    subject: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    attachments: Mapped[str] = mapped_column(Text, nullable=False, default="")
    be_no: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    erp_job_no: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    quotation: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    quotation_branch: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    message_id: Mapped[str] = mapped_column(String(998), nullable=False, default="")   # of the mail sent
    ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
