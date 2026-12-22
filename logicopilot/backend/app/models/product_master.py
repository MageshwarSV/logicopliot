"""Product Master (being built, phase 1 of 8 - 2026-12-13): one company-wide product list per
customer - part code / description -> CTH and the customs duty notifications that follow the product
(IGST levy, BCD, SWS ...) - in the database instead of per-template Excel dumps.

Built BESIDE the existing Reference CTH Dump (app/core/material_master.py), which keeps doing exactly
what it does. Nothing on a job reads these tables until a company's Shipment Type is switched On
(ProductMasterSwitch) - until then they only hold data. See docs/knowledge/modules/product-master.md.

Three layers:
    global    DutyType, DutyNotification - Cargora maintains them, the same for every customer
              (no tenant_id on purpose, like customs_tariff)
    company   Product (+ ProductDutyTreatment rows, ProductExtraField definitions) - one master per
              company; a row is company-wide (importer_key "") or for one importer, which overrides
              the company-wide row for that importer's jobs
    output    ProductOutputMapping - per Shipment Type (template): which ERP column gets which part
              of a duty value. ERP column names live here, never in code.

Duty types are ROWS, not columns: a new duty (like AIDC in 2021) is a new DutyType row.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import JSON, Boolean, Date, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

# The parts a duty value can have. A DutyType lists the ones it uses; an output mapping maps each
# used part to an ERP column.
DUTY_PARTS = ("notification", "serial", "flag", "type")
# ProductMasterSwitch.mode
MODE_OFF, MODE_SHADOW, MODE_ON = "off", "shadow", "on"
MODES = (MODE_OFF, MODE_SHADOW, MODE_ON)


class DutyType(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One kind of customs duty a Bill of Entry item carries a notification for (global)."""

    __tablename__ = "duty_types"

    code: Mapped[str] = mapped_column(String(40), nullable=False, unique=True, index=True)  # IGST_LEVY
    name: Mapped[str] = mapped_column(String(150), nullable=False, default="")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    parts: Mapped[list] = mapped_column(JSON, nullable=False, default=list)                  # subset of DUTY_PARTS
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class DutyNotification(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A government notification (e.g. 050/2017-Customs) - the list every product duty value is
    checked against (global). Never deleted: an old one is ended (valid_until) and points to the one
    that replaced it, so a job that carries it still shows what it was."""

    __tablename__ = "duty_notifications"

    number: Mapped[str] = mapped_column(String(40), nullable=False, index=True)               # 050/2017
    number_key: Mapped[str] = mapped_column(String(40), nullable=False, index=True)           # 50/2017
    issued_by: Mapped[str] = mapped_column(String(100), nullable=False, default="")           # Customs / Integrated Tax (Rate)
    title: Mapped[str] = mapped_column(Text, nullable=False, default="")
    duty_types: Mapped[list] = mapped_column(JSON, nullable=False, default=list)              # DutyType codes it is used for
    valid_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    valid_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    replaced_by_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")


class Product(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One product of a company. importer_key "" = company-wide; a value = only that importer's jobs
    (it overrides the company-wide row for them). One part code can have more than one row (the same
    part under different CTHs, told apart by description - as in today's dumps)."""

    __tablename__ = "products"

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    part_code: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    part_key: Mapped[str] = mapped_column(String(255), nullable=False, default="", index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    description_key: Mapped[str] = mapped_column(Text, nullable=False, default="")
    cth: Mapped[str] = mapped_column(String(8), nullable=False, default="", index=True)
    general_description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    end_use: Mapped[str] = mapped_column(Text, nullable=False, default="")
    importer: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    importer_key: Mapped[str] = mapped_column(String(255), nullable=False, default="", index=True)
    # Values of the company's extra fields (ProductExtraField.key -> value).
    extra: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="active")        # active | inactive
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="")              # dump | checklist | operator | manual
    source_ref: Mapped[str] = mapped_column(String(255), nullable=False, default="")         # e.g. the dump file name
    # Every file the row is in: "dump:<group_id>" (a Shipment Type's CTH dump), "upload:<import id>".
    # A dump re-sync only changes or switches off rows that dump alone owns.
    sources: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # {group_id: row number in that Shipment Type's dump}, set by every dump copy / re-sync. The lookup
    # reads a template's products in its dump's row order - the dump lookup keeps only a part's first
    # MAX_PART_ROWS rows, so the order decides which rows a long part keeps.
    dump_rows: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    updated_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")


