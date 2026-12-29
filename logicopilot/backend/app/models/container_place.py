"""Where a Daily Status Report's containers are (app/core/container_places.py).

ContainerPlace: what the LDB container site (ldb.co.in) says about one container of a Daily Status Report's job -
port in / out, the CFS it goes to or reached, or direct port delivery (app/core/container_places.py). Always the
latest look; one row per company and container.

IgmContainer: what ICEGATE's public IGM enquiry says about a job's MBL - the IGM and, for a job whose papers gave no
container number, its containers. One row per company, MBL and HBL."""
from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, Integer, String, Text, UniqueConstraint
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


class IgmContainer(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "igm_containers"
    __table_args__ = (UniqueConstraint("tenant_id", "mbl_no", "hbl_no", name="uq_igm_container"),)

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    mbl_no: Mapped[str] = mapped_column(String(40), nullable=False)
    hbl_no: Mapped[str] = mapped_column(String(40), nullable=False, default="")         # empty: the job has none
    containers: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    igm_no: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    igm_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    inward_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    looked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    tries: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
