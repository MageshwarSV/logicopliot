"""ContainerPlace: what the LDB container site (ldb.co.in) says about one container of a Daily Status Report's job -
port in / out, the CFS it goes to or reached, or direct port delivery (app/core/container_places.py). Always the
latest look; one row per company and container."""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class ContainerPlace(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "container_places"
    __table_args__ = (UniqueConstraint("tenant_id", "container_no", name="uq_container_place"),)

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    container_no: Mapped[str] = mapped_column(String(11), nullable=False)
    dpd: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)            # direct port delivery: no CFS
    cfs_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")       # as the site has it
    port_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    port_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cfs_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    looked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")                 # the last look failed
    tries: Mapped[int] = mapped_column(Integer, nullable=False, default=0)               # failed looks in a row
