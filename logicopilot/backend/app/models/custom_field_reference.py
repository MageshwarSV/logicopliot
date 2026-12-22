from sqlalchemy import JSON, Boolean, CheckConstraint, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text, true
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin


_SHARED = "owner_tenant_id IS NOT NULL AND scope_group_id IS NULL AND party_kind <> 'q_branch'"
_SCOPED = "owner_tenant_id IS NOT NULL AND scope_group_id IS NOT NULL AND party_kind <> 'q_branch'"
_LIST = "owner_tenant_id IS NOT NULL AND party_kind = 'q_branch'"


class CustomFieldReferenceValue(Base, TimestampMixin):
    """What a lookup-backed field resolved to, learned the one time someone supplied it because
    the automatic answer had nothing. Two independent uses share this one table:

    - kind="lookup" custom fields (per_row only): the customer's material master had nothing
      for a line, an operator typed it in, and up to four identifying values (usually a
      material code and a description) are kept here so the SAME line never has to be typed
      twice - on this job or any later one.
    - is_target_value fields (either a FieldMark or a CustomField, not per_row-only): the
      field's own extracted value IS the key - a single slot (match_value_1), nothing derived.
      A match replaces the extraction with the stored value; no match returns empty.

    Owned by exactly ONE of custom_field_id / mark_id / owner_tenant_id (see the check constraint) - the same
    part code can mean a different thing to a different field, so a row only ever answers for
    the one field it was learned against. Matching is exact on normalised text, never fuzzy -
    the same rule material_master.py uses for the sheet the lookup case backs up, because a
    near-miss here is a wrong customs declaration, not a near-enough guess."""

    __tablename__ = "custom_field_reference_values"
    __table_args__ = (
        UniqueConstraint(
            "custom_field_id", "mark_id", "match_value_1", "match_value_2", "match_value_3", "match_value_4",
            name="uq_custom_field_reference_values_key",
        ),
        CheckConstraint(
            "(custom_field_id IS NOT NULL AND mark_id IS NULL AND owner_tenant_id IS NULL) OR "
            "(custom_field_id IS NULL AND mark_id IS NOT NULL AND owner_tenant_id IS NULL) OR "
            "(custom_field_id IS NULL AND mark_id IS NULL AND owner_tenant_id IS NOT NULL AND party_kind IS NOT NULL)",
            name="ck_custom_field_reference_values_one_owner",
        ),
        # Tenant-owned rows (migration zzzzzzzzzpartylist01): one shared answer per key, at most
        # one more per template (scope_group_id), and ERP Quotation Branch ("q_branch") a LIST -
        # one row per branch under the same key.
        Index(
            "uq_custom_field_reference_values_tenant_key",
            "owner_tenant_id", "party_kind", "match_value_1", "match_value_2", "match_value_3", "match_value_4",
            unique=True,
            postgresql_where=text(_SHARED), sqlite_where=text(_SHARED),
        ),
        Index(
            "uq_custom_field_reference_values_tenant_scoped_key",
            "owner_tenant_id", "party_kind", "match_value_1", "match_value_2", "match_value_3", "match_value_4",
            "scope_group_id", unique=True,
            postgresql_where=text(_SCOPED), sqlite_where=text(_SCOPED),
        ),
        Index(
            "uq_custom_field_reference_values_tenant_list_key",
            "owner_tenant_id", "party_kind", "match_value_1", "match_value_2", "match_value_3", "match_value_4",
            "resolved_value", unique=True,
            postgresql_where=text(_LIST), sqlite_where=text(_LIST),
        ),
    )

    # A running row number, not a UUID: this table is meant to be looked at and edited directly
    # (the admin screen, the downloaded template) where a short number reads far better than a
    # 36-character id, and nothing else ever references a row of it by id.
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    custom_field_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("custom_fields.id", ondelete="CASCADE"), nullable=True, index=True
    )
    mark_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("field_marks.id", ondelete="CASCADE"), nullable=True, index=True
    )
    # Third owner (2026-12-16): the TENANT, for a tenant whose party_master_scope is "tenant" -
    # one importer / exporter master shared by all its templates instead of a copy per template.
    # party_kind says which of the three cascade tables the row belongs to: "name" (ERP Consignee
    # Name), "branch" (ERP Importer Address / Branch Code) or "address" (ERP Branch Address).
    # Who owns a row is decided in one place: app/core/party_master.py.
    owner_tenant_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True
    )
    party_kind: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # Tenant rows only: None = shared by every template; a template id = that template's OWN
    # answer for this key, read before the shared one (Erp Entry Name, whose document forwarder
    # means a different customer per Shipment Type). See party_master.read_filter.
    scope_group_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("template_groups.id", ondelete="CASCADE"), nullable=True
    )
    # Tenant party rows only: the company + branch's roles as ",importer,customer," (see
    # party_master.ROLES). None = no roles set = offered on every template, as before roles.
    party_roles: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # Tenant address rows only: the branch's ERP-specific parts some ERPs take in separate
    # columns - {"iec", "address1".."address5", "city", "state", "pin", "commercial_tax"} (party_master.DETAIL_KEYS).
    # None everywhere else. Read into a job's Excel as "Party IEC", "Party Address 1", ...
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    match_value_1: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    match_value_2: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    match_value_3: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    match_value_4: Mapped[str] = mapped_column(String(255), nullable=False, default="")

    resolved_value: Mapped[str] = mapped_column(Text, nullable=False)

    # The importer's GSTIN, on an ERP Branch Address row only (Tenant Admin -> ERP Master Data
    # - Importer). Display/data only: never part of the lookup key above. Null everywhere else.
    gstin: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # False = switched off by a Tenant Admin (ERP Master Data): kept, but never offered or
    # matched on a job. Every READ path filters on it; writes still see the row, so the same
    # key can't be added twice.
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
