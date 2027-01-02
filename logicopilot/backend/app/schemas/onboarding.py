from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


# --------------------------------------------------------------------------- #
# Step 1 — declare the group and its documents
# --------------------------------------------------------------------------- #
class DocumentDeclaration(BaseModel):
    name: str
    doc_type: str = "Custom"
    # False = the job can move past Document Capture without this one ever being uploaded.
    # True (the default) is the behaviour every template already had before this existed.
    is_required: bool = True


class TemplateGroupCreate(BaseModel):
    tenant_id: str
    name: str
    # Which transport mode this template is for — see app/core/modes.py. Required: every
    # template built from here on has to say what it's for, not just what documents it reads.
    mode: str
    documents: list[DocumentDeclaration] = Field(min_length=1)


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    group_id: str
    name: str
    doc_type: str
    order_index: int
    page_count: int
    is_uploaded: bool
    # False = Document Capture can complete without this one ever being uploaded.
    is_required: bool = True
    # See TemplateDocument.manual_entry_when_missing.
    manual_entry_when_missing: bool = False
    # NOTE: file_path is intentionally NOT exposed.


class MarkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    document_id: str
    label_name: str
    page_number: int
    x: float
    y: float
    width: float
    height: float
    color: str
    detected_anchor: str | None
    example_value: str | None
    anchor_variations: list[str] | None
    semantic_description: str | None
    value_format_hint: str | None
    extraction_prompt: str | None
    correction_prompt: str | None
    tenant_format_prompt: str | None = None
    verify_with_other_document: bool
    # Operator must confirm this value before the ERP entry can be submitted.
    ask_operator: bool = False
    ask_operator_required: bool = True
    ask_operator_hint: str | None = None
    is_multi_value: bool = False
    standalone_multi_value: bool = False
    standalone_group_heading: str | None = None
    is_target_value: bool = False
    fuzzy_match: bool = False
    display_label: str | None = None
    validation_pattern: str | None = None
    validation_uppercase: bool = False
    validation_message: str | None = None
    ai_aided_prompt: str | None = None
    full_width: bool = False
    quarter_width: bool = False
    third_width: bool = False
    show_if: dict | None = None
    reference_document: dict | None = None
    multiline: bool = False
    date_picker: bool = False
    date_format: str | None = None
    field_order: int | None = None
    copy_from_pdf_text: bool = False  # see FieldMark.copy_from_pdf_text
    # A closed list of choices, drawn as a dropdown on the job screen - see
    # FieldMark.fixed_options / dropdown_style (the same pair a custom field has).
    fixed_options: list[str] | None = None
    dropdown_style: str | None = None


class CrossDocLinkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    group_id: str
    source_mark_id: str | None = None
    source_custom_field_id: str | None = None
    target_mark_id: str
    condition: str


class CustomFieldOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    group_id: str
    label_name: str
    kind: str  # hardcoded | ai | lookup
    hardcoded_value: str | None
    ai_prompt: str | None
    source_document_ids: list[str] | None
    ask_operator: bool = False
    ask_operator_required: bool = True
    per_row: bool = False
    multi_value_from_document: bool = False
    ask_operator_hint: str | None = None
    # kind="lookup": the line field whose value is the key into the reference sheet, and which
    # of the sheet's columns to match against / bring back.
    lookup_key_label: str | None = None
    lookup_match_columns: list[str] | None = None
    lookup_return_column: str | None = None
    # kind="lookup": skip the customer's material master entirely, match only this field's own
    # reference sheet - see CustomField.skip_material_master's own docstring.
    skip_material_master: bool = False
    lookup_ai_fallback: bool = False
    # Never shown on the job screen (product card or Dump Data) - computed and stored exactly
    # as normal, purely for something else to read (e.g. an ERP script's field mapping). See
    # CustomField.hidden_from_capture's own docstring.
    hidden_from_capture: bool = False
    # See CrossDocLink.source_custom_field_id - this field is linked to a mark on another
    # document for cross-verification. The tick itself; the actual pairing(s) are separate rows.
    verify_with_other_document: bool = False
    # This field's own computed value is looked up in a reference table keyed on itself - a
    # match replaces it, no match returns empty. See CustomFieldReferenceValue.custom_field_id.
    is_target_value: bool = False
    fuzzy_match: bool = False
    # Typed live into the ERP while recording a script - see FieldMark.example_value.
    example_value: str | None = None
    # Links this field to another already-configured custom field into a picker pair - see
    # CustomField.paired_custom_field_id's own docstring.
    paired_custom_field_id: str | None = None
    picker_heading: str | None = None
    sync_field_ids: list[str] | None = None
    # kind="composite": ordered label_names of other fields on the same line, joined with a
    # single space (blank pieces skipped) - see CustomField.composite_source_labels.
    # Each piece is either another field's label_name (a string) or a fixed literal value
    # typed straight in ({"fixed": "<text>"}) - see app.api.v1.jobs._composite_piece_value.
    composite_source_labels: list[str | dict[str, str]] | None = None
    composite_separators: list[str] | None = None
    # A "Manual Entry" field (created from the ERP Script Recorder): a closed dropdown of
    # exactly these choices instead of free text, and which document's own tab it is grouped
    # under instead of Additional Details. See CustomField.fixed_options/display_document_id.
    fixed_options: list[str] | None = None
    # fixed_options only: null/"plain" | "search" | "search_free" - see CustomField.dropdown_style.
    dropdown_style: str | None = None
    display_document_id: str | None = None
    # Mirrors FieldMark.standalone_group_heading - this field's own section heading on the Job
    # Run page, instead of relying only on JobRunPage.tsx's hardcoded FIELD_GROUPS_BY_DOC_TYPE.
    standalone_group_heading: str | None = None
    # Mirrors FieldMark.display_label - what the operator sees, when different from label_name.
    display_label: str | None = None
    validation_pattern: str | None = None
    validation_uppercase: bool = False
    validation_message: str | None = None
    ai_aided_prompt: str | None = None
    full_width: bool = False
    quarter_width: bool = False
    third_width: bool = False
    show_if: dict | None = None
    multiline: bool = False
    date_picker: bool = False
    date_format: str | None = None
    field_order: int | None = None
    requires_value_of: str | None = None  # see CustomField.requires_value_of


