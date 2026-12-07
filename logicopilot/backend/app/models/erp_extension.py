"""Cargora ERP extension (Chrome, on the customer's ERP site), X0 + X1 (2026-12-07).

ExtSettings     the SaaS Admin's switch per customer (off by default).
ExtDevice       one installed browser: who signed in, its token (stored hashed), version, last seen;
                revoked = the token stops working at once.
ErpObservation  one thing seen in the ERP: a Save (X1) with the job number and the job form's fields
                as they were saved, the fields mapped to Cargora labels, and the Cargora job if any.
"""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class ExtSettings(Base, TimestampMixin):
    __tablename__ = "ext_settings"

    tenant_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class ExtDevice(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "ext_devices"

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    user_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    label: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    version: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class ErpObservation(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "erp_observations"

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    device_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), nullable=False)
    event: Mapped[str] = mapped_column(String(20), nullable=False, default="save")
    erp_job_no: Mapped[str] = mapped_column(String(100), nullable=False, default="", index=True)
    job_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    page: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    fields: Mapped[dict | None] = mapped_column(JSON, nullable=True)      # raw: frame -> {element id: value}
    mapped: Mapped[dict | None] = mapped_column(JSON, nullable=True)      # Cargora label -> value
