"""Mail intake / auto-forward (Dec 2026, 4S): pre-alerts reach Cargora without anyone forwarding them.

A customer's own shared mailbox (e.g. airimport@4slogistics.com) is a SOURCE. Every few minutes
app/core/mail_intake.py reads its new mail (headers only, never marking anything read), checks the
RULES - plain words, no AI - and copies each matching mail, unchanged, into one of Cargora's own
connected mailboxes (e.g. cargora.airimport@...), where the email puller makes the job as before.

  MailIntakeSource  one customer mailbox: its login (app password encrypted, mail_crypto), the mode
                    (watch = decide and log only / on = copy / paused) and where reading got to.
  MailIntakeRule    which mails go where: must contain all / any of / never if / senders, for one
                    customer and one destination mailbox. First matching rule (by priority) wins.
  MailIntakeLog     every mail looked at: forwarded, would forward (watch), skipped or error - and why.
  MailRuleSuggestion  a rule Cargora suggests from mails the AI check (or a person) said were pre-alerts - a person
                    approves it (the rule is added) or rejects it (never suggested again).
  MailGapRun        one Gap check: the customer's ERP jobs of some days against Cargora's jobs (job number,
                    then house bill), and for each job Cargora does not have, the mail and why it was missed.
"""
from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.modes import MODES
from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

INTAKE_MODES = ("watch", "on", "paused")
# One customer mailbox carries one shipment type (airimport@ = Air Import) - its rules forward only to the
# Cargora mailbox whose template has that shipment type (TemplateGroup.mode).
SHIPMENT_TYPES = tuple(MODES)
# A customer mailbox that gets more than one kind (jose@ gets Air Import and Sea Import pre-alerts, 14 Dec 2026):
# each of its rules forwards to the Cargora mailbox it names, whatever that mailbox's shipment type.
SEVERAL = "Several"
# How often a customer mailbox can be checked, in minutes (Super Admin > Mail intake, per mailbox).
CHECK_EVERY_CHOICES = (1, 3, 5, 10, 15, 30, 60)
# Attachment kinds a rule can ask for, and the file endings that count as each.
ATTACHMENT_TYPES = {"pdf": (".pdf",), "excel": (".xls", ".xlsx", ".xlsm", ".csv"), "word": (".doc", ".docx"),
                    "image": (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".gif", ".bmp"), "zip": (".zip", ".rar", ".7z")}