class CustomFieldCreate(BaseModel):
    label_name: str
    kind: str = "ai"  # hardcoded | ai | lookup
    hardcoded_value: str | None = None
    ai_prompt: str | None = None
    source_document_ids: list[str] = []  # empty = use all documents
    ask_operator: bool = False
    ask_operator_hint: str | None = None
    ask_operator_required: bool = True  # False = optional, never blocks Submit Entry
    per_row: bool = False  # one value per line item instead of one per job
    # kind="ai" only: read this field's own value directly off its document(s) as a LIST
    # instead of a single value — one JobFieldValue per row found.
    multi_value_from_document: bool = False
    # kind="lookup": which line field supplies the key. Empty = the line's material code, then
    # the leading token of its description.
    lookup_key_label: str | None = None
    lookup_match_columns: list[str] | None = None
    lookup_return_column: str | None = None
    skip_material_master: bool = False
    lookup_ai_fallback: bool = False
    hidden_from_capture: bool = False
    is_target_value: bool = False
    fuzzy_match: bool = False
    example_value: str | None = None
    paired_custom_field_id: str | None = None
    picker_heading: str | None = None
    sync_field_ids: list[str] | None = None
    # Each piece is either another field's label_name (a string) or a fixed literal value
    # typed straight in ({"fixed": "<text>"}) - see app.api.v1.jobs._composite_piece_value.
    composite_source_labels: list[str | dict[str, str]] | None = None
    composite_separators: list[str] | None = None
    # See CustomFieldOut's own comment - a "Manual Entry" field's closed dropdown choices and
    # which document tab it renders under.
    fixed_options: list[str] | None = None
    dropdown_style: str | None = None
    display_document_id: str | None = None
    standalone_group_heading: str | None = None
    display_label: str | None = None
    validation_pattern: str | None = None
    validation_uppercase: bool = False
    validation_message: str | None = None
    ai_aided_prompt: str | None = None
    full_width: bool = False
    quarter_width: bool = False
    third_width: bool = False
    show_if: dict | None = None
    multiline: bool = False
    date_picker: bool = False
    date_format: str | None = None
    field_order: int | None = None
    requires_value_of: str | None = None  # see CustomField.requires_value_of