class ProductDutyTreatment(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One duty value of a product: for duty type X use notification N, serial S (+ flag / type).
    Conditions are optional - empty = any. The narrowest matching row wins on a job."""

    __tablename__ = "product_duty_treatments"

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    product_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    duty_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)           # DutyType.code
    notification: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    notification_key: Mapped[str] = mapped_column(String(40), nullable=False, default="", index=True)  # 50/2017
    serial: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    flag: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    treatment_type: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    # Conditions (empty = any)
    importer_key: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    origin_country: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    group_id: Mapped[str | None] = mapped_column(String(36), nullable=True)                  # Shipment Type
    valid_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    valid_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="active")        # active | inactive
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    source_ref: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    created_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    updated_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")


class ProductExtraField(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A company's own product field (Brand, Model, BIS number ...): its definition. The values sit
    in Product.extra under `key`. The screen to manage these comes later; the storage is here now."""

    __tablename__ = "product_extra_fields"
    __table_args__ = (UniqueConstraint("tenant_id", "key", name="uq_product_extra_fields_tenant_key"),)

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    key: Mapped[str] = mapped_column(String(60), nullable=False)
    label: Mapped[str] = mapped_column(String(150), nullable=False, default="")
    field_type: Mapped[str] = mapped_column(String(20), nullable=False, default="text")      # text | number | date | choice
    check: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)                  # e.g. {"required": true, "choices": [...]}
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class ProductOutputMapping(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """For one Shipment Type (template): which ERP Excel column gets which part of a duty value -
    e.g. IGST_LEVY / notification -> IGST_LevyNotn."""

    __tablename__ = "product_output_mappings"
    __table_args__ = (UniqueConstraint("group_id", "duty_type", "part", name="uq_product_output_mappings_slot"),)

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    group_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    duty_type: Mapped[str] = mapped_column(String(40), nullable=False)
    part: Mapped[str] = mapped_column(String(20), nullable=False)                            # one of DUTY_PARTS
    excel_sheet: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    excel_column: Mapped[str] = mapped_column(String(150), nullable=False)


class ProductMasterSwitch(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Whether a company's Shipment Type uses the Product Master. No row = off.
    off     jobs work exactly as before; the Product Master only holds data
    shadow  jobs still work as before; Cargora compares what the Product Master would have given
    on      jobs use the Product Master (not allowed until the switch phase is built)"""

    __tablename__ = "product_master_switches"
    __table_args__ = (UniqueConstraint("tenant_id", "group_id", name="uq_product_master_switches_group"),)

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    group_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default=MODE_OFF)
    changed_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")


class ProductMasterChange(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Every change to a product, a duty value or a notification: who, when, old -> new.
    review: "" = applied straight away (a Tenant Admin's own edit, an upload); pending = an
    operator's correction waiting for a Tenant Admin / reviewer; approved | rejected."""

    __tablename__ = "product_master_changes"

    tenant_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)     # None = global list
    entity: Mapped[str] = mapped_column(String(20), nullable=False)                          # product | treatment | notification | duty_type | switch
    entity_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(20), nullable=False)                          # created | edited | removed | proposed
    before: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    after: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    review: Mapped[str] = mapped_column(String(10), nullable=False, default="", index=True)
    job_id: Mapped[str | None] = mapped_column(String(36), nullable=True)                    # an operator correction's job
    by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    by_role: Mapped[str] = mapped_column(String(30), nullable=False, default="")
    reviewed_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")


class ProductImport(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One load into a company's Product Master: a copy / re-sync of a Shipment Type's CTH dump
    (kind "dump", read only - the dump file is never changed) or an uploaded product file (kind
    "upload", with its column mapping). Always previewed first, then applied.
    status: reading -> ready (preview counted) -> applying -> done | failed"""

    __tablename__ = "product_imports"

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)                            # dump | upload
    group_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)      # the dump's Shipment Type
    file_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    stored_path: Mapped[str] = mapped_column(String(500), nullable=False, default="")        # an upload's saved copy
    dump_stamp: Mapped[str] = mapped_column(String(100), nullable=False, default="")         # the dump file's size + time
    headers: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    mapping: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)                # field -> column heading
    options: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)                # importer, on_conflict
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="reading", index=True)
    counts: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    samples: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)                # a few rows per outcome
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    applied_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")


class ProductColumnMapping(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A saved column mapping for one file layout (its headings), so the next upload of the same
    layout is mapped in one click."""

    __tablename__ = "product_column_mappings"
    __table_args__ = (UniqueConstraint("tenant_id", "signature", name="uq_product_column_mappings_sig"),)

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    signature: Mapped[str] = mapped_column(String(64), nullable=False)
    headers: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    mapping: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")


class ProductLookupCheck(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A check of the Product Master engine for one Shipment Type. status: running -> done | failed.
    kind "dump" (phase 5): every row of the CTH dump looked up with today's dump lookup and with the
         engine; counts same / different / new_only / old_only / none.
    kind "jobs" (phase 7): past jobs' sent ERP Excel (+ the team's later checklist changes) against what
         the engine would have put in each mapped column; see app/core/product_shadow.py."""

    __tablename__ = "product_lookup_checks"

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    group_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="running")
    counts: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    samples: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    kind: Mapped[str] = mapped_column(String(10), nullable=False, default="dump", server_default="dump")
    options: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class ProductShadowLine(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Shadow mode (ProductMasterSwitch "shadow"): for one job line of a plain CTH lookup field, what the
    template's CTH dump answered (what the job USED) and what the Product Master would have answered.
    One row per (job, field, line), replaced when the line is looked up again. Nothing reads it on a
    job - it is the evidence for switching a Shipment Type On. See app/core/product_switch.py."""

    __tablename__ = "product_shadow_lines"
    __table_args__ = (UniqueConstraint("job_id", "field_label", "line_key", name="uq_product_shadow_lines_line"),)

    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    group_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    job_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    job_reference: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    field_label: Mapped[str] = mapped_column(String(150), nullable=False)
    line_key: Mapped[str] = mapped_column(String(40), nullable=False)
    part: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    dump_cth: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    master_cth: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    # same | different | dump_only | master_only | candidates_differ | neither
    outcome: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
