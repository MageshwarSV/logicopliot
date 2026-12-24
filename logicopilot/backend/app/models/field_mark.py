from sqlalchemy import Boolean, Float, ForeignKey, Integer, JSON, String, Text, false as sa_false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class FieldMark(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A bounding box the admin drew on a document page, with its generated
    extraction profile. 'Mark' == bounding box (the user's term)."""

    __tablename__ = "field_marks"

    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("template_documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    label_name: Mapped[str] = mapped_column(String(100), nullable=False)  # e.g. "bl_number"
    page_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    # Normalized 0-1 box coordinates (scale to any image resolution).
    x: Mapped[float] = mapped_column(Float, nullable=False)
    y: Mapped[float] = mapped_column(Float, nullable=False)
    width: Mapped[float] = mapped_column(Float, nullable=False)
    height: Mapped[float] = mapped_column(Float, nullable=False)
    color: Mapped[str] = mapped_column(String(20), nullable=False, default="red")

    # Generated extraction profile (both-mode: caption list + semantic fallback).
    detected_anchor: Mapped[str | None] = mapped_column(String(255), nullable=True)
    example_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    anchor_variations: Mapped[list | None] = mapped_column(JSON, nullable=True)
    semantic_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    value_format_hint: Mapped[str | None] = mapped_column(Text, nullable=True)
    extraction_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    correction_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Tenant Admin's formatting instruction (e.g. "return the date as MM/DD/YYYY").
    tenant_format_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)

    verify_with_other_document: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Ticked while drawing the field: the operator must confirm/enter this value before the
    # ERP entry may be submitted. Any number of fields on a template can carry it — the job
    # is blocked until every one of them has been answered.
    ask_operator: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Shown to the operator next to the input, so they know what is expected of them —
    # e.g. "T for Transaction, D for Deferred". A tick without this is a blank box.
    ask_operator_hint: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Mandatory or optional when ask_operator is on. True = Submit Entry is blocked until the
    # operator supplies it; False = still asked for, but the job can be sent without it (an IGM
    # number that has not arrived yet). Ignored entirely when ask_operator is False.
    ask_operator_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    # "This document holds MULTIPLE values for this field" — a line-item table. Extraction
    # returns one value per table row instead of a single value, and the job stores one
    # JobFieldValue per row (see JobFieldValue.row_index).
    is_multi_value: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # is_multi_value only: this field's rows are their OWN table, never meant to line up
    # against any other per-row field (a container count has nothing to do with how many
    # products are on the invoice) - unlike item_material_code/product_description, which
    # genuinely are the same line item read off two different documents and must stay
    # aligned. See entry_values_and_rows' own docstring for what this changes.
    standalone_multi_value: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # standalone_multi_value only: the heading the job screen shows above this field's own
    # group of rows, e.g. "Container" - each tenant's template can word this however fits
    # that tenant's documents, the same way CustomField.picker_heading already lets a picker
    # pair be worded per template rather than with one fixed phrase everywhere. Falls back to
    # the field's own label_name when blank.
    standalone_group_heading: Mapped[str | None] = mapped_column(Text, nullable=True)

    # What the OPERATOR sees on the job screen, when it should read differently from
    # label_name - e.g. label_name stays "HBL No" (what extraction/matching/the Excel export
    # all key on, unchanged), while one tenant's template shows "HAWB Number" instead. None
    # (every field before this existed) falls back to whatever JobRunPage.tsx's own hardcoded
    # FIELD_LABEL_OVERRIDES_BY_DOC_TYPE/BY_GROUP maps already show, unchanged - this is a NEW,
    # higher-priority source on top of those, not a replacement for them.
    display_label: Mapped[str | None] = mapped_column(Text, nullable=True)
    # What this field MEANS in the Cargora party standard (app/core/party_standard.py) -
    # "party.name", "customer.branch" ... None = not part of it. label_name is unchanged.
    standard_key: Mapped[str | None] = mapped_column(String(40), nullable=True)

    # Admin-settable format check, purely client-side (same enforcement point the earlier
    # hand-coded checks already used - ExtractedField's onBeforeSave, and the document-approval
    # gate's own invalidFormat check - nothing new is enforced server-side). A regex BODY, not
    # anchored - the frontend always tests it as `^(?:pattern)$` against the trimmed value, so
    # an admin typing "[A-Za-z]{3}" (not "^[A-Za-z]{3}$") still gets a whole-value match. None
    # (every field before this existed, and the hand-coded TOI/CustomsHouseCode/Shipment
    # Country Code checks already in JobRunPage.tsx) means no format restriction from this
    # mechanism - those three keep working exactly as they do today until someone moves them
    # over to this column too.
    validation_pattern: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Auto-convert to UPPERCASE on save, independent of validation_pattern (a field can have
    # one, both, or neither) - same idea as Shipment Country Code's own existing hand-coded
    # uppercase-on-save.
    validation_uppercase: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Shown when validation_pattern fails. None = a generic auto-worded message naming the
    # field.
    validation_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    # AI-aided (4S, 2026-11-27): the condition a typed value is converted by - e.g. "Port Name
    # (UN/LOCODE)". Null = an ordinary field. See app/api/v1/jobs.py correct_field_value.
    ai_aided_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    # A closed list of choices for this field - the operator PICKS one on the job screen instead
    # of typing. Mirrors CustomField.fixed_options / dropdown_style exactly (same "CODE:Label"
    # form, same None/"plain" | "search" | "search_free" styles), which until now only a custom
    # field could have: a quantity unit read off an invoice is one of a known set of codes, and
    # was a free text box all the same. None (every existing mark) = a text box, as before.
    # This only shapes the box - what the reader answers is still governed by the field's own
    # prompt, so a list here should be matched by a prompt that names the same choices.
    fixed_options: Mapped[list | None] = mapped_column(JSON, nullable=True)
    dropdown_style: Mapped[str | None] = mapped_column(String(20), nullable=True)

    # This mark is extracted normally, then its OWN raw value is looked up in a reference
    # table keyed on itself (see CustomFieldReferenceValue.mark_id) - a match replaces the
    # extraction with the table's stored value, no match returns empty rather than the raw
    # extracted text. Distinct from a CustomField of kind="lookup": that keys on a DERIVED,
    # multi-column value from elsewhere on the line; this keys on nothing but the field's own
    # extracted text, and works for a single field (not just per-row custom fields).
    is_target_value: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # is_target_value only: match on the SAME real-world thing despite OCR/formatting noise
    # ("KUEHNE + NAGEL PVT. LTD." vs "KUEHNE+NAGEL") instead of requiring byte-identical text.
    # Off by default - a near-miss here is fine for a freight forwarder's name, but never for
    # a material code or CTH, which is why this is opt-in per field, not a global behavior.
    fuzzy_match: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Spans the full row in the job screen's two-column field grid instead of sharing it with
    # whatever sits beside it - admin-settable per field, replacing the old
    # FULL_WIDTH_FIELD_LABELS hardcoded list in JobRunPage.tsx (kept there too, as a fallback,
    # so a field already relying on it is unaffected). False (half width) is today's existing
    # behavior for every field that predates this column.
    full_width: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # A quarter of the row instead of half, so three or four short fields (a currency code
    # beside its amount) fit on one line. Ignored when full_width is also set.
    quarter_width: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    third_width: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Shown on the job screen only when another field holds one of the listed values -
    # {"field": "Scheme Code", "in": ["19", "21", "RD"]}. A product-line field follows its own
    # line; a job-level one shows when any line (or the job) matches. Hidden = empty: not
    # mandatory and blank in the ERP Excel. None (default) = always shown. See app/core/show_if.py.
    show_if: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # This field's value calls for a SUPPORTING document read from the job's Unclassified pile
    # (Scheme Code 03 -> the DEEC declaration). See app/core/reference_document.py.
    reference_document: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # Renders as a multi-line, auto-growing box (wraps onto as many lines as the value needs,
    # taller as the value gets longer) instead of a single-line box the operator scrolls
    # sideways through - admin-settable per field, replacing the old MULTILINE_FIELD_LABELS
    # hardcoded list in JobRunPage.tsx (kept there too, as a fallback). False (single line) is
    # today's existing behavior for every field that predates this column.
    multiline: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


    # This field holds a DATE: the Job Run screen puts a calendar button beside its box, so an
    # operator can click a day instead of typing one. Purely additive - the text box itself is
    # unchanged, still showing and still accepting whatever the document actually said, because
    # an OCR'd date this app cannot parse ("15 MAR 26", a smudged year) must still be visible
    # and correctable rather than rendering as an empty calendar.
    #
    # A pick is written back in the format the box's CURRENT value already uses, not in a
    # format of this feature's choosing: values are stored exactly as the document wrote them
    # (see extraction._DATE_FORMATS, which exists precisely because they vary), the ERP robot
    # re-renders them itself (browser._set_date), and the Excel export copies the string
    # through untouched. Normalising here would silently rewrite a tenant's own
    # tenant_format_prompt choice.
    date_picker: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # date_picker only: the format a pick is written in when the box is EMPTY and there is no
    # existing value to match. None (the default) means day-first DD/MM/YYYY, the convention
    # the rest of this product already reads ambiguous dates with.
    date_format: Mapped[str | None] = mapped_column(String(20), nullable=True)

    # Where this field sits, lowest-first, among the other fields under the SAME section
    # heading on the job screen - admin-settable, so reordering never needs a deploy. None
    # (every field that predates this column) falls back to whatever position the old hardcoded
    # FIELD_GROUPS_BY_DOC_TYPE label-order list in JobRunPage.tsx already gives it (unchanged),
    # or last, for a field that list never mentioned. Only meaningful relative to sibling
    # fields sharing the same heading - not a global ordering.
    field_order: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # "Copy exactly from the PDF text": on a typed PDF (one with a text layer, not a scan) this
    # field is read once more, on its own, with the page pictures AND the PDF's own text, and
    # its characters are copied from that text - a picture read can drop or swap a digit of a
    # long invoice number (MAA/AI/39114, 23 Dec 2026). Single-value fields only; off = read as
    # before. See extraction.extract_exact_from_pdf_text.
    copy_from_pdf_text: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sa_false())

    document: Mapped["TemplateDocument"] = relationship(back_populates="marks")