class CustomFieldEdit(BaseModel):
    """Edit an existing custom tag in place.

    Every field is optional: only what is sent is changed. Editing rather than
    delete-and-recreate matters because job_field_values.custom_field_id is ON DELETE
    CASCADE — removing a tag would wipe that field's value from every past job.
    """

    label_name: str | None = None
    kind: str | None = None  # hardcoded | ai | lookup
    hardcoded_value: str | None = None
    ai_prompt: str | None = None
    source_document_ids: list[str] | None = None
    lookup_key_label: str | None = None
    lookup_match_columns: list[str] | None = None
    lookup_return_column: str | None = None
    skip_material_master: bool | None = None
    lookup_ai_fallback: bool | None = None
    hidden_from_capture: bool | None = None
    ask_operator: bool | None = None
    ask_operator_required: bool | None = None
    per_row: bool | None = None
    multi_value_from_document: bool | None = None
    ask_operator_hint: str | None = None
    is_target_value: bool | None = None
    fuzzy_match: bool | None = None
    verify_with_other_document: bool | None = None
    example_value: str | None = None
    paired_custom_field_id: str | None = None
    picker_heading: str | None = None
    sync_field_ids: list[str] | None = None
    # Each piece is either another field's label_name (a string) or a fixed literal value
    # typed straight in ({"fixed": "<text>"}) - see app.api.v1.jobs._composite_piece_value.
    composite_source_labels: list[str | dict[str, str]] | None = None
    composite_separators: list[str] | None = None
    # See CustomFieldOut's own comment - a "Manual Entry" field's closed dropdown choices and
    # which document tab it renders under.
    fixed_options: list[str] | None = None
    dropdown_style: str | None = None
    display_document_id: str | None = None
    standalone_group_heading: str | None = None
    display_label: str | None = None
    validation_pattern: str | None = None
    validation_uppercase: bool | None = None
    validation_message: str | None = None
    ai_aided_prompt: str | None = None
    full_width: bool | None = None
    quarter_width: bool | None = None
    third_width: bool | None = None
    show_if: dict | None = None
    multiline: bool | None = None
    date_picker: bool | None = None
    date_format: str | None = None
    field_order: int | None = None
    requires_value_of: str | None = None  # see CustomField.requires_value_of


class DocumentDetailOut(DocumentOut):
    marks: list[MarkOut] = []


class TemplateGroupOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    tenant_id: str
    name: str
    status: str
    # Shown under the name on All Templates ("Created: 02-Dec-2026").
    created_at: datetime | None = None
    mode: str | None = None
    pull_email: str | None = None
    pull_operator_id: str | None = None
    ruling_prompt: str | None = None
    # How this customer's data reaches the ERP: typed field by field, or handed over as one
    # workbook for a bulk import.
    entry_mode: str = "fields"
    excel_config: dict | None = None
    # See TemplateGroup.prealert_shipments.
    prealert_shipments: bool = False
    # See TemplateGroup.importer_requires_gstin.
    importer_requires_gstin: bool = False
    # Excel by sheet - see TemplateGroup.excel_mode / excel_ignore_patterns.
    excel_mode: str = "legacy"
    excel_ignore_patterns: list[str] | None = None
    auto_extract: bool = True
    large_zip_hold: bool = False
    large_zip_mb: int = 5
    large_job_lane: bool = False
    large_doc_count: int = 30
    use_customs_tariff: bool = False
    charges_need_certificate: bool = False
    freight_bills_apart: bool = False
    invoice_split: dict | None = None        # TemplateGroup.invoice_split
    charges_certificate_exempt_importers: list[str] | None = None
    # See TemplateGroup.docket_format (None = no docket).
    docket_format: str | None = None
    # See TemplateGroup.unread_page_titles (None = every page read as before).
    unread_page_titles: list[str] | None = None
    # See TemplateGroup.party_suggest (None = the importer suggestion as before).
    party_suggest: dict | None = None
    # Jobs run on this template - filled only by the list endpoint (All Templates' Jobs column).
    job_count: int | None = None


class TemplateGroupDetailOut(TemplateGroupOut):
    documents: list[DocumentDetailOut] = []
    cross_doc_links: list[CrossDocLinkOut] = []
    custom_fields: list[CustomFieldOut] = []


# --------------------------------------------------------------------------- #
# Step 3 — create a mark (bounding box)
# --------------------------------------------------------------------------- #
class MarkCreate(BaseModel):
    label_name: str
    page_number: int = 1
    x: float
    y: float
    width: float
    height: float
    color: str = "red"
    verify_with_other_document: bool = False
    ask_operator: bool = False
    ask_operator_hint: str | None = None
    ask_operator_required: bool = True  # False = optional, never blocks Submit Entry
    is_multi_value: bool = False
    standalone_multi_value: bool = False
    standalone_group_heading: str | None = None
    is_target_value: bool = False
    fuzzy_match: bool = False
    display_label: str | None = None
    validation_pattern: str | None = None
    validation_uppercase: bool = False
    validation_message: str | None = None
    ai_aided_prompt: str | None = None
    full_width: bool = False
    quarter_width: bool = False
    third_width: bool = False
    show_if: dict | None = None
    multiline: bool = False
    date_picker: bool = False
    date_format: str | None = None
    field_order: int | None = None


class MarkCorrect(BaseModel):
    correction_prompt: str