class MailIntakeSource(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A customer's own mailbox that Cargora reads for pre-alerts (Super Admin > Mail intake)."""

    __tablename__ = "mail_intake_sources"

    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True)
    # A name people know it by ("Nokia Air Import pre-alerts"); "" = none, the mailbox address is shown.
    name: Mapped[str] = mapped_column(String(255), nullable=False, default="", server_default="")
    provider: Mapped[str] = mapped_column(String(20), nullable=False)        # "gmail" | "zoho"
    host: Mapped[str] = mapped_column(String(255), nullable=False)           # the IMAP host the login worked on
    app_password_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    folder: Mapped[str] = mapped_column(String(255), nullable=False, default="INBOX")
    # Air Import / Air Export / Sea Import / Sea Export (SHIPMENT_TYPES): the rules may only copy into a
    # Cargora mailbox whose template has this shipment type. None = a source added before 2026-12-12.
    shipment_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # watch: decide and log, copy nothing (every new rule starts here) / on: copy / paused: not read
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="watch")
    # Shipment check (app/core/shipment_check.py): off / watch / on. On holds a mail naming an AWB / HAWB Cargora
    # already has; Watch only logs it. Both flag a skipped mail naming a number Cargora has never seen.
    shipment_check: Mapped[str] = mapped_column(String(10), nullable=False, default="off", server_default="off")
    # AI check (app/core/mail_ai.py): off / watch / on. Asks the AI about mails no rule took (from outside, with
    # documents, about a shipment Cargora has not seen): new pre-alert yes / no / unsure. On (and the mailbox On)
    # forwards a yes; Watch only logs the answer.
    ai_check: Mapped[str] = mapped_column(String(10), nullable=False, default="off", server_default="off")
    # From when each check works (asked when it is switched on: now, or a date and time): a mail that arrived before
    # is decided as if that check were off. None = every mail read.
    shipment_check_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ai_check_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # A reply about a shipment with no job (mail_intake.reply_naming_new_shipment) is sent on only when a file is
    # named as an invoice; any other such reply is left to the AI check. Off = any document is enough.
    reply_needs_invoice: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    # Ignore list (21 Dec 2026): subject words, or senders (an entry with "@"), that this mailbox never sends on -
    # checked first, on the subject and sender only, before the rules and the AI check: such a mail is not
    # downloaded, not shown to the AI and makes no job (Expeditors "Arrival-Alert", DHL "Tomorrow Landing").
    ignore_list: Mapped[list] = mapped_column(JSON, nullable=False, default=list, server_default="[]")
    # Where reading got to: the IMAP UID of the last mail looked at, and the folder's UIDVALIDITY
    # (if that changes the UIDs mean something else, so reading starts again from the newest mail).
    last_uid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    uid_validity: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # How often this mailbox is checked, in minutes (one of CHECK_EVERY_CHOICES); None = the server's
    # MAIL_INTAKE_MINUTES.
    check_every_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Mail that arrived before this moment is never copied; None = from the first check. Changing it
    # starts reading again from that moment (each mail is still handled only once - see the log).
    start_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The latest approval of one of its rules: who and when (each rule carries its own approval -
    # MailIntakeRule.approved_version). approved_hash is the old whole-mailbox fingerprint, kept for history
    # only: nothing reads it since 20 Dec 2026, and a rule change never changes the mode any more.
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by: Mapped[str] = mapped_column(String(255), nullable=False, default="", server_default="")
    approved_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_forward_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # "Test on the last days": the latest result (counts and examples), shown on the page.
    last_test: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class MailIntakeRule(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Which mails of a source go to which Cargora mailbox. Words are matched in the subject, ignoring
    case and extra spaces; senders are matched in the From address. Empty list = no condition."""

    __tablename__ = "mail_intake_rules"

    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    source_id: Mapped[str] = mapped_column(String(36), ForeignKey("mail_intake_sources.id", ondelete="CASCADE"), nullable=False, index=True)
    destination_mailbox_id: Mapped[str] = mapped_column(String(36), ForeignKey("connected_mailboxes.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)           # e.g. "Nokia - Air Import pre-alerts"
    must_contain: Mapped[list] = mapped_column(JSON, nullable=False, default=list)   # every one of these words
    any_of: Mapped[list] = mapped_column(JSON, nullable=False, default=list)         # at least one of these
    never_if: Mapped[list] = mapped_column(JSON, nullable=False, default=list)       # none of these (RE:, CHECKLIST FOR APPROVAL ...)
    senders_allowed: Mapped[list] = mapped_column(JSON, nullable=False, default=list)  # From contains one of these
    senders_blocked: Mapped[list] = mapped_column(JSON, nullable=False, default=list)  # From contains none of these
    to_contains: Mapped[list | None] = mapped_column(JSON, nullable=True)          # To / Cc contains one of these
    body_contains: Mapped[list | None] = mapped_column(JSON, nullable=True)        # the mail body has every one of these
    has_attachment: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)   # at least one attachment
    attachment_name_contains: Mapped[list | None] = mapped_column(JSON, nullable=True)  # an attachment's name has one
    attachment_types: Mapped[list | None] = mapped_column(JSON, nullable=True)     # pdf / excel / word / image / zip
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)      # lower = checked first
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # "Every mail in a thread is a new pre-alert": set (to the moment it was switched on) for an agent that
    # sends each new pre-alert inside one long thread with the same subject (DHL's daily Nokia mail to
    # Jagan, Dec 2026). Mails this rule matches are then never held as a repeat - only mails dated from this
    # moment, so mail that arrived before it was switched on is never sent again. None = off (the default).
    each_mail_new_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Approval of THIS rule (20 Dec 2026 - before, one approval covered every rule of the mailbox, and any rule
    # change stopped all forwarding until everything was approved again). approved_version is a copy of what
    # decides matching and destination (app/core/mail_intake.rule_snapshot) when it was approved: forwarding
    # always uses that copy. A new rule (None) only logs "waiting for approval"; an edited rule keeps
    # forwarding on its approved copy until the edit is approved. The name is not part of it.
    approved_version: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by: Mapped[str] = mapped_column(String(255), nullable=False, default="", server_default="")
    # Where the rule came from, in words ("AI suggestion, approved by Senthil on 20 Dec 2026"); "" = made by hand.
    origin: Mapped[str] = mapped_column(String(300), nullable=False, default="", server_default="")


class MailIntakeLog(Base, UUIDPrimaryKeyMixin):
    """One row per mail a source's reading looked at - the answer to "why did (or didn't) this reach Cargora?"."""

    __tablename__ = "mail_intake_log"
    __table_args__ = (UniqueConstraint("source_id", "message_id", name="uq_mail_intake_log_source_msg"),)

    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    source_id: Mapped[str] = mapped_column(String(36), ForeignKey("mail_intake_sources.id", ondelete="CASCADE"), nullable=False, index=True)
    message_id: Mapped[str] = mapped_column(String(998), nullable=False)
    uid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sender: Mapped[str] = mapped_column(String(320), nullable=False, default="")
    subject: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    rule_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("mail_intake_rules.id", ondelete="SET NULL"), nullable=True)
    rule_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    # forwarded / watch (would forward - the mailbox is in Watch only) / waiting (would forward, but only by a
    # rule, or a rule edit, not approved yet - approving it can forward these) / repeat / skipped / error
    decision: Mapped[str] = mapped_column(String(12), nullable=False, index=True)
    # shipment check: same_number (held), would_hold (Watch), new_number (skipped, possible missed pre-alert)
    flag: Mapped[str] = mapped_column(String(20), nullable=False, default="", server_default="")
    # AI check: yes / no / unsure ("" = not asked), and its reason in a few words
    ai_answer: Mapped[str] = mapped_column(String(10), nullable=False, default="", server_default="", index=True)
    ai_note: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    destination_email: Mapped[str] = mapped_column(String(320), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)


