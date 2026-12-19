from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, String, Text, false
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

KINDS = ("requirement", "defect")
PRIORITIES = ("blocker", "critical", "high", "medium", "low")
# Only three, on purpose (decided 2026-12-18): no QA / release steps for a small team.
STATUSES = ("open", "in_progress", "fixed")


class SupportItem(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One Requirement or Defect in Production Support's Requirements & Defects list
    (2026-12-18). Axiora's own internal list - not per customer: tenant / job only say which
    customer or job it is about. Raised by chat or voice (the AI writes the draft, a person
    presses Save) or by the plain form. Shown as RD-0001 from `number`."""

    __tablename__ = "support_items"

    number: Mapped[int] = mapped_column(Integer, nullable=False, unique=True, index=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="defect")
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    details: Mapped[str] = mapped_column(Text, nullable=False, default="")
    product: Mapped[str] = mapped_column(String(100), nullable=False, default="Cargora")
    module: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    priority: Mapped[str] = mapped_column(String(20), nullable=False, default="medium")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open", index=True)
    tenant_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True, index=True)
    job_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True)
    # The job as the person named it (kept even if the job is later deleted).
    job_ref: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    assigned_to_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    raised_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    raised_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # chat | form | import
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="form")
    # What the person actually typed or said (voice turned to text), before the AI wrote it up.
    original_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    fixed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Raised by the customer's own login (Cargora AI app, Help tab - 2026-12-19). The customer sees
    # only these tickets of their own company, and on them only our replies (notes to_customer).
    from_customer: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    # Archive (20 Dec 2026): pressed Archive on a Fixed ticket. A Fixed ticket also counts as archived
    # once fixed_at is ARCHIVE_AFTER_DAYS old (archived_condition). Moving it back clears this.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SupportItemNote(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """An item's comments and its history (created / status / assigned / edited). Never edited
    or deleted - the history is the record of who did what and when."""

    __tablename__ = "support_item_notes"

    item_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("support_items.id", ondelete="CASCADE"), nullable=False, index=True)
    # comment | created | status | assigned | edited
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="comment")
    text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    from_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    to_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    user_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    # Shown to the customer (on a from_customer ticket): our reply, or the customer's own comment.
    # False = an internal note only our team sees.
    to_customer: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())


class SupportItemFile(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A screenshot or file attached to an item. Stored under uploads_dir/support_items."""

    __tablename__ = "support_item_files"

    item_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("support_items.id", ondelete="CASCADE"), nullable=False, index=True)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    path: Mapped[str] = mapped_column(String(500), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    user_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")


# A Fixed ticket stays in the Fixed list this long (the customer can still say "still wrong"), then
# moves to Archived by itself (20 Dec 2026).
ARCHIVE_AFTER_DAYS = 7


def archived_condition(now=None):
    """SQL condition: the ticket is archived - Fixed AND (Archive pressed OR fixed long enough ago)."""
    from datetime import timedelta, timezone as tz

    from sqlalchemy import and_, or_

    cutoff = (now or datetime.now(tz.utc)) - timedelta(days=ARCHIVE_AFTER_DAYS)
    return and_(SupportItem.status == "fixed",
                or_(SupportItem.archived_at.isnot(None), SupportItem.fixed_at.is_(None), SupportItem.fixed_at < cutoff))


def is_archived(item, now=None) -> bool:
    from datetime import timedelta, timezone as tz

    if item.status != "fixed":
        return False
    if item.archived_at is not None or item.fixed_at is None:
        return True
    fixed = item.fixed_at if item.fixed_at.tzinfo else item.fixed_at.replace(tzinfo=tz.utc)
    return fixed < (now or datetime.now(tz.utc)) - timedelta(days=ARCHIVE_AFTER_DAYS)
