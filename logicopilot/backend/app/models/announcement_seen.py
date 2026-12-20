from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import UUIDPrimaryKeyMixin, utcnow


class AnnouncementSeen(Base, UUIDPrimaryKeyMixin):
    """One row = one person has seen (or used) one What's New announcement.

    The announcements themselves are not rows: they are files in docs/announcements/ that ship
    with the code (see app/core/announcements.py), so only the read side is stored here.
    kind "seen" = opened the list / closed the popup; "used" = clicked the highlighted button,
    which stops its highlight.
    """

    __tablename__ = "announcement_seen"
    __table_args__ = (UniqueConstraint("user_id", "key", "kind", name="uq_announcement_seen"),)

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tenant_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True
    )
    key: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