class MailGapRun(Base, UUIDPrimaryKeyMixin):
    """One Gap check (Super Admin > Mail Intake > Gap check, app/core/mail_gap_check.py): the customer's ERP
    jobs of one shipment type and some days (the ERP job register) against Cargora's jobs, and for each job
    Cargora does not have, the mail in the customer's mailboxes that named its HAWB / MAWB and why it was not
    made into a job. Kept so checks can be compared over time; `rows` holds one entry per ERP job."""
    __tablename__ = "mail_gap_runs"

    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    shipment_type: Mapped[str] = mapped_column(String(40), nullable=False)
    branch: Mapped[str] = mapped_column(String(20), nullable=False, default="", server_default="")
    date_from: Mapped[date] = mapped_column(Date, nullable=False)
    date_to: Mapped[date] = mapped_column(Date, nullable=False)
    # the customer mailboxes looked in (MailIntakeSource ids); empty = every mailbox of the customer
    source_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    run_by: Mapped[str] = mapped_column(String(255), nullable=False, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    totals: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    rows: Mapped[list] = mapped_column(JSON, nullable=False, default=list)


class MailRuleSuggestion(Base, UUIDPrimaryKeyMixin):
    """A rule Cargora suggests for one customer mailbox (app/core/mail_ai.py): 3 or more mails the AI check said
    were new pre-alerts (or a person forwarded by hand) from one sender domain with the same subject words and
    different shipment numbers. Never added by itself: a person approves it (the rule is added, approved) or
    rejects it - a rejected one (same sender and words) is never suggested again."""
    __tablename__ = "mail_rule_suggestions"
    __table_args__ = (UniqueConstraint("source_id", "key", name="uq_mail_rule_suggestion_key"),)

    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    source_id: Mapped[str] = mapped_column(String(36), ForeignKey("mail_intake_sources.id", ondelete="CASCADE"), nullable=False, index=True)
    key: Mapped[str] = mapped_column(String(300), nullable=False)              # "@dhl.com|AWB|LANDING"
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    senders_allowed: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    must_contain: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    never_if: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    destination_mailbox_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("connected_mailboxes.id", ondelete="SET NULL"), nullable=True)
    examples: Mapped[list] = mapped_column(JSON, nullable=False, default=list)  # [{log_id, sender, subject, at, by}]
    test: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)     # the last 14 days of the log, see mail_ai.test_rule
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="open", index=True)  # open / approved / rejected
    rule_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("mail_intake_rules.id", ondelete="SET NULL"), nullable=True)
    decided_by: Mapped[str] = mapped_column(String(255), nullable=False, default="", server_default="")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