class MarkEdit(BaseModel):
    """Direct edits to a field's prompt/anchors (Super Admin, Prompts step)."""

    label_name: str | None = None
    extraction_prompt: str | None = None
    anchor_variations: list[str] | None = None
    semantic_description: str | None = None
    value_format_hint: str | None = None
    ask_operator: bool | None = None
    ask_operator_hint: str | None = None
    ask_operator_required: bool | None = None
    is_multi_value: bool | None = None
    standalone_multi_value: bool | None = None
    standalone_group_heading: str | None = None
    is_target_value: bool | None = None
    fuzzy_match: bool | None = None
    display_label: str | None = None
    validation_pattern: str | None = None
    validation_uppercase: bool | None = None
    validation_message: str | None = None
    ai_aided_prompt: str | None = None
    full_width: bool | None = None
    quarter_width: bool | None = None
    third_width: bool | None = None
    show_if: dict | None = None
    reference_document: dict | None = None
    multiline: bool | None = None
    date_picker: bool | None = None
    date_format: str | None = None
    field_order: int | None = None
    copy_from_pdf_text: bool | None = None  # see FieldMark.copy_from_pdf_text
    # See FieldMark.fixed_options / dropdown_style. An empty list clears the choices.
    fixed_options: list[str] | None = None
    dropdown_style: str | None = None
    # The two pieces of evidence the wizard captures AUTOMATICALLY when a box is drawn - the
    # text it found around the box, and the value inside it. On a two-column layout the words
    # beside a value are not its caption, so both can come out wrong: a Gross Weight box that
    # recorded "Net Weight : 40.64 Kgs" as its anchor, a Rate box that recorded a product
    # description. They are fed to the reader as "the text around this box read ...", so a
    # wrong one actively misleads it - and until now nothing could correct them.
    detected_anchor: str | None = None
    example_value: str | None = None
    # Customer Onboarding edits the live field in place, so the settings the wizard only offered
    # at create time (or behind their own endpoints) can be changed here too: the box itself
    # (redrawn), its colour, the cross-document check, and the two prompts with separate routes.
    # correction_prompt is saved exactly as typed (PATCH /correct regenerates it with the AI);
    # tenant_format_prompt is the Data Transformation rule.
    page_number: int | None = Field(default=None, ge=1)
    x: float | None = Field(default=None, ge=0, le=1)
    y: float | None = Field(default=None, ge=0, le=1)
    width: float | None = Field(default=None, gt=0, le=1)
    height: float | None = Field(default=None, gt=0, le=1)
    color: str | None = None
    verify_with_other_document: bool | None = None
    correction_prompt: str | None = None
    tenant_format_prompt: str | None = None


# --------------------------------------------------------------------------- #
# Step 3 cross-doc — link a source mark to a target mark
# --------------------------------------------------------------------------- #
class CrossDocLinkCreate(BaseModel):
    source_mark_id: str
    target_mark_id: str
    condition: str = "must_equal"


class LinkFieldToDocuments(BaseModel):
    """Link a source field to other documents WITHOUT re-cropping: the field's
    semantic profile is copied so extraction finds the same value on each target doc."""

    target_document_ids: list[str]
    condition: str = "must_equal"


class LinkCustomFieldToMarks(BaseModel):
    """Link a custom field (an AI-computed value with no position on any document) to
    EXISTING marks on other documents. Unlike LinkFieldToDocuments (a mark, matched onto
    other documents by its own label), a custom field's label rarely matches any mark's -
    "Total Amount (Calculated)" has no mark called that anywhere - so the admin picks the
    mark(s) directly rather than relying on a name match."""

    target_mark_ids: list[str]
    condition: str = "must_equal"


# --------------------------------------------------------------------------- #
# Step 5 — demo run (what each mark extracts from the reference doc)
# --------------------------------------------------------------------------- #
class DemoFieldResult(BaseModel):
    mark_id: str
    label_name: str
    extracted_value: str | None
    matched_anchor: str | None
    # Populated for multi-value fields: every row found, in document order.
    extracted_values: list[str | None] | None = None


class DemoResult(BaseModel):
    document_id: str
    results: list[DemoFieldResult]
    # Only populated when test_extract's own debug=true is passed (structure-engine
    # verification only - see field_marks.py) - the exact ocr_text the fields above were
    # read from, so the admin API can inspect it directly instead of guessing why a value
    # came out wrong.
    debug_text: str | None = None
    # Same debug=true gate: the raw paragraph/table bounding boxes (x0/y0/x1/y1/text/kind)
    # docai.py's structure engine actually saw, one list per page - lets a real page's
    # geometry be inspected directly rather than inferred from its text alone.
    debug_blocks: list[list[dict]] | None = None
