from sqlalchemy import Boolean, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class TemplateGroup(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One 'Customer with Template Creation' unit: a named set of documents
    (BL + Invoice + Packing List ...) configured for a tenant in the wizard."""

    __tablename__ = "template_groups"

    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    # Which transport mode this template is for — one of app/core/modes.py's MODES, e.g.
    # "Sea Import". Asked for at creation and, when the tenant has allowed_modes set,
    # limited to those. Nullable only because templates built before this existed have none.
    mode: Mapped[str | None] = mapped_column(String(20), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")  # draft | ready
    # Mail integration: documents sent from this address are auto-pulled for this customer.
    pull_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # The operator who owns mail-pulled jobs for this customer (they see them alone).
    pull_operator_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # Custom ruling: a natural-language rule that decides, from a job's document data,
    # which documents are actually required (and can ask the operator when unsure).
    ruling_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    # HOW the job's data reaches the ERP.
    #   fields — the recorded script types each value into its own box, one at a time
    #   excel  — the ERP takes a bulk import, so the job is written to a workbook and the
    #            script attaches that one file instead of filling dozens of boxes
    # Air pre-alerts: one mail may cover several shipments ("//HAWB1 //HAWB2 //HAWB3" in the
    # subject, a row per shipment in the body). With this on, the email puller splits such a
    # mail into one job per shipment, and builds an "Air Waybill (Pre-Alert)" PDF from the
    # pre-alert's own data for any shipment that arrives without a waybill - see
    # app/core/prealert_shipments.py. Off for every existing template.
    prealert_shipments: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false")
    # Offer an INDIAN importer (name, branch, address) on a job only once its GSTIN is in the
    # dump - see app/core/importer_gstin.py. Off for every existing template: with no GSTIN
    # entered yet, on would empty the Indian importer list on every job.
    importer_requires_gstin: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false")
    # How Excel attachments are handled - "legacy" (every existing template: converted to a PDF
    # and classified like one) or "sheet": each sheet's cells are read directly, classified per
    # sheet, placed in a slot or sent to Unclassified, and extracted from the cells (see
    # app/core/excel_intake.py). Switched on per template once tested.
    excel_mode: Mapped[str] = mapped_column(
        String(10), nullable=False, default="legacy", server_default="legacy")
    # Excel file names that are never documents (internal tracking sheets) - matched as
    # case-insensitive "contains"; such a file goes straight to Unclassified, no AI call.
    # None = the defaults in app/core/excel_intake.DEFAULT_IGNORE_PATTERNS.
    excel_ignore_patterns: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # Page titles this template keeps but never reads, e.g. ["EXPORT INVOICE", "TAX INVOICE"]
    # for a pharma pack whose commercial INVOICE is the one to read. Such a page goes into no
    # slot: it stays on the job in Unclassified, headed "Not read: <title>", and nothing is
    # extracted from it (classifier_common.withhold_unread_title_pages). None = every page as before.
    unread_page_titles: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # How the job's ERP party is suggested from the documents (app/core/importer_suggest.py):
    # {"name_fields": [...], "address_fields": [...], "gstin_fields": [...]}. Set: the document
    # names are tried in order until one is in the party list, and the branch is picked from the
    # importer GSTIN and every importer address on the documents - only when one branch is clearly
    # ahead (no history guess). None = the suggestion as before.
    party_suggest: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Start extraction by itself once documents are placed (every existing template: yes). Off:
    # mail and uploads are read, classified and placed, and extraction waits for someone to
    # press Extract - for checking a new customer's documents before spending on extraction.
    auto_extract: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    # Hold extraction for a mail / upload carrying a zip larger than large_zip_mb (a big
    # consolidation): it is read, classified and placed, then waits for Run extraction so the
    # documents can be checked first. Every other job extracts automatically. Off by default.
    large_zip_hold: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    large_zip_mb: Mapped[int] = mapped_column(Integer, nullable=False, default=5, server_default="5")
    # Large-job lane (app/core/large_job_lane.py): a mail with a zip over large_zip_mb is handed
    # to its own worker - one large job at a time - instead of the email cycle's shared pool,
    # so it neither blocks the mail cycle nor takes the workers small jobs use. Off by default.
    large_job_lane: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    # With the lane on, a job with this many documents or more also goes to the lane, however it
    # arrived (separate PDFs, Duplicate Emails, upload, Re-run) - see large_job_lane.is_lane_job.
    large_doc_count: Mapped[int] = mapped_column(Integer, nullable=False, default=30, server_default="30")
    # Indian Customs Tariff (ICEGATE, app/core/customs_tariff_jobs.py): the CTH fields of this
    # template only take codes from the global tariff - dump codes outside it are not used, an
    # empty line gets the AI's nearest tariff code for the operator to confirm. Off by default.
    use_customs_tariff: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    # Air / Sea Import: freight / misc charges only from a freight certificate, never the air waybill or the
    # bill of lading (app/core/awb_charges.py).
    charges_need_certificate: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    # Importer names (whole word, any case, matched in the importer fields) whose jobs keep the carrier
    # document's freight when no certificate came, e.g. ["TEREX", "ITW"]. None = no exceptions.
    charges_certificate_exempt_importers: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # A forwarder's freight bill ("PRO FORMA TAX INVOICE" with freight charges) is filed as Freight only, never as
    # the invoice (app/core/freight_bills.py). Off by default.
    freight_bills_apart: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    # One job per invoice of a mail, except for the exporters named here (app/core/invoice_split.py):
    # {"since": ISO time it was switched on, "keep_together": [exporter names]}. None = one job per mail.
    invoice_split: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Which paper docket this template's jobs print (E-Docket page, Print pages, auto print):
    # sea_import | sea_export | air_import | air_export, or None = no docket (the default,
    # 2026-11-30). Set by a Super Admin on Document Processing.
    docket_format: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # What each ERP Excel column accepts, checked before the workbook goes to the ERP -
    # {"SHEET|Header": rule} (app/core/erp_rules.py). NULL = built-in rules only.
    erp_column_rules: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    entry_mode: Mapped[str] = mapped_column(String(10), nullable=False, default="fields")
    # For entry_mode="excel". Shape:
    #   {"source": "blank" | "template",        # a sheet we create, or the customer's own
    #    "sheet": "Sheet1",                     # which sheet the ERP reads
    #    "header_row": 1,                       # 1-based row holding the column headings
    #    "columns": [{"header": "Container No", "field": "container_number"}, ...],
    #    "file_name": "import.xlsx"}            # what the ERP's file picker will be handed
    # `columns` is ordered: it IS the column order of the produced sheet.
    excel_config: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    documents: Mapped[list["TemplateDocument"]] = relationship(
        back_populates="group", cascade="all, delete-orphan", order_by="TemplateDocument.order_index"
    )
