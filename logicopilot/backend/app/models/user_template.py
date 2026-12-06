from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class UserTemplateAssignment(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Which template sets a user (tenant admin / operator / manager) may work with.
    Operator: no assignments = every template of the tenant (backward-compatible); any = only
    those. Manager (2026-12-06): only the assigned ones - none assigned means no jobs."""

    __tablename__ = "user_template_assignments"
    __table_args__ = (UniqueConstraint("user_id", "group_id"),)

    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    group_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("template_groups.id", ondelete="CASCADE"), nullable=False, index=True
    )


def assigned_group_ids(db, user_id: str) -> list[str]:
    """The template sets assigned to one user."""
    return [gid for (gid,) in db.query(UserTemplateAssignment.group_id)
            .filter(UserTemplateAssignment.user_id == user_id).all()]
