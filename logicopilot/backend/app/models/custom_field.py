from sqlalchemy import Boolean, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


# The kinds a custom field can be. Kept here, next to the column, because a whitelist that
# lived only in the edit route fell out of step the moment "lookup" was added: the route dropped
# the value, answered 200, and the screen quietly did nothing.
CUSTOM_FIELD_KINDS = ("hardcoded", "ai", "lookup", "composite")

# fixed_options only - see CustomField.dropdown_style's own docstring. Kept here, next to the
# column, for the same reason CUSTOM_FIELD_KINDS is - a whitelist checked only in one of the
# two write routes (create/edit) falls out of step the moment the other one changes.
DROPDOWN_STYLES = ("plain", "search", "search_free")


class CustomField(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A non-cropped field on a template set: either a fixed hardcoded value, or a value
    the AI computes/extracts from one or more of the set's documents (e.g. a calculation
    across the invoice + packing list). Defined by the Super Admin in the wizard."""

    __tablename__ = "custom_fields"

    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    group_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("template_groups.id", ondelete="CASCADE"), nullable=False, index=True
    )
    label_name: Mapped[str] = mapped_column(String(100), nullable=False)
    # hardcoded | ai | lookup
    #   lookup - the value comes from the customer's own material master, keyed on another
    #   field of the same line. Used for the CTH/HS code: the classification of a part is
    #   settled long before any shipment, the documents do not carry it, and asking an operator
    #   to type it on every line of every job is the thing this exists to avoid.
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="ai")
    hardcoded_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Which of the set's documents feed the AI (template_document ids). Empty = all documents.
    source_document_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # kind="ai" only: instead of one value for the whole field, read its own document(s)
    # directly and write one JobFieldValue per row found there (every container number, every
    # line with no mark of its own) — the AI-computed counterpart to a Mark ticked "multiple
    # values in this document". Ignored for "hardcoded"/"lookup".
    multi_value_from_document: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # The operator must confirm this value before the ERP entry may be submitted. Used for
    # values that appear on no document at all — e.g. the insurance percentage, where the
    # hardcoded value is a default the operator checks rather than a constant.
    ask_operator: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Guidance shown to the operator at Submit Entry, e.g. "T for Transaction, D for Deferred".
    ask_operator_hint: Mapped[str | None] = mapped_column(Text, nullable=True)
    # This field's own computed/looked-up value is never shown anywhere on the job screen
    # (not on the product card, not on Dump Data) - it still computes and writes a real
    # JobFieldValue on every row, exactly as any other field does, purely for something else
    # to read later (an ERP script's own field mapping). Built for ContainerTypeCode: the
    # operator never needs to see or re-verify it, only SOFTLINK's own container-type
    # dropdown does, and showing it next to CTH/RITC on the product card made it look like
    # one more thing the operator was expected to check.
    hidden_from_capture: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Mandatory or optional when ask_operator is on. True = Submit Entry is blocked until the
    # operator supplies it; False = still asked for, but the job can be sent without it (an IGM
    # number that has not arrived yet). Ignored entirely when ask_operator is False.
    ask_operator_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    # One value per LINE ITEM instead of one per job. Used with ask_operator for a value the
    # documents cannot supply and that differs per product - the CTH / HS code. The job gets
    # one empty slot per invoice line, numbered, and the synchronised row loop feeds line N's
    # value into line N of the ERP product grid.
    per_row: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # kind="lookup" only: which field of the SAME LINE supplies the key to look up. For Nokia
    # that is the material code read off the invoice. Empty falls back to the line's material
    # code and then to the leading token of its description, the way the invoices are written.
    lookup_key_label: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # Which columns of the reference sheet to match that key against, and which column to bring
    # back. Left empty, the sheet is read the way a material master usually is - match on
    # anything called "material"/"part" or a description, return anything called
    # "comm"/"code"/"cth". Naming them explicitly is what lets the same sheet answer a second
    # question: match the part, return the duty rate instead of the classification.
    lookup_match_columns: Mapped[list | None] = mapped_column(JSON, nullable=True)
    lookup_return_column: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # kind="lookup" only: this field's own key has nothing to do with the customer's product
    # catalog (a container type, say, not a part number) - so never try the material master at
    # all, only this field's own reference sheet. Without this, the master's DESCRIPTION-match
    # fallback (see lookup_cth) can exact-match whatever unrelated product happens to share this
    # line's row number and hand back THAT product's CTH as if it were this field's own answer -
    # found live on a container-type field, which got a real HS code back instead of a blank.
    skip_material_master: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # kind="lookup" only: when the reference sheet has nothing for this line EITHER, ask an AI
    # classifier to translate the raw value into one of a small, fixed set of known-correct
    # answers, rather than asking an operator or leaving it blank - built for a value whose
    # real-world spelling varies endlessly (a container type: "40HC", "40 HQ", "40' High
    # Cube", ...) but whose actual meaning is always one of a short, closed list a hand-
    # maintained reference sheet can never fully anticipate. A match found this way is
    # remembered into the reference sheet (see remember_reference), so the SAME spelling never
    # pays for a second AI call. Off by default - the vast majority of lookup fields (Dump CTH
    # Number and the like) have no such fixed answer set to classify into at all.
    lookup_ai_fallback: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Mirrors FieldMark.verify_with_other_document: this field is meant to be cross-checked
    # against a mark on another document (e.g. "Total Amount (Calculated)" vs the Invoice's own
    # "Total"). The actual pairing(s) live as CrossDocLink rows with source_custom_field_id set
    # to this field's id; this flag is the tick itself, kept true even before a target mark has
    # been picked.
    verify_with_other_document: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Mirrors FieldMark.is_target_value: this field's own computed/extracted value is looked
    # up in a reference table keyed on itself (CustomFieldReferenceValue.custom_field_id) - a
    # match replaces it with the table's stored value, no match returns empty. Independent of
    # kind="lookup" above, which keys on a DERIVED value from elsewhere on the line rather than
    # the field's own value, and only ever applies to per_row fields.
    is_target_value: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # is_target_value only: match on the SAME real-world thing despite OCR/formatting noise
    # ("KUEHNE + NAGEL PVT. LTD." vs "KUEHNE+NAGEL") instead of requiring byte-identical text.
    # Off by default - a near-miss here is fine for a freight forwarder's name, but never for
    # a material code or CTH, which is why this is opt-in per field, not a global behavior.
    fuzzy_match: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Mirrors FieldMark.example_value: typed live into the ERP while a Super Admin is
    # RECORDING a script (see _sample_for_label), so the field validates and the steps after
    # it can be recorded - never used as the field's real answer on any actual job. Mainly for
    # an ask_operator field with no hardcoded_value of its own (a "Manual Entry" field created
    # straight from the recorder, which otherwise has nothing to type but its own label - not
    # a valid quotation number, PO number, etc. on the live ERP).
    example_value: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Links this field to ANOTHER already-fully-configured custom field (of any kind) into a
    # picker pair - e.g. a reference-sheet "Dump CTH Number" paired with a document-read
    # "Document CTH". Deliberately not a new kind: each half keeps computing its own value
    # exactly as its own kind already does (hardcoded/ai/lookup, unchanged); pairing only adds
    # a UI picker on top and a write-through onto THIS field's own corrected value, which is
    # the one export actually reads. Set on the field the operator's pick writes INTO - the
    # other half is read from, never written to, by the picker itself.
    paired_custom_field_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("custom_fields.id", ondelete="SET NULL"), nullable=True
    )
    # The heading shown above the two options, e.g. "CTH - pick which one is right for this
    # line". Blank falls back to a generic "Pick which one is right for this line".
    picker_heading: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Other custom_field ids (usually just one, e.g. "RITC No.") that also get set to whichever
    # value the operator picks, on the same row - fields that are supposed to carry the same
    # answer as this one but are tracked separately (their own reference-sheet lookup, their
    # own export column) rather than silently falling out of sync with it.
    sync_field_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)

    # kind="composite" only: an ORDERED list of pieces, each one joined to whatever came before
    # it using ITS OWN separator (composite_separators below) - a blank piece for a given line
    # is skipped entirely, along with its own separator. No AI prompt and no reference sheet -
    # purely a join over data already extracted/computed elsewhere (plus, optionally, fixed
    # literal text). Each piece is either a plain label_name string (another mark or custom
    # field, whatever this line already has a value for) or {"fixed": "<text>"} - a literal
    # piece typed straight in, the SAME on every line - see app.api.v1.jobs._composite_piece_value.
    # Order matters (this is a list, unlike sync_field_ids above, which is an unordered set) -
    # it is exactly the sequence the pieces are concatenated in.
    composite_source_labels: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # Parallel to composite_source_labels, same length, same order - separators[i] is the text
    # inserted immediately BEFORE piece i, whenever there is already real content to separate it
    # from (never a leading separator on the very first real piece a line actually has). None
    # (a field saved before this existed) falls back to a single space before every piece - see
    # _join_composite_pieces's own docstring.
    composite_separators: Mapped[list | None] = mapped_column(JSON, nullable=True)

    # A "Manual Entry" field created straight from the ERP Script Recorder (see
    # example_value's own comment above) - the operator sees a closed dropdown of exactly
    # these choices instead of a free-text box. None (every field before this existed, and
    # every ordinary ask_operator field) means plain free text, unchanged.
    fixed_options: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # fixed_options only: how it renders on the Job Run screen - None/"plain" (every field
    # before this existed) is a plain closed <select>, exactly as before; "search" is a
    # searchable combobox that still only accepts one of these values; "search_free" is the
    # same searchable combobox, but typing something not in the list still saves it. Set once
    # in the Wizard's Custom Tag modal, same no-deploy idea as standalone_group_heading/
    # display_label below - a long fixed_options list (a country list, say) reads better
    # searchable than scrolled through a plain <select>.
    dropdown_style: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Which document's own tab this field is grouped under on the Job Run capture screen,
    # instead of Additional Details (None = Additional Details, today's only behavior for
    # every field that predates this). Generalizes what JobRunPage.tsx's own
    # RELOCATED_FIELD_LABELS_BY_DOC_TYPE constant used to require a code change for, into a
    # plain per-field setting an admin sets once when creating the field.
    display_document_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("template_documents.id", ondelete="SET NULL"), nullable=True
    )

    # Mirrors FieldMark.standalone_group_heading - this field's own section heading on the Job
    # Run page (e.g. "Party Details"), set once by an admin rather than hardcoded into
    # JobRunPage.tsx's own FIELD_GROUPS_BY_DOC_TYPE map. None (every field before this existed)
    # keeps falling back to that hardcoded map, unchanged.
    standalone_group_heading: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Mirrors FieldMark.display_label - what the operator sees, when it should read
    # differently from label_name, set once by an admin instead of a frontend code change.
    # None (every field before this existed) falls back to whatever JobRunPage.tsx's own
    # hardcoded label-override maps already show, unchanged.
    display_label: Mapped[str | None] = mapped_column(Text, nullable=True)
    # What this field MEANS in the Cargora party standard (app/core/party_standard.py) -
    # "party.name", "customer.branch" ... None = not part of it. label_name is unchanged.
    standard_key: Mapped[str | None] = mapped_column(String(40), nullable=True)

    # Mirrors FieldMark.validation_pattern/validation_uppercase/validation_message - see those
    # columns' own docstrings. Purely client-side, same as every format check already hand-
    # coded into JobRunPage.tsx (CustomsHouseCode's own 5-letters-then-1-digit shape included).
    validation_pattern: Mapped[str | None] = mapped_column(Text, nullable=True)
    validation_uppercase: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    validation_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    # AI-aided (4S, 2026-11-27): the condition a typed value is converted by - e.g. "Port Name
    # (UN/LOCODE)". Null = an ordinary field. See app/api/v1/jobs.py correct_field_value.
    ai_aided_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Mirrors FieldMark.full_width - see its own docstring. Admin-settable replacement for the
    # FULL_WIDTH_FIELD_LABELS hardcoded list in JobRunPage.tsx (kept there too, as a fallback).
    full_width: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Mirrors FieldMark.quarter_width.
    quarter_width: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    third_width: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Shown on the job screen only when another field holds one of the listed values -
    # {"field": "Scheme Code", "in": ["19", "21", "RD"]}. A product-line field follows its own
    # line; a job-level one shows when any line (or the job) matches. Hidden = empty: not
    # mandatory and blank in the ERP Excel. None (default) = always shown. See app/core/show_if.py.
    show_if: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # Mirrors FieldMark.multiline - see its own docstring. Admin-settable replacement for the
    # MULTILINE_FIELD_LABELS hardcoded list in JobRunPage.tsx (kept there too, as a fallback).
    multiline: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Mirrors FieldMark.date_picker/date_format - see those columns' own docstrings.
    date_picker: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    date_format: Mapped[str | None] = mapped_column(String(20), nullable=True)

    # Mirrors FieldMark.field_order - see its own docstring.
    field_order: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # "Fill only when <another field> has a value": the label of another JOB-LEVEL field on the
    # same job. While that field is empty, this one is kept empty too - at extraction, on a
    # recompute, and the moment an operator clears that field. Built for MAWB Date, which must
    # be blank whenever MAWB Number is (a plain House Air Waybill has no master date to give),
    # and reusable for any such pair (HBL No / HBL Date, ...). None = no condition.
    requires_value_of: Mapped[str | None] = mapped_column(String(255), nullable=True)

