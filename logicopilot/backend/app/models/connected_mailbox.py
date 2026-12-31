from sqlalchemy import JSON, Boolean, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class ConnectedMailbox(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A mailbox connected for the email puller to read - independent of any user.

    Connecting one needs nothing but its own credentials (see app/api/v1/
    email_puller_mailboxes.py): no tenant, no template. tenant_id/group_id are set
    afterwards, separately, whenever a Super Admin is ready - null on either means
    "Unassigned", and the puller (see app/core/email_puller.py) skips a mailbox with no
    tenant_id entirely, since there is nowhere to route its mail into yet.

    Replaces the OLD approach of putting mail_provider/mail_email/mail_app_password_encrypted
    directly on an operator's own User row (those columns still exist there, untouched, for
    the data migration that carried every already-working one of them into this table - see
    that migration's own docstring - but nothing NEW is ever written to them after this).
    """

    __tablename__ = "connected_mailboxes"

    provider: Mapped[str] = mapped_column(String(20), nullable=False)  # "gmail" | "zoho"
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True, index=True)
    # The exact host a live IMAP login actually succeeded on (matters for Zoho's regional
    # data centers - see _verify_mailbox's own docstring in users.py, which this reuses).
    host: Mapped[str] = mapped_column(String(255), nullable=False)
    app_password_encrypted: Mapped[str] = mapped_column(Text, nullable=False)

    # null = Unassigned. Set independently of group_id - a mailbox can be tenant-assigned
    # with no specific template chosen yet, in which case the puller still identifies the
    # customer from the documents themselves across every template in this tenant.
    tenant_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # Set only once a specific template is picked - routes every message from this mailbox
    # directly into this one template, no document-based identification needed at all.
    group_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("template_groups.id", ondelete="SET NULL"), nullable=True, index=True
    )

    paused: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Subjects of mails this mailbox receives that are NOT pre-alerts (Ex-Bond checklist
    # approvals). A mail whose subject matches one is set aside - no job - see app/core/exbond.py.
    exbond_subjects: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # Words that make a mail Ex-Bond when an attachment's name has one (FATP, MLB) - checked only
    # when the subject decided nothing. See app/core/exbond.classify.
    exbond_attachment_words: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # Subjects that make a mail a PRE-ALERT whatever is attached ("Pre-Alert", "Pre Advice").
    # None = exbond.DEFAULT_PREALERT_SUBJECTS; [] = no such rule.
    prealert_subjects: Mapped[list | None] = mapped_column(JSON, nullable=True)

    # Exception mails: From addresses (or whole "@domain"s) whose mails to this mailbox never make a
    # job - see app/core/exception_senders.py.
    exception_senders: Mapped[list | None] = mapped_column(JSON, nullable=True)

    # "Mail table → ERP" (Ex-Bond): what to do with the table of a mail set aside by
    # exbond_subjects - which ERP script to run per group, how the columns map to its fields,
    # reply on/off, dry run. None = only set the mail aside. See app/core/mail_table_runs.py.
    table_run_config: Mapped[dict | None] = mapped_column(JSON, nullable=True)
