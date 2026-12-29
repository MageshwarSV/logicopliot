"""Support WhatsApp inbox (2026-12-24): messages from chosen WhatsApp groups become tickets.

One person's own WhatsApp (settings.support_whatsapp_owner), linked once by QR. Kept apart from the
customers' BI Snapshots tables (app/models/bi_whatsapp.py): that side only sends, this side reads (and
sends two things: the late ticket reminder to our own group, and a question about a job to the
customer's ticked group).

SupportWaChannel  the link: status, number, the login keys (encrypted), who is on our own team.
SupportWaGroup    a group the owner ticked. Groups never ticked are not stored at all.
SupportWaMessage  a message from a ticked group, kept until it is dealt with and as the record.
SupportWaReport   what one person's burst of messages became: a ticket, a comment on a ticket, a
                  draft waiting for a yes, or not a problem.
SupportWaQuestion a question about one job we asked in the customer's group, and the answers to it.
"""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class SupportWaChannel(Base, TimestampMixin):
    __tablename__ = "support_wa_channel"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)     # always "support-inbox"
    # off | starting | waiting_qr | connected | reconnecting | disconnecting | logged_out
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="off")
    phone: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    display_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    session_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    team: Mapped[list | None] = mapped_column(JSON, nullable=True)    # [{"id": sender id, "name"}]
    last_connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    down_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    down_told: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Late ticket reminders to our own group (app/core/support_reminders.py). None = never set up.
    reminders: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class SupportWaGroup(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "support_wa_groups"

    jid: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)       # …@g.us
    name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    watching: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Only messages written after this moment are read (the moment it was ticked).
    watch_since: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    tenant_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    module: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="auto")     # auto | ask


class SupportWaMessage(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "support_wa_messages"

    wa_id: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    group_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    sender_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    sender_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    from_me: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    quoted_wa_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    quoted_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    photo_path: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    photo_type: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="waiting", index=True)  # waiting | done
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_try_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SupportWaReport(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "support_wa_reports"

    group_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    sender_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    sender_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    message_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)     # support_wa_messages ids
    # ticket | comment | draft | ignored | team | answer
    result: Mapped[str] = mapped_column(String(10), nullable=False, default="ignored")
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    item_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    draft: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class SupportWaQuestion(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """app/core/support_questions.py. Its id is also the send id the WhatsApp worker gets."""

    __tablename__ = "support_wa_questions"

    group_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    job_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    topic: Mapped[str] = mapped_column(String(60), nullable=False)          # "branch", "invoice date" ...
    text: Mapped[str] = mapped_column(Text, nullable=False)
    asked_by: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="sending")   # sending | sent | failed | answered
    wa_id: Mapped[str] = mapped_column(String(128), nullable=False, default="", index=True)
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    answers: Mapped[list | None] = mapped_column(JSON, nullable=True)       # [{"by", "text", "at", "message_ids"}]
