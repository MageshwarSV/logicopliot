import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { branchSlNo } from "../../utils/partyStandard";
import { ExcelSheetModal, ExcelSheetViewer, UnclassifiedExcelFiles } from "./ExcelPanels";
import { HeldPasswordPanel } from "./HeldPasswordPanel";
import { PrintPagesModal } from "./PrintPagesModal";
import { docketPages } from "./DocketForms";
import { ErpExcelEditor, type ErpExcelSubmit } from "./ErpExcelEditor";
import { ErpFixCard } from "./ErpFixCard";
import { ErpActionButtons } from "./ErpActionButtons";
import { LiveErpCheck } from "./LiveErpCheck";
import { getJobErpCheck, getMasterList, type MasterEntry } from "../../api/erpRules";
import { formatDateTime } from "../../utils/dateTime";
import { Pill } from "../../components/ui/StatusBadge";
import { createPortal } from "react-dom";
import { ModeIcon } from "../../components/ModeIcon";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import axios from "axios";
import { AppShell } from "../../components/AppShell";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { Alert } from "../../components/ui/Alert";
import { displayStatusLabel } from "../../utils/statusDisplay";
import { ArrowPathIcon, ArrowRightIcon, CalendarIcon, CheckBadgeIcon, CheckCircleIcon, ClockIcon, DownloadIcon, LayersIcon, PencilIcon, PrinterIcon, SparklesIcon, UploadIcon } from "../../components/ui/icons";
import { pickedDateToFieldValue, toInputDate } from "../../utils/fieldDates";
import { isNumberPattern, sanitizeNumericInput } from "../../utils/fieldNumbers";
import { Input } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { FloatingPanel } from "../../components/ui/FloatingPanel";
import * as jobsApi from "../../api/jobs";
import { searchTariff, type TariffCode } from "../../api/customsTariff";
import { CombinedDescriptionConfigModal } from "./CombinedDescriptionConfigModal";
import { ProductQuantityUnitsModal } from "./ProductQuantityUnitsModal";
import { ApplyCthModal, findCthField } from "./ApplyCthModal";
import { ApplyCountryModal, findCountryField } from "./ApplyCountryModal";
import { ApplyLineFieldModal } from "./ApplyLineFieldModal";
import { Hash } from "lucide-react";
import { ProductTableView } from "./ProductTableView";
import type { BulkInvoice } from "./BulkUpdateParts";
import { useAuth } from "../../auth/useAuth";
import type { ErpHelpItem, JobDetail, JobDocument, JobEvent, JobFieldValue } from "../../types/jobs";
import { screenLayoutRef } from "../../types/jobs";
import { useIrnStepEnabled } from "../../features/irnStep";
import { WrongMailButton } from "../support/WrongMailButton";

// The operator's stages, as the customs desk actually works through a job. The backend still
// tracks four (Documents / Verification / ERP Entry / Completed) — these seven are how the
// work is DIVIDED on screen, and several of them share one backend stage. Keeping the two
// apart means the job list, the history and the submit gate are untouched by this.
// "dump" and "manual" used to be two more steps here (Dump Data, Manual Data Entry) — their
// content now renders directly on "extraction" (Required Details Review), below the
// extracted values, instead of on their own screens. See DumpDataView and the Manual Data
// Entry section rendered under the "extraction" tab further down.
type TabKey =
  | "capture"
  | "extraction"
  | "validation"
  | "irn"
  | "submission";

// `label` is the internal stage word - matched against the backend's _job_stage() answer
// above, and sent verbatim to recordStage() (see goNext() below), which stores it in
// job_events.stage. It must never change: existing jobs already have these exact strings in
// their history, and changing it would both break matching for them and start writing a
// different value going forward. `displayLabel` is the ONLY thing shown on screen - the rail
// button, the blocker text, the "Next: X" prompts - so the two can read differently (e.g.
// "Data Extraction" internally, "Required Details Review" on screen) without touching what
// is actually stored or compared.
// How long the "Submitting to the ERP" popup stays up before moving the user to the dashboard.
const ERP_LEAVE_SECONDS = 10;

const STEPS: { key: TabKey; label: string; displayLabel: string; built: boolean }[] = [
  { key: "capture", label: "Document Capture", displayLabel: "Document Capture", built: true },
  { key: "extraction", label: "Data Extraction", displayLabel: "Required Details Review", built: true },
  { key: "validation", label: "Data Validation", displayLabel: "Cross Docs Verification", built: true },
  { key: "irn", label: "IRN Processing", displayLabel: "IRN Processing", built: true },
  { key: "submission", label: "ERP Submission", displayLabel: "ERP Submission", built: true },
];

// The sidebar's document checklist under "Required Details Review" gets one extra row after
// every real document, opening the fields the system asks a person for (internally still the
// Manual Data Entry fields — nothing about how a value is asked or saved changed) instead of a
// document's extracted values. A plain string, not a document id, so it can never collide with
// a real uploaded file's UUID.
const ADDITIONAL_DETAILS_ID = "additional-details";

// Display-only relocation, requested for 4S Logistics' Sea Import template: these "worked
// out for this job" custom fields read more naturally next to the document they actually
// describe than lumped under Additional Details. Keyed by the owning document's doc_type
// (BL / Invoice) - matched by label_name since these are custom fields, not marks, so there
// is no mark_id to key off. Purely where they render; nothing about extraction, ask_operator,
// or the underlying data changes.
const RELOCATED_FIELD_LABELS_BY_DOC_TYPE: Record<string, string[]> = {
  BL: [
    "HBL Date", "Consignment Type", "TransportModeCode",
    "CustomsHouseCode", "Shipment Country", "Shipment City", "Shipment Port Code", "Package Unit",
  ],
  Invoice: [
    "Currency_type", "Product Value", "Consignee", "Shipper Address",
    "ERP Consignee Country", "ERP Consignee Name", "ERP Importer Address / Branch Code",
    "ERP Branch Address",
  ],
  Custom: [
    "Frt_Currency", "Misc_Charge_Currency", "insurance_percentage", "insurance_amount",
    "Ins_Currency",
  ],
};
const ALL_RELOCATED_FIELD_LABELS = new Set(
  Object.values(RELOCATED_FIELD_LABELS_BY_DOC_TYPE).flat(),
);
// Of every relocated field above, only these were reported as showing a second time under
// Additional Details' "Other" section - removed by request there, scoped to exactly these
// labels. Every other relocated field (insurance_percentage included) is meant to keep
// showing in Additional Details too.
//   - "ERP Importer Address / Branch Code" / "ERP Consignee Name": now live on the Invoice
//     tab's own Party Details.
//   - "ERP Consignee Country": same Invoice tab Party Details card.
//   - "Destination": a manual-entry field whose own display_document_id already puts it on
//     the Bill of Lading tab - the operator fills it there, it belongs there once, not again
//     under Additional Details.
const DUPLICATED_ADDITIONAL_DETAILS_LABELS = new Set([
  "ERP Importer Address / Branch Code", "ERP Consignee Name", "ERP Consignee Country",
  "ERP Branch Address", "Destination",
]);
// Additional Details custom fields hidden outright, not relocated - "Cont Type" is a
// separate, older field from "Consignment Type" (both read the same BL/Freight documents);
// now that "Consignment Type" shows directly on the Bill of Lading tab, this duplicate has
// no reason to still show under Additional Details. "consignee_full_name" is a word-for-word
// duplicate of "Consignee" (identical ai_prompt) - only "Consignee" is shown anywhere now.
// "Supplier City"/"Supplier Country" (shown as Shipper City/Country) are removed by request -
// Supplier Country's own Excel export mapping (INVOICES!AH, Supplier_Country_Code) was
// cleared at the same time, so nothing downstream still reads it either. Display only - the
// fields themselves, ask_operator, and extraction are unchanged.
const HIDDEN_ADDITIONAL_DETAILS_LABELS = new Set([
  "Cont Type", "consignee_full_name", "Supplier City", "Supplier Country",
  // Removed by request - no longer mapped into the Excel export either (see excel_config.
  // GENERAL!F, repointed to send nothing). Display only - the field/extraction is unchanged.
  "ad_code",
  // Removed by request - Consignee Fields Update (the ERP's own consignee name/branch are the
  // ones that matter for the ERP entry; the document-read address was dropped entirely rather
  // than relocated anywhere). Display only - the field/extraction is unchanged.
  "Consignee Address",
]);
// A document tab's own field hidden outright (not relocated anywhere) - "mode_of_transport"
// ("Transport Mode") is redundant with "TransportModeCode" ("Transport Mode Code") already
// shown on the same Bill of Lading tab. Display only - the mark itself and its data are
// unchanged; only this field no longer renders. "PortOfShipmentCode" (the AI-read mark) is
// replaced on screen by "Shipment Port Code" (the new country+city reference-sheet lookup,
// fuzzy-matched against a 72k-row world port table) - its own Excel mapping (GENERAL!I) was
// repointed to the new field at the same time, so the export reads what the operator now sees.
const HIDDEN_DOCUMENT_FIELD_LABELS_BY_DOC_TYPE: Record<string, Set<string>> = {
  BL: new Set(["mode_of_transport", "PortOfShipmentCode"]),
};
// A field's name on screen comes ONLY from its template (FieldMark / CustomField.display_label,
// set in onboarding or Screen Designer). The hardcoded per-document / per-template label lists
// that used to sit here were copied into every template's own labels on 2026-11-28
// (deploy/oneoff/move_ui_labels_to_template.py) and removed - label_name, which the Excel, ERP,
// rules and robot work on, is never changed by a label. Without a label the field's own name shows.
function fieldLabelOverride(
  displayLabel: string | null | undefined,
  _groupId?: string,
  _docType?: string,
  _label?: string,
): string | undefined {
  return displayLabel && displayLabel.trim() ? displayLabel.trim() : undefined;
}
// The Combined Description Configuration modal lists its source fields by label_name
// (item_material_code, item_po_no, ...). This gives each one the name the product card on this
// screen shows it under ("Item Material Code", "Purchase Order Number", ...). Display only: the
// option's value - and so every saved format, the combined text, the Excel and the ERP - stays
// the label_name. A label this screen has no other name for is shown as it is.
function compositeFieldNamer(job: JobDetail | null): (label: string) => string {
  const names = new Map<string, string>();
  for (const fv of job?.field_values ?? []) {
    if (names.has(fv.label_name)) continue;
    const name = fieldLabelOverride(fv.display_label);
    if (name) names.set(fv.label_name, name);
  }
  return (label) => names.get(label) ?? label;
}
// A static, informational caption under a field - background on a business rule applied to
// it, not tied to this job's own data (see ExtractedField's own `hint` prop).
const FIELD_HINTS: Record<string, string> = {
  TOI: "E and F terms (EXW, FCA, FAS, FOB) are declared as FOB; CFR and CPT as C&F; CIF, CIP and all D terms (DAP, DPU, DDP) as CIF.",
};
// A fixed, short set of valid values reads better as a dropdown than free text. `label` is
// what the operator sees; `value` is what actually gets saved as the field's corrected value
// (and so what the ERP export reads) - e.g. picking "Transaction" saves "T", not the word.
export type FieldSelectOption = { value: string; label: string };
// CustomField.fixed_options (admin-typed in the Wizard's Custom Tag modal) is a plain string
// list - "Chennai" saves and displays as "Chennai", value and label the same, which is right
// for almost every admin-typed list. Some fields need a short saved CODE with a longer label
// instead (e.g. Bill of Entry Type's own "P"/"Prior", "N"/"Normal" - the ERP export reads the
// single-letter code, same as this field's existing hand-coded FIELD_SELECT_OPTIONS entry
// below). An admin can type "P:Prior" for one of these instead of a plain choice - anything
// without a colon keeps behaving exactly as before.
export function parseFixedOption(raw: string): FieldSelectOption {
  const i = raw.indexOf(":");
  return i === -1 ? { value: raw, label: raw } : { value: raw.slice(0, i).trim(), label: raw.slice(i + 1).trim() };
}
// The dropdown a field's OWN list of choices asks for - a custom field's (CustomField.
// fixed_options) or a document field's (FieldMark.fixed_options), the server sends both the
// same way. One place, because a job screen draws these in three spots (a document tab's
// header fields, its product lines, Additional Details) and the product lines had none: a
// quantity unit on line 3 stayed a free text box while the same unit in the header was a list.
//
// A value that is NOT one of the choices is kept as an extra option, marked. A native <select>
// shows its first option when the value matches none - so a line still holding "EA" from before
// the list existed would read "not found" while "EA" was what the Excel went on receiving.
function fixedChoiceProps(fv: {
  value?: string | null;
  fixed_options?: string[] | null;
  dropdown_style?: string | null;
}): { options?: FieldSelectOption[]; comboOptions?: string[]; comboPickOnly?: boolean } {
  if (!fv.fixed_options?.length) return {};
  if (fv.dropdown_style === "search" || fv.dropdown_style === "search_free") {
    return { comboOptions: fv.fixed_options, comboPickOnly: fv.dropdown_style === "search" };
  }
  const options = fv.fixed_options.map(parseFixedOption);
  const value = (fv.value ?? "").trim();
  if (value && !options.some((o) => o.value === value)) {
    options.push({ value, label: `${value} (not in the list)` });
  }
  return { options };
}
export const FIELD_SELECT_OPTIONS: Record<string, FieldSelectOption[]> = {
  TransportModeCode: [
    { value: "S", label: "S" },
    { value: "A", label: "A" },
  ],
  "Gross Weight Unit": [
    { value: "KGS", label: "KGS" },
    { value: "MTS", label: "MTS" },
  ],
  "Payment Method": [
    { value: "T", label: "Transaction" },
    { value: "D", label: "Deferred" },
  ],
  AdvancePriorNormal: [
    { value: "A", label: "Advance" },
    { value: "P", label: "Prior" },
    { value: "N", label: "Normal" },
  ],
  // The real ICEGATE BE Type codes - single capital letters, exactly as the reference sheet
  // the user supplied lists them. The PREVIOUS list here was wrong: multi-character made-up
  // codes ("SEZ-Z", "SEZ-M", ...) and an "I"/"In-Bond" option that isn't one of the real eight
  // at all, with "W" (Warehouse) missing entirely - any job that picked anything but H or X
  // would have saved an invalid BE Type for customs filing. The stored VALUE is the bare
  // letter (what the Excel export's GENERAL!C/BETypeCode column needs); the LABEL is the
  // descriptive text so the operator can actually tell the options apart.
  BETypeCode: [
    { value: "H", label: "H - Home Consumption" },
    { value: "W", label: "W - Ware House" },
    { value: "X", label: "X - Ex-bond BE" },
    { value: "Z", label: "Z - SEZ BE (FTA - SEZ)" },
    { value: "T", label: "T - SEZ (DTA Sales - Trading)" },
    { value: "M", label: "M - SEZ (DTA Sales - Manufacturing)" },
    { value: "V", label: "V - SEZ Goods Movement (Manufacturing Goods)" },
    { value: "S", label: "S - SEZ (DTA Sales - Stock Clearance of BEs filed prior to ICES implementation)" },
  ],
  // ISO 6346 size/type codes - the same closed list app.core.llm's classify_container_type_code
  // constrains its own AI fallback to, so a wrong read is always pickable from here instead of
  // retyped freehand. Only ever applies to an FCL shipment - see run_extraction's own
  // container-field blanking pass for every other shipment type.
  ContainerTypeCode: [
    { value: "22B0", label: "20 Bulk (22B0)" },
    { value: "22G0", label: "20 Standard Dry (22G0)" },
    { value: "22G1", label: "20 Ft. Dry Container (22G1)" },
    { value: "22P1", label: "20 Flat Rack (22P1)" },
    { value: "22P3", label: "20 Collapsible Flat Rack (22P3)" },
    { value: "22R1", label: "20 Reefer (22R1)" },
    { value: "22U1", label: "20 Open Top (22U1)" },
    { value: "22UP", label: "20 Hard Top (22UP)" },
    { value: "29P0", label: "20 Platform (29P0)" },
    { value: "42G0", label: "40 Standard Dry (42G0)" },
    { value: "42G1", label: "40 Ft. Dry Container (42G1)" },
    { value: "42P1", label: "40 Flat Rack (42P1)" },
    { value: "42P3", label: "40 Collapsible Flat Rack (42P3)" },
    { value: "42R1", label: "40 Reefer (42R1)" },
    { value: "42U1", label: "40 Open Top (42U1)" },
    { value: "42UP", label: "40 Hard Top (42UP)" },
    { value: "45G0", label: "40 High Cube (45G0)" },
    { value: "45R1", label: "40 Reefer High Cube (45R1)" },
    { value: "49P0", label: "40 Platform (49P0)" },
    { value: "L5G1", label: "45 High Cube (L5G1)" },
    { value: "L5R1", label: "45 Reefer High Cube (L5R1)" },
  ],
};
// Fields whose dropdown options come from the server instead of the fixed list above - a
// reference-backed (is_target_value) custom field's own table (e.g. every real Customs House
// Code), fetched per-job via listCustomFieldReferenceOptions rather than hardcoded, so
// updating the reference sheet changes the dropdown without a frontend redeploy. Each entry
// narrows that field's own option list to whatever is relevant to THIS job, keyed off the
// CURRENT value of the other job field named by filterByLabel - two ways a field's reference
// table can encode "relevant to this job":
//   - "match-column": the table's own match column (matchSlot, default the first) was uploaded
//     holding exactly the filter field's own vocabulary (e.g. a forwarder NAME) - narrow to the
//     rows whose column equals the current value, exactly.
//   - "value-suffix": the OPTION VALUE itself (not a separate column) encodes which of the
//     filter field's values it belongs to, by how it's spelled (e.g. a Customs House Code's own
//     last digit says which transport mode it is for) - narrow to values ending in one of the
//     suffixes listed for the filter field's current value.
// Both kinds go through the single narrowDynamicDropdownOptions() below, at every call site
// that renders one of these fields' options.
type DynamicDropdownFilterConfig =
  | { kind: "match-column"; filterByLabel: string; matchSlot?: number }
  | { kind: "value-suffix"; filterByLabel: string; suffixesByValue: Record<string, string[]> };
export const DYNAMIC_REFERENCE_DROPDOWN_FILTER_BY: Record<string, DynamicDropdownFilterConfig> = {
  // A forwarder's own branch list only ever matters once you know WHICH forwarder (ERP
  // Quotation Name / Erp Entry Name) - AIT's own branches, not Kuehne+Nagel's. Reference table
  // seeded from the Super Admin's own "Billing customers" sheet (Organization -> branch code,
  // one row per branch).
  branch_name: { kind: "match-column", filterByLabel: "Erp Entry Name" },
  // CustomsHouseCode's own code always ends in the digit for its transport mode (1 Sea, 4 Air,
  // or 6 for a handful of codes usable under either) - narrowed on the CODE itself rather than
  // a match column, since not every "6" code's reference row is tagged for both modes yet (the
  // column approach would silently hide a valid code the moment its row for one mode is
  // missing; the suffix is the one thing guaranteed to say what it is).
  CustomsHouseCode: {
    kind: "value-suffix",
    filterByLabel: "TransportModeCode",
    suffixesByValue: { A: ["4", "6"], S: ["1", "6"] },
  },
};
// Of the fields above, these offer EVERY row their reference table holds instead of only the
// ones matching the filter field's current value. The entry above is still what makes their
// options get fetched at all - only the NARROWING is skipped.
const DYNAMIC_REFERENCE_DROPDOWN_SHOW_ALL = new Set<string>([]);
/** The single place every dropdown narrowed by DYNAMIC_REFERENCE_DROPDOWN_FILTER_BY goes
 *  through, so a field added to that map is narrowed identically wherever its options are
 *  rendered (today: the Additional Details card and ExtractionReview's relocated-field cards),
 *  rather than each call site growing its own copy of "read the filter field, then filter".
 *  liveOverrides carries a value some caller already has in hand BEFORE it's saved to
 *  job.field_values (e.g. Erp Entry Name's own live, not-yet-saved pick) - only ever read when
 *  present; everything else (today: TransportModeCode) falls back to the saved value below. */
export function narrowDynamicDropdownOptions(
  label: string,
  rows: jobsApi.CustomFieldReferenceOption[],
  job: JobDetail,
  liveOverrides?: Record<string, string>,
): string[] {
  const allValues = () => dedupe(rows.map((r) => r.value));
  const config = DYNAMIC_REFERENCE_DROPDOWN_FILTER_BY[label];
  if (!config) return allValues();
  const filterValue = (
    liveOverrides?.[config.filterByLabel] ??
    job.field_values.find((x) => x.row_index == null && x.label_name === config.filterByLabel)
      ?.corrected_value ??
    job.field_values.find((x) => x.row_index == null && x.label_name === config.filterByLabel)
      ?.extracted_value ??
    ""
  )
    .trim()
    .toUpperCase();
  if (!filterValue || DYNAMIC_REFERENCE_DROPDOWN_SHOW_ALL.has(label)) return allValues();
  if (config.kind === "value-suffix") {
    const suffixes = config.suffixesByValue[filterValue];
    if (!suffixes) return allValues();
    return dedupe(rows.map((r) => r.value).filter((v) => suffixes.some((s) => v.endsWith(s))));
  }
  const slot = config.matchSlot ?? 0;
  return dedupe(
    rows.filter((r) => (r.match_values[slot] ?? "").toUpperCase() === filterValue).map((r) => r.value),
  );
}
// Fields that offer every previously-typed value as a dropdown (same server-side reference
// table as DYNAMIC_REFERENCE_DROPDOWN_FILTER_BY, fetched the same way) while still taking a
// brand-new typed value - unlike that one, this never replaces free text with a closed
// <select>: the operator can pick a known name or type one that's not there yet, and either
// way the save path (correct_field_value) remembers it so it shows up next time too.
//
// CustomsHouseCode moved here by request: it used to render as a forced <select> PLUS a
// separate "search the full list" box underneath it (SEARCHABLE_REFERENCE_FIELD_LABELS) - two
// stacked controls for one field. One typeable, searchable box replaces both.
export const COMBOBOX_REFERENCE_FIELD_LABELS = new Set(["Erp Entry Name", "insurance_percentage", "CustomsHouseCode"]);
// "ERP Quotation Address" - 4S Logistics only, UI-only (no JobFieldValue, no export mapping,
// no ERP script reads it - see check_jfv_exists.py). A read-only wide box shown right after
// "ERP Quotation Branch" in the "ERP Reference Mapping" card, resolved two-key (ERP Quotation
// Name + ERP Quotation Branch's own current values) against the quotation_address CustomField's
// reference table - fetched by LABEL (listCustomFieldReferenceOptionsByLabel), since there is
// no JobFieldValue to read a custom_field_id off of the usual way.
const QUOTATION_ADDRESS_LABEL = "quotation_address";
// A reference table backing a combobox/dropdown is a LEARNED (raw text -> corrected value)
// mapping, not a plain list of unique names - the same resolved value can legitimately be
// re-learned from several different raw texts (operator corrections on different jobs), so the
// rows themselves are never deduped. The dropdown built FROM them must dedupe its own option
// list, or a value learned twice shows twice.
const dedupe = (values: string[]): string[] => [...new Set(values)];
// "ERP Branch Address" - the street address of whichever branch was picked just above it,
// resolved three-key (ERP Consignee Name + ERP Importer Address / Branch Code + ERP Consignee
// Country) against its own reference table: one row per branch of every organization, ~31,000
// of them, the same sheet the name and branch lists themselves came from.
//
// Unlike ERP Quotation Address above (read-only, UI-only, no JobFieldValue), this is a REAL
// field. The resolved address is SAVED, so it survives a reload, can be corrected by hand
// when the sheet is wrong, and is available to the Excel entry mapping like any other field.
const BRANCH_ADDRESS_LABEL = "ERP Branch Address";
// The server stores every match key through normalize_key (app/core/reference_cache.py):
// upper case, single spaces, no surrounding punctuation. A value picked on this side has to
// be put through the same shape before it can be compared against one - "ORAGADAM (8)" is
// stored as "ORAGADAM (8", so a raw comparison silently matches nothing.
const normalizeRefKey = (text: string): string =>
  (text ?? "")
    .split(/\s+/)
    .filter(Boolean)
    .join(" ")
    .replace(/^[-\u2013\u2014:,;()]+|[-\u2013\u2014:,;()]+$/g, "")
    .toUpperCase();
// A combobox field whose starting value should be SUGGESTED (not forced) from another field on
// the same job, fuzzy-matched against this field's own reference table - see
// suggestCustomFieldValue. Different customers often carry a fixed, previously-quoted premium
// rate, so a Nokia shipment should start pre-filled with Nokia's own known rate rather than a
// blank box or yesterday's customer's rate.
// A field whose empty box should START showing ANOTHER field's value from this same job, as a
// plain suggestion typed over freely. Nothing is saved by showing it - and nothing needs to
// be, because the ERP export resolves the very same chain server-side (see the Ins_Currency
// column's own fallback_fields), so an operator who simply agrees with what they see gets the
// identical value exported whether they commit the box or never touch it.
//
// The insurance is billed in the freight's currency far more often than not, and that currency
// is already on screen two rows above - retyping it is work the screen can do.
const DEFAULT_FROM_OTHER_FIELD_LABEL: Record<string, string> = {
  Ins_Currency: "Frt_Currency",
};
const SUGGESTED_VALUE_KEYED_ON_LABEL: Record<string, string> = {
  insurance_percentage: "Consignee",
};
// A full postal address reads better as a few short lines than as one long line the operator
// has to scroll sideways through to check - a taller, multi-line box shows it all at a glance.
//
// Superseded by FieldMark.multiline/CustomField.multiline (an admin-settable per-field toggle
// through the Template Creation Wizard, no deploy needed) for every field going forward - kept
// here only as a fallback for these three, which predate that column.
const MULTILINE_FIELD_LABELS = new Set([
  "Supplier Address", "Shipper Address", "Combined Description",
]);
// A label too long to read fully under the shared truncate style wraps onto a second line
// instead of being cut off mid-word.
const WRAP_LABEL_FIELD_LABELS = new Set(["ERP Importer Address / Branch Code"]);
// "Use this value as Supplier" - which party is the SUPPLIER on the ERP entry (Excel INVOICES
// Supplier_Name / Supplier_Address). A checkbox beside each candidate NAME field, only one ticked
// at a time; the choice is saved in the hidden "Supplier Source" field as the ticked field's own
// label, and the Excel columns read whichever field it names (see excel_entry._picked_field /
// "pick_by"). Nothing saved yet = the first candidate (Shipper), the same default the Excel uses.
// Shown only on a template that HAS a "Supplier Source" field - November 5 today - so adding it
// to another template is a template setting, not a code change.
const SUPPLIER_SOURCE_LABEL = "Supplier Source";
const SUPPLIER_SOURCE_NAME_LABELS = ["shipper", "Sold By / Buyer Name"];
function SupplierSourceCheckbox({
  checked, disabled, onPick,
}: { checked: boolean; disabled: boolean; onPick: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  return (
    <label
      className="flex items-center gap-1.5 whitespace-nowrap text-xs font-normal text-slate-600 dark:text-slate-300"
      title="Use this party as the Supplier (name and address) in the ERP Excel"
    >
      <input
        type="checkbox"
        checked={checked}
        disabled={disabled || busy || checked}
        onChange={async () => {
          setBusy(true);
          try {
            await onPick();
          } finally {
            setBusy(false);
          }
        }}
      />
      Use this value as Supplier
    </label>
  );
}
// A reference-backed field too large to ever offer as a plain dropdown (Shipment Port Code's
// ~72,000-row world port table) - when the automatic lookup (exact, then AI-assisted on the
// backend) leaves it blank, a manual search-and-pick box shows up right under the normal box
// so the operator can find the right row themselves by inspecting the document.
// "ERP Consignee Name" is the same scale of problem (~25,000 consignee organizations) - same
// treatment. Its paired branch field ("ERP Importer Address / Branch Code") is NOT listed
// here: it is narrowed to one consignee's own branches instead (see consigneeBranchOptions
// below), which a flat, ungated search box can't do.
const SEARCHABLE_REFERENCE_FIELD_LABELS = new Set(["Shipment Port Code", "ERP Consignee Name"]);
// Picking a row in one of those searches also ANSWERS other fields, straight off the same row.
// A world-port row is (country, place, code) - so choosing "CHINA SHEKOU(CNSHK)" has already
// told us the country and the city, and making the operator retype both from the same document
// they just read the port off is pure duplicate work they can get wrong. Keyed by the searched
// field's own label; the values are the labels of the job-level fields each matched key fills.
// Only for a table whose two keys genuinely mean this - ERP Consignee Name's are (organization,
// country), which answers nothing else on the job, so it is deliberately absent.
const REFERENCE_PICK_FILLS_FIELDS: Record<string, { fromMatch1?: string; fromMatch2?: string }> = {
  "Shipment Port Code": { fromMatch1: "Shipment Country", fromMatch2: "Shipment City" },
};
// The reference tables are normalized to ALL CAPS (normalize_key), but every value these target
// fields already carry is Title Case - "China", "Shekou", "Shanghai", "Genova", "Antwerp" on
// real jobs - so copying a key across raw would change how they read on every job that used the
// picker. Apostrophes are left alone ("ST JOHN'S" -> "St John's", not "St John'S") and so is any
// other separator ("HAITANG/SHEKOU" -> "Haitang/Shekou").
const titleCasePlace = (text: string): string =>
  text
    .toLowerCase()
    .replace(/(^|[^a-z'])([a-z])/g, (_match, before: string, letter: string) => before + letter.toUpperCase());
// Consignee / ERP Consignee Name / ERP Consignee Branch sat two-per-row in the shared grid,
// which split each box's width in half - the document's own long company names (e.g.
// "FLEXTRONICS INTERNATIONAL MANAGEMENT SERVICES LIMITED") were getting cut off mid-word.
// Each of these three now spans the full row on its own, by request.
//
// Superseded by FieldMark.full_width/CustomField.full_width (an admin-settable per-field
// toggle through the Template Creation Wizard, no deploy needed) for every field going
// forward - kept here only as a fallback for these three, which predate that column.
const FULL_WIDTH_FIELD_LABELS = new Set([
  "Consignee", "ERP Consignee Name", "ERP Importer Address / Branch Code",
]);
// ReferenceSearchPicker's own placeholder, per field - found live: it was hardcoded to the
// Shipment Port Code wording ("Search by city or country...") even while showing up under ERP
// Consignee Name, which searches company names, not places. A label added to
// SEARCHABLE_REFERENCE_FIELD_LABELS without an entry here still gets a sensible generic prompt
// instead of silently inheriting the wrong one.
const REFERENCE_SEARCH_PLACEHOLDERS: Record<string, string> = {
  "Shipment Port Code": "Search by city or country to find or correct the code…",
  "ERP Consignee Name": "Search by importer to find or correct the match…",
};
// What an EMPTY field says, where "not found" is the wrong words for it. "not found" reads as
// a failure - the system looked and could not find it - and that is right for a value the
// paperwork should carry. It is wrong for a field whose blank is itself the answer: an Air
// Import shipment on a direct house waybill genuinely HAS no master number, and the client
// reads "not found" there as something to chase.
//
// Extraction already writes "NO MAWB" into this field on most such jobs (24 of them on
// production against 7 left empty), so the empty ones were the odd ones out - two different
// things on screen for one situation. This only changes the empty ones to match.
//
// DISPLAY ONLY. The stored value stays empty and the ERP still receives an empty MAWB number;
// this changes what the operator READS, not what is filed. Giving the field a real default
// value would be a different change, with a different blast radius.
const EMPTY_PLACEHOLDER_BY_LABEL: Record<string, string> = {
  "MAWB Number": "NO MAWB",
};
// Shipment Country Code: 2-3 LETTERS only ("IN", "IND") - no digits, no symbols. Deliberately
// format-only for now (confirmed with the user) - there is no country master data source in
// the system yet to also check the code is a REAL country, only that it LOOKS like one.
const COUNTRY_CODE_FORMAT_FIELD_LABELS = new Set(["CountryOfShipmentCode"]);
function countryCodeFormatError(raw: string): string | null {
  const v = raw.trim();
  if (!v) return null; // blank is a MISSING-value concern, not a format one - see approveActive
  return /^[A-Za-z]{2,3}$/.test(v)
    ? null
    : "Shipment Country Code must be 2-3 letters only (e.g. IN, IND) - no numbers, symbols, or longer codes.";
}
// CustomsHouseCode: 5 letters then 1 digit ("INKAT1") - the standard Indian customs house
// code shape. Format-only, same reasoning as Shipment Country Code above.
const CUSTOMS_HOUSE_CODE_FORMAT_FIELD_LABELS = new Set(["CustomsHouseCode"]);
function customsHouseCodeFormatError(raw: string): string | null {
  const v = raw.trim();
  if (!v) return null; // blank is a MISSING-value concern, not a format one - see approveActive
  return /^[A-Za-z]{5}[0-9]$/.test(v)
    ? null
    : "Customs House Code must be 5 letters followed by 1 digit (e.g. INKAT1).";
}
// Terms of Invoice: a 3-letter code ("FOB", "CIF") or one of the two written with an ampersand
// ("C&F", "C&I"). Lowercase is accepted and upper-cased on save (transformBeforeSave below),
// same as Shipment Country Code/Customs House Code; only the SHAPE is enforced here, not which
// code - that is the field's own list of choices (FieldMark.fixed_options) where it has one.
//
// It was "exactly 3 letters", which refused C&F and C&I outright: the customs filing's Nature
// of Contract is one of FOB / CIF / C&F / C&I, so two of the four valid answers could not be
// saved, and an operator correcting a CPT invoice to C&F got an alert instead.
const TOI_FORMAT_FIELD_LABELS = new Set(["TOI"]);
function toiFormatError(raw: string): string | null {
  const v = raw.trim();
  if (!v) return null; // blank is a MISSING-value concern, not a format one - see approveActive
  return /^(?:[A-Za-z]{3}|[A-Za-z]&[A-Za-z])$/.test(v)
    ? null
    : "Terms of Invoice must be one of FOB, CIF, C&F or C&I.";
}
// Display-only grouping, requested for 4S Logistics' Sea Import template: the flat field grid
// read better as named sections, grouped the way an operator actually thinks about a
// shipment's paperwork rather than in whatever order marks happen to be stored. Keyed by
// doc_type; a doc_type with no entry here (any other template) keeps the plain ungrouped
// grid exactly as before. Within a doc_type, any field not listed in any group still renders,
// under a final "Other" section, so nothing silently disappears if a field is added later.
const FIELD_GROUPS_BY_DOC_TYPE: Record<string, { heading: string; labels: string[] }[]> = {
  BL: [
    {
      heading: "HBL & Shipment Details",
      labels: [
        "HBL No", "HBL Date", "MAWB Number", "MAWB Date", "vessel_name", "voyage_number",
        "Consignment Type",
      ],
    },
    {
      heading: "Port & Transport Details",
      labels: [
        "TransportModeCode", "Shipment Country", "CountryOfShipmentCode", "Shipment City",
        // "Destination" sits on this tab because its own display_document_id names the Bill of
        // Lading (a Manual Entry field - see CustomField.display_document_id). Listed here, it
        // pairs off into the right-hand column beside CustomsHouseCode, which was otherwise
        // alone on the last row of a 2-column grid; unlisted, it fell through to a near-empty
        // "Other" section of its own at the very bottom of the card.
        "Shipment Port Code", "port_of_entry", "CustomsHouseCode", "Destination",
      ],
    },
    {
      heading: "Package & Weight Details",
      // Each value beside its own unit on the 2-column grid: Package Count | Package Unit,
      // then Gross Weight | Gross Weight Unit (by request - it was count, weight / unit, unit).
      labels: ["package_count", "Package Unit", "Gross Wt", "Gross Weight Unit"],
    },
    {
      heading: "Shipper Details",
      labels: ["Supplier Name", "Supplier Address"],
    },
  ],
  Invoice: [
    { heading: "Invoice Details", labels: ["Invoice No", "Invoice Date", "HBL No"] },
    {
      heading: "Value & Quantity Details",
      // Gross Wt Unit straight after Gross Wt, so on the 2-column grid each value sits beside
      // its own unit: Total Quantity | Total Quantity Unit, then Gross Wt | Gross Wt Unit.
      labels: ["Currency_type", "Product Value", "total_quantity", "unit", "Gross Wt", "Gross Wt Unit"],
    },
    {
      // "Party" - the party standard's name for the importer / exporter (app/core/party_standard.py).
      heading: "Party",
      labels: [
        "shipper", "Shipper Address", "Sold By / Buyer Name", "Sold By / Buyer Name Address", "Consignee",
        "ERP Consignee Country", "ERP Consignee Name", "ERP Importer Address / Branch Code",
        "ERP Branch Address",
      ],
    },
    { heading: "Origin Details", labels: ["CountryOfOriginCode", "TOI"] },
  ],
  PackingList: [
    { heading: "Shipment Reference", labels: ["Invoice No", "Invoice Date", "HBL No"] },
    {
      heading: "Package & Weight Details",
      // Each value beside its own unit on the 2-column grid: Total Quantity | Total Quantity
      // Unit ("unit"), Gross Wt | Gross Wt Unit, Net Weight | Net Weight Unit, then Package
      // Count on its own last row so it doesn't push every pair out of line.
      labels: [
        "total_quantity", "unit", "Gross Wt", "Gross Wt Unit", "Net Weight", "Net Weight Unit",
        "package_count",
      ],
    },
  ],
  Custom: [
    { heading: "Shipment Reference", labels: ["HBL No", "package_count", "Gross Wt"] },
    {
      heading: "Charges",
      labels: [
        "Freight Amount", "Frt_Currency", "Misc Charge Amount", "Misc_Charge_Currency",
        // One currency for the insurance pair, straight after them: the ERP sheet has exactly
        // one Ins_Currency column, and insurance_mode already forces Rate OR Amount, never
        // both, so a second currency would have nowhere to go.
        "insurance_percentage", "insurance_amount", "Ins_Currency",
      ],
    },
    { heading: "Shipper Details", labels: ["Supplier Name", "Supplier Address"] },
  ],
};
// Same grouping idea, for Additional Details - computed ("Worked out for this job") and
// manual-ask ("For the whole job") fields used to render as two separate, origin-based cards;
// these named sections mix both kinds together the way an operator actually thinks about them
// (e.g. "ERP Reference Mapping" holds both a computed field and a manual one), replacing that
// origin split entirely. A field not listed in any group still renders, under a final "Other"
// card, so nothing silently disappears.
const CUSTOMER_HEADING = "Customer";
const ADDITIONAL_DETAILS_GROUPS: { heading: string; labels: string[] }[] = [
  {
    // The Customer (who hires and bills the broker - its quotation), party standard 20 Dec 2026.
    // Was "ERP Reference Mapping".
    heading: CUSTOMER_HEADING,
    labels: ["Quotation Name", "Erp Entry Name", "branch_name"],
  },
  // "ERP Quotation Address" (below) is NOT listed here - unlike every other field in this
  // group, it has no JobFieldValue at all (a brand-new CustomField created after jobs were
  // already extracted - see check_jfv_exists.py). It is looked up purely client-side (two-key:
  // ERP Quotation Name + ERP Quotation Branch's own current values) and rendered directly in
  // the "ERP Reference Mapping" card below, right after branch_name.
  { heading: "Duty Details", labels: ["Payment Method"] },
  {
    heading: "Bill of Entry & Manifest Details",
    labels: ["BETypeCode", "AdvancePriorNormal", "IGM No", "IGM Date", "MBL No", "MBL Date"],
  },
];
// The NAME an Additional Details field goes by on screen. Its field box, the "still need an
// answer" banner and the "You haven't changed anything" confirmation all use this, so the
// same field is never called one thing where it is typed and its backend name
// ("AdvancePriorNormal") where it is confirmed. An admin's own per-template display name
// (CustomField.display_label - "PriorNormal" on Air import (November 5), where Advance is not
// offered) wins; the name the Excel and the ERP script use is never changed by this.
function askFieldLabel(fv: { label_name: string; display_label?: string | null }): string {
  return fv.display_label?.trim() || fv.label_name;
}
// ...and the VALUE as the operator picked it: a dropdown saves a short code ("P") and shows a
// word ("Prior"). The confirmation listed the code, which nobody can check at a glance. The
// saved value - what the Excel and the ERP receive - stays the code.
function askFieldValueText(fv: { label_name: string; value?: string | null; fixed_options?: string[] | null }): string {
  const value = fv.value ?? "";
  const options = fv.fixed_options?.length
    ? fv.fixed_options.map(parseFixedOption)
    : FIELD_SELECT_OPTIONS[fv.label_name];
  return options?.find((o) => o.value === value)?.label ?? value;
}
// These dropdowns' own options already cover every real possibility - no blank "not found"
// choice to accidentally leave selected.
const NO_BLANK_DROPDOWN_OPTION_LABELS = new Set(["Payment Method", "AdvancePriorNormal", "BETypeCode"]);

/** Which of the four steps this job is on.
 *
 *  The SERVER already works this out - it is the badge in the jobs list - so use its answer
 *  rather than a second rule that disagrees with it. The old rule here only knew "completed"
 *  and "extracted": every other status fell through to 1, so a job whose ERP entry FAILED
 *  opened on the Documents tab, as if nothing had happened, instead of on ERP Entry where the
 *  failure and the fields to correct actually are. `status` is only a fallback for the moment
 *  before the job has loaded its stage.
 */
/** Which stage to open a job on, from the stage the server reports.
 *
 * The server now speaks the same seven words the rail does, so most stages map straight
 * across. The rest are outcomes rather than places — a failed or running job belongs on ERP
 * Submission, which is where the outcome is shown.
 */
function tabFromStage(job: JobDetail, isGk2: boolean): TabKey {
  const { stage, status, documents } = job;
  // A mandatory document is missing RIGHT NOW (outer_status "Missing Documents") - checked
  // first, ahead of everything else below, since this can be true even for a job whose own
  // `stage` says it progressed further already (a document removed or swapped out AFTER a
  // job was extracted leaves job.status/stage exactly where they were - see _outer_status's
  // own identical precedence on the backend). Always opens on Document Capture so there is
  // somewhere to actually fix it, regardless of what tab the stale stage would otherwise pick.
  if (job.missing_documents && job.missing_documents.length > 0) return "capture";
  // AI processing just finished, but nobody has looked at a single document yet — the
  // backend's own stage computation defaults straight to "Data Validation" the moment there
  // is no blocking cross-check, well before anything on Data Extraction has actually been
  // approved. Trust the real per-document gate here instead of that coarser label, so a
  // freshly-extracted job opens where there is still something to do, not past it. GK2
  // checks their OWN gk2_approved column — GK1 having approved everything already does not
  // mean GK2 has looked at a single document yet.
  // ...except on a job whose ERP entry has FAILED. Such a job is deliberately left on
  // status "extracted" so it can be retried, so this check still matches - and it then sent
  // the operator to Data Extraction on a job the list has just badged "Failed", past the
  // failure banner and the Retry button entirely. It bit GK2 hardest: documents are rarely
  // gk2_approved on a job that reached the ERP through a GK2-skipped or GK1-only path, so
  // for GK2 this matched on every failed job there is (all 8 on production, 2026-11-11).
  // A failed job's business is the failure; whether a document was ticked comes after that.
  if (
    status === "extracted" &&
    job.gk2_status !== "failed" &&
    documents.filter((d) => d.is_uploaded).some((d) => !(isGk2 ? d.gk2_approved : d.approved))
  ) {
    return "extraction";
  }
  const direct = STEPS.find((s) => s.label === stage);
  if (direct) return direct.key;
  switch (stage) {
    case "Completed":
    case "Duplicate":
    case "Failed":
    case "Running":
      return "submission";
    // A job whose LAST recorded move (before this merge) was into one of these two now-gone
    // stages re-opens on "extraction" — that is exactly where their content lives today.
    case "Dump Data":
    case "Manual Data Entry":
      return "extraction";
  }
  if (status === "completed" || status === "failed") return "submission";
  if (status === "extracted" || status === "processing") return "validation";
  return "capture";
}

/** "90s" -> "1m 30s", so the OCR progress bar's ETA reads like a duration a person would say,
 *  not a raw second count. */
/** Product lines whose CTH came from the AI, for the people who check the entry (4S, 25 Dec 2026).
 *  Goes away line by line once somebody changes the code. */
function AiCthNote({ job }: { job: JobDetail }) {
  const lines = new Map<string, string>();
  const invoices = new Set((job.field_values ?? []).filter((f) => f.row_index != null).map((f) => f.set_index ?? 1));
  for (const f of job.field_values ?? []) {
    if (f.row_index == null || (f.value_source !== "tariff_ai" && f.value_source !== "tariff_fallback")) continue;
    if ((f.corrected_value ?? "").trim() || !(f.extracted_value ?? "").trim()) continue;
    const where = invoices.size > 1 ? `invoice ${f.set_index ?? 1} product ${f.row_index}` : `product ${f.row_index}`;
    lines.set(where, (f.extracted_value ?? "").trim());
  }
  if (lines.size === 0) return null;
  const shown = [...lines].slice(0, 8).map(([where, cth]) => `${where} (${cth})`).join(", ");
  return (
    <div className="mb-4 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200">
      <span className="font-medium">CTH filled by AI. Please double check.</span>{" "}
      It was not found in the CTH dump for {shown}
      {lines.size > 8 ? ` and ${lines.size - 8} more` : ""}.
    </div>
  );
}

function formatEtaSeconds(seconds: number): string {
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  return rest ? `${minutes}m ${rest}s` : `${minutes}m`;
}

/** popup: the same screen in Job Buddy's own window (/fix/<job id>), opened over the ERP for a job that did
 *  not go in: no app menu, the stages as a row on top, and every way "back" closes the window. */
export function JobRunPage({ popup = false }: { popup?: boolean } = {}) {
  const { jobId = "" } = useParams();
  const navigate = useNavigate();
  // Opened in its own tab (window.open, not client-side routing - see JobsPage.tsx's
  // onRowClick), so there is no real browser history to go "back" to: this tab's own history
  // has only ever had this one URL in it. JobsPage carries the screen it was opened FROM as
  // ?from=new|submitted|completed when it opens this tab, so the "back to Jobs" links here
  // can return to that SAME screen instead of landing on the plain, uncategorized /jobs list
  // (which still exists but is no longer any real nav link's own destination, so it read as
  // an "old" page to land on by surprise). Missing/unrecognised -> plain /jobs, same as
  // before this existed - a job opened any other way (a dashboard box, a direct link).
  const [searchParams] = useSearchParams();
  const fromCategory = searchParams.get("from");
  const backToJobsPath = fromCategory ? `/jobs?category=${fromCategory}` : "/jobs";
  const leave = () => { if (popup) window.close(); else navigate(backToJobsPath); };
  const { user } = useAuth();
  // Production Support works any customer's job as its operator would (2026-12-22): every
  // button the operator has, except deleting the job. The server writes each change into the
  // job's history ("Production Support - <name>: ..."). The Support bar at the top says so and
  // keeps the quick Retry buttons (see supportRetry).
  const isSupport = user?.role === "support";
  // A Manager and a Tenant Admin work a job as Gate Keeper 1 does (2026-12-06), so neither is
  // read-only here.
  const readOnly = user?.role === "super_admin";
  // Correcting a value is separated from the rest of readOnly. An admin watching a job should
  // not upload documents, accept its cross-checks or submit its entry — those belong to the
  // operator the job is assigned to. But a Super Admin who can rewrite the whole template was
  // barred from fixing one misread value, which is the smallest and most obvious repair there
  // is, and the person most likely to spot it.
  const canEditValues = !readOnly || user?.role === "super_admin";
  // The step-by-step replay log, the ERP's internal URL and the progress bar are diagnostics
  // for whoever RECORDED the script — step numbers, selector names and timings mean nothing
  // to an operator, and the final-page URL exposes the ERP's internals. The operator is told
  // the outcome and shown the screenshot; the machinery behind it belongs to the Super Admin.
  const showsMachinery = user?.role === "super_admin";

  const [job, setJob] = useState<JobDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<TabKey>("capture");
  // The stages on screen: without the IRN step while it is switched off in Platform Settings ->
  // Controls (features/irnStep.ts) - Cross Docs Verification then goes straight to Final Submit.
  // A job whose last stage was IRN opens on Final Submit instead.
  const irnStepOn = useIrnStepEnabled();
  const steps = useMemo(() => (irnStepOn ? STEPS : STEPS.filter((s) => s.key !== "irn")), [irnStepOn]);
  useEffect(() => {
    if (!irnStepOn && activeTab === "irn") setActiveTab("submission");
  }, [irnStepOn, activeTab]);
  // Why Next was refused. Shown as a popup rather than an inline banner, because the
  // operator has just pressed a button and expects an answer to THAT press.
  // The job's own history, for the header: when it last moved and to what. Read from the
  // recorded events rather than updated_at, so the header can say WHAT happened and not
  // merely that something did.
  const [history, setHistory] = useState<JobEvent[]>([]);
  const [blocker, setBlocker] = useState<
    { key: TabKey; label: string; displayLabel: string; why: string } | null
  >(null);
  // Asked fields that already carry a value nobody has confirmed — the duty notifications
  // arrive pre-filled, so "unanswered" and "empty" are no longer the same thing.
  const [approveOpen, setApproveOpen] = useState(false);
  const [approving, setApproving] = useState(false);
  // The bulk confirm was opened BY Retry & Proceed, so approving should go straight on to
  // the retry rather than drop the operator back on the page to press it a second time.
  const [approveThenRetry, setApproveThenRetry] = useState(false);
  const [validationApproving, setValidationApproving] = useState(false);
  // "Hold" dismisses the popup for THIS visit only — the job stays possible_duplicate, so
  // leaving and reopening it shows the popup again until someone actually decides.
  const [dupDismissed, setDupDismissed] = useState(false);
  const [dupBusy, setDupBusy] = useState(false);
  const [dupError, setDupError] = useState<string | null>(null);
  const [uploadingId, setUploadingId] = useState<string | null>(null);
  const [dragOverId, setDragOverId] = useState<string | null>(null);
  const [extracting, setExtracting] = useState(false);
  const [gk2Busy, setGk2Busy] = useState(false);
  // Seconds left on the "Submitting to the ERP" popup before it moves the user to the
  // dashboard; null = popup closed. See leaveWhileErpRuns.
  const [erpLeaveIn, setErpLeaveIn] = useState<number | null>(null);
  useEffect(() => {
    if (erpLeaveIn === null || popup) return;    // Job Buddy's window stays until the person closes it
    if (erpLeaveIn <= 0) {
      navigate(backToJobsPath);
      return;
    }
    const t = setTimeout(() => setErpLeaveIn((s) => (s === null ? s : s - 1)), 1000);
    return () => clearTimeout(t);
  }, [erpLeaveIn, navigate, backToJobsPath, popup]);
  // GK2's own "Approve & Proceed" press on IRN Processing - a dummy stand-in gate, like Data
  // Validation's "Approved and Proceed", since nothing real runs here yet for GK2. Kept
  // client-side (not persisted): this step has no real backend state of its own for GK2, and
  // it resets on a fresh page load, which is fine for a confirmation step rather than a fact
  // about data. GK1's own IRN stage (IRN Documents Upload) is now real, persisted state - see
  // job.irn_documents_done below.
  const [irnApproved, setIrnApproved] = useState(false);
  const [supportingDocs, setSupportingDocs] = useState<jobsApi.SupportingDocument[]>([]);
  const [prealert, setPrealert] = useState<jobsApi.Prealert | null>(null);
  const [irnLabel, setIrnLabel] = useState("");
  const [irnFiles, setIrnFiles] = useState<File[]>([]);
  const [irnUploading, setIrnUploading] = useState(false);
  const [irnError, setIrnError] = useState<string | null>(null);
  const [irnSkipping, setIrnSkipping] = useState(false);
  const [irnApproving, setIrnApproving] = useState(false);
  const [excelBusy, setExcelBusy] = useState(false);
  const [excelError, setExcelError] = useState<string | null>(null);
  const [smartBusy, setSmartBusy] = useState(false);
  const [reclassifyBusy, setReclassifyBusy] = useState(false);
  // Not an error: reclassify outlives its own HTTP request (see handleReclassifyDocuments).
  const [reclassifyNote, setReclassifyNote] = useState<string | null>(null);
  const [rerunning, setRerunning] = useState(false);
  // Set when Submit is pressed with something still empty. The button used to be disabled
  // instead, which says "you cannot" without ever saying WHAT is missing.
  // The first empty box, so Submit can scroll straight to it instead of leaving the operator
  // to hunt down a long invoice for whichever one it means.
  // What the ERP entry is doing RIGHT NOW. play_steps photographs the page as it goes; a job
  // run never asked for those frames, so a running entry was invisible until it finished.
  const [live, setLive] = useState<jobsApi.LiveRun | null>(null);
  // How far the entry got. Kept apart from `live`, which is deliberately null unless the job
  // is running - the progress has to outlive the run, or a job opened tomorrow says nothing
  // about how far it reached. The server works it out (from the live frame while running, from
  // the saved log afterwards) so the rule lives in one place, not two.
  const [progress, setProgress] = useState<jobsApi.RunProgress | null>(null);
  // Page-by-page OCR progress for a job a single-template mailbox just created, before any
  // document has landed in a slot - see jobPullProgress. null once there is nothing left to
  // report (classification has started, or the job already has a real file in some slot).
  const [pullProgress, setPullProgress] = useState<jobsApi.PullProgress | null>(null);
  // Live progress of a running extraction - see jobsApi.jobExtractionProgress.
  const [extractProgress, setExtractProgress] = useState<jobsApi.ExtractionProgress | null>(null);
  // Pressing Submit with something unfilled used to paint a red banner naming the fields and
  // leave the operator to find them. On a fourteen-line invoice that is a hunt. Instead the
  // fields are asked for one at a time, in a popup, with a count of how many are left.
  const [fixOpen, setFixOpen] = useState(false);
  const [fixAt, setFixAt] = useState(0);
  const [fixDraft, setFixDraft] = useState("");
  const [fixSaving, setFixSaving] = useState(false);
  const [fixError, setFixError] = useState<string | null>(null);
  const [ruling, setRuling] = useState<jobsApi.RulingResult | null>(null);
  const [rulingBusy, setRulingBusy] = useState(false);
  const [rulingAnswer, setRulingAnswer] = useState("");
  const [smartResult, setSmartResult] = useState<{ filename: string; matched: string[] | null; error?: string }[] | null>(null);
  // Pages a smart-upload could not confidently place - shown as draggable cards next to the
  // document slots so an operator resolves them by hand instead of them being silently gone.
  const [unclassifiedPages, setUnclassifiedPages] = useState<jobsApi.UnclassifiedPage[]>([]);
  // Excel by sheet: Excel files not placed in a slot, and the Excel document being viewed.
  const [unclassifiedFiles, setUnclassifiedFiles] = useState<jobsApi.UnclassifiedFile[]>([]);
  const [viewingExcelDoc, setViewingExcelDoc] = useState<{ id: string; title: string } | null>(null);
  // Document Capture -> Print pages (PrintPagesModal). ?print=1 opens it at once: the
  // E-Docket's "Save & back to Print pages" comes back here that way.
  const [printPagesOpen, setPrintPagesOpen] = useState(() => searchParams.get("print") === "1");
  // The job's ERP Excel, opened and edited in the app (ErpExcelEditor).
  const [excelEditorOpen, setExcelEditorOpen] = useState(false);
  const [draggedPageId, setDraggedPageId] = useState<string | null>(null);
  const [assigningPageId, setAssigningPageId] = useState<string | null>(null);
  // An already-placed document being dragged onto a DIFFERENT slot - "Move to" by drag,
  // sharing the same copy-then-remove-the-source recipe the right-click menu uses. Distinct
  // from draggedPageId (an Unclassified Pages card), which assigns rather than moves.
  const [draggedDocId, setDraggedDocId] = useState<string | null>(null);
  const [draggedDocFromTdocId, setDraggedDocFromTdocId] = useState<string | null>(null);
  const [docActionBusyId, setDocActionBusyId] = useState<string | null>(null);
  // An already-placed document being dragged directly OVER another specific already-placed
  // document (not just its slot's general area) - that drop target means "merge into THIS
  // one", separate from dragOverId's slot-level "land as its own, separate document" highlight.
  const [dragOverDocId, setDragOverDocId] = useState<string | null>(null);
  // Menu on an already-placed document (whole document, or one of its own pages when
  // `pageNumber` is set): "Copy and send to X" / "Move to X". mode null = the two top-level
  // choices; "copy"/"move" = the list of other document-type labels to send it to. Once a slot
  // is picked, `chosenTdocId` advances to a THIRD step ONLY when that slot already holds one or
  // more documents - merge into one of them (same as dropping directly onto it) or keep this
  // as its own, separate document. A slot with nothing in it yet skips straight to acting, same
  // as before this step existed.
  const [docMenu, setDocMenu] = useState<
    {
      docId: string; fromTdocId: string; x: number; y: number;
      mode: "copy" | "move" | null; pageNumber?: number; chosenTdocId?: string;
    } | null
  >(null);
  // Which unclassified page the zoom viewer is open on - an index into unclassifiedPages, not
  // a copy of it, so Prev/Next just move this and the viewer re-fetches that page's image.
  const [viewingPageIndex, setViewingPageIndex] = useState<number | null>(null);
  const didInit = useRef(false);

  async function refreshUnclassifiedPages() {
    try {
      // Pages with a heading (e.g. a consolidation's house waybills, "Air Waybill") first and
      // together, then the rest - same order the viewer's Prev/Next walks.
      const pages = await jobsApi.getUnclassifiedPages(jobId);
      const labelled = pages.filter((p) => p.group_label);
      labelled.sort((a, b) => (a.group_label ?? "").localeCompare(b.group_label ?? ""));
      setUnclassifiedPages([...labelled, ...pages.filter((p) => !p.group_label)]);
    } catch {
      /* non-critical - the slots themselves still load and work */
    }
    try {
      setUnclassifiedFiles(await jobsApi.getUnclassifiedFiles(jobId));
    } catch {
      /* non-critical - same as above */
    }
  }

  /** `jobDocumentId` is set when the page was dropped straight ONTO one already-placed
   *  document rather than onto the slot's general area - it then joins the end of that
   *  document instead of landing beside it as a second, separate one. */
  async function handleAssignUnclassifiedPage(
    pageId: string,
    templateDocumentId: string,
    jobDocumentId?: string,
  ) {
    setAssigningPageId(pageId);
    setError(null);
    try {
      setJob(await jobsApi.assignUnclassifiedPage(jobId, pageId, templateDocumentId, jobDocumentId));
      setUnclassifiedPages((prev) => prev.filter((p) => p.id !== pageId));
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Could not assign that page.");
    } finally {
      setAssigningPageId(null);
      setDraggedPageId(null);
    }
  }

  async function load() {
    try {
      const j = await jobsApi.getJob(jobId);
      setJob(j);
      if (!didInit.current) {
        didInit.current = true;
        // In Job Buddy's window a failed job opens on its errors, any other job on its documents.
        setActiveTab(popup ? (j.gk2_status === "failed" ? "submission" : "capture") : tabFromStage(j, user?.role === "gk2"));
      }
    } catch {
      setError("Failed to load the job.");
    }
    // The pile can change as a side effect of an action on the SLOTS - deleting a page or
    // removing a document parks what it took onto it (see _park_pages_as_unclassified). It was
    // previously fetched only on mount and after a smart upload, so a parked page did not
    // appear until the page was reloaded, which reads exactly like the page was destroyed -
    // the thing parking exists to stop. Kept here rather than at each call site because
    // `reload` is what the document viewer's own Delete (a child component) already calls.
    await refreshUnclassifiedPages();
  }

  useEffect(() => {
    load();
    jobsApi
      .jobHistory(jobId)
      .then(setHistory)
      .catch(() => {
        /* the header falls back to the job's own timestamp */
      });
    refreshUnclassifiedPages();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId]);

  // Loaded only once the IRN tab is actually opened - a job's supporting documents and its
  // supportingDocs are not needed anywhere else on the page.
  useEffect(() => {
    if (activeTab !== "irn") return;
    jobsApi
      .listSupportingDocuments(jobId)
      .then(setSupportingDocs)
      .catch(() => setSupportingDocs([]));
  }, [activeTab, jobId]);

  // Prealert is loaded once, unconditionally - shown on Document Capture (the job's first
  // stage, so an operator sees what actually arrived before touching anything) AND on IRN
  // Documents Upload, not gated to either tab specifically.
  useEffect(() => {
    jobsApi
      .getPrealert(jobId)
      .then(setPrealert)
      .catch(() => setPrealert({ available: false }));
  }, [jobId]);

  async function handleIrnUpload() {
    if (!irnLabel.trim() || irnFiles.length === 0) return;
    setIrnUploading(true);
    setIrnError(null);
    try {
      const doc = await jobsApi.uploadSupportingDocuments(jobId, irnLabel.trim(), irnFiles);
      setSupportingDocs((prev) => [...prev, doc]);
      setIrnLabel("");
      setIrnFiles([]);
      const j = await jobsApi.getJob(jobId);
      setJob(j);
    } catch {
      setIrnError("Could not upload that document. Try again.");
    } finally {
      setIrnUploading(false);
    }
  }

  async function handleIrnDelete(docId: string) {
    try {
      await jobsApi.deleteSupportingDocument(jobId, docId);
      setSupportingDocs((prev) => prev.filter((d) => d.id !== docId));
    } catch {
      setIrnError("Could not remove that document. Try again.");
    }
  }

  async function handleIrnSkip() {
    setIrnSkipping(true);
    setIrnError(null);
    try {
      await jobsApi.skipIrnDocuments(jobId);
      const j = await jobsApi.getJob(jobId);
      setJob(j);
    } catch {
      setIrnError("Could not mark this stage complete. Try again.");
    } finally {
      setIrnSkipping(false);
    }
  }

  async function handleIrnApprove() {
    setIrnApproving(true);
    setIrnError(null);
    try {
      await jobsApi.approveIrnDocuments(jobId);
      const j = await jobsApi.getJob(jobId);
      setJob(j);
    } catch {
      setIrnError("Could not mark this stage complete. Try again.");
    } finally {
      setIrnApproving(false);
    }
  }

  async function openSupportingDocumentFile(docId: string, storedAs: string, name: string) {
    try {
      const url = await jobsApi.supportingDocumentFileUrl(jobId, docId, storedAs);
      window.open(url, "_blank", "noopener");
    } catch {
      setIrnError(`Could not open ${name}.`);
    }
  }

  async function openPrealertOriginal() {
    try {
      const url = await jobsApi.prealertOriginalUrl(jobId);
      window.open(url, "_blank", "noopener");
    } catch {
      setIrnError("Could not open the original email.");
    }
  }

  async function openPrealertAttachment(storedAs: string, name: string) {
    try {
      const url = await jobsApi.prealertAttachmentUrl(jobId, storedAs);
      window.open(url, "_blank", "noopener");
    } catch {
      setIrnError(`Could not open ${name}.`);
    }
  }

  // Poll only while it is actually running, and stop the moment it is not: an idle job page
  // must not sit there asking the server for a screenshot every second forever.
  useEffect(() => {
    // NO JOB YET. This runs on the very first render, before the job has loaded - so there is
    // nothing to ask about and, more to the point, nothing to take an id from. Asking anyway
    // threw on `job.id` and took the whole page down to a blank screen. TypeScript did not
    // catch it because the call said `job!.id`: the `!` promises the compiler that job is not
    // null, inside a branch entered precisely because it might be.
    if (!job) {
      setLive(null);
      return;
    }
    if (job.status !== "processing") {
      setLive(null);
      // Not running: ask ONCE for how far it got, and do not poll. The answer comes from the
      // log the run saved, so it is as true tomorrow as it is now.
      let dropped = false;
      jobsApi
        .jobLive(job.id)
        .then((f) => {
          if (!dropped) setProgress(f.progress ?? null);
        })
        .catch(() => {
          /* no progress to show is not an error worth a banner */
        });
      return () => {
        dropped = true;
      };
    }
    // Taken once, here, where the guards above have already proved there IS a job. Nothing
    // below needs a `!` to promise the compiler something the code has not established - which
    // is exactly the promise that put a blank page in front of the operator.
    const runningJobId = job.id;
    let stop = false;
    let timer: ReturnType<typeof setTimeout>;
    async function tick() {
      try {
        const f = await jobsApi.jobLive(runningJobId);
        if (stop) return;
        setLive(f);
        setProgress(f.progress ?? null);
        if (!f.live) {
          // the run has finished - pull the job again so its outcome replaces the live view
          load();
          return;
        }
      } catch {
        /* a missed frame is not worth showing an error for; the next one will do */
      }
      if (!stop) timer = setTimeout(tick, 1500);
    }
    tick();
    return () => {
      stop = true;
      clearTimeout(timer);
    };
  }, [job?.id, job?.status]);

  // Page-by-page OCR progress for a job a single-template mailbox just created, before any
  // document has a real file in it yet - see jobsApi.jobPullProgress. Stops the moment any
  // slot gets filled (classification has resolved it one way or another) or the job reaches
  // a settled status - from there on the job's own stage/status already says what's happening.
  const hasAnyUploadedDoc = job?.documents.some((d) => d.is_uploaded) ?? false;
  useEffect(() => {
    if (!job) {
      setPullProgress(null);
      return;
    }
    const settled = job.status === "completed" || job.status === "failed"
      || job.status === "possible_duplicate";
    if (settled || hasAnyUploadedDoc) {
      setPullProgress(null);
      return;
    }
    const watchedJobId = job.id;
    let stop = false;
    let timer: ReturnType<typeof setTimeout>;
    async function tick() {
      try {
        const p = await jobsApi.jobPullProgress(watchedJobId);
        if (stop) return;
        setPullProgress(p.active ? p : null);
      } catch {
        /* a missed frame is not worth showing an error for; the next one will do */
      }
      if (!stop) timer = setTimeout(tick, 2000);
    }
    tick();
    return () => {
      stop = true;
      clearTimeout(timer);
    };
  }, [job?.id, job?.status, hasAnyUploadedDoc]);

  // While extracting: which phase it is in and how far, every 2 s (jobsApi.jobExtractionProgress).
  useEffect(() => {
    if (!job || job.status !== "extracting") {
      setExtractProgress(null);
      return;
    }
    const watchedJobId = job.id;
    let stop = false;
    let timer: ReturnType<typeof setTimeout>;
    async function tick() {
      try {
        const p = await jobsApi.jobExtractionProgress(watchedJobId);
        if (stop) return;
        setExtractProgress(p.active ? p : null);
      } catch {
        /* a missed frame is not worth an error; the next one will do */
      }
      if (!stop) timer = setTimeout(tick, 2000);
    }
    tick();
    return () => {
      stop = true;
      clearTimeout(timer);
    };
  }, [job?.id, job?.status]);

  // Extraction now starts on its own — the moment every slot is filled, or on a manual
  // (Re-run) press — and runs in the background, so there is nothing here to watch a live
  // feed for. Just keep reloading the job until its status moves off "extracting" and the
  // "AI Processing" badge gives way to whatever the extraction actually decided.
  useEffect(() => {
    if (!job || job.status !== "extracting") return;
    const jobId2 = job.id;
    let stop = false;
    let timer: ReturnType<typeof setTimeout>;
    async function tick() {
      try {
        const j = await jobsApi.getJob(jobId2);
        if (stop) return;
        setJob(j);
        if (j.status === "extracting") timer = setTimeout(tick, 1500);
      } catch {
        if (!stop) timer = setTimeout(tick, 1500);
      }
    }
    timer = setTimeout(tick, 1500);
    return () => {
      stop = true;
      clearTimeout(timer);
    };
  }, [job?.id, job?.status]);

  /**
   * Upload one or more files into a slot. A shipment covered by three invoices is three
   * files in the Invoice slot, so the picker takes several at once and they are sent one
   * after another — each response carries the whole job back, and sending them in parallel
   * would let the last reply win and hide the others.
   */
  async function handleUpload(
    templateDocumentId: string,
    picked: File | null | undefined | FileList,
  ) {
    const files = !picked ? [] : picked instanceof File ? [picked] : Array.from(picked);
    if (!files.length) return;
    // Word/Excel are accepted here too (converted to PDF server-side - see office_convert) -
    // a multi-sheet Excel workbook still gets rejected, but only once the server tries to
    // convert it and finds more than one sheet, since there's no way to tell sheet count from
    // the file alone on this side.
    if (files.some((f) => !/\.(pdf|png|jpe?g|docx?|xlsx?)$/i.test(f.name))) {
      setError("Only PDF, PNG, JPG, Word, or Excel files are allowed.");
      return;
    }
    setError(null);
    setUploadingId(templateDocumentId);
    try {
      for (const f of files) {
        setJob(await jobsApi.uploadJobDocument(jobId, templateDocumentId, f));
      }
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Upload failed.");
    } finally {
      setUploadingId(null);
    }
  }

  async function handleRemoveFile(jobDocumentId: string) {
    setError(null);
    setUploadingId(jobDocumentId);
    try {
      setJob(await jobsApi.deleteJobDocumentFile(jobId, jobDocumentId, true));
      // Its pages were parked, not destroyed - show them on the pile straight away.
      await refreshUnclassifiedPages();
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Could not remove that file.");
    } finally {
      setUploadingId(null);
    }
  }

  /** "Copy and send to X" — the document stays where it is AND a fresh, independent copy is
   *  extracted into the other slot too. For a page that genuinely is two documents at once
   *  (a combined BL/Freight sheet, say). */
  async function handleCopyDocumentToSlot(jobDocumentId: string, targetTemplateDocumentId: string) {
    setError(null);
    setDocActionBusyId(jobDocumentId);
    try {
      setJob(await jobsApi.copyJobDocumentToSlot(jobId, jobDocumentId, targetTemplateDocumentId));
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Could not copy that document.");
    } finally {
      setDocActionBusyId(null);
    }
  }

  /** "Move to X" — the same copy, immediately followed by removing the original from its old
   *  slot (the existing Remove button's own call). Also what dragging a placed document onto a
   *  different slot does. */
  async function handleMoveDocumentToSlot(jobDocumentId: string, targetTemplateDocumentId: string) {
    setError(null);
    setDocActionBusyId(jobDocumentId);
    try {
      await jobsApi.copyJobDocumentToSlot(jobId, jobDocumentId, targetTemplateDocumentId);
      setJob(await jobsApi.deleteJobDocumentFile(jobId, jobDocumentId));
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Could not move that document.");
    } finally {
      setDocActionBusyId(null);
    }
  }

  /** ONE page of a multi-page document, copied into another slot as its own single-page
   *  document — the source document (every page of it) is left exactly as it was. */
  async function handleCopyDocumentPageToSlot(
    jobDocumentId: string,
    pageNumber: number,
    targetTemplateDocumentId: string,
  ) {
    setError(null);
    setDocActionBusyId(jobDocumentId);
    try {
      setJob(await jobsApi.copyJobDocumentPageToSlot(jobId, jobDocumentId, pageNumber, targetTemplateDocumentId));
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Could not copy that page.");
    } finally {
      setDocActionBusyId(null);
    }
  }

  /** "Delete page N" — cutting a page out without sending it anywhere first.
   *
   *  For a page that belongs in no slot at all: a blank scan, a duplicate the sender
   *  included twice, a carrier's terms page the filter did not catch. The same cut "Move
   *  page" already performs as its second half, just without the copy. */
  async function handleDeleteDocumentPage(jobDocumentId: string, pageNumber: number) {
    setError(null);
    setDocActionBusyId(jobDocumentId);
    try {
      setJob(await jobsApi.deleteJobDocumentPage(jobId, jobDocumentId, pageNumber, true));
      // Parked, not destroyed - show it on the pile straight away.
      await refreshUnclassifiedPages();
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Could not delete that page.");
    } finally {
      setDocActionBusyId(null);
    }
  }

  /** "Move page N to X" — the same per-page copy, immediately followed by cutting that page
   *  out of the source document (rebuilt from its remaining pages, or removed outright if it
   *  was the only one left). */
  async function handleMoveDocumentPageToSlot(
    jobDocumentId: string,
    pageNumber: number,
    targetTemplateDocumentId: string,
  ) {
    setError(null);
    setDocActionBusyId(jobDocumentId);
    try {
      await jobsApi.copyJobDocumentPageToSlot(jobId, jobDocumentId, pageNumber, targetTemplateDocumentId);
      setJob(await jobsApi.deleteJobDocumentPage(jobId, jobDocumentId, pageNumber));
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Could not move that page.");
    } finally {
      setDocActionBusyId(null);
    }
  }

  /** Dropping a whole document directly ONTO an already-placed document (as opposed to onto
   *  the slot's general area) means "this belongs WITH that one" - merges its pages onto the
   *  end of the target, then (since dragging is always a move, same as handleMoveDocumentToSlot)
   *  removes the source outright. */
  async function handleMergeDocumentIntoDocument(sourceJobDocumentId: string, targetJobDocumentId: string) {
    setError(null);
    setDocActionBusyId(sourceJobDocumentId);
    try {
      await jobsApi.mergeJobDocumentIntoDocument(jobId, targetJobDocumentId, sourceJobDocumentId);
      setJob(await jobsApi.deleteJobDocumentFile(jobId, sourceJobDocumentId));
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Could not merge that document.");
    } finally {
      setDocActionBusyId(null);
    }
  }

  /** The "..." menu's own "merge into X" choice (as opposed to dragging) - keeps the source
   *  untouched (a copy-style merge) when `isMove` is false, or removes it afterward when true. */
  async function handleMergeDocumentIntoDocumentFromMenu(
    sourceJobDocumentId: string,
    targetJobDocumentId: string,
    isMove: boolean,
  ) {
    setError(null);
    setDocActionBusyId(sourceJobDocumentId);
    try {
      const updated = await jobsApi.mergeJobDocumentIntoDocument(jobId, targetJobDocumentId, sourceJobDocumentId);
      setJob(isMove ? await jobsApi.deleteJobDocumentFile(jobId, sourceJobDocumentId) : updated);
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Could not merge that document.");
    } finally {
      setDocActionBusyId(null);
    }
  }

  /** The single-page version of handleMergeDocumentIntoDocumentFromMenu - merges ONE page into
   *  an already-placed document instead of sending it in as its own new entry. */
  async function handleMergeDocumentPageIntoDocument(
    sourceJobDocumentId: string,
    pageNumber: number,
    targetJobDocumentId: string,
    isMove: boolean,
  ) {
    setError(null);
    setDocActionBusyId(sourceJobDocumentId);
    try {
      const updated = await jobsApi.mergeJobDocumentPageIntoDocument(
        jobId, targetJobDocumentId, sourceJobDocumentId, pageNumber,
      );
      setJob(isMove ? await jobsApi.deleteJobDocumentPage(jobId, sourceJobDocumentId, pageNumber) : updated);
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Could not merge that page.");
    } finally {
      setDocActionBusyId(null);
    }
  }

  async function handleSmartUpload(fileList: FileList | null | undefined) {
    if (!fileList || fileList.length === 0) return;
    setSmartBusy(true);
    setError(null);
    setSmartResult(null);
    const files = Array.from(fileList);
    try {
      let zip: { password?: string; remember?: boolean; skipLocked?: boolean } | undefined;
      // A password-protected zip that no saved password opens: the server says so (409) before
      // reading anything - ask for the password and send the same files again.
      for (let attempt = 0; ; attempt++) {
        try {
          const res = await jobsApi.smartUpload(jobId, files, zip);
          setJob(res.detail);
          setSmartResult(res.results);
          await refreshUnclassifiedPages();
          break;
        } catch (err) {
          const detail = axios.isAxiosError(err) ? err.response?.data?.detail : null;
          if (!(axios.isAxiosError(err) && err.response?.status === 409 && detail?.code === "zip_password_needed") || attempt >= 5) throw err;
          const names = (detail.locked ?? []).map((l: { path: string }) => l.path.split("/").slice(-2).join(" / ")).join("\n");
          const pw = window.prompt(`${detail.message}\n\n${names}\n\nEnter the zip password (Cancel to read the upload without it):`);
          if (pw && pw.trim()) {
            zip = { password: pw.trim(), remember: window.confirm("Remember this password for this customer?") };
          } else if (window.confirm("Read the upload without the password-protected zip(s)?")) {
            zip = { skipLocked: true };
          } else {
            break;
          }
        }
      }
    } catch (err) {
      if (axios.isAxiosError(err)) {
        const d = err.response?.data?.detail;
        setError(typeof d === "string" ? d : d?.message ?? "Smart upload failed.");
      }
    } finally {
      setSmartBusy(false);
    }
  }

  /** Super Admin only - wipes this job's documents and field values, then re-classifies its
   *  own already-uploaded files from scratch (see reclassify_documents in jobs.py). Destructive
   *  on purpose: confirmed before running, same as every other irreversible action on this page. */
  async function handleReclassifyDocuments() {
    if (!window.confirm(
      "This replaces every document on this job with a fresh classification of the same "
      + "files, and clears every field value and correction already saved. This cannot be "
      + "undone. Continue?",
    )) {
      return;
    }
    setReclassifyBusy(true);
    setError(null);
    setReclassifyNote(null);
    setSmartResult(null);
    try {
      const res = await jobsApi.reclassifyDocuments(jobId);
      setJob(res.detail);
      setSmartResult(res.results);
      await refreshUnclassifiedPages();
    } catch (err) {
      // Reclassify re-reads AND re-extracts every document on the job - minutes of work on a
      // job with many pages, well past the 60 seconds nginx gives a single request. The
      // connection is cut long before the work stops, and this used to report that as
      // "Reclassify failed." while the job was in fact being rebuilt successfully - so the
      // operator pressed it again, on a job already half way through.
      //
      // A cut connection tells us nothing about the outcome, so do not claim one. Re-read the
      // job: the run sets it to "extracting", which the poll above already follows to
      // completion and the "AI Processing…" badge already shows.
      const connectionCut =
        axios.isAxiosError(err) &&
        (!err.response || err.code === "ECONNABORTED" ||
          [502, 503, 504].includes(err.response.status));
      if (connectionCut) {
        setReclassifyNote(
          "Still re-classifying — this takes a few minutes on a job with many pages. " +
            "It is running on the server and will finish on its own; this page updates as it goes. " +
            "Pressing the button again would start it over.",
        );
        // Re-read QUIETLY. Not load(): its own catch sets "Failed to load the job.", and a
        // read that fails here says no more about the outcome than the cut connection did -
        // the server may simply be mid-rebuild. Printing that in red directly above a note
        // saying the work is fine is the worst of both, and it happened on the first run.
        for (let attempt = 0; attempt < 3; attempt += 1) {
          try {
            setJob(await jobsApi.getJob(jobId));
            break;
          } catch {
            await new Promise((resolve) => setTimeout(resolve, 2000));
          }
        }
        try {
          await refreshUnclassifiedPages();
        } catch {
          /* the note above already says where to look */
        }
      } else if (axios.isAxiosError(err)) {
        setError(err.response?.data?.detail ?? "Reclassify failed.");
      }
    } finally {
      setReclassifyBusy(false);
    }
  }

  /** `jobDocumentId` re-reads only that one document - the Extract button on its own card,
   *  for when only that file changed. Fields that span documents are still recomputed, so
   *  nothing downstream is left pointing at content that moved. */
  async function runExtract(jobDocumentId?: string) {
    // The request now returns as soon as extraction has STARTED, not once it is done — the job
    // comes back with status "extracting", and the poll effect above takes it from there. Move
    // to Data Extraction so the operator lands where the "AI Processing" progress actually
    // shows, rather than staying on Document Capture wondering if the press did anything.
    setExtracting(true);
    setError(null);
    try {
      const j = await jobsApi.extractJob(jobId, jobDocumentId);
      setJob(j);
      setActiveTab("extraction");
      // A fresh read means a fresh review of everything downstream too. The backend already
      // clears the document/validation approvals this depends on; IRN Processing's own
      // "Approved" state lives only here in the browser, so nothing else would ever clear it
      // — without this, a job re-run after already reaching IRN Processing kept showing it as
      // approved, letting the operator skip straight to Final Submit without pressing it again.
      setIrnApproved(false);
      setActiveFileId(null);
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Extraction failed.");
    } finally {
      setExtracting(false);
    }
  }

  async function decideVerification(linkId: string, accept: boolean) {
    setError(null);
    try {
      setJob(await jobsApi.setVerificationDecision(jobId, linkId, accept));
    } catch {
      setError("Could not update that check.");
    }
  }

  async function checkRuling(answer?: string) {
    setRulingBusy(true);
    setError(null);
    try {
      const res = await jobsApi.evaluateRuling(jobId, answer);
      setRuling(res);
      if (!res.needs_input) setRulingAnswer("");
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Could not evaluate the ruling.");
    } finally {
      setRulingBusy(false);
    }
  }

  /** Clear this job's failed run and stand it ready to enter again. Nothing is lost.
   *
   *  This used to restart from the first stage - deleting every extracted value and every
   *  verification approval - so correcting one rejected field and pressing it threw away all
   *  the other work. No confirmation is asked for any more, because there is nothing to lose:
   *  the values stay exactly as they are and the job simply becomes runnable again. It lands
   *  on ERP Entry, which is where the operator was working.
   */
  async function rerunJob() {
    setRerunning(true);
    setError(null);
    try {
      const j = await jobsApi.rerunJob(jobId);
      setJob(j);
      setActiveTab("submission");
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Could not make the job ready to run.");
    } finally {
      setRerunning(false);
    }
  }

  /** The real ERP run has started on the server (gk2_status preparing_erp / entering_erp).
   *  It runs in the background there and takes minutes, so the user is told so and moved to
   *  the dashboard instead of being held on a "Running the ERP entry..." screen; the
   *  notification bell reports "Submitted to ERP" or "Failed to submit to ERP" when it ends. */
  function isErpRunning(j: JobDetail): boolean {
    return j.gk2_status === "preparing_erp" || j.gk2_status === "entering_erp";
  }
  function leaveWhileErpRuns() {
    setErpLeaveIn(ERP_LEAVE_SECONDS);
  }

  /** GK1 (operator) presses "Final Submit for Approval" — normally hands the job to GK2's own
   *  queue (gk2_status "pending"). When this tenant has turned GK2 review off for this job's
   *  shipment type, the server instead runs the real ERP submission right away (gk2_skipped),
   *  and the user is moved to the dashboard while it runs (see leaveWhileErpRuns). */
  /** Final Submit as GK1 presses it: unanswered required fields are asked one at a time first
   *  (instead of naming them in a banner), then the job is submitted. Used by the page button
   *  and by the ERP Excel editor's Submit. */
  function startFinalSubmit() {
    if (fixQueue.length > 0) {
      setFixAt(0);
      setFixDraft(fixQueue[0].fv.corrected_value ?? fixQueue[0].fv.value ?? "");
      setFixError(null);
      setFixOpen(true);
      return;
    }
    submitForGk2Approval();
  }

  async function submitForGk2Approval() {
    setGk2Busy(true);
    setError(null);
    try {
      const fresh = await jobsApi.submitForGk2Approval(jobId);
      setJob(fresh);
      if (fresh.gk2_skipped && isErpRunning(fresh)) leaveWhileErpRuns();
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Could not submit this for GK2 approval.");
    } finally {
      setGk2Busy(false);
    }
  }

  /** GK2 presses "Final Approve & Proceed" — the server moves the job to "preparing_erp"
   *  ("AI - Preparing for ERP") right away, builds the import workbook, then to "entering_erp"
   *  ("ERP Entry Process Started") once it actually starts replaying the ERP script for real -
   *  a real browser run (login, ~30 recorded steps, upload, submit) that can take well over a
   *  minute. That runs in the background on the server, so GK2 is moved to the dashboard
   *  while it does (see leaveWhileErpRuns). An approval that parks the job for IRN signing
   *  instead does not start the ERP, and stays on this screen. */
  /** Retry & Proceed, once there is nothing left to ask the operator. */
  async function runGk2Approve() {
    setGk2Busy(true);
    setError(null);
    try {
      const fresh = await jobsApi.gk2Approve(jobId);
      setJob(fresh);
      if (isErpRunning(fresh)) leaveWhileErpRuns();
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Could not record the GK2 approval.");
    } finally {
      setGk2Busy(false);
    }
  }

  /** Retry & Proceed.
   *
   *  A job sent to the ERP automatically never passed the operator gate - auto submission
   *  skips it - so a failure is the FIRST time anyone is asked to confirm its "ask the
   *  operator" fields. Pressing Retry answered that with a red refusal from the server
   *  listing six fields, every one of them already filled in by the reading, and no way to
   *  confirm them from this screen: the bulk confirm was only ever offered by goNext, which
   *  also wants every document approved first - something an auto job has never done either.
   *
   *  So the same confirm is offered here, and only when every one of those fields already
   *  carries a value. Nothing is rubber-stamped into existence: a field that is genuinely
   *  blank still blocks, exactly as before.
   */
  /** Resubmit to ERP: this job is already ERP job N - send its Excel (the edited copy when there
   *  is one) into that same ERP job again. Overwrites what the ERP job holds, so it asks first. */
  async function runErpResubmit() {
    const no = job?.erp_resubmit_job_no;
    if (!no) return;
    if (!window.confirm(`Resubmit this job into ERP job ${no}?\n\nWhat ERP job ${no} holds now is replaced by `
      + "this job's current Excel, and a new checklist is made.")) return;
    setGk2Busy(true);
    setError(null);
    try {
      const fresh = await jobsApi.erpResubmit(jobId);
      setJob(fresh);
      if (isErpRunning(fresh)) leaveWhileErpRuns();
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? "Could not resubmit to the ERP.");
    } finally {
      setGk2Busy(false);
    }
  }

  async function gk2ApproveAndProceed() {
    if (unconfirmedButFilled) {
      setApproveThenRetry(true);
      setApproveOpen(true);
      return;
    }
    await runGk2Approve();
  }

  /** "Download as Excel" — GK1's Final Submit for Approval and GK2's Final Approve & Proceed
   *  both offer this for an Excel-entry job: the same workbook the real submission builds,
   *  rebuilt fresh from the job's current data every time it's pressed. */
  /** What the ERP Excel editor's Submit does - exactly what this page's own button would. */
  function erpExcelSubmit(j: JobDetail): ErpExcelSubmit | null {
    if (readOnly) return null;
    if (j.erp_status === "ok" && j.erp_resubmit_job_no) {
      return { label: `Resubmit to ERP job ${j.erp_resubmit_job_no}`, disabled: gk2Busy, run: runErpResubmit };
    }
    if (user?.role === "gk2") {
      const canAct = j.gk2_status === "pending" || j.gk2_status === "failed";
      return { label: j.gk2_status === "failed" ? "Retry & submit to ERP" : "Approve & submit to ERP",
        disabled: !canAct || gk2Busy, hint: canAct ? undefined : "Nothing for GK2 to approve on this job yet.",
        run: gk2ApproveAndProceed };
    }
    if (j.gk2_status === "failed") {
      return { label: "Retry & submit to ERP", disabled: gk2Busy, run: gk2ApproveAndProceed };
    }
    if (j.gk2_status != null) return null;
    const notReady = j.status !== "extracted" || !j.validation_approved;
    return {
      label: j.gk2_required === false ? "Submit to ERP" : "Submit for Approval",
      disabled: notReady || gk2Busy,
      hint: notReady ? "Submit is available once the job's review steps are complete." : undefined,
      run: startFinalSubmit,
    };
  }

  async function resetEditedExcel() {
    if (!window.confirm("Throw away the edited Excel and build it again from the job's data?")) return;
    try {
      await jobsApi.resetJobExcel(jobId);
      setJob(await jobsApi.getJob(jobId));
    } catch {
      window.alert("Could not reset the Excel.");
    }
  }

  async function downloadExcel() {
    setExcelBusy(true);
    setExcelError(null);
    try {
      const { url, filename } = await jobsApi.downloadJobExcelUrl(jobId);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      if (axios.isAxiosError(err)) {
        setExcelError(err.response?.data?.detail ?? "Could not build the Excel file for this job.");
      }
    } finally {
      setExcelBusy(false);
    }
  }

  /** Beside every document header on the IRN tab, once GK1 has chosen Approval for IRN (not
   *  Skip) - a placeholder for a feature still being designed ("later I will tell the
   *  concept"), so it is deliberately inert for now: no click handler, no backend call. Shown
   *  to GK1 (as soon as they choose Approval) and GK2 alike, since both read the same
   *  persisted job.irn_approval_requested rather than anything role-specific. When GK1 chose
   *  Skip instead, this same spot just says so - nothing to place a placeholder beside. */
  function renderIrnPlaceholder() {
    if (!job) return null;
    if (job.irn_approval_requested) {
      return (
        <div className="mt-1 flex items-center gap-2">
          <span className="text-xs text-slate-400">IRN: —</span>
          <Button variant="secondary" disabled className="!px-2 !py-1 !text-xs">
            Get DSC + IRN Number
          </Button>
        </div>
      );
    }
    if (job.irn_documents_done) {
      return <p className="mt-1 text-xs text-slate-400">Skipped</p>;
    }
    return null;
  }

  /** The original email this job was created from, if it was created from one at all - shown
   *  on both Document Capture (so an operator sees what actually arrived, before touching
   *  anything) and IRN Documents Upload. A job started any other way (a manual upload, an
   *  Excel entry) has no email to show automatically, so the IRN tab instead lists whatever
   *  was captured on Document Capture - same header either way, so this card is never a hidden
   *  inconsistency between what GK1 saw and what GK2 sees. */
  function renderPrealert() {
    return (
      <div className="rounded-lg border border-slate-200 p-4 dark:border-slate-700">
        <p className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
          Prealert
        </p>
        {prealert === null ? (
          <p className="mt-2 text-sm text-slate-400">Loading…</p>
        ) : !prealert.available ? (
          <div className="mt-2 space-y-3">
            <p className="text-sm text-slate-400">
              No original email is on file for this job.
            </p>
            {/* The documents already captured on Document Capture - for a job started by hand
                instead of arriving by email, these ARE the pre-alert documents, just uploaded
                directly rather than attached to a mail. Shown here too so GK1 and GK2 see them
                on the IRN tab without switching back to Document Capture to check. */}
            {docSlots.some((s) => s.files.some((f) => f.is_uploaded)) && (
              <div className="grid gap-3 sm:grid-cols-2">
                {docSlots.map(({ tdocId, name, doc_type, files }) => {
                  const uploaded = files.filter((f) => f.is_uploaded);
                  if (uploaded.length === 0) return null;
                  return (
                    <div key={tdocId}>
                      <p className="text-xs font-medium text-slate-600 dark:text-slate-300">
                        {name} <span className="text-slate-400">({doc_type})</span>
                      </p>
                      {uploaded.map((d) => (
                        <JobDocPreview key={d.id} jobId={jobId} docId={d.id} pages={d.page_count} updatedAt={d.updated_at} />
                      ))}
                      {renderIrnPlaceholder()}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        ) : (
          <div className="mt-2 space-y-2">
            <p className="text-sm text-slate-700 dark:text-slate-300">
              <span className="font-medium">{prealert.subject}</span>
              {prealert.sender ? ` — from ${prealert.sender}` : ""}
            </p>
            <div className="flex flex-wrap items-center gap-2">
              {prealert.has_original_eml && (
                <button
                  type="button"
                  onClick={openPrealertOriginal}
                  className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
                >
                  Download original email
                </button>
              )}
              {(prealert.attachments ?? []).map((a) => (
                <button
                  key={a.stored_as}
                  type="button"
                  onClick={() => openPrealertAttachment(a.stored_as, a.name)}
                  className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
                >
                  {/* Labelled by its own filename, the same way a document slot elsewhere on
                      this page shows "name (doc_type)" - an attachment carries no document
                      TYPE of its own (it hasn't been classified into a slot), so its original
                      filename is the label. */}
                  {a.name}
                </button>
              ))}
            </div>
          </div>
        )}
      </div>
    );
  }

  /** The last ERP entry failed and the job is still submittable — so the operator can correct
   *  the rejected value and re-run just the entry, without re-extracting the documents. */
  const entryFailed =
    !!job && job.status === "extracted" &&
    (job.erp_status === "failed" || job.erp_status === "error");
  /** "Completed" but the ERP's own job number was never actually captured - its capture step
   *  may simply have failed against a differently-laid-out page (see persist_run_outcome /
   *  _outer_status's "AI - ERP Submitted"). Not trustworthy as a real success, so - unlike a
   *  genuinely completed entry - still shown as retryable (backend enforces the same rule:
   *  see _put_back_on_entry). */
  const erpJobNoCapture = job?.erp_captured?.["ERP_Job_No"];
  const erpJobNo = (typeof erpJobNoCapture === "object" ? erpJobNoCapture?.value : "")?.trim();
  const completedWithoutJobNo = !!job && job.status === "completed" && !erpJobNo;
  /** Where a failed run actually stopped, persisted to disk by persist_run_outcome - unlike
   *  job.erp_screenshot (only ever present in the single response from the run that just
   *  fired), this survives a reload, re-opening the job later, and — the gap this fixes — the
   *  GK2/skip-GK2 "Retry & Proceed" flow's own result banner, which never merges a fresh
   *  job.erp_screenshot back into state the way Submit Entry's response does. */
  const erpFailureShotCapture = job?.erp_captured?.erp_failure_screenshot;
  const erpFailureShotFile =
    typeof erpFailureShotCapture === "object" ? erpFailureShotCapture?.file : null;
  /**
   * The document slots, each with every file uploaded into it. A slot holds as many files as
   * the shipment has — three invoices is three files under one "Invoice" heading, not three
   * headings — so the list is grouped rather than rendered flat.
   */
  const docSlots = useMemo(() => {
    const order: string[] = [];
    const by: Record<string, { tdocId: string; name: string; doc_type: string; required: boolean; files: JobDocument[] }> = {};
    for (const d of job?.documents ?? []) {
      if (!by[d.template_document_id]) {
        by[d.template_document_id] = {
          tdocId: d.template_document_id, name: d.name, doc_type: d.doc_type,
          required: d.is_required !== false, files: [],
        };
        order.push(d.template_document_id);
      }
      by[d.template_document_id].files.push(d);
    }
    for (const k of order) by[k].files.sort((a, b) => a.file_index - b.file_index);
    return order.map((k) => by[k]);
  }, [job?.documents]);
  // Every uploaded FILE, flat (a slot with three invoices is three of these) — the rail's own
  // checklist under "Required Details Review" needs one row per file, in the template's own
  // order, same as ExtractionReview shows them. Lifted up here (rather than left inside that
  // component) so the sidebar and the content pane share ONE "which file is open" state
  // instead of the sidebar being unable to drive what the content pane shows.
  const reviewFiles = useMemo(
    // ...plus a document with no file that the template lets be entered by hand.
    () => (job?.documents ?? []).filter((d) => d.is_uploaded || d.manual_entry),
    [job?.documents],
  );
  const [activeFileId, setActiveFileId] = useState<string | null>(null);
  // The boxes the ERP refused (ErpFixCard's Fix button): outlined in red on Required Details
  // Review until the operator moves on.
  const [erpFixIds, setErpFixIds] = useState<Set<string>>(new Set());
  // P4: what the ERP would refuse in the job's current values - re-checked after every save
  // (job.field_values changes), outlined in red on Review and listed above it.
  const [liveErpItems, setLiveErpItems] = useState<ErpHelpItem[]>([]);
  const liveCheckOn = !!job && !!job.excel_entry && job.status === "extracted";
  const fieldValuesRef = job?.field_values;
  useEffect(() => {
    if (!liveCheckOn) {
      setLiveErpItems([]);
      return;
    }
    let gone = false;
    const t = window.setTimeout(() => {
      getJobErpCheck(jobId)
        .then((r) => { if (!gone) setLiveErpItems(r.items ?? []); })
        .catch(() => { if (!gone) setLiveErpItems([]); });
    }, 600);
    return () => { gone = true; window.clearTimeout(t); };
  }, [jobId, liveCheckOn, fieldValuesRef]);
  const outlinedIds = useMemo(() => {
    const all = new Set(erpFixIds);
    for (const it of liveErpItems) for (const id of it.field_value_ids) all.add(id);
    return all;
  }, [erpFixIds, liveErpItems]);
  const fixErpItem = (item: ErpHelpItem) => {
    if (!job) return;
    const ids = item.field_value_ids;
    setErpFixIds(new Set(ids));
    const fv = job.field_values.find((f) => f.id === ids[0]);
    const doc = fv
      ? reviewFiles.find((d) => d.template_document_id === fv.template_document_id)
      : undefined;
    if (doc) setActiveFileId(doc.id);
    setActiveTab("extraction");
    // The document has to render before its box can be scrolled to.
    let tries = 0;
    const seek = () => {
      const el = ids.map((id) => document.getElementById(`field-${id}`)).find(Boolean);
      if (el) el.scrollIntoView({ behavior: "smooth", block: "center" });
      else if (tries++ < 10) window.setTimeout(seek, 150);
    };
    window.setTimeout(seek, 150);
  };
  // The sidebar's own last row, sat below every document — same list, same click-to-open
  // pattern, just showing the fields the system asks a person for (never called "Manual Data
  // Entry" out loud; that name is internal only, this is what the operator sees) instead of
  // one document's extracted values.
  const isAdditionalDetailsActive = activeFileId === ADDITIONAL_DETAILS_ID;
  // Product Table: a full-screen popup of the open document's products only - every product
  // a row, every product field a column - for correcting product data quickly. Opened from
  // the header, next to Print pages; drawn by ExtractionReview (see ProductTableView).
  const [productTableOpen, setProductTableOpen] = useState(false);
  const activeFile = isAdditionalDetailsActive
    ? undefined
    : reviewFiles.find((f) => f.id === activeFileId) ?? reviewFiles[0];
  // The product lines of the open document and every other invoice of its kind (not a
  // standalone table like Container Detail) - the header's Product Table button is offered only
  // when there is more than one.
  const activeProductCount = (() => {
    if (!activeFile || !job) return 0;
    const docs = new Set(
      reviewFiles.filter((f) => f.template_document_id === activeFile.template_document_id).map((f) => f.id),
    );
    const rows = new Set<string>();
    for (const fv of job.field_values) {
      if (fv.row_index != null && fv.mark_id && fv.job_document_id && docs.has(fv.job_document_id) && !fv.standalone_multi_value) {
        rows.add(`${fv.job_document_id}:${fv.row_index}`);
      }
    }
    return rows.size;
  })();
  // GK2 re-reviews every document independently, on its own column — never GK1's.
  const isFileApproved = (d: JobDocument) => (user?.role === "gk2" ? d.gk2_approved : d.approved);
  // Ready when every MANDATORY slot has at least one file — an optional one is never waited
  // on. Counting files instead of slots would keep the job waiting forever once an extra
  // invoice added a row of its own.
  const allUploaded =
    docSlots.length > 0 && docSlots.every((s) => !s.required || s.files.some((f) => f.is_uploaded));
  // Fields the Super Admin ticked "ask the operator": each must be explicitly confirmed
  // (a saved corrected value) before the ERP entry may run.
  const askFields = job?.field_values.filter((fv) => fv.ask_operator) ?? [];
  // A field the system worked out itself (a custom field, computed rather than read verbatim
  // off one document) used to render duplicated on whichever document tab happened to list it
  // in its own (often default-to-every-document) source_document_ids, framed as "worked out
  // from THIS document" even when it was not read from that document at all. It belongs once,
  // here under Additional Details, common to the whole job - see the same exclusion
  // ExtractionReview's own isSelfVerifyingLabel used to apply for these fields.
  const isSelfVerifyingLabel = (label: string) => {
    const l = label.toLowerCase();
    return l.includes("verification") || l.trim().endsWith("(calculated)");
  };
  const commonComputedFields =
    job?.field_values.filter(
      (fv) =>
        fv.origin === "computed" &&
        fv.row_index == null &&
        !isSelfVerifyingLabel(fv.label_name) &&
        !ALL_RELOCATED_FIELD_LABELS.has(fv.label_name) &&
        !HIDDEN_ADDITIONAL_DETAILS_LABELS.has(fv.label_name),
    ) ?? [];
  // What Manual Data Entry actually asks for. Reference-sheet fields are asked too — the CTH
  // and RITC are marked "ask the operator" so a part missing from the sheet gets typed — but
  // they have their own screen, Dump Data, which shows them and refuses to pass while one is
  // blank. Listing them here as well put the same box on two screens, and two editable copies
  // of one value is how an edit gets typed into the one nobody is reading.
  const manualFields = askFields.filter((fv) => fv.self_filled !== true);
  // Dropdown options for an Additional Details combobox field (COMBOBOX_REFERENCE_FIELD_LABELS)
  // - every value previously saved for this custom field, fetched once per custom_field_id.
  // Separate from ExtractionReview's own copy of this same idea (a different component further
  // down this file, for the Data Extraction tab's relocated fields) - this page has no access
  // to that one's state.
  const [comboReferenceOptions, setComboReferenceOptions] =
    useState<Record<string, jobsApi.CustomFieldReferenceOption[]>>({});
  // `job` is nullable at the top of this component - read once here (where it's already been
  // null-checked for everything above) rather than inside the effect below, where a closure
  // loses that narrowing and tsc rightly refuses to compile `job.field_values`.
  const jobFieldValues = job?.field_values ?? [];
  useEffect(() => {
    const toFetch = jobFieldValues.filter(
      (fv) =>
        (COMBOBOX_REFERENCE_FIELD_LABELS.has(fv.label_name) ||
          fv.label_name in DYNAMIC_REFERENCE_DROPDOWN_FILTER_BY) &&
        fv.custom_field_id &&
        !(fv.custom_field_id in comboReferenceOptions),
    );
    if (!toFetch.length) return;
    let cancelled = false;
    toFetch.forEach((fv) => {
      jobsApi
        .listCustomFieldReferenceOptions(jobId, fv.custom_field_id!)
        .then((options) => {
          if (cancelled) return;
          setComboReferenceOptions((prev) => ({ ...prev, [fv.custom_field_id!]: options }));
        })
        .catch(() => {
          if (!cancelled) setComboReferenceOptions((prev) => ({ ...prev, [fv.custom_field_id!]: [] }));
        });
    });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobFieldValues, jobId]);
  // ERP Quotation Address's own reference rows (see QUOTATION_ADDRESS_LABEL) - fetched once by
  // label rather than custom_field_id, and empty (not an error) on any template other than 4S
  // Logistics' Sea Import. Only fetched once branch_name actually appears on this job, so this
  // never fires an extra request on every other template.
  const hasBranchField = jobFieldValues.some((fv) => fv.label_name === "branch_name");
  const [quotationAddressOptions, setQuotationAddressOptions] =
    useState<jobsApi.CustomFieldReferenceOption[] | null>(null);
  useEffect(() => {
    if (!hasBranchField || quotationAddressOptions !== null) return;
    let cancelled = false;
    jobsApi.listCustomFieldReferenceOptionsByLabel(jobId, QUOTATION_ADDRESS_LABEL).then((options) => {
      if (!cancelled) setQuotationAddressOptions(options);
    });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hasBranchField, jobId, quotationAddressOptions]);
  // ERP Quotation Address previews off whatever is currently PICKED in ERP Quotation Name /
  // ERP Quotation Branch, before either is saved - the operator wants to see the address while
  // still choosing, not only after committing a value (ExtractedField's own saved
  // corrected_value only updates post-save). ExtractedField's onDraftChange reports every
  // keystroke/pick; these re-sync to the saved value whenever IT changes (mirrors
  // ExtractedField's own draft/current resync), so a different field's save elsewhere on the
  // job can never clobber an in-progress, not-yet-saved pick here.
  const savedErpEntryName = (
    jobFieldValues.find((fv) => fv.row_index == null && fv.label_name === "Erp Entry Name")
      ?.corrected_value ??
    jobFieldValues.find((fv) => fv.row_index == null && fv.label_name === "Erp Entry Name")
      ?.extracted_value ??
    ""
  ).trim();
  const savedBranchName = (
    jobFieldValues.find((fv) => fv.row_index == null && fv.label_name === "branch_name")
      ?.corrected_value ??
    jobFieldValues.find((fv) => fv.row_index == null && fv.label_name === "branch_name")
      ?.extracted_value ??
    ""
  ).trim();
  const [liveErpEntryName, setLiveErpEntryName] = useState(savedErpEntryName);
  const [liveBranchName, setLiveBranchName] = useState(savedBranchName);
  useEffect(() => setLiveErpEntryName(savedErpEntryName), [savedErpEntryName]);
  useEffect(() => setLiveBranchName(savedBranchName), [savedBranchName]);
  // insurance_percentage and insurance_amount are mutually exclusive - a checkbox picks which
  // ONE the operator fills in; the ERP import reads whichever one actually holds a value (each
  // maps to its own Excel column already), so the one being hidden is cleared the moment the
  // operator switches, rather than silently keeping a stale number alongside the one they
  // actually meant. Shared between the Additional Details card below and ExtractionReview's own
  // copy on the Custom document tab (same field, shown in both places already, same as
  // insurance_percentage alone always has been) - lifted up here so the two stay in sync rather
  // than drifting into two independent checkboxes.
  const insurancePercentageFv = jobFieldValues.find(
    (fv) => fv.row_index == null && fv.label_name === "insurance_percentage",
  );
  const insuranceAmountFv = jobFieldValues.find(
    (fv) => fv.row_index == null && fv.label_name === "insurance_amount",
  );
  // Tracks which of the two is active WITHOUT ever touching either field's own stored value -
  // an earlier version cleared the hidden field's corrected_value on every toggle instead, which
  // permanently destroyed insurance_percentage's hardcoded tenant default the first time anyone
  // switched to amount mode and back (found live on MAA/SI/03328/26-27 and JOB-470880: the
  // field read blank forever after, with no way for an operator to get the default back short
  // of retyping it from memory). A hidden_from_capture custom field (never shown, never part of
  // any Excel column) is the one thing both ExtractedField copies and the Excel/ERP export
  // (_category_condition's own sibling, entry_values_and_rows in jobs.py) can read the SAME
  // decision from - the backend blanks whichever Excel column is inactive at read time instead.
  const insuranceModeFv = jobFieldValues.find(
    (fv) => fv.row_index == null && fv.label_name === "insurance_mode",
  );
  // null = neither box checked yet. A rate that is already filled checks Rate (%) by itself (RD-0028,
  // 30 Dec 2026: insurance is not mandatory, and the pick only held the approval up) - nothing is saved,
  // the server reads "no choice" as the rate anyway. The person can still change it to Amount, and a
  // saved choice always wins. With no rate, both stay read-only until a choice is made.
  const [insuranceMode, setInsuranceModeState] = useState<"percentage" | "amount" | null>(null);
  useEffect(() => {
    if (insuranceModeFv) {
      const mode = (insuranceModeFv.corrected_value ?? insuranceModeFv.extracted_value ?? "").trim();
      const has = (fv?: JobFieldValue) => (fv?.corrected_value ?? fv?.extracted_value ?? "").trim() !== "";
      setInsuranceModeState(
        mode === "amount" ? "amount"
          : mode === "percentage" || (has(insurancePercentageFv) && !has(insuranceAmountFv)) ? "percentage"
          : null,
      );
      return;
    }
    // No insurance_mode field on this template (not yet backfilled, or an older template this
    // feature was never added to) - fall back to the old heuristic: a non-blank amount can only
    // mean it was deliberately set on an earlier visit, since amount is never pre-filled.
    const amt = (insuranceAmountFv?.corrected_value ?? insuranceAmountFv?.extracted_value ?? "").trim();
    if (amt) setInsuranceModeState("amount");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [insuranceModeFv?.corrected_value, insuranceModeFv?.extracted_value,
      insurancePercentageFv?.corrected_value, insurancePercentageFv?.extracted_value,
      insuranceAmountFv?.corrected_value, insuranceAmountFv?.extracted_value]);
  async function switchInsuranceMode(toAmount: boolean) {
    const mode = toAmount ? "amount" : "percentage";
    setInsuranceModeState(mode);
    try {
      if (insuranceModeFv) {
        await jobsApi.correctFieldValue(insuranceModeFv.id, mode);
      }
    } finally {
      await load();
    }
  }
  // Suggested starting value for a SUGGESTED_VALUE_KEYED_ON_LABEL field (e.g. Insurance Rate
  // (%), suggested off this job's own Consignee) - only ever a default, never forced; the
  // operator can still pick a different option or type a new one. Only fetched while the field
  // is still blank (current ?? "" empty) - once it has a real value, a later Consignee
  // correction must never silently overwrite what was already saved or confirmed.
  const [suggestedValues, setSuggestedValues] = useState<Record<string, string | null>>({});
  useEffect(() => {
    const toFetch = jobFieldValues.filter((fv) => {
      const keyedOn = SUGGESTED_VALUE_KEYED_ON_LABEL[fv.label_name];
      const current = fv.corrected_value ?? fv.extracted_value ?? "";
      return keyedOn && fv.custom_field_id && !current.trim() && !(fv.custom_field_id in suggestedValues);
    });
    if (!toFetch.length) return;
    let cancelled = false;
    toFetch.forEach((fv) => {
      jobsApi
        .suggestCustomFieldValue(jobId, fv.custom_field_id!, SUGGESTED_VALUE_KEYED_ON_LABEL[fv.label_name])
        .then((value) => {
          if (cancelled) return;
          setSuggestedValues((prev) => ({ ...prev, [fv.custom_field_id!]: value }));
        })
        .catch(() => {
          if (!cancelled) setSuggestedValues((prev) => ({ ...prev, [fv.custom_field_id!]: null }));
        });
    });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobFieldValues, jobId]);
  // Named sections for Additional Details - see ADDITIONAL_DETAILS_GROUPS. Computed and
  // manual-ask fields are pooled together here (an operator doesn't care which one worked a
  // value out); a field not listed in any group still renders, under a final "Other" section.
  const groupedAdditionalDetailsFields = (() => {
    // "ERP Importer Address / Branch Code" and "ERP Consignee Name" both relocated onto the
    // Invoice tab's own Party Details (see RELOCATED_FIELD_LABELS_BY_DOC_TYPE) but still
    // rendered a second time here, under "Other" - removed by request, scoped to exactly these
    // two labels. Every OTHER relocated manual-ask field (insurance_percentage included) keeps
    // showing here too, same as before - only these two were ever asked to be dropped from
    // this screen.
    // A field already shown on a document tab - moved there (display_document_id names one of
    // this job's documents) or placed in that tab's screen layout - is not shown again here
    // (4S, 2026-11-27: Sea Export's charges, moved to the INVOICE tab's Charges section, were
    // still repeated under Additional Details). A template that moves nothing is unaffected.
    const tabDocIds = new Set((job?.documents ?? []).map((d) => d.template_document_id));
    const placedRefs = new Set(
      Object.values(job?.screen_layouts ?? {}).flatMap((l) => (l?.sections ?? []).flatMap((s) => s.fields)),
    );
    // hidden_from_capture means "renders nowhere on this screen" everywhere else - an AI-filled
    // field hidden by a Super Admin (Sea Export's Note) still showed here until this.
    const shownOnATab = (fv: JobFieldValue) =>
      fv.hidden_from_capture === true ||
      // hidden by its show_if (not counted as "on a tab" - just never shown here either)
      !showIfMet(fv, job?.field_values ?? []) ||
      (fv.display_document_id != null && tabDocIds.has(fv.display_document_id)) ||
      placedRefs.has(screenLayoutRef(fv) ?? "");
    const pool = [
      ...commonComputedFields.filter((fv) => !shownOnATab(fv)),
      ...manualFields.filter(
        (fv) => fv.row_index == null && !DUPLICATED_ADDITIONAL_DETAILS_LABELS.has(fv.label_name) && !shownOnATab(fv),
      ),
    ];
    const byLabel = new Map(pool.map((fv) => [fv.label_name, fv] as const));
    const used = new Set<string>();
    const sections = ADDITIONAL_DETAILS_GROUPS.map(({ heading, labels }) => {
      const items = labels
        .map((label) => byLabel.get(label))
        .filter((fv): fv is JobFieldValue => !!fv);
      items.forEach((fv) => used.add(fv.label_name));
      return { heading, items };
    }).filter((section) => section.items.length > 0);
    const leftover = pool.filter((fv) => !used.has(fv.label_name));
    if (leftover.length) sections.push({ heading: "Other", items: leftover });
    return sections;
  })();
  // Only mandatory ones hold up Submit Entry. Optional ones are still asked for and still
  // highlighted, but a value the operator does not have yet must not block the entry.
  // A field with a value the system worked out itself needs no confirming. The CTH comes
  // from the customer's own reference sheet, which is more authoritative than anything an
  // operator would retype - and requiring a "correction" on it blocked Submit while the
  // screen plainly showed the value. Same rule as the server's gate, or the button and the
  // server disagree about whether the job can go.
  // A field is answered once the operator has saved a value on it. A self-filling field —
  // the CTH and RITC, looked up in the customer's own reference sheet — counts as answered
  // on its own value, because that sheet is more authoritative than anything retyped.
  //
  // Anything else keeps needing a confirmation even when it arrives pre-filled. That matters
  // for a standing value that changes: the duty notification numbers start filled in, and the
  // operator confirming them is the step that catches the year one of them rolls over. This
  // is the server's rule exactly — the two used to differ, and a pre-filled field would have
  // shown Submit as ready while the server refused it. (An OPTIONAL field — ask_operator_
  // required false — is exempt from needing an answer at all; see the two filters below. A
  // MANDATORY per-row field genuinely does require real content, not just a saved blank — the
  // backend's own per-row gate agrees, unlike its job-level one, because "line 7's duty notn.
  // is blank" cannot become "line 7's duty notn. is confirmed blank" the way a shipment-level
  // field can.)
  const answered = (fv: JobFieldValue) =>
    (fv.corrected_value ?? "").trim() !== "" ||
    ((fv.self_filled === true || (fv.id === insurancePercentageFv?.id && insuranceMode === "percentage"))
      && (fv.value ?? "").trim() !== "");
  // Insurance Rate (%) / Insurance Amount are a pair - only whichever one the operator picked
  // (InsuranceModeField) is ever meant to be filled in; the Submit Entry gate must not also
  // demand an answer for the untouched other half. Before a mode is picked at all, both still
  // count as pending (there is genuinely no value anywhere yet) - this only excludes the ONE
  // the operator has explicitly ruled out by picking the other.
  const insuranceOtherId = insuranceMode === "amount" ? insurancePercentageFv?.id
    : insuranceMode === "percentage" ? insuranceAmountFv?.id
    : undefined;
  // Same self_filled exclusion as manualFields/perRowAsks (see their own comments): a
  // self_filled candidate like "Dump CTH Number" lives on its own dedicated screen (Dump
  // Data / the CTH picker), which already enforces it correctly - without this, the "still
  // need an answer" banner and the bulk-confirm modal both wrongly demanded it even after the
  // operator had resolved it via the picker (JOB-8BA341).
  const askPending = askFields.filter(
    (fv) => fv.id !== insuranceOtherId && fv.self_filled !== true && !answered(fv) && fv.ask_operator_required !== false,
  );
  const manualPending = manualFields.filter(
    (fv) => fv.id !== insuranceOtherId && !answered(fv) && fv.ask_operator_required !== false,
  );
  // Fields asked once per LINE ITEM (the CTH on each product line). They must be shown
  // numbered and next to the product they belong to, or the operator cannot tell which
  // value goes with which row.
  const perRowAsks = useMemo(() => {
    const rows = new Map<number, { fv: JobFieldValue; context: string }[]>();
    (job?.field_values ?? []).forEach((fv) => {
      // Same exclusion as manualFields: the CTH and RITC live on Dump Data, and showing
      // them here as well is the same value in two places.
      if (!fv.ask_operator || fv.row_index == null || fv.self_filled === true) return;
      const arr = rows.get(fv.row_index) ?? [];
      arr.push({ fv, context: "" });
      rows.set(fv.row_index, arr);
    });
    // Label each line with something the operator recognises — the product description of
    // that same row, falling back to any other extracted value on it.
    const describe = (n: number) => {
      const onRow = (job?.field_values ?? []).filter((f) => f.row_index === n && !f.ask_operator);
      const desc = onRow.find((f) => /descri/i.test(f.label_name) && (f.value ?? "").trim());
      return (desc ?? onRow.find((f) => (f.value ?? "").trim()))?.value ?? "";
    };
    return [...rows.entries()]
      .sort((a, b) => a[0] - b[0])
      .map(([n, items]) => ({
        line: n,
        // Always the same order on every line. Unsorted, the six boxes appeared in whatever
        // order the values happened to come back in - a different order on each row, so the
        // eye had to re-read every label instead of running straight down a column.
        items: items
          .map((i) => i.fv)
          .sort((a, b) => a.label_name.localeCompare(b.label_name)),
        context: describe(n),
      }));
  }, [job]);
  // Everything still unanswered, as ONE list. Job-level fields first - they describe the whole
  // shipment - then the line items in row order, each carrying the product it belongs to so the
  // popup can say WHICH line it is asking about.
  const fixQueue = useMemo(() => {
    const out: { fv: JobFieldValue; where: string }[] = [];
    askFields.forEach((fv) => {
      // Insurance Rate (%) / Insurance Amount are a pair - only whichever one the operator
      // picked is ever meant to be filled in. Same exclusion as askPending/manualPending
      // above; this queue builds its own list straight from askFields and needs it too.
      if (fv.id === insuranceOtherId) return;
      // Same exclusion as manualFields/perRowAsks above, and for the same reason: a
      // self_filled field (CTH, RITC, "Dump CTH Number") lives on its own dedicated screen
      // (Dump Data / the CTH picker), which already enforces it correctly - including it here
      // too duplicates the box AND, for a per-row candidate like "Dump CTH Number" that only
      // ever feeds the real CTH field through the picker, wrongly demands a value in a box the
      // operator was never meant to fill in directly. Without this, every self_filled per-row
      // field leaked in here mislabeled as "This shipment" (job-level) instead of being
      // skipped - reported live on JOB-8BA341: "Dump CTH Number" asked for 11 times over, after
      // the operator had already resolved every line via "Document CTH".
      if (fv.self_filled === true) return;
      if (!answered(fv) && fv.ask_operator_required !== false) {
        out.push({ fv, where: "This shipment" });
      }
    });
    perRowAsks.forEach((row) => {
      row.items.forEach((fv) => {
        if (!answered(fv) && fv.ask_operator_required !== false) {
          out.push({
            fv,
            where: `Line ${row.line}${row.context ? ` — ${row.context}` : ""}`,
          });
        }
      });
    });
    return out;
    // insuranceOtherId has to be a real dependency, not just read from closure: insuranceMode
    // (which it's derived from) is set by a SEPARATE useEffect that only fires one render
    // AFTER job.field_values changes - so right after the operator picks a mode and the page
    // reloads, this memo would otherwise recompute once using the previous, not-yet-updated
    // insuranceMode, then never recompute again (nothing else changes job.field_values), stuck
    // demanding the other field forever. Found live on JOB-CF6A66: picking percentage and
    // saving it still asked for insurance_amount on every subsequent look at this exact queue.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job?.field_values, insuranceOtherId]);

  const unresolved = job?.verifications.filter((v) => v.status !== "match" && !v.accepted).length ?? 0;

  if (!job) {
    return (
      <AppShell title="Job" bare={popup}>{error ? <Alert>{error}</Alert> : <p className="text-sm text-slate-400">Loading…</p>}</AppShell>
    );
  }


  // Why this stage is not finished yet — null when it is. The wording is what the operator
  // is shown, so it names the actual thing to do rather than "incomplete".
  const blockedBecause = (key: TabKey): string | null => {
    switch (key) {
      case "capture": {
        const missing = docSlots.filter((s) => s.required && !s.files.some((f) => f.is_uploaded));
        if (missing.length) {
          return `Every mandatory document has to be uploaded first. Still missing: ${missing
            .map((s) => s.name)
            .join(", ")}.`;
        }
        return null;
      }
      case "extraction": {
        if (job.status === "draft" || job.status === "extracting") {
          return "The documents have not been read yet. Press Extract on Document Capture.";
        }
        const uploaded = job.documents.filter((d) => d.is_uploaded);
        // GK2 re-reviews every document independently — their own gk2_approved column,
        // never GK1's approved, so GK2 must press through this screen themselves too.
        const isGk2Tab = user?.role === "gk2";
        const unapproved = uploaded.filter((d) => !(isGk2Tab ? d.gk2_approved : d.approved));
        if (unapproved.length) {
          return `${unapproved.length} document${unapproved.length === 1 ? "" : "s"} still need${
            unapproved.length === 1 ? "s" : ""
          } ${isGk2Tab ? '"Approve & Proceed"' : "their review completed (Complete … Review)"}: ${unapproved.map((d) => d.name).join(", ")}.`;
        }
        // Formerly Dump Data's own gate: a part the reference sheet does not carry is left
        // blank on purpose rather than guessed — and a Bill of Entry cannot go without a CTH.
        // Blank is the one thing that holds this up; the rest of that section is a view.
        //
        // hidden_from_capture excluded: that field never renders anywhere on this screen (see
        // lookedUpByRow/DumpDataView's own identical exclusion), so blocking on it here would
        // ask for something the operator has no box to type into at all - a stage that can
        // never finish. It still computes and writes a value on every row exactly as normal;
        // it just never needs a human to confirm it.
        //
        // ask_operator_required === false excluded too: a self-filled field is mandatory by
        // default (a Bill of Entry cannot go without a CTH), but not every one genuinely is -
        // ContainerTypeCode only ever applies to an FCL shipment (blank on purpose for every
        // other shipment type, see run_extraction's own container-field blanking pass) and
        // must never hold up a job that has nothing to put there at all.
        //
        // A product-row (row_index != null) self_filled field that is only ever a CANDIDATE
        // feeding a picker pairing - e.g. "Dump CTH Number" feeding the real "CTH" field via
        // its own sync_field_ids - is excluded unless IT is the answer side of that pairing
        // (its own custom_field_id is someone else's sync target). Mirrors approveActive's own
        // identical answerFieldIds exclusion (see that comment for why): the candidate is
        // evidence and may genuinely be empty when the customer's sheet has no row for a part;
        // the answer field is the declaration and is what must not be blank. Reported live:
        // "Document CTH" correctly picked as the answer, CTH filled, yet the stage stayed
        // blocked on "Dump CTH Number" - a field nothing asked the operator to fill in.
        // row_index == null (job/document/container-level self_filled fields, e.g.
        // ContainerTypeCode) are untouched by this - same scope approveActive uses it in.
        const answerFieldIds = new Set<string>();
        for (const fv of job.field_values) {
          for (const id of fv.sync_field_ids ?? []) answerFieldIds.add(id);
        }
        const blank = job.field_values.filter(
          (fv) =>
            fv.self_filled === true &&
            !fv.hidden_from_capture &&
            fv.ask_operator_required !== false &&
            (fv.row_index == null || (fv.custom_field_id != null && answerFieldIds.has(fv.custom_field_id))) &&
            !(fv.value ?? "").trim(),
        );
        if (blank.length) {
          return `${blank.length} value(s) were not found on the reference sheet and need typing: ${[
            ...new Set(blank.map((f) => f.label_name)),
          ].join(", ")}.`;
        }
        // Formerly Manual Data Entry's own gate.
        if (manualPending.length) {
          return `${manualPending.length} field(s) still need an answer: ${manualPending
            .map((f) => f.label_name)
            .join(", ")}.`;
        }
        return null;
      }
      case "validation":
        // A single gate: the reviewer's own "Approved and Proceed" press — GK1's and GK2's
        // are two separate columns (validation_approved / gk2_validation_approved), so GK2
        // reviewing a job GK1 already approved still has to press it themselves. That press
        // now accepts the data as-is even over an open Mismatch/Review flag — the reviewer is
        // the one deciding it's fine to move on, not the system silently deciding for them -
        // so nothing here re-checks the cross-checks themselves, only whether that press
        // has happened yet.
        return (user?.role === "gk2" ? job.gk2_validation_approved : job.validation_approved)
          ? null
          : "Press \"Approved and Proceed\" once the data has been reviewed.";
      // GK1's IRN Documents Upload is real, persisted state - done once a supporting document
      // has been uploaded, or the stage explicitly skipped (it is optional). GK2's IRN
      // Processing still has nothing real behind it - its own dummy "Approve" press is the
      // one thing that finishes it.
      case "irn":
        if (user?.role === "gk2") {
          return irnApproved ? null : "Press \"Approve & Proceed\" to mark it complete.";
        }
        return job.irn_documents_done
          ? null
          : "Upload IRN documents, or skip, to mark this stage complete.";
      case "submission":
        return job.status === "completed" ? null : "The entry has not been submitted yet.";
    }
    return null;
  };

  // A stage counts as finished only when IT and everything BEFORE it is finished.
  //
  // Checking a stage alone made a brand-new job show Data Validation, Dump Data and Manual
  // Data Entry as complete before a single document had been uploaded: each asks "is anything
  // outstanding?", and on an empty job the answer is no — there are no cross-checks to fail,
  // no looked-up values to be blank and no questions to answer. An empty list of problems is
  // not the same as no problems; it means nothing has happened yet. The chain is what tells
  // them apart.
  const finishedThrough = (key: TabKey): boolean => {
    for (const step of steps) {
      if (blockedBecause(step.key)) return false;
      if (step.key === key) return true;
    }
    return true;
  };

  // When the job last actually moved. The newest history row whose stage matches where the
  // job is now; failing that, the newest row at all.
  const lastMoved = (() => {
    const rows = [...history].sort((a, b) => (a.at < b.at ? 1 : -1));
    const hit = rows.find((e) => e.stage && e.stage === job.stage) ?? rows[0];
    if (!hit) return null;
    const d = new Date(hit.at);
    return Number.isNaN(d.getTime())
      ? null
      : formatDateTime(d);
  })();

  const stageIndex = steps.findIndex((s) => s.key === activeTab);
  const nextStage = stageIndex >= 0 ? steps[stageIndex + 1] : undefined;

  // The "irn" step reads differently per role everywhere it is named on screen (the rail,
  // "Next: X", the blocker banner) - GK1's IRN Documents Upload vs GK2's unchanged IRN
  // Processing. One place for that instead of repeating the same ternary at each call site.
  const displayLabelFor = (key: TabKey): string =>
    key === "irn"
      ? user?.role === "gk2"
        ? "IRN Processing"
        : "IRN Documents Upload"
      : STEPS.find((s) => s.key === key)?.displayLabel ?? key;

  // Pre-filled but unconfirmed. Refusing to move on would be right if these were blank, but
  // they are not — the operator has read them and changed nothing, which IS an answer. So ask
  // for it once, rather than making them retype six values on every line to say "yes, fine".
  const unconfirmedButFilled =
    askPending.length > 0 && askPending.every((fv) => (fv.value ?? "").trim());

  const approveDuplicateNow = async () => {
    setDupBusy(true);
    setDupError(null);
    try {
      await jobsApi.approveDuplicate(jobId);
      await load();
    } catch {
      setDupError("Could not record the decision — try again.");
    } finally {
      setDupBusy(false);
    }
  };

  const deleteDuplicateNow = async () => {
    setDupBusy(true);
    setDupError(null);
    try {
      await jobsApi.deleteJob(jobId);
      if (popup) window.close();
      else navigate("/jobs");
    } catch {
      setDupError("Could not delete the job — try again.");
      setDupBusy(false);
    }
  };

  const approveValidationNow = async () => {
    setValidationApproving(true);
    try {
      await jobsApi.approveValidation(jobId);
      await load();
    } catch {
      setError("Could not record the approval — a cross-check may still be open.");
    } finally {
      setValidationApproving(false);
    }
  };

  const approveUnchanged = async () => {
    setApproving(true);
    try {
      // Confirming is saving the value that is already there — the same corrected_value the
      // submit gate looks for, so nothing downstream needs to know this happened in bulk.
      for (const fv of askPending) {
        await jobsApi.correctFieldValue(fv.id, (fv.value ?? "").trim());
      }
      await load();
      setApproveOpen(false);
      if (approveThenRetry) {
        setApproveThenRetry(false);
        await runGk2Approve();
        return;
      }
      if (nextStage) setActiveTab(nextStage.key);
    } catch {
      setError("Could not record the approval.");
    } finally {
      setApproving(false);
    }
  };

  // The FIRST unfinished stage at or before the one on screen. Jumping ahead in the rail is
  // allowed — looking is not gated — but moving forward from there was refusing with the
  // wrong reason: it complained about the stage you were on while the real blocker was one
  // you had skipped past, and never said which.
  const firstUnfinished = (): { key: TabKey; label: string; displayLabel: string; why: string } | null => {
    for (const step of steps) {
      const why = blockedBecause(step.key);
      if (why) return { key: step.key, label: step.label, displayLabel: step.displayLabel, why };
      if (step.key === activeTab) break;
    }
    return null;
  };

  const goNext = () => {
    const blocker = firstUnfinished();
    if (blocker) {
      // Formerly Manual Data Entry's own shortcut: a pre-filled-but-unconfirmed ask field
      // doesn't need retyping, just a bulk confirm — but only when THAT is actually what is
      // blocking "extraction" now, not an unapproved document or a still-blank reference-
      // sheet lookup, which need their own real fix rather than a rubber stamp.
      const uploaded = job.documents.filter((d) => d.is_uploaded);
      const isGk2Tab = user?.role === "gk2";
      const docsApproved = uploaded.every((d) => (isGk2Tab ? d.gk2_approved : d.approved));
      // Same answerFieldIds exclusion as blockedBecause's own "extraction" case - a product-row
      // candidate like "Dump CTH Number" must not count as a blank here either.
      const answerFieldIds = new Set<string>();
      for (const fv of job.field_values) {
        for (const id of fv.sync_field_ids ?? []) answerFieldIds.add(id);
      }
      const noSelfFilledBlanks = !job.field_values.some(
        (fv) =>
          fv.self_filled === true &&
          !fv.hidden_from_capture &&
          fv.ask_operator_required !== false &&
          (fv.row_index == null || (fv.custom_field_id != null && answerFieldIds.has(fv.custom_field_id))) &&
          !(fv.value ?? "").trim(),
      );
      if (blocker.key === "extraction" && docsApproved && noSelfFilledBlanks && unconfirmedButFilled) {
        setActiveTab("extraction");
        setApproveOpen(true);
        return;
      }
      setBlocker(blocker);
      return;
    }
    if (nextStage) {
      setActiveTab(nextStage.key);
      // Leave a trace in the history. Fire-and-forget: a job must never fail to advance
      // because the note about advancing could not be written.
      jobsApi
        .recordStage(jobId, nextStage.label)
        .then(() => jobsApi.jobHistory(jobId).then(setHistory))
        .catch(() => {
          /* the stage still moved */
        });
    }
  };

  // The job's stages belong in the app's REAL left rail, under Dashboard and Jobs — not in a
  // card floating in the content area beside it, which read as two competing navigations.
  const stageNav = (
    <div>
      {/* No top margin: this is now the whole rail, not a section under the app links. */}
      <h3 className="px-3 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
        Job Progress
      </h3>
      <ul className="mt-2 space-y-1">
        {steps.map((step, i) => {
          const n = i + 1;
          // Green ONLY when the stage is genuinely finished — itself AND everything before
          // it — and never for one with nothing behind it. Checked exactly the way Next
          // checks it, so the tick and the button cannot disagree.
          const done = step.built && finishedThrough(step.key);
          const current = activeTab === step.key;
          return (
            <li key={step.key}>
              <button
                type="button"
                aria-current={current ? "step" : undefined}
                onClick={() => setActiveTab(step.key)}
                className={`flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-sm font-medium transition-colors ${
                  current
                    ? "bg-brand-50 text-brand-700 dark:bg-brand-500/10 dark:text-brand-300"
                    : "text-slate-700 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-slate-50"
                }`}
              >
                <span
                  className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-full border text-[10px] font-semibold ${
                    done
                      ? "border-emerald-500 bg-emerald-500 text-white"
                      : current
                        ? "border-brand-600 bg-brand-600 text-white"
                        : "border-slate-300 bg-transparent text-slate-400 dark:border-slate-600"
                  }`}
                >
                  {done ? "✓" : n}
                </span>
                <span className="min-w-0 flex-1 truncate">
                  {step.key === "submission"
                    ? user?.role === "gk2"
                      ? "Final Approve & Proceed"
                      : job.gk2_status == null && job.gk2_required === false
                        ? "Final Submit"
                        : "Final Submit for Approval"
                    : displayLabelFor(step.key)}
                </span>
              </button>
              {/* Every uploaded document, one line each, nested under Required Details
                  Review instead of a row of tabs above the extracted values — pressing one
                  opens it on the right, and a document already approved gets its own tick
                  the moment it is, the same way the stage above it does. Shown only while
                  this step is the one open, so the rail stays short everywhere else. */}
              {step.key === "extraction" && current && (
                <ul className="ml-7 mt-1 space-y-0.5 border-l border-slate-200 pl-3 dark:border-slate-700">
                  {reviewFiles.map((f) => {
                    const approved = isFileApproved(f);
                    const isOpen = activeFile?.id === f.id;
                    // Serial number within its document type (Invoice 1, Invoice 2 ... of 57) -
                    // only when the type has more than one file, so a single Air Waybill stays plain.
                    const sameType = reviewFiles.filter((x) => x.name === f.name);
                    const serial = sameType.length > 1 ? sameType.indexOf(f) + 1 : null;
                    return (
                      <li key={f.id}>
                        <button
                          type="button"
                          onClick={() => setActiveFileId(f.id)}
                          className={`flex w-full items-center gap-1.5 rounded-lg px-2 py-1.5 text-left text-xs transition-colors ${
                            isOpen
                              ? "bg-brand-50 font-medium text-brand-700 dark:bg-brand-500/10 dark:text-brand-300"
                              : "text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-50"
                          }`}
                        >
                          <span
                            className={`flex h-3.5 w-3.5 shrink-0 items-center justify-center rounded-full border text-[8px] ${
                              approved
                                ? "border-emerald-500 bg-emerald-500 text-white"
                                : "border-slate-300 bg-transparent dark:border-slate-600"
                            }`}
                          >
                            {approved ? "✓" : ""}
                          </span>
                          <span className="min-w-0 flex-1 truncate" title={serial ? `${f.name} ${serial} of ${sameType.length}${f.original_name ? ` · ${f.original_name}` : ""}` : undefined}>
                            {f.name}
                            {serial ? <span className="ml-1 font-semibold tabular-nums">{serial}</span> : null}
                            {f.original_name ? <span className="opacity-60"> · {f.original_name}</span> : null}
                            {f.manual_entry ? <span className="opacity-60"> · enter by hand</span> : null}
                            {f.set_index ? <span className="opacity-60"> · set {f.set_index}</span> : null}
                          </span>
                        </button>
                      </li>
                    );
                  })}
                  <li>
                    <button
                      type="button"
                      onClick={() => setActiveFileId(ADDITIONAL_DETAILS_ID)}
                      className={`flex w-full items-center gap-1.5 rounded-lg px-2 py-1.5 text-left text-xs transition-colors ${
                        isAdditionalDetailsActive
                          ? "bg-brand-50 font-medium text-brand-700 dark:bg-brand-500/10 dark:text-brand-300"
                          : "text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-50"
                      }`}
                    >
                      <span
                        className={`flex h-3.5 w-3.5 shrink-0 items-center justify-center rounded-full border text-[8px] ${
                          manualPending.length === 0
                            ? "border-emerald-500 bg-emerald-500 text-white"
                            : "border-slate-300 bg-transparent dark:border-slate-600"
                        }`}
                      >
                        {manualPending.length === 0 ? "✓" : ""}
                      </span>
                      <span className="min-w-0 flex-1 truncate">Additional Details</span>
                    </button>
                  </li>
                </ul>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );

  // Support's Retry - the same endpoints the operator's buttons use; the server allows Support
  // only on a failed ERP entry / an extraction that did not finish.
  const supportCanRetryErp = isSupport && job.gk2_status === "failed";
  const supportCanRetryExtraction = isSupport && job.status === "draft" && (job.documents ?? []).some((d) => d.is_uploaded);
  async function supportRetry(what: "erp" | "extraction") {
    if (!job) return;
    const label = what === "erp" ? "ERP entry" : "extraction";
    if (!window.confirm(`Retry the ${label} for ${job.reference}?`)) return;
    setError(null);
    try {
      if (what === "erp") await jobsApi.gk2Approve(job.id);
      else await jobsApi.extractJob(job.id);
      await load();
    } catch (err) {
      if (axios.isAxiosError(err)) setError(err.response?.data?.detail ?? `Could not retry the ${label}.`);
    }
  }

  const markInErp = async () => {
    if (!window.confirm(`Is ${job.reference} already in the ERP? Cargora will not send it again.`)) return;
    setError(null);
    try {
      setJob(await jobsApi.markAlreadyInErp(jobId));
    } catch (err) {
      setError((axios.isAxiosError(err) && err.response?.data?.detail) || "Could not save this. Try again.");
    }
  };

  return (
    <AppShell
      bare={popup}
      title={`Job · ${job.reference}`}
      subtitle={
        <span className="flex items-center gap-2">
          {job.group_name}
          {job.mode && (
            <span className="inline-flex items-center gap-1 text-slate-500 dark:text-slate-400">
              <span aria-hidden="true">·</span>
              <ModeIcon mode={job.mode} />
              {job.mode}
            </span>
          )}
        </span>
      }
      sidebar={stageNav}
      actions={
        <div className="flex items-center gap-3">
          {activeTab === "extraction" && !isAdditionalDetailsActive && activeProductCount > 1 && (
            <Button variant="primary" data-whatsnew="product-table" onClick={() => setProductTableOpen(true)}
              title="New: all products of every invoice in one table, to correct them quickly">
              <LayersIcon className="h-4 w-4" />
              Product Table
              <span className="rounded-full bg-accent-500 px-1.5 py-0.5 text-[10px] font-bold uppercase leading-none tracking-wide text-white">New</span>
            </Button>
          )}
          {/* Print from any step - operators print while reviewing, not only on Document Capture. */}
          <button
            type="button"
            onClick={() => setPrintPagesOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-200 bg-cyan-50 px-3 py-1.5 text-sm font-medium text-cyan-700 shadow-sm transition-colors hover:bg-cyan-100 dark:border-cyan-500/30 dark:bg-cyan-500/10 dark:text-cyan-300 dark:hover:bg-cyan-500/20"
            title="Pick the pages to print (E-Docket first), or download them as one PDF"
          >
            <PrinterIcon className="h-4 w-4" />
            Print pages
          </button>
          {/* The bond document pack - Note for Order, the transfer FORM and the Space
              Certificate - for a warehoused import going to the importer's own bonded
              warehouse. Its own page, like the E-Docket, because it is three printed forms
              rather than anything to fill in here.

              Shown ONLY for a customer that HAS a bonded warehouse on file. Moving a
              warehoused import to the importer's own warehouse is a small minority of jobs;
              on every other customer the button would open a pack with no bond number, no
              warehouse and no licence. */}
          {job.has_bond_profile && (
          <a
            href={`/jobs/${job.id}/bond-documents`}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1.5 rounded-lg border border-amber-200 bg-amber-50 px-3 py-1.5 text-sm font-medium text-amber-700 shadow-sm transition-colors hover:bg-amber-100 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-300 dark:hover:bg-amber-500/20"
            title="Note for Order, transfer FORM and Space Certificate - print or save as PDF"
          >
            <PrinterIcon className="h-4 w-4" />
            Bond documents
          </a>
          )}
          <div className="text-right">
            {(() => {
              const outer = job.outer_status ?? job.stage ?? job.status;
              const busy =
                job.status === "processing" || job.status === "extracting" ||
                outer === "AI - Processing" || outer === "AI - Preparing for ERP" ||
                outer === "ERP Entry Process Started";
              const cls =
                job.status === "completed" || outer === "AI - ERP Submitted"
                  ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300"
                  : job.status === "failed" || job.gk2_status === "failed"
                    ? "bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300"
                    : busy
                      ? "bg-cyan-50 text-cyan-700 dark:bg-cyan-500/10 dark:text-cyan-300"
                      : outer === "Pending GK2 Approval"
                        ? "bg-brand-50 text-brand-700 dark:bg-brand-500/10 dark:text-brand-300"
                        : outer === "GK1 Review" || outer === "GK1 Reviewing"
                          ? "bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300"
                          : outer === "Missing Documents"
                            ? "bg-amber-50 text-amber-800 ring-1 ring-amber-300 dark:bg-amber-500/10 dark:text-amber-300"
                            : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300";
              return (
                <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ${cls}`}>
                  {busy && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-cyan-500" />}
                  {displayStatusLabel(outer)}
                </span>
              );
            })()}
            {/* Named right here too, not only on the Document Capture tab below - an operator
                scanning the header should see WHICH document without switching tabs. */}
            {job.missing_documents && job.missing_documents.length > 0 && (
              <p className="mt-0.5 max-w-[220px] text-[11px] text-amber-700 dark:text-amber-400">
                Missing: {job.missing_documents.join(", ")}
              </p>
            )}
            {/* WHEN it reached this stage, from the job's own history. "Last updated" alone
                says something moved without saying what, and on a job parked for two days
                that is the question being asked. */}
            {lastMoved && (
              <p className="mt-0.5 text-[11px] text-slate-400">since {lastMoved}</p>
            )}
          </div>
          {popup ? (
            <>
              {!readOnly && job.gk2_status === "failed" && (
                <Button variant="secondary" size="sm" onClick={() => void markInErp()}>Already in the ERP</Button>
              )}
              <Button variant="secondary" size="sm" onClick={leave}>Close window</Button>
            </>
          ) : (
          <Link
            to={isSupport ? "/support" : backToJobsPath}
            className="rounded-lg border border-slate-200 px-3 py-1.5 text-sm font-medium text-slate-600 transition-colors hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
          >
            Back to dashboard
          </Link>
          )}
        </div>
      }
    >
      {popup && job.erp_status === "ok" && (
        <p className="mb-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200">
          {job.erp_resubmit_job_no
            ? `This job is in the ERP as ${job.erp_resubmit_job_no}. After your changes, press Resubmit to ERP under Final Submit.`
            : "This job is already in the ERP. A change here does not go to the ERP: change it in the ERP too."}
        </p>
      )}
      {popup && (
        <nav aria-label="Job progress" className="mb-4 space-y-2">
          <div className="flex flex-wrap gap-1.5">
            {steps.map((step, i) => {
              const done = step.built && finishedThrough(step.key);
              const current = activeTab === step.key;
              return (
                <button key={step.key} type="button" aria-current={current ? "step" : undefined} onClick={() => setActiveTab(step.key)}
                  className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-sm font-medium ${
                    current ? "border-brand-600 bg-brand-50 text-brand-700" : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"}`}>
                  <span className={done ? "font-semibold text-emerald-600" : "text-slate-400"}>{done ? "✓" : i + 1}</span>
                  {step.key === "submission" ? "Final Submit" : displayLabelFor(step.key)}
                </button>
              );
            })}
          </div>
          {activeTab === "extraction" && (
            <div className="flex max-h-24 flex-wrap gap-1 overflow-y-auto">
              {reviewFiles.map((f) => {
                const same = reviewFiles.filter((x) => x.name === f.name);
                return (
                  <button key={f.id} type="button" onClick={() => setActiveFileId(f.id)} title={f.original_name ?? undefined}
                    className={`rounded-md px-2 py-1 text-xs ${activeFile?.id === f.id ? "bg-brand-600 font-medium text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"}`}>
                    {isFileApproved(f) ? "✓ " : ""}{f.name}{same.length > 1 ? ` ${same.indexOf(f) + 1}` : ""}
                  </button>
                );
              })}
              <button type="button" onClick={() => setActiveFileId(ADDITIONAL_DETAILS_ID)}
                className={`rounded-md px-2 py-1 text-xs ${isAdditionalDetailsActive ? "bg-brand-600 font-medium text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"}`}>
                Additional Details
              </button>
            </div>
          )}
        </nav>
      )}
      {isSupport && (
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-orange-200 bg-orange-50 px-4 py-3 text-sm text-orange-900 dark:border-orange-500/30 dark:bg-orange-500/10 dark:text-orange-200">
          <span>
            <b>Production Support is editing</b> — you can fix this job as its operator would. Every
            change is written in the job&apos;s history with your name.
          </span>
          <div className="flex gap-2">
            {supportCanRetryErp && (
              <button type="button" onClick={() => supportRetry("erp")}
                className="rounded-lg bg-brand-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-brand-500">
                Retry ERP entry
              </button>
            )}
            {supportCanRetryExtraction && (
              <button type="button" onClick={() => supportRetry("extraction")}
                className="rounded-lg bg-brand-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-brand-500">
                Retry extraction
              </button>
            )}
            {(job.missing_documents ?? []).length > 0 && <WrongMailButton jobId={job.id} />}
            <Link to="/support/issues" className="rounded-lg border border-orange-300 px-3 py-1.5 text-xs font-semibold hover:bg-orange-100 dark:border-orange-500/40">
              ← Failed jobs
            </Link>
          </div>
        </div>
      )}
      {/* A single-template mailbox's job exists from the moment OCR starts, long before any
          document lands in a slot - this is the one place that says what's actually happening
          in that gap, instead of Document Capture just sitting there looking frozen. */}
      {pullProgress?.active && (
        <div className="mb-4 rounded-lg border border-cyan-200 bg-cyan-50 px-4 py-3 dark:border-cyan-500/30 dark:bg-cyan-500/10">
          <div className="flex items-center justify-between gap-3 text-sm font-medium text-cyan-800 dark:text-cyan-200">
            <span className="flex items-center gap-2">
              <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-cyan-500" />
              Reading the attached documents — {pullProgress.done ?? 0} of {pullProgress.total ?? 0} page(s)
            </span>
            {pullProgress.eta_seconds != null && (
              <span className="shrink-0 text-xs text-cyan-600 dark:text-cyan-300">
                ~{formatEtaSeconds(pullProgress.eta_seconds)} remaining
              </span>
            )}
          </div>
          <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-cyan-100 dark:bg-cyan-500/20">
            <div
              className="h-full rounded-full bg-cyan-500 transition-all"
              style={{
                width: `${Math.round(
                  ((pullProgress.done ?? 0) / Math.max(pullProgress.total ?? 1, 1)) * 100,
                )}%`,
              }}
            />
          </div>
        </div>
      )}
      {/* The Auto ERP Submission checklist (AutoErpChecklist.tsx) is not shown on the job screen
          - removed on the user's request 2026-12-02. The note is still kept on the job
          (jobs.auto_erp_note) and the job's history; put the component back here to show it. */}
      <AiCthNote job={job} />
      {/* What came with the mail/upload but could not be read - a password-protected zip, a
          damaged one, a file type that is not read - so nothing is missed without a trace. */}
      {job.attachment_notes?.large_zip && job.status === "draft" && (
        <div className="mb-4 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200">
          <span className="font-medium">Large zip ({job.attachment_notes.large_zip.size_mb} MB, over {job.attachment_notes.large_zip.limit_mb} MB)</span>
          {" "}— the documents are placed. Check them in Data Capture, then press <span className="font-medium">Run extraction</span>.
        </div>
      )}
      {job.attachment_notes?.lane_extract && job.status === "extracting" && (
        <div className="mb-4 rounded-lg border border-cyan-200 bg-cyan-50 px-4 py-3 text-sm text-cyan-900 dark:border-cyan-500/30 dark:bg-cyan-500/10 dark:text-cyan-200">
          <span className="font-medium">Extraction is on the large-job lane</span>
          {" "}— large jobs run one at a time, so it starts as soon as the one before it finishes. Small jobs are not held up by it.
        </div>
      )}
      {(job.outer_status === "Waiting for Password" || job.stage === "Waiting for Password") && (
        <HeldPasswordPanel job={job} readOnly={readOnly} onJob={setJob} />
      )}
      {(() => {
        const held = job.outer_status === "Waiting for Password" || job.stage === "Waiting for Password";
        const locked = held ? [] : job.attachment_notes?.locked ?? [];
        const skipped = job.attachment_notes?.skipped ?? [];
        if (locked.length === 0 && skipped.length === 0) return null;
        const shortPath = (p: string) => p.split("/").slice(-3).join(" / ");
        return (
          <div className="mb-4 space-y-2">
            {locked.map((l, i) => (
              <div key={`l${i}`} className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200">
                <div className="font-medium">
                  🔒 Password-protected zip not opened: <span className="break-all">{shortPath(l.path)}</span>
                </div>
                <details className="mt-1 text-xs">
                  <summary className="cursor-pointer">{l.files.length} file(s) inside were not read</summary>
                  <ul className="mt-1 list-disc pl-5">
                    {l.files.map((f, k) => <li key={k} className="break-all">{f}</li>)}
                  </ul>
                </details>
              </div>
            ))}
            {skipped.length > 0 && (
              <details className="rounded-lg border border-slate-200 bg-slate-50 px-4 py-2 text-sm text-slate-700 dark:border-slate-700 dark:bg-slate-800/50 dark:text-slate-300">
                <summary className="cursor-pointer font-medium">Files not read ({skipped.length})</summary>
                <ul className="mt-1 space-y-0.5 text-xs">
                  {skipped.map((sk, k) => (
                    <li key={k} className="break-all">
                      {shortPath(sk.path)} <span className="text-slate-500">— {sk.reason}</span>
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </div>
        );
      })()}
      <div className="mb-4 flex items-center justify-between">
        {popup ? <span /> : <Link to={backToJobsPath} className="inline-block text-sm text-brand-600 hover:underline">← All jobs</Link>}
        {(job.status === "failed" || completedWithoutJobNo) && (
          <Button
            size="sm"
            variant="secondary"
            onClick={rerunJob}
            isLoading={rerunning}
            title={
              completedWithoutJobNo
                ? "This run reported success but never captured the ERP's own job number - there is no proof it actually went in. Clears it and makes this job ready to enter again. Everything you have filled in is kept."
                : "Clears the last failed run and makes this job ready to enter again. Everything you have filled in is kept."
            }
          >
            ↻ Rerun job
          </Button>
        )}
      </div>
      {error && <div className="mb-6"><Alert>{error}</Alert></div>}

      {/* One of this job's documents was removed after it was already extracted (an
          operator deleting the wrong file, or the custom-filter-page sweep stripping one
          that turned out to be junk-reference content) - its custom fields were cleared
          along with it, and this is the only thing that says so. Shown above every tab,
          not just Document Capture, since whoever opens the job next could land anywhere. */}
      {job.needs_reextraction && job.status !== "extracting" && (
        <div className="mb-4 flex items-center justify-between gap-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800 dark:border-amber-500/20 dark:bg-amber-500/10 dark:text-amber-300">
          {/* Names the documents rather than leaving the operator to find them. Each one also
              carries its own prompt and its own "Extract this one" on its card in Document
              Capture; this banner stays because whoever opens the job could land on any tab. */}
          <span>
            ⚠️{" "}
            {(() => {
              const stale = job.documents.filter((d) => d.needs_reextraction);
              const names = [...new Set(stale.map((d) => d.name))];
              return names.length
                ? `${names.join(", ")} changed since the last extraction — press Extract to refresh.`
                : "One of this job's documents changed since it was last extracted — press Extract to refresh its data.";
            })()}
          </span>
          {!readOnly && (
            <Button size="sm" variant="secondary" onClick={() => runExtract()} isLoading={extracting}>
              Extract now
            </Button>
          )}
        </div>
      )}

      {/* Extraction is running RIGHT NOW - shown above every tab, same as the banner above,
          since the Document Capture tab's own "AI Processing…" pill is only visible from
          there. Found live: an operator deleted a wrong document, re-extraction kicked off,
          and looking at Required Details Review while it ran showed only blank CTH/RITC
          fields with nothing anywhere saying why - indistinguishable from the data simply
          being gone for good. */}
      {job.status === "extracting" && extractProgress?.active && (() => {
        const p = extractProgress;
        const steps = ["text", "ai", "docs", "finishing"] as const;
        const label =
          p.phase === "text" ? `Loading the OCR text — ${p.done ?? 0} of ${p.total ?? 0} page(s)`
          : p.phase === "ai" ? `AI is reading the documents — ${p.done ?? 0} of ${p.total ?? 0} read(s)`
          : p.phase === "docs" ? `Checking the values — document ${p.done ?? 0} of ${p.total ?? 0}`
          : (p.total ?? 0) > 0 ? `Computed fields — ${p.done ?? 0} of ${p.total} (CTH, duty, descriptions)`
          : "Saving the values";
        // "finishing" carries a count while the computed fields run side by side (the prefetch);
        // after that it is the save, with no count - a full, pulsing bar.
        const countless = p.phase === "finishing" && !(p.total ?? 0);
        const pct = countless ? 100
          : Math.round(((p.done ?? 0) / Math.max(p.total ?? 1, 1)) * 100);
        return (
          <div className="mb-4 rounded-lg border border-cyan-200 bg-cyan-50 px-4 py-3 dark:border-cyan-500/30 dark:bg-cyan-500/10">
            <div className="flex flex-wrap items-center justify-between gap-3 text-sm font-medium text-cyan-800 dark:text-cyan-200">
              <span className="flex items-center gap-2">
                <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-cyan-500" />
                {label}
              </span>
              <span className="shrink-0 text-xs text-cyan-600 dark:text-cyan-300">
                {p.eta_seconds != null ? `~${formatEtaSeconds(p.eta_seconds)} remaining · ` : ""}
                {p.elapsed_seconds != null ? `${formatEtaSeconds(p.elapsed_seconds)} so far` : ""}
              </span>
            </div>
            <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-cyan-100 dark:bg-cyan-500/20">
              <div className={`h-full rounded-full bg-cyan-500 transition-all ${countless ? "animate-pulse" : ""}`}
                style={{ width: `${pct}%` }} />
            </div>
            <div className="mt-2 flex gap-3 text-[11px] text-cyan-600/80 dark:text-cyan-300/70">
              {steps.map((s, i) => {
                const at = steps.indexOf((p.phase ?? "text") as (typeof steps)[number]);
                const names = { text: "OCR text", ai: "AI reading", docs: "Checking values", finishing: "Computed fields & save" };
                return (
                  <span key={s} className={i < at ? "line-through opacity-60" : i === at ? "font-semibold text-cyan-800 dark:text-cyan-200" : ""}>
                    {i + 1}. {names[s]}
                  </span>
                );
              })}
            </div>
          </div>
        );
      })()}
      {job.status === "extracting" && !extractProgress?.active && (
        <div className="mb-4 flex items-center gap-2 rounded-lg border border-cyan-200 bg-cyan-50 px-4 py-3 text-sm text-cyan-800 dark:border-cyan-500/20 dark:bg-cyan-500/10 dark:text-cyan-300">
          <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-cyan-500" />
          <span>AI is reading this job's documents right now — fields will fill in as soon as it finishes. This can take a minute or two.</span>
        </div>
      )}

      {/* ---------------- Document Capture ---------------- */}
      {activeTab === "capture" && (
        <Card className="p-5">
          <div className="mb-4 flex items-center justify-between">
            <h2 className="font-semibold text-slate-900 dark:text-slate-50">Upload documents</h2>
            {readOnly && !showsMachinery && (
<button
                  type="button"
                  onClick={() => setPrintPagesOpen(true)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-200 bg-cyan-50 px-3 py-1.5 text-sm font-medium text-cyan-700 shadow-sm transition-colors hover:bg-cyan-100 dark:border-cyan-500/30 dark:bg-cyan-500/10 dark:text-cyan-300 dark:hover:bg-cyan-500/20"
                  title="Pick the pages to print, or download them as one PDF"
                >
                  <PrinterIcon className="h-4 w-4" />
                  Print pages
                </button>
            )}
            {(!readOnly || showsMachinery) && (
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setPrintPagesOpen(true)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-200 bg-cyan-50 px-3 py-1.5 text-sm font-medium text-cyan-700 shadow-sm transition-colors hover:bg-cyan-100 dark:border-cyan-500/30 dark:bg-cyan-500/10 dark:text-cyan-300 dark:hover:bg-cyan-500/20"
                  title="Pick the pages to print, or download them as one PDF"
                >
                  <PrinterIcon className="h-4 w-4" />
                  Print pages
                </button>
                {!readOnly && (
                  <label className={`inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-violet-200 bg-violet-50 px-3 py-1.5 text-sm font-medium text-violet-700 shadow-sm transition-colors hover:bg-violet-100 dark:border-violet-500/30 dark:bg-violet-500/10 dark:text-violet-300 dark:hover:bg-violet-500/20 ${smartBusy ? "opacity-60" : ""}`}>
                    <UploadIcon className="h-4 w-4" />
                    {smartBusy ? "Classifying…" : "Smart upload (auto-classify)"}
                    <input
                      type="file"
                      multiple
                      accept=".pdf,.png,.jpg,.jpeg,.tif,.tiff,.bmp,.gif,.webp,.zip,.doc,.docx,.xls,.xlsx"
                      className="hidden"
                      disabled={smartBusy}
                      onChange={(e) => {
                        handleSmartUpload(e.target.files);
                        // Selecting the SAME file(s) again later must still fire onChange.
                        e.target.value = "";
                      }}
                    />
                  </label>
                )}
                {/* Super Admin only - re-runs Smart Upload's own classification on whatever is
                    ALREADY uploaded, in place. Built for a job whose documents were placed
                    before a classifier fix shipped (JOB-A58BCB: a 40-page Invoice attachment
                    holding 20 separate invoices, only split correctly once that fix landed) -
                    no need to download and re-upload by hand to pick up a fix like that.
                    Destructive (wipes and rebuilds this job's documents and field values), so
                    gated the same way as every other super-admin-only recovery action on this
                    page (showsMachinery), not just hidden behind readOnly. */}
                {showsMachinery && (
                  <button
                    type="button"
                    onClick={handleReclassifyDocuments}
                    disabled={reclassifyBusy || !job.documents.some((d) => d.is_uploaded)}
                    title="Re-run classification on this job's own already-uploaded documents - replaces them entirely with the result."
                    className="inline-flex items-center gap-1.5 rounded-lg border border-amber-200 bg-amber-50 px-3 py-1.5 text-sm font-medium text-amber-800 shadow-sm transition-colors hover:bg-amber-100 disabled:cursor-not-allowed disabled:opacity-50 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-300 dark:hover:bg-amber-500/20"
                  >
                    <LayersIcon className="h-4 w-4" />
                    {reclassifyBusy ? "Re-classifying…" : "Re-classify documents"}
                  </button>
                )}
                {reclassifyNote && (
                  // Deliberately not <Alert> - that is styled for a failure, and this is the
                  // opposite: the work is going fine, it is just outliving its own request.
                  <span className="inline-flex max-w-xl items-start gap-1.5 rounded-lg border border-cyan-200 bg-cyan-50 px-3 py-1.5 text-xs text-cyan-800 dark:border-cyan-500/30 dark:bg-cyan-500/10 dark:text-cyan-200">
                    {reclassifyNote}
                  </span>
                )}
                {job.status === "extracting" ? (
                  // Extraction now starts on its own once every slot is filled — nothing left
                  // to press here, just something to show is actually happening.
                  <span className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-200 bg-cyan-50 px-3 py-1.5 text-sm font-medium text-cyan-700 dark:border-cyan-500/30 dark:bg-cyan-500/10 dark:text-cyan-300">
                    <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-cyan-500" />
                    AI Processing…
                  </span>
                ) : (
                  !readOnly && (
                    <button
                      type="button"
                      onClick={() => runExtract()}
                      disabled={extracting || !allUploaded}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-sm font-medium text-white shadow-sm transition-colors hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {job.status === "draft" ? <SparklesIcon className="h-4 w-4" /> : <ArrowPathIcon className="h-4 w-4" />}
                      {extracting ? "Starting…" : job.status === "draft" ? "Run extraction" : "Re-run extraction"}
                    </button>
                  )
                )}
              </div>
            )}
          </div>
          {/* What actually arrived for this job, before anything is touched - shown here only
              once loaded and only when the job really was created from an email, so a job
              started any other way (a manual upload) sees no empty "Prealert" box. */}
          {prealert?.available && <div className="mb-4">{renderPrealert()}</div>}
          {smartResult && (
            <div className="mb-4 rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm dark:border-slate-800 dark:bg-slate-900">
              <p className="mb-1 font-medium text-slate-700 dark:text-slate-200">Auto-classification result</p>
              {smartResult.map((r, i) => (
                <div key={i} className="text-xs text-slate-600 dark:text-slate-400">
                  <span className="font-mono">{r.filename}</span>{" → "}
                  {r.error ? <span className="text-rose-500">{r.error}</span>
                    : r.matched && r.matched.length ? <span className="text-emerald-600">{r.matched.join(", ")}</span>
                    : <span className="text-amber-600">no match (couldn't classify)</span>}
                </div>
              ))}
            </div>
          )}
          <p className="mb-3 text-xs text-slate-400">Upload a PDF/image per slot below, or use <b>Smart upload</b> to pick several files (or a ZIP) at once and auto-route every doc — a combined file fills every type it contains, and several invoices in one PDF each become their own row.</p>

          {/* Custom ruling — which documents are required for this job */}
          {!readOnly && (
            <div className="mb-4 rounded-lg border border-amber-200 bg-amber-50/50 p-3 text-sm dark:border-amber-500/20 dark:bg-amber-500/5">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs text-slate-600 dark:text-slate-300">⚖️ This template may require only some documents depending on the data.</span>
                <Button size="sm" variant="secondary" onClick={() => checkRuling()} isLoading={rulingBusy}>Check required documents</Button>
              </div>
              {ruling && ruling.has_ruling === false && (
                <p className="mt-2 text-xs text-slate-400">No custom ruling on this template — all declared documents apply.</p>
              )}
              {ruling && ruling.has_ruling && (
                <div className="mt-2 text-xs">
                  {ruling.decision && <p className="text-slate-600 dark:text-slate-300">Decision: <b>{ruling.decision}</b></p>}
                  {ruling.required_documents && ruling.required_documents.length > 0 && (
                    <p className="mt-0.5 text-emerald-700 dark:text-emerald-400">Required: <b>{ruling.required_documents.join(", ")}</b></p>
                  )}
                  {ruling.reason && <p className="mt-0.5 text-slate-400">{ruling.reason}</p>}
                  {ruling.missing_documents && ruling.missing_documents.length > 0 && (
                    <p className="mt-0.5 text-amber-700 dark:text-amber-400">
                      Still to upload: <b>{ruling.missing_documents.join(", ")}</b>
                    </p>
                  )}
                  {ruling.needs_input && (
                    <div className="mt-2 rounded-md border border-amber-300 bg-white p-2 dark:border-amber-500/30 dark:bg-slate-900">
                      <p className="mb-1 font-medium text-amber-700 dark:text-amber-300">
                        ⚠ {ruling.question || "The AI needs your input to decide which documents are required."}
                      </p>
                      <div className="flex gap-2">
                        {ruling.options && ruling.options.length > 0 ? (
                          <select
                            value={rulingAnswer}
                            onChange={(e) => setRulingAnswer(e.target.value)}
                            className="min-w-0 flex-1 rounded-md border border-slate-300 px-2 py-1 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
                          >
                            <option value="">— select —</option>
                            {ruling.options.map((o) => (
                              <option key={o} value={o}>{o}</option>
                            ))}
                          </select>
                        ) : (
                          <input
                            value={rulingAnswer}
                            onChange={(e) => setRulingAnswer(e.target.value)}
                            placeholder="Type your answer (e.g. the incoterm / document type)"
                            className="min-w-0 flex-1 rounded-md border border-slate-300 px-2 py-1 text-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
                          />
                        )}
                        <Button size="sm" onClick={() => checkRuling(rulingAnswer)} isLoading={rulingBusy} disabled={!rulingAnswer.trim()}>Submit</Button>
                      </div>
                      <p className="mt-1 text-[11px] text-slate-400">
                        The ERP entry is blocked until this is answered.
                      </p>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
          <div className="grid gap-4 lg:grid-cols-[1fr_260px]">
          <div className="grid gap-3 sm:grid-cols-2">
            {docSlots.map(({ tdocId, name, doc_type, required, files }) => {
              const isUploading = uploadingId === tdocId;
              const uploaded = files.filter((f) => f.is_uploaded);
              const isDropTarget = draggedPageId !== null
                || (draggedDocId !== null && draggedDocFromTdocId !== tdocId);
              return (
                <div
                  key={tdocId}
                  onDragOver={(e) => {
                    if (!isDropTarget) return;
                    e.preventDefault();
                    setDragOverId(tdocId);
                  }}
                  onDragLeave={() => { if (draggedPageId || draggedDocId) setDragOverId(null); }}
                  onDrop={(e) => {
                    e.preventDefault();
                    setDragOverId(null);
                    if (draggedPageId) {
                      handleAssignUnclassifiedPage(draggedPageId, tdocId);
                    } else if (draggedDocId && draggedDocFromTdocId !== tdocId) {
                      handleMoveDocumentToSlot(draggedDocId, tdocId);
                    }
                    setDraggedDocId(null);
                    setDraggedDocFromTdocId(null);
                  }}
                  className={isDropTarget
                    ? `rounded-lg p-1.5 transition-colors ${dragOverId === tdocId ? "bg-teal-50 ring-2 ring-teal-400 dark:bg-teal-500/10" : "ring-1 ring-dashed ring-teal-300 dark:ring-teal-500/30"}`
                    : undefined}
                >
                  <p className="mb-1 text-sm font-medium text-slate-900 dark:text-slate-100">
                    {name} <span className="text-xs text-slate-400">({doc_type})</span>
                    {!required && (
                      <span className="ml-1 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-500 dark:bg-slate-800 dark:text-slate-400">
                        optional
                      </span>
                    )}
                    {uploaded.length > 1 && (
                      <span className="ml-1 text-xs font-normal text-slate-400">
                        — {uploaded.length} files
                      </span>
                    )}
                  </p>
                  {uploaded.map((d) => (
                    // The WHOLE block is the drop target - its header row AND its page
                    // thumbnails. The handlers used to sit on the thin green row alone, which
                    // is a few pixels of a card whose bulk is the thumbnails underneath it, so
                    // a page dropped onto what obviously looks like that document fell through
                    // to the slot behind it and landed as a SECOND document instead. That is
                    // the whole bug this feature was meant to fix, reappearing as a hit-area
                    // problem rather than a logic one.
                    <div
                      key={d.id}
                      onDragOver={(e) => {
                        if (!draggedPageId && (!draggedDocId || draggedDocId === d.id)) return;
                        e.preventDefault();
                        e.stopPropagation();
                        setDragOverDocId(d.id);
                      }}
                      onDragLeave={() => { if (draggedDocId || draggedPageId) setDragOverDocId(null); }}
                      onDrop={(e) => {
                        if (!draggedPageId && (!draggedDocId || draggedDocId === d.id)) return;
                        e.preventDefault();
                        // Stopped here so the slot's own onDrop cannot ALSO fire and land the
                        // same thing a second time, as its own separate document.
                        e.stopPropagation();
                        setDragOverDocId(null);
                        if (draggedPageId) {
                          handleAssignUnclassifiedPage(draggedPageId, tdocId, d.id);
                        } else if (draggedDocId) {
                          handleMergeDocumentIntoDocument(draggedDocId, d.id);
                        }
                        setDraggedDocId(null);
                        setDraggedDocFromTdocId(null);
                      }}
                      className={`mb-2 rounded-lg transition-colors ${
                        dragOverDocId === d.id
                          ? "bg-brand-50 p-1 ring-2 ring-brand-400 dark:bg-brand-500/10"
                          : ""
                      }`}
                    >
                      <div
                        draggable={!readOnly && docActionBusyId !== d.id}
                        onDragStart={(e) => {
                          // Firefox refuses to start a drag at all without setData (Chrome is
                          // lenient about this, which is how this went unnoticed at first) -
                          // same call the Unclassified Pages cards already make.
                          e.dataTransfer.setData("text/plain", d.id);
                          e.dataTransfer.effectAllowed = "move";
                          setDraggedDocId(d.id);
                          setDraggedDocFromTdocId(tdocId);
                        }}
                        onDragEnd={() => { setDraggedDocId(null); setDraggedDocFromTdocId(null); setDragOverId(null); setDragOverDocId(null); }}
                        // Dropping directly ON this specific document (rather than on the
                        // slot's general area below) means "merge into THIS one" - caught and
                        // stopped here before it can also bubble to the slot's own onDrop,
                        // which would otherwise ALSO fire and land it as a second, separate
                        // document instead.
                        // Drop handling lives on the WRAPPER above, so the thumbnails count too.
                        title={readOnly ? undefined : "Drag onto another document type to move it there, or onto another document to merge into it. Drop an unclassified page here to add it to this document."}
                        className={`flex items-center justify-between rounded-lg border px-3 py-2 text-sm transition-colors ${
                          dragOverDocId === d.id
                            ? "border-brand-400 bg-brand-50 text-brand-800 ring-2 ring-brand-400 dark:border-brand-500/40 dark:bg-brand-500/10 dark:text-brand-200"
                            : "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-500/20 dark:bg-emerald-500/10 dark:text-emerald-300"
                        } ${!readOnly ? "cursor-grab active:cursor-grabbing" : ""} ${docActionBusyId === d.id ? "opacity-50" : ""}`}
                      >
                        <span className="min-w-0 truncate">
                          ✓ {d.original_name ?? `${d.page_count} page${d.page_count === 1 ? "" : "s"}`}
                          {d.source_kind === "excel" && (
                            <button
                              type="button"
                              onClick={(e) => { e.stopPropagation(); setViewingExcelDoc({ id: d.id, title: d.original_name ?? "Excel sheet" }); }}
                              className="ml-1 rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700 hover:bg-emerald-200 dark:bg-emerald-500/20 dark:text-emerald-300"
                              title="Read from the sheet's cells - click to view the sheet"
                            >
                              Excel · view sheet
                            </button>
                          )}
                          <span className="ml-1 text-xs opacity-70">
                            {/* Which invoice this file was paired into — by invoice number,
                                not by the order it was uploaded. An Excel sheet has no pages. */}
                            {(() => {
                              const bits = [
                                d.source_kind === "excel" ? "" : `${d.page_count} page${d.page_count === 1 ? "" : "s"}`,
                                uploaded.length > 1 && d.set_index ? `invoice ${d.set_index}` : "",
                                uploaded.length > 1 && !d.set_index ? "whole job" : "",
                              ].filter(Boolean);
                              return bits.length ? `(${bits.join(", ")})` : "";
                            })()}
                          </span>
                        </span>
                        {!readOnly && (
                          <div className="ml-2 flex shrink-0 items-center gap-2">
                            {/* A dedicated small button for Copy/Move, separate from the row's
                                own drag handle - a click anywhere on the row used to open this
                                same menu, which fought with starting a drag from that same
                                spot (a touchpad tap-then-slide in particular reads as a click,
                                not a drag, so the menu kept winning). */}
                            <button
                              type="button"
                              draggable={false}
                              onClick={(e) => {
                                e.stopPropagation();
                                setDocMenu({ docId: d.id, fromTdocId: tdocId, x: e.clientX, y: e.clientY, mode: null });
                              }}
                              disabled={docActionBusyId === d.id}
                              title="Copy or move this document to another document type"
                              className="rounded p-1 leading-none text-emerald-700 hover:bg-emerald-100 disabled:opacity-50 dark:text-emerald-300 dark:hover:bg-emerald-500/20"
                            >
                              ⋯
                            </button>
                            <button
                              type="button"
                              onClick={(e) => { e.stopPropagation(); handleRemoveFile(d.id); }}
                              disabled={uploadingId === d.id || docActionBusyId === d.id}
                              className="text-xs font-medium text-rose-600 hover:underline disabled:opacity-50"
                            >
                              {uploadingId === d.id ? "Removing…" : "Remove"}
                            </button>
                          </div>
                        )}
                      </div>
                      {/* THIS document changed since it was last read. The job-level banner at
                          the top of the page says only that "one of this job's documents"
                          changed, which leaves the operator to work out which - so it is said
                          here, on the card it is actually about, with a button that re-reads
                          only this file. Fields that span documents are still recomputed, so
                          nothing downstream keeps a value taken from content that moved. */}
                      {d.needs_reextraction && job.status !== "extracting" && (
                        <div className="mt-1 flex items-center justify-between gap-2 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-[11px] text-amber-800 dark:border-amber-500/20 dark:bg-amber-500/10 dark:text-amber-300">
                          <span>⚠️ Changed since it was last read.</span>
                          {!readOnly && (
                            <button
                              type="button"
                              onClick={() => runExtract(d.id)}
                              disabled={extracting}
                              className="shrink-0 rounded bg-amber-600 px-2 py-0.5 text-[11px] font-medium text-white hover:bg-amber-700 disabled:opacity-50"
                            >
                              {extracting ? "Extracting…" : "Extract this one"}
                            </button>
                          )}
                        </div>
                      )}
                      <JobDocPreview
                        jobId={jobId}
                        docId={d.id}
                        pages={d.page_count}
                        updatedAt={d.updated_at}
                        readOnly={readOnly}
                        onPageMenu={(pageNumber, x, y) =>
                          setDocMenu({ docId: d.id, fromTdocId: tdocId, x, y, mode: null, pageNumber })
                        }
                      />
                    </div>
                  ))}
                  {readOnly ? (
                    uploaded.length === 0 && (
                      <div className="rounded-lg border border-dashed border-slate-300 px-3 py-4 text-center text-sm text-slate-400 dark:border-slate-700">Not uploaded</div>
                    )
                  ) : (
                    <label
                      onDragOver={(e) => { e.preventDefault(); setDragOverId(tdocId); }}
                      onDragLeave={() => setDragOverId(null)}
                      onDrop={(e) => { e.preventDefault(); setDragOverId(null); handleUpload(tdocId, e.dataTransfer.files); }}
                      className={`flex cursor-pointer items-center justify-center rounded-lg border-2 border-dashed px-3 py-3 text-center text-sm transition-colors ${
                        dragOverId === tdocId ? "border-brand-500 bg-brand-50 dark:bg-brand-500/10" : "border-slate-300 bg-slate-50 hover:border-brand-400 dark:border-slate-700 dark:bg-slate-900"
                      }`}
                    >
                      {isUploading ? (
                        <span className="text-brand-600">Uploading…</span>
                      ) : (
                        <span className="text-slate-500">
                          {uploaded.length === 0
                            ? "Click or drag a file (PDF, PNG, JPG, Word, Excel)"
                            : `Add another ${name.toLowerCase()}`}
                        </span>
                      )}
                      {/* `multiple`: three invoices are picked in one go, not one at a time. */}
                      <input type="file" multiple accept=".pdf,.png,.jpg,.jpeg,.tif,.tiff,.bmp,.gif,.webp,.doc,.docx,.xls,.xlsx" className="hidden" disabled={isUploading} onChange={(e) => handleUpload(tdocId, e.target.files)} />
                    </label>
                  )}
                </div>
              );
            })}
          </div>
          {(unclassifiedPages.length > 0 || unclassifiedFiles.length > 0) && (
            <div className="lg:sticky lg:top-4 lg:self-start">
              <UnclassifiedExcelFiles
                jobId={jobId}
                files={unclassifiedFiles}
                slots={docSlots.map((sl) => ({ id: sl.tdocId, name: sl.name }))}
                readOnly={readOnly}
                onJob={setJob}
                onChanged={refreshUnclassifiedPages}
              />
              {unclassifiedPages.length > 0 && (<>
              <p className="mb-2 text-xs font-medium uppercase tracking-wider text-slate-500">
                Not Required pages · {unclassifiedPages.length}
              </p>
              <p className="mb-2 text-xs text-slate-400">
                Couldn't be auto-routed — drag one onto the right document type on the left, or
                straight onto a document already there to add it to that one.
              </p>
              {/* Its own scroll, separate from the page's - so a long list never pushes the
                  document-type slots on the left out of reach while you're mid-drag. */}
              <div className="flex max-h-[70vh] flex-col gap-2 overflow-y-auto pr-1">
                {unclassifiedPages.map((p, i) => (
                  <div key={p.id}>
                  {(i === 0 || (unclassifiedPages[i - 1].group_label ?? "") !== (p.group_label ?? "")) && (unclassifiedPages.some((x) => x.group_label)) && (
                    <p className="mb-1 mt-2 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                      {p.group_label
                        ? `${p.group_label} · ${unclassifiedPages.filter((x) => x.group_label === p.group_label).length} pages (house waybills — not used)`
                        : "Other pages"}
                    </p>
                  )}
                  <UnclassifiedPageCard
                    key={p.id}
                    jobId={jobId}
                    page={p}
                    busy={assigningPageId === p.id}
                    readOnly={readOnly}
                    onDragStart={() => setDraggedPageId(p.id)}
                    // dragOverDocId too, now that a page can hover one specific document -
                    // without it, cancelling a drag (Esc, or letting go over nothing) left
                    // that document ringed as if it were still about to receive something.
                    onDragEnd={() => { setDraggedPageId(null); setDragOverId(null); setDragOverDocId(null); }}
                    onView={() => setViewingPageIndex(i)}
                  />
                  </div>
                ))}
              </div>
              </>)}
            </div>
          )}
          {viewingExcelDoc && (
            <ExcelSheetModal
              title={viewingExcelDoc.title}
              load={async () => [await jobsApi.getDocumentSheet(jobId, viewingExcelDoc.id)]}
              onClose={() => setViewingExcelDoc(null)}
            />
          )}
          {viewingPageIndex !== null && unclassifiedPages[viewingPageIndex] && (
            <UnclassifiedPageViewer
              jobId={jobId}
              pages={unclassifiedPages}
              index={viewingPageIndex}
              onIndexChange={setViewingPageIndex}
              onClose={() => setViewingPageIndex(null)}
            />
          )}
          {/* The "..." menu on an already-placed document (whole document) or on one of its own
              page thumbnails (that one page only) - for a sheet that genuinely IS two documents
              at once (e.g. one sheet that is both the BL and the Freight Certificate). "Copy and
              send to X" keeps the original and extracts a fresh, independent copy into X too;
              "Move to X" does the same copy and then removes the original (the whole document
              via handleMoveDocumentToSlot/dragging the document card, or just the one page via
              handleMoveDocumentPageToSlot). */}
          {docMenu && (
            <>
              <div
                className="fixed inset-0 z-40"
                onClick={() => setDocMenu(null)}
                onContextMenu={(e) => { e.preventDefault(); setDocMenu(null); }}
              />
              <div
                className="fixed z-50 w-60 overflow-hidden rounded-lg border border-slate-200 bg-white py-1 text-sm shadow-lg dark:border-slate-700 dark:bg-slate-900"
                style={{ left: docMenu.x, top: docMenu.y }}
              >
                {docMenu.mode === null ? (
                  <>
                    <button
                      type="button"
                      onClick={() => setDocMenu({ ...docMenu, mode: "copy" })}
                      className="flex w-full items-center justify-between px-3 py-2 text-left text-slate-700 hover:bg-slate-50 dark:text-slate-200 dark:hover:bg-slate-800"
                    >
                      {docMenu.pageNumber != null ? `Copy page ${docMenu.pageNumber} to` : "Copy and send to"}{" "}
                      <span className="text-slate-400">▸</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => setDocMenu({ ...docMenu, mode: "move" })}
                      className="flex w-full items-center justify-between px-3 py-2 text-left text-slate-700 hover:bg-slate-50 dark:text-slate-200 dark:hover:bg-slate-800"
                    >
                      {docMenu.pageNumber != null ? `Move page ${docMenu.pageNumber} to` : "Move to"}{" "}
                      <span className="text-slate-400">▸</span>
                    </button>
                    {/* Only for a single page. Deleting the WHOLE document already has its
                        own "Remove" on the document row, and putting a second way to do it
                        in here would be two buttons for one action, one of them easy to hit
                        by accident while aiming for a page. */}
                    {docMenu.pageNumber != null && (
                      <>
                        <div className="my-1 border-t border-slate-100 dark:border-slate-800" />
                        <button
                          type="button"
                          onClick={() => {
                            // Confirmed, not undoable: the page is cut out of the PDF and the
                            // file rebuilt without it. Re-uploading the original is the only
                            // way back, and on a mail-created job that means asking the
                            // customer to send it again.
                            if (
                              !window.confirm(
                                `Delete page ${docMenu.pageNumber} from this document?\n\n` +
                                  "The page is removed from the file. This cannot be undone.",
                              )
                            ) {
                              return;
                            }
                            handleDeleteDocumentPage(docMenu.docId, docMenu.pageNumber!);
                            setDocMenu(null);
                          }}
                          className="flex w-full items-center px-3 py-2 text-left text-rose-600 hover:bg-rose-50 dark:text-rose-400 dark:hover:bg-rose-500/10"
                        >
                          Delete page {docMenu.pageNumber}
                        </button>
                      </>
                    )}
                  </>
                ) : docMenu.chosenTdocId === undefined ? (
                  <>
                    <button
                      type="button"
                      onClick={() => setDocMenu({ ...docMenu, mode: null })}
                      className="flex w-full items-center gap-1 px-3 py-2 text-left text-xs font-medium uppercase tracking-wide text-slate-400 hover:bg-slate-50 dark:hover:bg-slate-800"
                    >
                      ‹ {docMenu.pageNumber != null
                        ? `${docMenu.mode === "copy" ? "Copy" : "Move"} page ${docMenu.pageNumber} to`
                        : docMenu.mode === "copy" ? "Copy and send to" : "Move to"}
                    </button>
                    <div className="my-1 border-t border-slate-100 dark:border-slate-800" />
                    {docSlots.filter((s) => s.tdocId !== docMenu.fromTdocId).length === 0 ? (
                      <p className="px-3 py-2 text-xs text-slate-400">No other document type on this template.</p>
                    ) : (
                      docSlots.filter((s) => s.tdocId !== docMenu.fromTdocId).map((s) => {
                        const existing = s.files.filter((f) => f.is_uploaded);
                        return (
                          <button
                            key={s.tdocId}
                            type="button"
                            onClick={() => {
                              if (existing.length === 0) {
                                // Nothing there yet - land as its own document immediately,
                                // same as before this merge step existed.
                                if (docMenu.pageNumber != null) {
                                  if (docMenu.mode === "copy") {
                                    handleCopyDocumentPageToSlot(docMenu.docId, docMenu.pageNumber, s.tdocId);
                                  } else {
                                    handleMoveDocumentPageToSlot(docMenu.docId, docMenu.pageNumber, s.tdocId);
                                  }
                                } else if (docMenu.mode === "copy") {
                                  handleCopyDocumentToSlot(docMenu.docId, s.tdocId);
                                } else {
                                  handleMoveDocumentToSlot(docMenu.docId, s.tdocId);
                                }
                                setDocMenu(null);
                              } else {
                                // Already has one or more documents - ask whether this belongs
                                // WITH one of them (merge) or stays its own, separate entry.
                                setDocMenu({ ...docMenu, chosenTdocId: s.tdocId });
                              }
                            }}
                            className="flex w-full items-center justify-between px-3 py-2 text-left text-slate-700 hover:bg-slate-50 dark:text-slate-200 dark:hover:bg-slate-800"
                          >
                            <span className="truncate">{s.name}</span>
                            {existing.length > 0 && <span className="shrink-0 text-slate-400">▸</span>}
                          </button>
                        );
                      })
                    )}
                  </>
                ) : (
                  (() => {
                    const chosenSlot = docSlots.find((s) => s.tdocId === docMenu.chosenTdocId);
                    const existing = chosenSlot?.files.filter((f) => f.is_uploaded) ?? [];
                    const isMove = docMenu.mode === "move";
                    const keepSeparate = () => {
                      if (docMenu.pageNumber != null) {
                        if (docMenu.mode === "copy") {
                          handleCopyDocumentPageToSlot(docMenu.docId, docMenu.pageNumber, docMenu.chosenTdocId!);
                        } else {
                          handleMoveDocumentPageToSlot(docMenu.docId, docMenu.pageNumber, docMenu.chosenTdocId!);
                        }
                      } else if (docMenu.mode === "copy") {
                        handleCopyDocumentToSlot(docMenu.docId, docMenu.chosenTdocId!);
                      } else {
                        handleMoveDocumentToSlot(docMenu.docId, docMenu.chosenTdocId!);
                      }
                      setDocMenu(null);
                    };
                    return (
                      <>
                        <button
                          type="button"
                          onClick={() => setDocMenu({ ...docMenu, chosenTdocId: undefined })}
                          className="flex w-full items-center gap-1 px-3 py-2 text-left text-xs font-medium uppercase tracking-wide text-slate-400 hover:bg-slate-50 dark:hover:bg-slate-800"
                        >
                          ‹ {chosenSlot?.name}
                        </button>
                        <div className="my-1 border-t border-slate-100 dark:border-slate-800" />
                        {existing.map((f) => (
                          <button
                            key={f.id}
                            type="button"
                            onClick={() => {
                              if (docMenu.pageNumber != null) {
                                handleMergeDocumentPageIntoDocument(docMenu.docId, docMenu.pageNumber, f.id, isMove);
                              } else {
                                handleMergeDocumentIntoDocumentFromMenu(docMenu.docId, f.id, isMove);
                              }
                              setDocMenu(null);
                            }}
                            className="block w-full truncate px-3 py-2 text-left text-slate-700 hover:bg-slate-50 dark:text-slate-200 dark:hover:bg-slate-800"
                          >
                            Merge into {f.original_name ?? "this document"}
                          </button>
                        ))}
                        <div className="my-1 border-t border-slate-100 dark:border-slate-800" />
                        <button
                          type="button"
                          onClick={keepSeparate}
                          className="block w-full truncate px-3 py-2 text-left text-slate-500 hover:bg-slate-50 dark:text-slate-400 dark:hover:bg-slate-800"
                        >
                          Keep as a separate, new document
                        </button>
                      </>
                    );
                  })()
                )}
              </div>
            </>
          )}
          </div>
          {!allUploaded && !readOnly && <p className="mt-3 text-xs text-slate-400">Upload every document — extraction starts on its own once all of them are in.</p>}
        </Card>
      )}

      {/* ---------------- Data Validation ---------------- */}
      {activeTab === "validation" && (
        <Card>
          <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4 dark:border-slate-800">
            <div>
              <h2 className="font-semibold text-slate-900 dark:text-slate-50">Document Cross-Verification</h2>
              <p className="text-xs text-slate-500">The same field compared across documents.</p>
            </div>
            {job.verifications.length > 0 && (
              <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium ${job.all_checks_passed ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300" : "bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300"}`}>
                {job.all_checks_passed ? "✓ All checks passed" : `${unresolved} to review`}
              </span>
            )}
          </div>
          {job.verifications.length === 0 ? (
            <p className="px-5 py-4 text-sm text-slate-400">No cross-document checks configured for this template.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="text-xs uppercase tracking-wider text-slate-500">
                  <tr className="border-b border-slate-200 dark:border-slate-800">
                    <th className="px-5 py-3">Field</th><th className="px-5 py-3">Source 1</th><th className="px-5 py-3">Source 2</th><th className="px-5 py-3 text-right">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {job.verifications.map((v) => {
                    const rowTint =
                      v.accepted || v.status === "match" ? ""
                      : v.status === "mismatch" ? "bg-rose-50/40 dark:bg-rose-500/5"
                      : v.status === "review" ? "bg-amber-50/40 dark:bg-amber-500/5"
                      : "bg-slate-50/60 dark:bg-slate-800/30"; // missing
                    const badge =
                      v.accepted ? { c: "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300", t: "✓ Accepted" }
                      : v.status === "match" ? { c: "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300", t: "✓ Match" }
                      : v.status === "mismatch" ? { c: "bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300", t: "✗ Mismatch" }
                      : v.status === "review" ? { c: "bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300", t: "≈ Review" }
                      : { c: "bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400", t: "— Missing" };
                    const val = (x: string | null) =>
                      x ? <span className="whitespace-pre-line text-slate-900 dark:text-slate-100">{x}</span> : <span className="italic text-slate-400">not found</span>;
                    // A field whose own prompt already reconciled several documents itself
                    // (see _self_verifying_findings on the backend) has no second document to
                    // name - target_document comes back "" for that row.
                    const selfVerifying = v.target_document === "";
                    const canAct = !readOnly && !v.accepted && (v.status === "review" || v.status === "mismatch");
                    return (
                      <tr key={v.link_id} className={`border-b border-slate-100 dark:border-slate-800/60 ${rowTint}`}>
                        <td className="px-5 py-3">
                          <div className="font-medium text-slate-900 dark:text-slate-100">{v.field_label}</div>
                          <div className="text-xs text-slate-400">
                            {selfVerifying ? "Self-verifying" : `${v.source_document} vs ${v.target_document}`}
                          </div>
                        </td>
                        <td className="px-5 py-3"><div className="text-xs text-slate-400">{v.source_document}</div>{val(v.source_value)}</td>
                        <td className="px-5 py-3">
                          {selfVerifying ? <span className="text-slate-300 dark:text-slate-600">—</span> : (
                            <>
                              <div className="text-xs text-slate-400">{v.target_document}</div>
                              {val(v.target_value)}
                            </>
                          )}
                        </td>
                        <td className="px-5 py-3 text-right">
                          <div className="flex items-center justify-end gap-2">
                            <span className={`inline-flex rounded-full px-2 py-0.5 text-xs font-medium ${badge.c}`}>{badge.t}</span>
                            {canAct && (
                              <Button size="sm" variant="secondary" onClick={() => decideVerification(v.link_id, true)}>Accept</Button>
                            )}
                            {!readOnly && v.accepted && (
                              <button onClick={() => decideVerification(v.link_id, false)} className="text-xs text-slate-400 hover:underline">undo</button>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          {!readOnly && (
            <div className="flex items-center justify-end gap-3 border-t border-slate-200 px-5 py-4 dark:border-slate-800">
              {(user?.role === "gk2" ? job.gk2_validation_approved : job.validation_approved) ? (
                <>
                  <span className="text-xs font-medium text-emerald-600 dark:text-emerald-400">
                    ✓ Approved
                  </span>
                  <Button variant="secondary" onClick={() => setActiveTab("submission")}>
                    Continue to ERP Submission →
                  </Button>
                </>
              ) : (
                <>
                  {unresolved > 0 && (
                    <span className="text-xs text-slate-400">
                      {unresolved} cross-check{unresolved === 1 ? "" : "s"} still flagged above —
                      pressing Approved and Proceed accepts the data as-is anyway.
                    </span>
                  )}
                  <Button onClick={approveValidationNow} isLoading={validationApproving}>
                    Approved and Proceed
                  </Button>
                </>
              )}
            </div>
          )}
        </Card>
      )}

      {/* ---------------- ERP Submission ---------------- */}
      {/* Outside every tab block - the button lives on Final Submit. */}
      {excelEditorOpen && job && (
        <ErpExcelEditor
          jobId={jobId}
          readOnly={readOnly}
          submit={erpExcelSubmit(job)}
          onClose={() => setExcelEditorOpen(false)}
          onSaved={() => { jobsApi.getJob(jobId).then(setJob).catch(() => undefined); }}
        />
      )}
      {activeTab === "submission" && (
        <Card className="p-5">
          {(() => {
            // The raw field, not outer_status - "Failed" reads identically whether it came
            // from GK2's own run or an ordinary GK1 entry that never went near GK2, and only
            // gk2_status (null once no GK2 hand-off has happened) tells those apart.
            const gk2Started = job.gk2_status != null;
            const isGk2 = user?.role === "gk2";
            const gk2CanAct = job.gk2_status === "pending" || job.gk2_status === "failed";
            const gk2Skipped = job.gk2_skipped === true;
            const erpRunning = job.gk2_status === "preparing_erp" || job.gk2_status === "entering_erp";
            // Predictive (job.gk2_required, known before Final Submit is pressed) rather than
            // gk2_skipped (only ever set AFTER submission) - lets GK1 see up front whether this
            // job is headed to GK2 or straight to the real ERP, not just after the fact.
            const gk2NotNeeded = !gk2Started && job.gk2_required === false;
            return (
              <div className="mb-4 flex items-center justify-between">
                <div>
                  <h2 className="font-semibold text-slate-900 dark:text-slate-50">
                    {isGk2
                      ? "Final Approve & Proceed"
                      : !isGk2 && job.gk2_status === "failed"
                        ? "Retry & Proceed"
                        : gk2NotNeeded
                          ? "Final Submit"
                          : "Final Submit for Approval"}
                  </h2>
                  <p className="text-xs text-slate-500">
                    {isGk2
                      ? "Give this job its final approval, or send it back for GK1 to fix."
                      : job.gk2_status === "failed"
                        ? "The last ERP entry failed — fix what's wrong, then resubmit."
                        : gk2NotNeeded || gk2Skipped
                          ? "GK2 review isn't required for this shipment type — this goes straight to the real ERP entry."
                          : gk2Started
                            ? "Waiting on GK2's final approval."
                            : "Hand this job over to GK2 for a final approval and the real ERP entry."}
                  </p>
                  {job.excel_entry && job.erp_excel_edited && (
                    <p className="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-1.5 text-xs text-amber-800 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200">
                      Edited Excel in use
                      {job.erp_excel_edited.saved_by ? ` — saved by ${job.erp_excel_edited.saved_by}` : ""}
                      {job.erp_excel_edited.saved_at ? ` on ${formatDateTime(job.erp_excel_edited.saved_at)}` : ""}.
                      {" "}Download and the ERP import use this copy; field changes made after it are not in it.
                      {!readOnly && (
                        <button type="button" onClick={resetEditedExcel} className="ml-2 font-semibold underline hover:text-amber-900">
                          Reset to generated
                        </button>
                      )}
                    </p>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  {job.excel_entry && (
                    <button
                      type="button"
                      onClick={() => setExcelEditorOpen(true)}
                      title="Open the ERP Excel here, add or correct details, and save - Submit to ERP then sends your saved copy"
                      className="inline-flex items-center gap-2 whitespace-nowrap rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm font-medium text-amber-800 shadow-sm transition-colors hover:bg-amber-100 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200 dark:hover:bg-amber-500/20"
                    >
                      <PencilIcon className="h-4 w-4" />
                      Edit ERP Excel
                    </button>
                  )}
                  {job.excel_entry && (
                    <button
                      type="button"
                      onClick={downloadExcel}
                      disabled={excelBusy}
                      title="Download the Excel that goes to the ERP"
                      className="inline-flex items-center gap-2 whitespace-nowrap rounded-xl border border-cyan-200 bg-cyan-50 px-4 py-2.5 text-sm font-medium text-cyan-700 shadow-sm transition-colors hover:bg-cyan-100 disabled:cursor-wait disabled:opacity-60 dark:border-cyan-500/30 dark:bg-cyan-500/10 dark:text-cyan-300 dark:hover:bg-cyan-500/20"
                    >
                      <DownloadIcon className="h-4 w-4" />
                      {excelBusy ? "Preparing…" : "Download ERP Excel"}
                    </button>
                  )}
                  {/* Job actions beside the Excel: "Get checklist" on a job in the ERP without the
                      PDF yet, "Download Checklist" once it has it (ErpActionButtons). */}
                  <ErpActionButtons jobId={job.id} onFinished={() => { void load(); }} />
                  {/* Already in the ERP, and its script can update that ERP job: send it again. */}
                  {!readOnly && job.erp_status === "ok" && job.erp_resubmit_job_no && (
                    <Button
                      variant="secondary"
                      onClick={() => { void runErpResubmit(); }}
                      isLoading={gk2Busy}
                      disabled={gk2Busy}
                      title={`Send this job's Excel again into ERP job ${job.erp_resubmit_job_no}`}
                      className="whitespace-nowrap"
                    >
                      Resubmit to ERP
                    </Button>
                  )}
                  {!readOnly && isGk2 && (
                    <Button
                      onClick={gk2ApproveAndProceed}
                      isLoading={gk2Busy}
                      disabled={!gk2CanAct}
                    >
                      {job.gk2_status === "failed" ? "Retry & Proceed" : "Final Approve & Proceed"}
                    </Button>
                  )}
                  {!readOnly && !isGk2 && !gk2Started && (
                    <button
                      type="button"
                      className="inline-flex items-center gap-2 whitespace-nowrap rounded-xl bg-emerald-600 px-5 py-2.5 text-sm font-semibold text-white shadow-sm shadow-emerald-600/25 transition-colors hover:bg-emerald-500 disabled:cursor-not-allowed disabled:bg-slate-300 disabled:text-slate-500 disabled:shadow-none dark:disabled:bg-slate-700 dark:disabled:text-slate-400"
                      onClick={startFinalSubmit}
                      disabled={gk2Busy || job.status !== "extracted" || !job.validation_approved}
                    >
                      <ArrowRightIcon className="h-4 w-4" />
                      {gk2Busy ? "Submitting…" : gk2NotNeeded ? "Submit to ERP" : "Submit for Approval"}
                    </button>
                  )}
                  {/* GK1's own correct-and-resubmit, scoped to a FAILED ERP run only - the
                      original "pending" sign-off stays GK2's own (see gk2_approve's own
                      backend guard). Every other gk2Started state (mid-run, skipped,
                      submitted) still shows as plain status text below, unchanged. */}
                  {!readOnly && !isGk2 && gk2Started && job.gk2_status === "failed" && (
                    <Button onClick={gk2ApproveAndProceed} isLoading={gk2Busy}>
                      Retry & Proceed
                    </Button>
                  )}
                  {!readOnly && !isGk2 && gk2Started && job.gk2_status !== "failed" && (
                    <span className="text-xs font-medium text-brand-600 dark:text-brand-400">
                      {gk2Skipped
                        ? erpRunning
                          ? "Running the ERP entry…"
                          : "✓ Submitted — GK2 review not required for this shipment type"
                        : "✓ Submitted for GK2 approval"}
                    </span>
                  )}
                </div>
              </div>
            );
          })()}
          {excelError && (
            <div className="mb-4">
              <Alert>{excelError}</Alert>
            </div>
          )}

          {/* GK1 chose Approval for IRN, and GK2 has pressed Final Approve & Proceed - the
              real ERP submission does not run for this job, so there is no progress to show
              here (no spinner, no "preparing"/"entering" banner - job.erp_status is never
              touched on this path). Just says where the job actually is. */}
          {job.gk2_status === "irn_document_process" && (
            <div className="mb-4 rounded-lg border border-slate-200 bg-slate-50 px-4 py-3 text-sm text-slate-600 dark:border-slate-700 dark:bg-slate-800/60 dark:text-slate-300">
              This job is in IRN Document Process.
            </div>
          )}

          {/* The last entry failed. Say what was rejected, point at the red field, and make the
              retry obvious — it re-runs the ERP script with the corrected values, WITHOUT
              re-extracting the documents, so a fixed value is all that changes. */}
          {/* ERP error code (Production Support's failure codes, 2026-12-07): the run that failed
              now, for every kind of failure - the fix card and the red box below say what to
              correct - and every earlier ERP failure, which stays after the job went through. */}
          {entryFailed && job.erp_failure_label && (
            <div className="mb-2 flex flex-wrap items-center gap-2 text-sm text-slate-700">
              <span className="font-medium">ERP error code:</span>
              <Pill tone="rose">{job.erp_failure_number ? `${job.erp_failure_number} · ` : ""}{job.erp_failure_label}</Pill>
              {job.erp_failure_fix && <span className="text-xs text-slate-500">{job.erp_failure_fix}</span>}
            </div>
          )}
          {(job.erp_failure_history?.length ?? 0) > 0 && (
            <div className="mb-2 flex flex-wrap items-center gap-2 text-xs text-slate-500">
              <span className="font-medium text-slate-600">Earlier ERP failures:</span>
              {job.erp_failure_history!.map((f, i) => (
                <span key={i} className="inline-flex items-center gap-1" title={f.reason}>
                  <Pill tone="slate">{f.number ? `${f.number} · ` : ""}{f.label}</Pill>
                  {f.at ? formatDateTime(f.at) : ""}
                </span>
              ))}
            </div>
          )}
          {((entryFailed && job.erp_failure_label) || (job.erp_failure_history?.length ?? 0) > 0) && (
            <ErpErrorCodeList />
          )}
          {!job.erp_help?.items?.length && liveErpItems.length > 0 && (
            <LiveErpCheck items={liveErpItems} onFix={canEditValues ? fixErpItem : undefined} />
          )}
          {!readOnly && entryFailed && !job.erp_help?.items?.length && (
            <div className="mb-4 rounded-lg border border-rose-300 bg-rose-50 px-4 py-3 text-sm dark:border-rose-500/30 dark:bg-rose-500/10">
              <p className="font-semibold text-rose-800 dark:text-rose-300">
                ⚠ The last ERP entry failed
                {job.erp_failed_field ? <> — the ERP rejected <b>{job.erp_failed_field}</b></> : null}
              </p>
              {job.erp_diagnosis && (
                <p className="mt-1 text-xs text-rose-800 dark:text-rose-200">{job.erp_diagnosis}</p>
              )}
              {!job.erp_diagnosis && job.erp_reason && (
                <p className="mt-1 text-xs text-rose-700 dark:text-rose-300">{job.erp_reason}</p>
              )}
              <p className="mt-2 text-xs text-rose-700 dark:text-rose-400">
                {job.erp_failed_field
                  ? "Correct the value outlined in red below, press Save on it, then Run failed job again."
                  : "Correct anything wrong below, press Save, then Run failed job again."}
              </p>
            </div>
          )}
          {/* These fields have their own section on Required Details Review now. Pointing at
              it rather than repeating the boxes here — two editable copies of one field is
              how a value gets typed in the place that is not the one being read. Pressing
              Submit still walks through whatever is unanswered, one at a time, so the fast
              path is unchanged. */}
          {!readOnly && askPending.length > 0 && (
            <div className="mb-4 rounded-lg border border-cyan-300 bg-cyan-50 px-4 py-3 text-sm dark:border-cyan-500/30 dark:bg-cyan-500/10">
              <p className="font-semibold text-cyan-800 dark:text-cyan-300">
                ✎ {askPending.length} field{askPending.length === 1 ? "" : "s"} still need an answer before this entry can be submitted
              </p>
              <p className="mt-1 text-xs text-cyan-700 dark:text-cyan-400">
                {askPending.map((f) => askFieldLabel(f)).join(", ")}
              </p>
              <button
                type="button"
                onClick={() => setActiveTab("extraction")}
                className="mt-2 text-xs font-medium text-cyan-800 underline hover:no-underline dark:text-cyan-300"
              >
                Fill them on Required Details Review →
              </button>
            </div>
          )}
          {/* The per-line boxes and the whole extracted-value listing used to sit here.
              They belong to Required Details Review now — this stage is about the run: press
              Submit, watch it go, and see how it ended. Keeping editable copies here meant
              the same value had two homes, and the one being read was not always the one
              being typed into. */}
          {/* ERP replay result — shown after Submit Entry */}
          {job.erp_status && (
            <div
              className={`mb-4 rounded-lg border px-4 py-3 text-sm ${
                job.erp_status === "ok"
                  ? "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-500/20 dark:bg-emerald-500/10 dark:text-emerald-300"
                  : job.erp_status === "no_script" || job.erp_status === "partial"
                    ? "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-500/20 dark:bg-amber-500/10 dark:text-amber-300"
                    : job.erp_status === "already_submitted"
                      ? "border-violet-200 bg-violet-50 text-violet-800"
                    : "border-rose-200 bg-rose-50 text-rose-800 dark:border-rose-500/20 dark:bg-rose-500/10 dark:text-rose-300"
              }`}
            >
              {job.erp_status !== "ok" && job.erp_status !== "partial" && job.erp_status !== "no_script" &&
              job.erp_status !== "already_submitted" && job.erp_help?.items?.length ? (
                <ErpFixCard
                  help={job.erp_help}
                  jobReference={job.reference ?? job.id}
                  fieldValues={job.field_values}
                  onFix={readOnly ? undefined : fixErpItem}
                  onRetry={!readOnly && job.gk2_status === "failed" ? gk2ApproveAndProceed : undefined}
                  retryBusy={gk2Busy}
                  onOpenExcel={!readOnly && job.excel_entry ? () => setExcelEditorOpen(true) : undefined}
                  onResetExcel={!readOnly && job.erp_excel_edited ? resetEditedExcel : undefined}
                />
              ) : (
              <p className="font-semibold">
                {job.erp_status === "ok"
                  ? "✓ Entered into the ERP and submitted."
                  : job.erp_status === "partial"
                    ? /* Submitted, but not cleanly — the entry may be missing a date, a
                         document or a captured value. Not a re-run: that would duplicate it. */
                      `⚠ Entered and submitted, but some steps failed — check the entry in the ERP before relying on it.${job.erp_reason ? " " + job.erp_reason : ""}`
                  : job.erp_status === "no_script"
                      ? "No ERP script configured for this template — nothing was entered."
                  : job.erp_status === "already_submitted"
                      ? `Job Already Exists — the ERP already has a job for this invoice, so Cancel was pressed and nothing was saved.${job.erp_reason ? " " + job.erp_reason : ""}`
                      : `✗ ERP entry failed.${job.erp_reason ? " " + job.erp_reason : ""}`}
              </p>
              )}
              {showsMachinery && job.erp_final_url && (
                <p className="mt-0.5 text-xs opacity-80">Final page: {job.erp_final_url}</p>
              )}
              {showsMachinery && job.erp_log && job.erp_log.length > 0 && (
                <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap rounded bg-black/5 p-2 font-mono text-[11px] dark:bg-white/5">
                  {job.erp_log.join("\n")}
                </pre>
              )}
              {/* HOW FAR THROUGH. Shown whenever the length of the script is known - while the
                  entry is running, and afterwards from the log it left behind, so a job opened
                  tomorrow still says how far it got. Deliberately outside the screenshot block
                  below: the picture is dropped a few minutes after a run ends, and the progress
                  should not vanish with it. */}
              {/* An operator sees that it is working, without the step numbers. Hiding the
                  progress bar from them would otherwise leave a screen that looks frozen
                  through a run that takes a minute or more. */}
              {!showsMachinery && live?.live && (
                <p className="mt-2 flex items-center gap-2 text-xs">
                  <span className="h-2 w-2 animate-pulse rounded-full bg-cyan-500" />
                  Entering this job into the ERP — this takes a minute or two.
                </p>
              )}
              {showsMachinery && progress && progress.total > 0 && (
                <div className="mt-2">
                  <div className="mb-1 flex items-center justify-between text-xs font-medium">
                    <span>
                      {live?.live ? "Entering" : "Reached"} step {progress.done} of{" "}
                      {progress.total}
                    </span>
                    <span className="tabular-nums opacity-70">{progress.percent}%</span>
                  </div>
                  <div
                    className="h-2 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700"
                    role="progressbar"
                    aria-valuenow={progress.percent}
                    aria-valuemin={0}
                    aria-valuemax={100}
                    aria-label={`ERP entry progress: step ${progress.done} of ${progress.total}`}
                  >
                    <div
                      className={`h-full rounded-full transition-[width] duration-500 ${
                        live?.live
                          ? "bg-cyan-500"
                          : progress.percent === 100
                            ? "bg-emerald-500"
                            : "bg-amber-500"
                      }`}
                      style={{ width: `${progress.percent}%` }}
                    />
                  </div>
                </div>
              )}
              {/* THE LIVE VIEW - shown while the entry is happening, in place of the
                  after-the-fact screenshot. */}
              {live && live.screenshot && (
                <div className="mt-2">
                  <div className="mb-1 flex items-center justify-between text-xs">
                    <span className="inline-flex items-center gap-1.5 font-medium text-cyan-700 dark:text-cyan-300">
                      <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-cyan-500" />
                      {live.live ? "Entering now - live" : "Finished"}
                    </span>
                    <a
                      href={`data:image/png;base64,${live.screenshot}`}
                      target="_blank"
                      rel="noreferrer"
                      className="font-medium text-brand-600 hover:underline dark:text-brand-400"
                    >
                      Open full size ↗
                    </a>
                  </div>
                  <div className="max-h-[32rem] overflow-auto rounded border border-cyan-400 dark:border-cyan-600">
                    <img
                      src={`data:image/png;base64,${live.screenshot}`}
                      alt="The ERP screen as the entry happens"
                      className="block w-full"
                    />
                  </div>
                  {live.log.length > 0 && (
                    <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap rounded bg-black/5 p-2 font-mono text-[11px] dark:bg-white/5">
                      {live.log.slice(-14).join(String.fromCharCode(10))}
                    </pre>
                  )}
                </div>
              )}
              {!live && job.erp_screenshot && (
                <div className="mt-2">
                  <div className="mb-1 flex items-center justify-between text-xs opacity-80">
                    <span>The screen after the entry</span>
                    {/* A full-page capture of a bill of entry is far taller than this panel.
                        Opening it in a tab shows it at its own size, which is the point of
                        capturing it at twice the pixel density in the first place. */}
                    <a
                      href={`data:image/png;base64,${job.erp_screenshot}`}
                      target="_blank"
                      rel="noreferrer"
                      className="font-medium text-brand-600 hover:underline dark:text-brand-400"
                    >
                      Open full size ↗
                    </a>
                  </div>
                  {/* Scrolls rather than squashing: the whole page was captured, so the
                      operator can read down it instead of squinting at a shrunken copy. */}
                  <div className="max-h-[32rem] overflow-auto rounded border border-slate-300 dark:border-slate-700">
                    <img
                      src={`data:image/png;base64,${job.erp_screenshot}`}
                      alt="The ERP screen after the entry"
                      className="block w-full"
                    />
                  </div>
                </div>
              )}
              {/* job.erp_screenshot above is ephemeral - it only arrives in the one response
                  from the run that just fired, and Retry & Proceed's own flow (gk2ApproveAndProceed
                  polling job.gk2_status) never merges a fresh one back into state the way Submit
                  Entry's response does. This falls back to the PERSISTED copy (saved to disk by
                  persist_run_outcome) so the picture of where a failed Retry actually stopped
                  still shows, instead of this banner naming the problem with nothing to look at. */}
              {!live && !job.erp_screenshot && erpFailureShotFile && (
                <div className="mt-2">
                  <div className="mb-1 flex items-center justify-between text-xs opacity-80">
                    <span>The screen after the entry</span>
                    <a
                      href={jobsApi.capturedFileUrl(job.id, erpFailureShotFile)}
                      target="_blank"
                      rel="noreferrer"
                      className="font-medium text-brand-600 hover:underline dark:text-brand-400"
                    >
                      Open full size ↗
                    </a>
                  </div>
                  <div className="max-h-[32rem] overflow-auto rounded border border-slate-300 dark:border-slate-700">
                    <img
                      src={jobsApi.capturedFileUrl(job.id, erpFailureShotFile)}
                      alt="Where the ERP entry stopped"
                      className="block w-full"
                    />
                  </div>
                </div>
              )}
            </div>
          )}
        </Card>
      )}

      {/* ------- ERP Submission: the job once it has settled -------
          Completed AND failed both land here — this panel reports the outcome whichever way
          it went, and narrowing it to "completed" would have silently hidden the failure
          screen, which is the one an operator most needs to see. (The ERP already having a
          record used to be its own separate "duplicate" status - now folded into "failed",
          on the user's own call: just Completed or Failed, nothing else.) */}
      {activeTab === "submission" &&
        (job.status === "completed" || job.status === "failed") && (
        <div className="flex flex-col gap-4">
          {(() => {
            const failed = job.status === "failed" || job.erp_status === "error" || job.erp_status === "failed";
            return (
              <Card className={`flex flex-col items-center justify-center gap-3 px-6 py-10 text-center ${failed ? "border-rose-200 dark:border-rose-500/30" : ""}`}>
                <div className={`flex h-14 w-14 items-center justify-center rounded-2xl ${failed ? "bg-rose-50 text-rose-600 dark:bg-rose-500/10" : "bg-emerald-50 text-emerald-600 dark:bg-emerald-500/10"}`}>
                  {failed ? (
                    <svg className="h-7 w-7" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}><path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" /></svg>
                  ) : (
                    <svg className="h-7 w-7" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}><path strokeLinecap="round" strokeLinejoin="round" d="M5 13l4 4L19 7" /></svg>
                  )}
                </div>
                <h2 className="text-lg font-semibold text-slate-900 dark:text-slate-50">
                  {failed ? "Entry failed" : "Job completed"}
                </h2>
                <p className="max-w-md text-sm text-slate-500 dark:text-slate-400">
                  {failed ? (
                    <>The ERP entry for <b>{job.reference}</b> did not go through. {job.erp_reason}</>
                  ) : (
                    <>The ERP entry for <b>{job.reference}</b> has been submitted. This job now shows as Completed on the dashboard.</>
                  )}
                </p>
                {failed && job.erp_diagnosis && (
                  <div className="mt-1 max-w-lg rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-left dark:border-amber-500/30 dark:bg-amber-500/10">
                    <p className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-amber-700 dark:text-amber-300">
                      What the screen showed
                    </p>
                    <p className="text-sm text-amber-900 dark:text-amber-100">{job.erp_diagnosis}</p>
                  </div>
                )}
                {failed && job.erp_failed_field && (
                  <p className="text-xs text-rose-700 dark:text-rose-300">
                    Stopped at <b>{job.erp_failed_field}</b>
                    {job.erp_failed_value ? <> — value <span className="font-mono">{job.erp_failed_value}</span></> : null}
                  </p>
                )}
                {/* Where it actually stopped. job.erp_screenshot (below) only exists in the one
                    response that fired this exact run - reload the page, or open the job later,
                    and it's gone. This reads the PERSISTED copy instead (see
                    persist_run_outcome's own erp_failure_screenshot), so the picture an operator
                    needs to diagnose a failed Retry & Proceed survives exactly like the Entry
                    Browser's own view does. */}
                {failed && erpFailureShotFile && (() => {
                  const file = erpFailureShotFile;
                  return (
                    <a
                      href={jobsApi.capturedFileUrl(job.id, file)}
                      target="_blank"
                      rel="noreferrer"
                      title="Open the full-size screenshot"
                      className="mt-1 block w-full max-w-lg overflow-hidden rounded-xl border border-rose-200 hover:border-rose-400 dark:border-rose-500/30"
                    >
                      <img
                        src={jobsApi.capturedFileUrl(job.id, file)}
                        alt="Where the ERP entry stopped"
                        className="w-full"
                      />
                    </a>
                  );
                })()}
                {!popup && <Link to={backToJobsPath} className="text-sm text-brand-600 hover:underline">← Back to all jobs</Link>}
              </Card>
            );
          })()}

          {/* Everything the script PICKED out of the ERP. On a failed run this still shows what
              was read before it stopped — the reference may already have been generated. */}
          {job.erp_captured && Object.keys(job.erp_captured).length > 0 && (
            <Card className="p-5">
              <h3 className="mb-1 text-sm font-semibold text-slate-900 dark:text-slate-50">
                Picked from the ERP
              </h3>
              <p className="mb-4 text-xs text-slate-500">
                Values and documents the entry read back out of the ERP for this job.
              </p>
              <div className="flex flex-col gap-3">
                {Object.entries(job.erp_captured)
                  // "internal" picks exist only to be re-entered into a later ERP screen —
                  // showing them would clutter the operator's view with plumbing.
                  .filter(([, raw]) => typeof raw === "string" || (raw.usage ?? "both") !== "internal")
                  .map(([key, raw]) => {
                  // Older runs stored a bare string; newer ones store a record. Handle both so
                  // a job captured before this change still displays.
                  const item = typeof raw === "string"
                    ? { label: key, value: raw, kind: "value", description: "", file: null }
                    : raw;
                  return (
                    <div key={key} className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm font-semibold text-slate-900 dark:text-slate-50">
                          {item.label || key}
                        </span>
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium uppercase text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                          {item.kind || "value"}
                        </span>
                      </div>
                      {item.description && (
                        <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">{item.description}</p>
                      )}
                      {item.kind === "image" && item.file ? (
                        /* The success screenshot — the whole reason for recording that step is
                           that somebody can LOOK at what the ERP ended up showing. A download
                           link is not looking at it. Click to open the full-size picture. */
                        <a
                          href={jobsApi.capturedFileUrl(job.id, item.file)}
                          target="_blank"
                          rel="noreferrer"
                          title="Open the full-size screenshot"
                          className="mt-2 block overflow-hidden rounded-lg border border-slate-200 hover:border-brand-400 dark:border-slate-700"
                        >
                          <img
                            src={jobsApi.capturedFileUrl(job.id, item.file)}
                            alt={item.label || "The ERP screen at the end of the entry"}
                            className="w-full"
                          />
                        </a>
                      ) : item.kind === "document" && item.file ? (
                        <a
                          href={jobsApi.capturedFileUrl(job.id, item.file)}
                          target="_blank"
                          rel="noreferrer"
                          className="mt-2 inline-flex items-center gap-1.5 rounded-lg border border-brand-300 px-3 py-1.5 text-xs font-medium text-brand-700 hover:bg-brand-50 dark:border-brand-500/40 dark:text-brand-300"
                        >
                          ⬇ {item.file}
                        </a>
                      ) : item.value ? (
                        <p className={`mt-2 rounded-lg bg-slate-50 px-3 py-2 font-mono text-sm text-slate-900 dark:bg-slate-800 dark:text-slate-100 ${item.kind === "text" ? "whitespace-pre-wrap" : ""}`}>
                          {item.value}
                        </p>
                      ) : (
                        <p className="mt-2 text-xs italic text-slate-400">nothing was read for this item</p>
                      )}
                    </div>
                  );
                })}
              </div>
            </Card>
          )}
        </div>
      )}

      {/* ---------------- Data Extraction (Required Details Review) ----------------
          Dump Data and Manual Data Entry used to be their own separate stages, each with
          their own tab in the rail. Their content now renders here instead, below the
          extracted values, so everything to fill in before Cross Docs Verification is on
          one screen — nothing about what they show or how a value gets saved has changed. */}
      {activeTab === "extraction" && (
        <div className="flex flex-col gap-4">
          {liveErpItems.length > 0 && (
            <LiveErpCheck items={liveErpItems} onFix={canEditValues ? fixErpItem : undefined} />
          )}
          {!isAdditionalDetailsActive && (
            <ExtractionReview
              job={job}
              jobId={jobId}
              reload={load}
              readOnly={!canEditValues}
              activeFileId={activeFile?.id ?? null}
              setActiveFileId={setActiveFileId}
              insuranceMode={insuranceMode}
              onToggleInsuranceMode={switchInsuranceMode}
              erpFixIds={outlinedIds}
              productTableOpen={productTableOpen}
              onCloseProductTable={() => setProductTableOpen(false)}
            />
          )}

          {/* Formerly the Dump Data tab — the customer's reference-sheet lookups (CTH/RITC). */}
          <DumpDataView job={job} reload={load} readOnly={!canEditValues} />

          {/* Formerly the Manual Data Entry tab — the fields the system asks a person for.
              Selected from the sidebar's own "Additional Details" row, below every document —
              that name is what the operator sees; "Manual Data Entry" stays an internal-only
              name for how the fields are asked and saved, same as it always was. */}
          {isAdditionalDetailsActive && (
            <>
              <Card className="p-5">
                <h2 className="font-semibold text-brand-600 dark:text-brand-400">
                  Additional Details
                </h2>
                <p className="mt-1 text-xs text-slate-500">
                  {manualFields.length === 0
                    ? "This template asks the operator for nothing — every field comes off a document or is worked out."
                    : manualPending.length === 0
                      ? `All ${manualFields.length} field(s) are answered.`
                      : `${manualPending.length} of ${manualFields.length} still to answer. The entry cannot be submitted until they are.`}
                </p>
              </Card>

              {groupedAdditionalDetailsFields.map(({ heading, items }) => {
                // Bill of Entry Type defaults to Advance, and BE Type to Home (H) - both
                // pre-selected, not auto-saved (see ExtractedField's own defaultValue prop), by
                // request: Home is overwhelmingly the common case, so the operator corrects the
                // rare job instead of picking it every time. When Advance is in effect - either
                // already saved, or still just this default - there is no Master Bill of
                // Lading yet either, so MBL No defaults to "NO MBL" instead of a blank box.
                const advanceFv = job.field_values.find(
                  (fv) => fv.row_index == null && fv.label_name === "AdvancePriorNormal",
                );
                const advanceValue =
                  (advanceFv?.corrected_value ?? advanceFv?.extracted_value ?? "").trim() || "A";
                return (
                  <Card key={heading} className="p-5">
                    <h3 className="mb-3 text-sm font-semibold text-slate-900 dark:text-slate-50">
                      {heading}
                    </h3>
                    <div className="grid gap-x-4 gap-y-3 sm:grid-cols-2">
                      {items.map((fv) => {
                        // insurance_amount never renders on its own - it's shown (or not) from
                        // insurance_percentage's own slot below, via InsuranceModeField, so the
                        // toggle only ever appears once per card instead of as two separate rows.
                        if (fv.label_name === "insurance_amount") return null;
                        if (fv.label_name === "insurance_percentage") {
                          return (
                            <div key={fv.id} className="sm:col-span-2">
                              <InsuranceModeField
                                percentageFv={insurancePercentageFv}
                                amountFv={insuranceAmountFv}
                                mode={insuranceMode}
                                onToggle={switchInsuranceMode}
                                readOnly={!canEditValues}
                                reload={load}
                                labelOverridePercentage={fieldLabelOverride(fv.display_label)}
                                labelOverrideAmount={fieldLabelOverride(insuranceAmountFv?.display_label)}
                              />
                            </div>
                          );
                        }
                        const defaultValue =
                          fv.label_name === "AdvancePriorNormal"
                            ? "A"
                            : fv.label_name === "BETypeCode"
                              ? "H"
                              : fv.label_name === "MBL No" && advanceValue === "A"
                                ? "NO MBL"
                                : undefined;
                        const filterByLabel = DYNAMIC_REFERENCE_DROPDOWN_FILTER_BY[fv.label_name];
                        let comboOptions: string[] | undefined;
                        // Admin-typed fixed choices (CustomField.fixed_options), rendered as a
                        // searchable combobox when dropdown_style asks for one - see the
                        // document-tab ExtractedField's own copy of this same logic above for
                        // the full explanation of the three dropdown_style values.
                        const fixedChoicesSearchable =
                          !!fv.fixed_options?.length &&
                          (fv.dropdown_style === "search" || fv.dropdown_style === "search_free");
                        if (fixedChoicesSearchable) {
                          comboOptions = fv.fixed_options!;
                        } else if (fv.custom_field_id && (COMBOBOX_REFERENCE_FIELD_LABELS.has(fv.label_name) || filterByLabel)) {
                          // Both branches used to duplicate this narrowing by hand (one reading
                          // comboReferenceOptions raw, the other filtering it by another job
                          // field's current value first) - see narrowDynamicDropdownOptions'
                          // own docstring for why that's now one function used everywhere a
                          // DYNAMIC_REFERENCE_DROPDOWN_FILTER_BY field's options are rendered.
                          // Erp Entry Name specifically reads the LIVE, not-yet-saved pick (see
                          // liveErpEntryName above) rather than job.field_values' saved value -
                          // otherwise picking a name narrowed nothing until that pick was itself
                          // saved, so the operator had to save once just to see the branch list
                          // narrow, then again to save the branch.
                          comboOptions = narrowDynamicDropdownOptions(
                            fv.label_name,
                            comboReferenceOptions[fv.custom_field_id] ?? [],
                            job,
                            { "Erp Entry Name": liveErpEntryName.toUpperCase() },
                          );
                        }
                        return (
                          <div key={fv.id}>
                            <ExtractedField
                              fv={fv}
                              readOnly={!canEditValues}
                              reload={load}
                              tone={fv.origin === "computed" ? "computed" : undefined}
                              labelOverride={fieldLabelOverride(fv.display_label)}
                              options={
                                fv.fixed_options && fv.fixed_options.length && !fixedChoicesSearchable
                                  ? fv.fixed_options.map(parseFixedOption)
                                  : FIELD_SELECT_OPTIONS[fv.label_name]
                              }
                              defaultValue={defaultValue}
                              hideBlankOption={NO_BLANK_DROPDOWN_OPTION_LABELS.has(fv.label_name)}
                              comboOptions={comboOptions}
                              // By request: the quotation name/branch match must come from the
                              // reference list, not free-typed text that happens to disagree
                              // with it - typing still filters the dropdown below, but only
                              // clicking a result saves anything; blurring with unpicked typed
                              // text reverts to the last saved value instead of saving it.
                              // A fixed-choices field set to "search" (not "search_free") gets
                              // the exact same pick-only treatment, admin-configured instead.
                              comboPickOnly={
                                fv.label_name === "Erp Entry Name" || fv.label_name === "branch_name" ||
                                (fixedChoicesSearchable && fv.dropdown_style === "search")
                              }
                              onDraftChange={
                                fv.label_name === "Erp Entry Name"
                                  ? setLiveErpEntryName
                                  : fv.label_name === "branch_name"
                                    ? setLiveBranchName
                                    : undefined
                              }
                            />
                            {fv.ask_operator_hint && (
                              <p className="mt-1 text-[11px] text-slate-400">{fv.ask_operator_hint}</p>
                            )}
                          </div>
                        );
                      })}
                    </div>

                    {heading === CUSTOMER_HEADING && quotationAddressOptions?.length ? (
                      (() => {
                        // Live, pre-save drafts (see liveErpEntryName/liveBranchName above) -
                        // previews as the operator picks, not only once each is saved.
                        // Compared the way the server stores reference keys (reference_cache.
                        // normalize_key: single spaces, no surrounding " -–—:,;()", upper case) -
                        // a branch such as "3 (3)" is stored as "3 (3", so an exact comparison
                        // never found its address.
                        const norm = (s: string) =>
                          s.split(/\s+/).filter(Boolean).join(" ")
                            .replace(/^[ \-–—:,;()]+|[ \-–—:,;()]+$/g, "").toUpperCase();
                        const nameValue = norm(liveErpEntryName);
                        const branchValue = norm(liveBranchName);
                        const match = quotationAddressOptions.find(
                          (o) =>
                            norm(o.match_values[0] ?? "") === nameValue &&
                            norm(o.match_values[1] ?? "") === branchValue,
                        );
                        return (
                          <div className="mt-3">
                            <label className="mb-1 block text-xs font-medium text-slate-500 dark:text-slate-400">
                              {(job?.field_values ?? []).find((f) => f.label_name === "quotation_address")?.display_label?.trim() ||
                                "Customer Address"}
                            </label>
                            <textarea
                              readOnly
                              disabled
                              rows={3}
                              value={match?.value ?? ""}
                              placeholder={
                                nameValue && branchValue
                                  ? "No address on file for this quotation name/branch."
                                  : "Pick an ERP Quotation Name and ERP Quotation Branch first."
                              }
                              className="w-full resize-none rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-700 placeholder:text-slate-400 dark:border-slate-700 dark:bg-slate-800/60 dark:text-slate-200"
                            />
                          </div>
                        );
                      })()
                    ) : null}
                  </Card>
                );
              })}

              {/* "One value per product line" (perRowAsks) is deliberately not rendered here
                  per request - these duty-notification fields (AIDC, Basic, ...) no longer
                  show on Additional Details. Display only: perRowAsks/ask_operator and the
                  underlying data are unchanged. */}
            </>
          )}
        </div>
      )}

      {/* ---------------- IRN Documents Upload (GK1) / IRN Processing (GK2) ---------------- */}
      {activeTab === "irn" && (
        <div className="space-y-4">
          <Card className="p-6">
            <p className="text-sm font-semibold text-slate-900 dark:text-slate-50">
              {displayLabelFor("irn")}
            </p>

            <div className="mt-4">{renderPrealert()}</div>

            {/* Supporting documents: any file, under a name the uploader chooses. Never OCR'd
                or extracted - purely stored against the job. */}
            <div className="mt-4 rounded-lg border border-slate-200 p-4 dark:border-slate-700">
              <p className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                Supporting Documents
              </p>

              {supportingDocs.length > 0 && (
                <ul className="mt-3 space-y-2">
                  {supportingDocs.map((doc) => (
                    <li
                      key={doc.id}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-slate-50 px-3 py-2 dark:bg-slate-800/60"
                    >
                      <div className="min-w-0">
                        <p className="text-sm font-medium text-slate-800 dark:text-slate-100">
                          {doc.label}
                        </p>
                        <div className="mt-1 flex flex-wrap items-center gap-2">
                          {doc.files.map((f) =>
                            IMAGE_EXTENSIONS.some((ext) => f.original_name.toLowerCase().endsWith(ext)) ? (
                              <SupportingDocFileThumb
                                key={f.stored_as}
                                jobId={jobId}
                                docId={doc.id}
                                storedAs={f.stored_as}
                                name={f.original_name}
                              />
                            ) : (
                              <button
                                key={f.stored_as}
                                type="button"
                                onClick={() =>
                                  openSupportingDocumentFile(doc.id, f.stored_as, f.original_name)
                                }
                                className="text-xs text-brand-600 hover:underline dark:text-brand-400"
                              >
                                {f.original_name}
                              </button>
                            ),
                          )}
                        </div>
                        {renderIrnPlaceholder()}
                      </div>
                      <button
                        type="button"
                        onClick={() => handleIrnDelete(doc.id)}
                        className="text-xs text-rose-600 hover:underline dark:text-rose-400"
                      >
                        Remove
                      </button>
                    </li>
                  ))}
                </ul>
              )}

              <div className="mt-3 flex flex-wrap items-end gap-3">
                <div className="w-56">
                  <Input
                    label="Document name"
                    placeholder="e.g. Certificate of Origin"
                    value={irnLabel}
                    onChange={(e) => setIrnLabel(e.target.value)}
                  />
                </div>
                <div className="flex flex-col gap-1.5">
                  <label className="text-sm font-medium text-slate-700 dark:text-slate-300">
                    File(s)
                  </label>
                  <input
                    type="file"
                    multiple
                    onChange={(e) => setIrnFiles(Array.from(e.target.files ?? []))}
                    className="text-sm text-slate-600 dark:text-slate-300"
                  />
                </div>
                <Button
                  onClick={handleIrnUpload}
                  isLoading={irnUploading}
                  disabled={!irnLabel.trim() || irnFiles.length === 0}
                >
                  Upload
                </Button>
              </div>
              <p className="mt-2 text-xs text-slate-400">
                Optional — attach whatever is relevant under any name you choose, one or many
                files at a time. Nothing is required here.
              </p>
              {irnError && (
                <div className="mt-2">
                  <Alert>{irnError}</Alert>
                </div>
              )}
            </div>
          </Card>

          {/* Completion: GK1's own persisted tick (upload something above, or skip) vs GK2's
              unchanged dummy Approve & Proceed press. */}
          {user?.role === "gk2" ? (
            <Card className="p-8 text-center">
              <p className="mx-auto max-w-md text-sm text-slate-500">
                {irnApproved
                  ? "Marked complete — nothing real runs here yet, this is a stand-in."
                  : "Nothing real runs here yet — press below to mark it complete and move on."}
              </p>
              {irnApproved ? (
                <p className="mt-4 inline-flex items-center gap-1.5 text-sm font-medium text-emerald-600 dark:text-emerald-400">
                  <span className="flex h-5 w-5 items-center justify-center rounded-full bg-emerald-500 text-xs text-white">✓</span>
                  Approved
                </p>
              ) : (
                <Button className="mt-4" onClick={() => setIrnApproved(true)}>
                  Approve & Proceed
                </Button>
              )}
            </Card>
          ) : (
            <Card className="p-6 text-center">
              {job.irn_documents_done ? (
                <p className="inline-flex items-center gap-1.5 text-sm font-medium text-emerald-600 dark:text-emerald-400">
                  <span className="flex h-5 w-5 items-center justify-center rounded-full bg-emerald-500 text-xs text-white">✓</span>
                  Marked complete
                </p>
              ) : (
                <>
                  <p className="mx-auto max-w-md text-sm text-slate-500">
                    Upload a document above if there's anything to attach, then choose one:
                  </p>
                  <div className="mt-3 flex flex-wrap items-center justify-center gap-3">
                    <Button onClick={handleIrnApprove} isLoading={irnApproving}>
                      Approval for IRN
                    </Button>
                    <Button
                      variant="secondary"
                      onClick={handleIrnSkip}
                      isLoading={irnSkipping}
                    >
                      Skip — nothing to attach
                    </Button>
                  </div>
                </>
              )}
            </Card>
          )}
        </div>
      )}

      {/* The stages are chained: this is the only way forward, and it refuses while the
          current one is unfinished. Every screen stays readable either way — what is gated
          is advancing, not looking. Every stage now has its own explicit approve action
          inside its own content (IRN Processing's dummy button included), so this bar is
          just the plain "move on" prompt — it no longer needs a second, stage-specific
          confirm button of its own. */}
      {nextStage && (
        <div className="mt-6 flex items-center justify-between gap-4">
          <p className="text-xs text-slate-400">
            {blockedBecause(activeTab)
              ? "This stage is not finished yet."
              : `Ready to continue to ${displayLabelFor(nextStage.key)}.`}
          </p>
          {(() => {
            const ready = !blockedBecause(activeTab);
            const label = activeTab === "extraction" && nextStage.key === "validation"
              ? "Review Completed — Start Cross-Document Verification"
              : `Next: ${displayLabelFor(nextStage.key)}`;
            return (
              <button
                type="button"
                onClick={goNext}
                title={ready ? undefined : "This stage is not finished yet"}
                className={`group inline-flex items-center gap-2 whitespace-nowrap rounded-xl px-5 py-2.5 text-sm font-semibold transition-all ${
                  ready
                    ? "bg-emerald-600 text-white shadow-md shadow-emerald-600/25 hover:bg-emerald-500 hover:shadow-lg"
                    : "border border-emerald-200 bg-emerald-50 text-emerald-700 shadow-sm hover:bg-emerald-100 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-300 dark:hover:bg-emerald-500/20"
                }`}
              >
                {ready ? <CheckCircleIcon className="h-5 w-5" /> : <ClockIcon className="h-4 w-4" />}
                {label}
                <ArrowRightIcon className="h-4 w-4 transition-transform group-hover:translate-x-0.5" />
              </button>
            );
          })()}
        </div>
      )}

      <Modal
        open={approveOpen}
        onClose={() => setApproveOpen(false)}
        title="You haven't changed anything — is that right?"
      >
        <p className="text-sm text-slate-600 dark:text-slate-300">
          {askPending.length} field{askPending.length === 1 ? "" : "s"} arrived already filled
          in and {askPending.length === 1 ? "was" : "were"} left as {askPending.length === 1 ? "it is" : "they are"}. Approving records
          {askPending.length === 1 ? " it" : " them"} as checked, and the entry can be submitted.
        </p>
        <div className="mt-3 max-h-52 overflow-y-auto rounded-lg border border-slate-200 dark:border-slate-700">
          <table className="w-full text-left text-xs">
            <tbody>
              {askPending.slice(0, 40).map((fv) => (
                <tr key={fv.id} className="border-b border-slate-100 last:border-0 dark:border-slate-800">
                  <td className="px-3 py-1.5 text-slate-500">
                    {askFieldLabel(fv)}
                    {fv.row_index != null && (
                      <span className="ml-1 text-slate-400">· line {fv.row_index}</span>
                    )}
                  </td>
                  <td className="px-3 py-1.5 font-medium text-slate-800 dark:text-slate-200">
                    {askFieldValueText(fv)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {askPending.length > 40 && (
          <p className="mt-1 text-[11px] text-slate-400">
            …and {askPending.length - 40} more.
          </p>
        )}
        {/* Named plainly, because approving a stale duty notification is the mistake this
            step exists to catch — these values change from one year to the next. */}
        <p className="mt-3 text-xs text-slate-400">
          Check the notification numbers are the current ones before approving.
        </p>
        <div className="mt-4 flex items-center justify-between gap-3">
          <button
            type="button"
            onClick={() => setApproveOpen(false)}
            className="text-xs text-slate-500 hover:underline dark:text-slate-400"
          >
            Go back and change something
          </button>
          <Button onClick={approveUnchanged} isLoading={approving}>
            Approve and continue
          </Button>
        </div>
      </Modal>

      <Modal
        open={blocker !== null}
        onClose={() => setBlocker(null)}
        title="Finish the earlier stage first"
      >
        {/* Red, and it names the stage. The old wording described whatever screen you were
            standing on, which was rarely the thing actually blocking you — you can jump
            ahead in the rail, so the unfinished stage is usually one you have already
            walked past. */}
        <div className="rounded-lg border border-rose-300 bg-rose-50 px-4 py-3 dark:border-rose-500/30 dark:bg-rose-500/10">
          <p className="text-sm font-semibold text-rose-800 dark:text-rose-300">
            {blocker ? displayLabelFor(blocker.key) : ""} is not finished
          </p>
          <p className="mt-1 text-sm text-rose-700 dark:text-rose-200">{blocker?.why}</p>
        </div>
        <p className="mt-3 text-xs text-slate-400">
          The stages run in order, so this one has to be settled before the job moves on. You
          can still open any stage to see what is there.
        </p>
        <div className="mt-4 flex items-center justify-between gap-3">
          <button
            type="button"
            onClick={() => setBlocker(null)}
            className="text-xs text-slate-500 hover:underline dark:text-slate-400"
          >
            Stay here
          </button>
          <Button
            onClick={() => {
              const k = blocker?.key;
              setBlocker(null);
              if (k) setActiveTab(k);
            }}
          >
            Go to {blocker ? displayLabelFor(blocker.key) : ""} →
          </Button>
        </div>
      </Modal>

      {/* The job's own extracted data hashed the same as an already-settled job's - almost
          certainly the same shipment's paperwork arriving twice (a resend, a forward, the
          same PDF pulled from two mailboxes). Blocks nothing permanently: Hold just lets the
          operator look around before deciding, Approve treats it as genuinely separate,
          Delete removes it outright. */}
      <Modal
        open={job?.status === "possible_duplicate" && !dupDismissed}
        onClose={() => setDupDismissed(true)}
        title="This job may already exist"
      >
        <div className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 dark:border-amber-500/30 dark:bg-amber-500/10">
          <p className="text-sm font-semibold text-amber-800 dark:text-amber-300">
            Matches {job?.duplicate_of_reference ?? "an existing job"}
          </p>
          <p className="mt-1 text-sm text-amber-700 dark:text-amber-200">
            The documents on this job extracted to the same data as{" "}
            <span className="font-semibold">{job?.duplicate_of_reference ?? "another job"}</span>
            . That usually means the same shipment's paperwork arrived twice — a resend, a
            forward, or the same file pulled from two mailboxes.
          </p>
        </div>
        {job?.duplicate_of_reference && (
          <Link
            to={`/jobs/${job.duplicate_of_job_id}`}
            className="mt-2 inline-block text-xs text-cyan-600 hover:underline dark:text-cyan-400"
          >
            Open {job.duplicate_of_reference} to compare →
          </Link>
        )}
        {dupError && <p className="mt-2 text-xs text-rose-600 dark:text-rose-400">{dupError}</p>}
        <p className="mt-3 text-xs text-slate-400">
          Approve if this is genuinely a separate shipment that happens to match. Delete if it
          is a real repeat. Hold to decide later — this job stays flagged until you do.
        </p>
        <div className="mt-4 flex items-center justify-between gap-3">
          <button
            type="button"
            onClick={() => setDupDismissed(true)}
            disabled={dupBusy}
            className="text-xs text-slate-500 hover:underline dark:text-slate-400 disabled:opacity-50"
          >
            Hold — decide later
          </button>
          <div className="flex gap-2">
            {!isSupport && (
              <Button variant="danger" onClick={deleteDuplicateNow} disabled={dupBusy}>
                Delete
              </Button>
            )}
            <Button onClick={approveDuplicateNow} disabled={dupBusy}>
              Approve — it's a different job
            </Button>
          </div>
        </div>
      </Modal>

      {/* ONE FIELD AT A TIME. Submit used to paint a banner naming what was missing and leave
          the operator to find each one on the page - on a fourteen-line invoice that is a hunt
          through eighty boxes. This asks for them in order, says which line each belongs to,
          and counts down. The last one submits the job itself - through the SAME Final Submit
          for Approval the button runs, so it goes to GK2 (or straight to the ERP when GK2 is
          off for this shipment type). It used to call the old direct ERP entry instead,
          which skipped GK2 entirely for any job that had a field left to fill. */}
      <Modal
        open={fixOpen}
        onClose={() => setFixOpen(false)}
        title={
          fixQueue.length
            ? `Fill in ${fixQueue.length} field${fixQueue.length === 1 ? "" : "s"} to submit`
            : "Ready to submit"
        }
      >
        {fixQueue.length === 0 ? (
          <div>
            <p className="text-sm text-slate-600 dark:text-slate-300">
              Everything is filled in. Submitting the job now.
            </p>
            <div className="mt-4 flex justify-end">
              <Button
                onClick={() => {
                  setFixOpen(false);
                  void submitForGk2Approval();
                }}
              >
                Submit
              </Button>
            </div>
          </div>
        ) : (
          (() => {
            const at = Math.min(fixAt, fixQueue.length - 1);
            const { fv, where } = fixQueue[at];
            const save = async () => {
              const val = fixDraft.trim();
              if (!val) {
                setFixError("This field has to have a value before the entry can be submitted.");
                return;
              }
              setFixSaving(true);
              setFixError(null);
              try {
                await jobsApi.correctFieldValue(fv.id, val);
                await load();
                // The queue is rebuilt from the job, so the one just answered drops out of it
                // and the NEXT unanswered field becomes index 0. Staying put is what advances.
                const remaining = fixQueue.length - 1;
                if (remaining <= 0) {
                  setFixOpen(false);
                  void submitForGk2Approval();
                } else {
                  setFixAt(0);
                  setFixDraft("");
                }
              } catch {
                setFixError("That value could not be saved. Try again.");
              } finally {
                setFixSaving(false);
              }
            };
            return (
              <div>
                <div className="mb-3 flex items-center justify-between">
                  <span className="text-xs font-medium text-slate-500 dark:text-slate-400">
                    {fixQueue.length} left
                  </span>
                  <div className="h-1.5 w-32 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700">
                    <div
                      className="h-full rounded-full bg-brand-500 transition-[width] duration-300"
                      style={{
                        width: `${Math.max(4, 100 - (fixQueue.length * 100) / Math.max(fixQueue.length + at, 1))}%`,
                      }}
                    />
                  </div>
                </div>

                <p className="text-xs uppercase tracking-wide text-slate-400">{where}</p>
                <label
                  htmlFor="fix-value"
                  className="mt-1 block text-base font-semibold text-slate-900 dark:text-slate-50"
                >
                  {fieldLabelOverride(fv.display_label) ?? fv.label_name}
                </label>
                {fv.ask_operator_hint && (
                  <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                    {fv.ask_operator_hint}
                  </p>
                )}
                {(fv.value ?? "").trim() && (
                  <p className="mt-2 text-xs text-slate-500 dark:text-slate-400">
                    Read from the document:{" "}
                    <span className="font-mono text-slate-700 dark:text-slate-200">
                      {fv.value}
                    </span>
                  </p>
                )}
                <input
                  id="fix-value"
                  autoFocus
                  value={fixDraft}
                  onChange={(e) => setFixDraft(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !fixSaving) save();
                  }}
                  placeholder="Type the value"
                  className="mt-3 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-brand-500 focus:outline-none dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
                />
                {fixError && (
                  <p className="mt-2 text-xs text-rose-600 dark:text-rose-400">{fixError}</p>
                )}

                <div className="mt-4 flex items-center justify-between">
                  <button
                    type="button"
                    onClick={() => setFixOpen(false)}
                    className="text-xs text-slate-500 hover:underline dark:text-slate-400"
                  >
                    Close and fill them on the page instead
                  </button>
                  <Button onClick={save} isLoading={fixSaving}>
                    {fixQueue.length === 1 ? "Save and submit" : "Save and next →"}
                  </Button>
                </div>
              </div>
            );
          })()
        )}
      </Modal>

      {/* The ERP run has started and continues on the server: say how long it takes and where
          the result will turn up, then move on. Not dismissible - closing it would leave the
          user on a screen with nothing left to do but wait. */}
      <Modal
        open={erpLeaveIn !== null}
        onClose={leave}
        title="Submitting to the ERP"
        dismissible={false}
      >
        <div className="space-y-3 text-sm text-slate-600 dark:text-slate-300">
          <p>
            <span className="font-semibold text-slate-900 dark:text-slate-50">{job.reference}</span>{" "}
            is being entered in the ERP. This takes a few minutes, so there's no need to wait on
            this screen.
          </p>
          <p>
            {popup
              ? "You can close this window. If the ERP does not take it, the job comes back in your Failed jobs."
              : "You'll get a notification in the bell when it has been submitted, or if it fails."}
          </p>
          <div className="flex items-center justify-between gap-3 pt-2">
            <span className="text-xs text-slate-400">
              {popup ? "" : `Taking you to the dashboard in ${Math.max(erpLeaveIn ?? 0, 0)}s…`}
            </span>
            <Button onClick={leave}>{popup ? "Close window" : "Go to dashboard now"}</Button>
          </div>
        </div>
      </Modal>
      {/* Page level, not inside Document Capture: the header's Print pages opens it from any step. */}
      {printPagesOpen && job && (
        <PrintPagesModal
          jobId={jobId}
          jobReference={job.reference}
          slots={docSlots}
          pages={unclassifiedPages}
          files={unclassifiedFiles}
          docketPages={docketPages(job.docket_format)}
          onClose={() => setPrintPagesOpen(false)}
        />
      )}
    </AppShell>
  );
}

/** Which extracted value is focused right now, and where its mark sits on ITS OWN document
 *  (normalized 0-1, straight off JobFieldValue.mark_x/y/width/height) — lets DocViewer jump
 *  to the right page, zoom in, and draw a box over the exact spot so a person can cross-check
 *  the reading against the source page without hunting for it. */
export type DocHighlight = {
  fieldId: string;
  page: number; // 1-based
  x: number;
  y: number;
  width: number;
  height: number;
};

/** A document viewer for the Data Extraction screen: the page shown at a readable size in
 *  the panel, with zoom and page controls.
 *
 *  It replaced a strip of thumbnails that opened a modal on click. Checking twenty extracted
 *  values against a page means looking from one to the other and back — a picture you have to
 *  open, read, and close again before you can type makes that impossible, and a thumbnail is
 *  far too small to read a printed invoice from.
 *
 *  Pages are fetched through the API (they are behind auth, so a plain <img src> will not do)
 *  and the object URLs are revoked on unmount.
 */
function DocViewer({
  jobId,
  docId,
  pages,
  updatedAt,
  highlight,
}: {
  jobId: string;
  docId: string;
  pages: number;
  /** Bumped when this slot's file is replaced - see JobDocument.updated_at's own comment.
   *  A same-slot reupload keeps docId AND pages identical, so without this the viewer would
   *  keep showing the file that was just deleted instead of fetching the new one. */
  updatedAt: string;
  /** The field currently focused on the right, if its mark belongs to THIS document. */
  highlight?: DocHighlight | null;
}) {
  const [urls, setUrls] = useState<string[]>([]);
  const [page, setPage] = useState(0);
  const [zoom, setZoom] = useState(100);
  const [loading, setLoading] = useState(true);
  const containerRef = useRef<HTMLDivElement>(null);
  const imgRef = useRef<HTMLImageElement>(null);

  useEffect(() => {
    let alive = true;
    const created: string[] = [];
    setLoading(true);
    setPage(0);
    (async () => {
      const out: string[] = [];
      for (let p = 1; p <= pages; p++) {
        try {
          const u = await jobsApi.jobDocPageUrl(jobId, docId, p, updatedAt);
          created.push(u);
          out.push(u);
        } catch {
          /* a page that will not render is skipped rather than breaking the viewer */
        }
      }
      if (alive) {
        setUrls(out);
        setLoading(false);
      } else {
        created.forEach((u) => URL.revokeObjectURL(u));
      }
    })();
    return () => {
      alive = false;
      created.forEach((u) => URL.revokeObjectURL(u));
    };
  }, [jobId, docId, pages, updatedAt]);

  // Jump to the focused field's own page. Keyed on fieldId, not the whole object, so this
  // only fires when a DIFFERENT field is focused — not on every re-render.
  useEffect(() => {
    if (!highlight) return;
    const target = highlight.page - 1;
    if (target >= 0 && target < urls.length) setPage(target);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [highlight?.fieldId, urls.length]);

  // Zoom in enough to actually read the marked value, unless the reader already zoomed in
  // further themselves — this never zooms back OUT while they're cross-checking.
  useEffect(() => {
    if (!highlight || highlight.width <= 0 || highlight.height <= 0) return;
    setZoom((z) => (z < 150 ? 175 : z));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [highlight?.fieldId]);

  // Scroll the highlighted box to the centre of the panel, once the page image at the
  // current zoom has actually finished loading/laying out.
  useEffect(() => {
    if (!highlight || highlight.width <= 0 || highlight.height <= 0) return;
    if (highlight.page - 1 !== page) return;
    const container = containerRef.current;
    const img = imgRef.current;
    if (!container || !img) return;
    const h = highlight;
    const scrollToBox = () => {
      const cRect = container.getBoundingClientRect();
      const iRect = img.getBoundingClientRect();
      const boxCenterX = iRect.left - cRect.left + container.scrollLeft + h.x * iRect.width + (h.width * iRect.width) / 2;
      const boxCenterY = iRect.top - cRect.top + container.scrollTop + h.y * iRect.height + (h.height * iRect.height) / 2;
      container.scrollTo({
        left: Math.max(0, boxCenterX - container.clientWidth / 2),
        top: Math.max(0, boxCenterY - container.clientHeight / 2),
        behavior: "smooth",
      });
    };
    if (img.complete) {
      const id = requestAnimationFrame(scrollToBox);
      return () => cancelAnimationFrame(id);
    }
    img.addEventListener("load", scrollToBox, { once: true });
    return () => img.removeEventListener("load", scrollToBox);
  }, [highlight, page, zoom, urls]);

  if (loading) return <p className="text-sm text-slate-400">Loading the document…</p>;
  if (urls.length === 0) {
    return <p className="text-sm text-slate-400">This document has no pages to show.</p>;
  }

  const showBox = !!highlight && highlight.width > 0 && highlight.height > 0 && highlight.page - 1 === page;

  const btn =
    "flex h-7 w-7 items-center justify-center rounded text-slate-600 transition-colors hover:bg-slate-200 disabled:cursor-default disabled:opacity-30 dark:text-slate-300 dark:hover:bg-slate-700";

  return (
    <div className="flex flex-col">
      <div className="mb-2 flex items-center justify-between gap-2 rounded-lg bg-slate-100 px-2 py-1.5 dark:bg-slate-800">
        <div className="flex items-center gap-1">
          <button type="button" className={btn} onClick={() => setZoom((z) => Math.max(50, z - 25))}
            disabled={zoom <= 50} aria-label="Zoom out">−</button>
          <span className="w-12 text-center text-xs tabular-nums text-slate-500">{zoom}%</span>
          <button type="button" className={btn} onClick={() => setZoom((z) => Math.min(400, z + 25))}
            disabled={zoom >= 400} aria-label="Zoom in">+</button>
          <button
            type="button"
            onClick={() => setZoom(100)}
            className="ml-1 rounded px-2 py-1 text-[11px] text-slate-500 hover:bg-slate-200 dark:hover:bg-slate-700"
          >
            Fit
          </button>
        </div>
        {urls.length > 1 && (
          <div className="flex items-center gap-1">
            <button type="button" className={btn} onClick={() => setPage((n) => Math.max(0, n - 1))}
              disabled={page === 0} aria-label="Previous page">‹</button>
            <span className="text-xs tabular-nums text-slate-500">
              {page + 1} of {urls.length}
            </span>
            <button type="button" className={btn} onClick={() => setPage((n) => Math.min(urls.length - 1, n + 1))}
              disabled={page >= urls.length - 1} aria-label="Next page">›</button>
          </div>
        )}
        <a
          href={urls[page]}
          target="_blank"
          rel="noopener noreferrer"
          className="rounded px-2 py-1 text-[11px] text-brand-600 hover:underline dark:text-brand-400"
        >
          Open full size
        </a>
      </div>
      {/* Both axes scroll: zoomed past the panel width, the page has to be pannable sideways
          or the right-hand column of an invoice becomes unreachable. */}
      <div
        ref={containerRef}
        className="h-[34rem] overflow-auto rounded-lg border border-slate-200 bg-slate-50 dark:border-slate-700 dark:bg-slate-900"
      >
        <div className="relative inline-block">
          <img
            ref={imgRef}
            src={urls[page]}
            alt={`Page ${page + 1}`}
            style={{ width: `${zoom}%` }}
            className="block max-w-none"
          />
          {showBox && (
            <div
              className="pointer-events-none absolute rounded-sm ring-2 ring-amber-400 bg-amber-300/25 transition-all duration-300 dark:ring-amber-300 dark:bg-amber-400/20"
              style={{
                left: `${highlight!.x * 100}%`,
                top: `${highlight!.y * 100}%`,
                width: `${highlight!.width * 100}%`,
                height: `${highlight!.height * 100}%`,
              }}
            />
          )}
        </div>
      </div>
    </div>
  );
}

/** Dump Data — the values this job took from the customer's own reference sheet.
 *
 * Only those. The workbook has 298 columns across eight sheets, and showing them was a wall
 * of dashes that answered no question anyone had: what is worth checking before an entry
 * goes is the handful of values nobody read off a document and nobody typed — the CTH and
 * RITC looked up from a part code.
 *
 * They are editable here, because a part number missing from the sheet is deliberately left
 * blank rather than guessed, and this is where you would notice.
 */
function DumpDataView({
  job,
  reload,
  readOnly,
}: {
  job: JobDetail;
  reload: () => Promise<void>;
  readOnly: boolean;
}) {
  // self_filled is the server's own flag for "answered from the reference sheet", the same
  // one the submit gate uses — so this screen cannot drift from what the system believes.
  //
  // A row that carries an actual document line item (a mark read straight off the invoice)
  // now shows its own reference-sheet lookup right there on that same card, under Required
  // Details Review - see ExtractionReview's lineRows/lookedUpByRow. Showing it again here, in
  // a second "Line 1" disconnected from the part code it was looked up for, would just be the
  // same value in two places. Only a row with NO document line item of its own - or the
  // job-level fields at row_index null - still needs a home, and this is it.
  const rowsWithDocumentLineItem = useMemo(() => {
    const set = new Set<number>();
    for (const fv of job.field_values) {
      if (fv.row_index != null && fv.mark_id && fv.origin === "document") set.add(fv.row_index);
    }
    return set;
  }, [job.field_values]);

  const lookedUp = useMemo(() => {
    const rows = new Map<number, JobFieldValue[]>();
    for (const fv of job.field_values) {
      if (fv.self_filled !== true || fv.hidden_from_capture) continue;
      if (fv.row_index != null && rowsWithDocumentLineItem.has(fv.row_index)) continue;
      const key = fv.row_index ?? 0;
      const arr = rows.get(key) ?? [];
      arr.push(fv);
      rows.set(key, arr);
    }
    return [...rows.entries()]
      .sort((a, b) => a[0] - b[0])
      .map(([line, items]) => ({
        line,
        items: items.sort((a, b) => a.label_name.localeCompare(b.label_name)),
        // What the line is, so a code is checked against a product rather than a number.
        context:
          job.field_values.find(
            (f) =>
              f.row_index === line &&
              f.self_filled !== true &&
              /descri/i.test(f.label_name) &&
              (f.value ?? "").trim(),
          )?.value ?? "",
      }));
  }, [job.field_values, rowsWithDocumentLineItem]);

  const all = lookedUp.flatMap((r) => r.items);
  const missing = all.filter((fv) => !(fv.value ?? "").trim()).length;
  const mergedElsewhere = job.field_values.filter(
    (fv) =>
      fv.self_filled === true &&
      !fv.hidden_from_capture &&
      fv.row_index != null &&
      rowsWithDocumentLineItem.has(fv.row_index),
  ).length;

  if (all.length === 0) {
    return (
      <Card className="p-8 text-center">
        <p className="text-sm text-slate-500">
          {mergedElsewhere > 0
            ? `${mergedElsewhere} value(s) looked up from the reference sheet are shown on their own product line under Required Details Review.`
            : "Nothing on this job is looked up from a reference sheet."}
        </p>
      </Card>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      <Card className="p-5">
        <div className="flex items-baseline justify-between gap-3">
          <h2 className="font-semibold text-brand-600 dark:text-brand-400">Dump Data</h2>
          {missing > 0 && (
            <span className="rounded bg-amber-100 px-2 py-0.5 text-[11px] font-medium text-amber-800 dark:bg-amber-500/15 dark:text-amber-300">
              {missing} not found
            </span>
          )}
        </div>
        <p className="mt-1 text-xs text-slate-500">
          {all.length} value(s) looked up in the customer's own export by part code. A part
          that is not on the sheet, or one the sheet gives two codes for, is left blank rather
          than guessed — type it here and it goes into the dump.
        </p>
        <div className="mt-3">
          <ColourKey />
        </div>
      </Card>

      {lookedUp.map(({ line, items, context }) => (
        <Card key={line} className="p-5">
          {line > 0 && (
            <p className="mb-3 flex items-baseline gap-2 text-xs">
              <span className="font-semibold text-slate-500">Product {line}</span>
              {context && <span className="min-w-0 truncate text-slate-400">{context}</span>}
            </p>
          )}
          <div className="grid gap-x-4 gap-y-3 sm:grid-cols-2">
            {items.map((fv) => (
              <ExtractedField
                key={fv.id}
                fv={fv}
                readOnly={readOnly}
                reload={reload}
                tone="reference"
              />
            ))}
          </div>
        </Card>
      ))}
    </div>
  );
}


/** The colour language, defined ONCE and shown the same on every screen.
 *
 * Both screens had their own three-item legend listing only the colours that screen could
 * produce, so blue was explained on one and simply absent from the other — a reader could
 * not learn what the colours mean without visiting both. The key is the same everywhere;
 * what changes is which of them you happen to see.
 */
function ColourKey() {
  const items: { cls: string; label: string }[] = [
    {
      cls: "border-cyan-200 bg-cyan-50 dark:border-cyan-500/30 dark:bg-cyan-500/10",
      label: "read off a document",
    },
    {
      cls: "border-emerald-200 bg-emerald-50 dark:border-emerald-500/30 dark:bg-emerald-500/10",
      label: "from the reference sheet",
    },
    {
      cls: "border-violet-200 bg-violet-50 dark:border-violet-500/30 dark:bg-violet-500/10",
      label: "worked out from a document",
    },
    {
      cls: "border-amber-200 bg-amber-50 dark:border-amber-500/30 dark:bg-amber-500/10",
      label: "you changed it",
    },
    {
      cls: "border-rose-300 bg-rose-50/60 dark:border-rose-500/40 dark:bg-rose-500/10",
      label: "blank — nothing found",
    },
  ];
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-slate-500">
      {items.map((i) => (
        <span key={i.label} className="flex items-center gap-1.5">
          <span className={`h-3 w-3 rounded-sm border ${i.cls}`} />
          {i.label}
        </span>
      ))}
    </div>
  );
}

/** One extracted field, editable in place.
 *
 * Shows the CURRENT value — the correction if one was typed, otherwise what extraction read.
 * Saving on blur rather than behind a Save button: an operator checking twenty fields against
 * a page should not have to press twenty buttons, and a value left half-typed and navigated
 * away from is the commonest way to lose work.
 *
 * A field that has been corrected is marked, so it stays obvious which values came off the
 * page and which a person overrode.
 */
function ExtractedField({
  fv,
  readOnly,
  reload,
  small,
  tone,
  note,
  onFocusField,
  labelOverride,
  options,
  defaultValue,
  hideBlankOption,
  multiline,
  wrapLabel,
  subgrid,
  after,
  flagged,
  flagNote,
  hint: hintProp,
  comboOptions: comboOptionsProp,
  comboPickOnly: comboPickOnlyProp,
  asyncSearchPicker,
  onBeforeSave,
  onDraftChange,
  transformBeforeSave,
  neverEdited,
  digitsOnly,
  tariffSearch,
  id,
  headerExtra,
}: {
  fv: JobFieldValue;
  readOnly: boolean;
  reload: () => Promise<void>;
  small?: boolean;
  /** Where the value came from, painted onto the box itself: green from the customer's
   *  reference sheet, blue read off a document. An empty box stays plain — nothing came
   *  from anywhere, so there is no source to show. */
  tone?: "reference" | "document" | "computed";
  /** A line under the box. Used to say when this copy of a field is a cross-check rather
   *  than the one the entry actually uses. */
  note?: string;
  /** Data Extraction only: tell the document preview which value is focused, so it can jump
   *  to and highlight this field's mark on the page. */
  onFocusField?: (fv: JobFieldValue) => void;
  /** Display label only - fv.label_name (the template's own configured name) is unchanged,
   *  so nothing that matches on it elsewhere is affected. */
  labelOverride?: string;
  /** A fixed, short set of valid values reads better as a dropdown than free text. */
  options?: FieldSelectOption[];
  /** Shown pre-selected/pre-filled when this field has no value of its own yet (never saved
   *  until the operator actually interacts with it, or another field's own value triggers an
   *  auto-fill - see MBL No's "NO MBL" default). Mirrors how a pre-filled-but-unconfirmed
   *  value already works everywhere else: still needs an explicit confirm before it counts as
   *  answered. */
  defaultValue?: string;
  /** A dropdown whose options already cover every real possibility (Advance/Prior/Normal,
   *  Transaction/Deferred) reads better with no blank choice to accidentally pick. */
  hideBlankOption?: boolean;
  /** A full address reads better as a few short lines in a taller box than as one long line
   *  scrolled sideways through - see MULTILINE_FIELD_LABELS. */
  multiline?: boolean;
  /** A label too long to read under the default single-line truncate - see
   *  WRAP_LABEL_FIELD_LABELS. */
  wrapLabel?: boolean;
  /** Inside a document tab's field grid: the field spans two rows of its parent's subgrid -
   *  label row, then box row - so every box on a line starts at the same height, whatever
   *  each label wraps to and whatever caption sits under a neighbour's box. */
  subgrid?: boolean;
  /** Rendered at the end of the box row (under the box), e.g. a reference search picker. */
  after?: ReactNode;
  /** Painted red regardless of tone/corrected state, with `flagNote` shown under it - e.g. a
   *  product description that was translated from another language, so the operator knows to
   *  double-check it against the original printed text rather than trusting it blindly. */
  flagged?: boolean;
  flagNote?: string;
  /** A static, lightly-styled caption under the box - background on a business rule applied
   *  to this field (e.g. TOI's own EXW/FCA -> FOB mapping), not a warning and not tied to
   *  this job's own data the way `note`/`flagNote` are. */
  hint?: string;
  /** Previously-typed values offered alongside free text (see COMBOBOX_REFERENCE_FIELD_LABELS) -
   *  unlike `options`, picking one of these never closes off typing something new, UNLESS
   *  `comboPickOnly` is also set. */
  comboOptions?: string[];
  /** Only meaningful alongside `comboOptions`. By request (ERP Quotation Name/Branch): the
   *  value must come from the list, not free-typed text that happens to disagree with it.
   *  Typing still filters the dropdown exactly as before; clicking a result still saves
   *  immediately; but blurring with typed-and-unpicked text reverts to the last saved value
   *  instead of saving it. */
  comboPickOnly?: boolean;
  /** A single merged search-and-pick box for a reference-backed field too large to ever offer
   *  as a plain dropdown (ERP Consignee Name's ~25,000 organizations) - replaces the box +
   *  separate ReferenceSearchPicker underneath it that used to render for this one field (by
   *  request: one box, not two, and no free-typed value can ever disagree with the matched
   *  reference row - only a picked search result ever saves). Mutually exclusive with
   *  `options`/`comboOptions`. */
  asyncSearchPicker?: {
    jobId: string;
    customFieldId: string;
    placeholder?: string;
    /** Scopes the search to one country (ERP Consignee Country's own current value) - passed
     *  through to searchCustomFieldReferenceValues AS-IS, including "" (no country picked yet,
     *  which the backend deliberately returns zero results for rather than searching every
     *  country at once). `undefined` here means this field has no country concept at all. */
    country?: string;
    onPick: (value: string) => Promise<void>;
  };
  /** Never show the "edited" badge, however the value got there. For a field whose value is
   *  WRITTEN BY SOMETHING ELSE on the same card - the CTH and RITC No. that a Dump/Document
   *  pick fills in - every single value is a "correction" in the database sense, so the badge
   *  lit up permanently on a field the operator had never typed into. Same reasoning as the
   *  origin "fixed" exemption just below, which it sits alongside rather than replaces. */
  neverEdited?: boolean;
  /* A box on a product card writes ONE line and nothing else. It used to carry a typed CTH
   * to every other line of the invoice, with an "only this line" button to hold it back -
   * and because a carry leaves every line it touched holding the same value, the next
   * correction found them all "following along" and took them all again. One hundred and
   * forty-four lines could end up as whatever was typed last (JOB-107320). Changing several
   * lines at once is the Apply CTH button's job - all products, a range of product numbers,
   * or every line currently on one code - where the operator says outright what they mean. */
  /** Digits only, exactly this many of them. A CTH is eight digits - not "up to eight", so a
   *  shorter one is an UNFINISHED code rather than a different one, and is kept in the box
   *  without being saved until it is whole. Filtered on the way IN as well, because a paste
   *  out of a spreadsheet routinely carries "8482 4000 90" or "8482400090.0" and keeping just
   *  the digits is what the operator meant every time. */
  digitsOnly?: number;
  /** Indian Customs Tariff search on this box (the CTH answer box, template with the tariff on):
   *  typing 4-7 digits offers the tariff codes that start with them. */
  tariffSearch?: boolean;
  /** Runs before a save reaches the server - resolve false to cancel the save outright (the
   *  draft stays as typed, nothing is sent). Insurance Rate (%) uses this to require an
   *  uploaded certificate or a typed reason first (see InsuranceCertificatePopup) - every other
   *  field leaves this unset and saves exactly as before. */
  onBeforeSave?: (value: string) => Promise<boolean>;
  /** Fires on every keystroke/pick, BEFORE any save - the saved value (fv.corrected_value)
   *  only updates once the operator blurs/commits. A caller previewing something derived from
   *  this field live (e.g. ERP Quotation Address, keyed on ERP Quotation Name + ERP Quotation
   *  Branch) needs the in-progress draft, not the last-saved value. */
  onDraftChange?: (value: string) => void;
  /** Normalizes the draft right before it's sent (e.g. Shipment Country Code's own
   *  lowercase-to-uppercase conversion) - runs BEFORE onBeforeSave, which validates/rejects,
   *  never transforms. */
  transformBeforeSave?: (value: string) => string;
  /** DOM id on the root element - lets a caller scroll/center this exact box into view (see
   *  blockApproval's "drag the user to where the empty field is"). */
  id?: string;
  /** Shown in the field's own header row, beside its label - not below the box. */
  headerExtra?: ReactNode;
}) {
  // A box feeding an ERP country / currency code column (fv.erp_master, app/core/erp_rules.py):
  // a search dropdown - type "po", pick "PL - Poland", PL is saved and sent. Only when the
  // field has no list of its own.
  const masterKind = !options && !asyncSearchPicker && !comboOptionsProp ? (fv.erp_master ?? null) : null;
  const [masterList, setMasterList] = useState<MasterEntry[] | null>(null);
  useEffect(() => {
    if (!masterKind) { setMasterList(null); return; }
    let live = true;
    getMasterList(masterKind).then((l) => { if (live) setMasterList(l); }).catch(() => undefined);
    return () => { live = false; };
  }, [masterKind]);
  const comboLabels = useMemo(
    () => (masterList ? Object.fromEntries(masterList.map((m) => [m.code, m.name])) as Record<string, string> : undefined),
    [masterList],
  );
  const comboOptions = masterList ? masterList.map((m) => m.code) : comboOptionsProp;
  const comboPickOnly = masterList ? true : comboPickOnlyProp;
  const currentCode = (fv.value ?? "").trim().toUpperCase();
  const hint = hintProp ?? (comboLabels && currentCode
    ? (comboLabels[currentCode] !== undefined
        ? `${currentCode} = ${comboLabels[currentCode] || currentCode}`
        : masterKind === "country_name"
          ? `"${fv.value}" is not a country on the list - pick one from the list`
          : `"${fv.value}" is not a ${masterKind} code - pick one from the list`)
    : undefined);
  const current = fv.corrected_value ?? fv.extracted_value ?? "";
  const [draft, setDraft] = useState(current || defaultValue || "");
  // Indian Customs Tariff: while a code is being typed (4-7 digits), the tariff codes that start
  // with it are offered under the box - only codes from the tariff can be saved (server check).
  const [tariffHits, setTariffHits] = useState<TariffCode[]>([]);
  useEffect(() => {
    if (!tariffSearch || draft.length < 4 || draft.length >= CTH_LENGTH) {
      setTariffHits([]);
      return;
    }
    let live = true;
    const t = window.setTimeout(() => {
      searchTariff({ q: draft, page: 1, page_size: 30 })
        .then((r) => { if (live) setTariffHits(r.rows); })
        .catch(() => { if (live) setTariffHits([]); });
    }, 250);
    return () => { live = false; window.clearTimeout(t); };
  }, [tariffSearch, draft]);
  // multiline only: grows the box's own height to fit the content instead of a fixed row
  // count - a short value stays compact, a long wrapped address gets as many lines as it
  // actually needs. Measures the real rendered height (scrollHeight) rather than guessing a
  // line count from character width, so it tracks the box's own current width (half or full)
  // correctly either way.
  const multilineRef = useRef<HTMLTextAreaElement | null>(null);
  useEffect(() => {
    const el = multilineRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
  }, [draft]);
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(false);
  // Anchors the comboOptions/asyncSearchPicker dropdown panels below (see FloatingPanel) to
  // this field's own input wrapper, so they can be portaled out from under this Card's own
  // overflow-hidden instead of being clipped by it.
  const boxWrapRef = useRef<HTMLDivElement | null>(null);
  const [comboOpen, setComboOpen] = useState(false);
  const [comboQuery, setComboQuery] = useState("");
  // asyncSearchPicker's own state - a debounced server-side search, same mechanism
  // ReferenceSearchPicker already used as a separate component, now inlined into this same
  // box instead of rendered as a second box underneath it.
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<jobsApi.CustomFieldReferenceSearchResult[]>([]);
  const [searchLoading, setSearchLoading] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);

  // The job reloads after every save, so props change under us; re-sync unless the operator
  // is mid-edit on this very box.
  useEffect(() => {
    const next = current || defaultValue || "";
    setDraft(next);
    onDraftChange?.(next);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [current, defaultValue]);

  useEffect(() => {
    if (!asyncSearchPicker) return;
    // A country-scoped field (asyncSearchPicker.country !== undefined) with no country picked
    // yet never even calls the server - it would only come back empty anyway (see the backend's
    // own country-required rule), and skipping the call entirely lets the "pick a country
    // first" message below show instantly instead of after a round trip.
    if (searchQuery.trim().length < 2 || (asyncSearchPicker.country !== undefined && !asyncSearchPicker.country.trim())) {
      setSearchResults([]);
      setSearchLoading(false);
      return;
    }
    let cancelled = false;
    setSearchLoading(true);
    const handle = setTimeout(() => {
      jobsApi
        .searchCustomFieldReferenceValues(
          asyncSearchPicker.jobId, asyncSearchPicker.customFieldId, searchQuery.trim(), asyncSearchPicker.country,
        )
        .then((found) => {
          if (!cancelled) setSearchResults(found);
        })
        .catch(() => {
          if (!cancelled) setSearchResults([]);
        })
        .finally(() => {
          if (!cancelled) setSearchLoading(false);
        });
    }, 300);
    return () => {
      cancelled = true;
      clearTimeout(handle);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchQuery, asyncSearchPicker?.jobId, asyncSearchPicker?.customFieldId, asyncSearchPicker?.country]);

  const dirty = draft !== current;

  // A NUMBER field - the admin picked "Number (decimals)" in the wizard, which saves the one
  // shared NUMBER_PATTERN. Recognised here by that pattern rather than by the field's name,
  // because naming is exactly what cannot be trusted for this: "CountryOfShipmentCode" and
  // "ERP Consignee Country" both contain "count", "Gross Weight Unit" holds "KGS", and
  // "Basic Duty/Notn." holds "057/2017" - a notification number, not an amount. Every one of
  // those would have been caught by a list of numeric-sounding labels.
  const numericField = isNumberPattern(fv.validation_pattern) && !readOnly;

  // The format complaint, shown UNDER the box instead of in a window.alert. An alert steals
  // focus, has to be dismissed before the value can be corrected, and is gone the moment it
  // is - so the operator is left looking at a box with no indication of what was wrong.
  const [formatError, setFormatError] = useState<string | null>(null);

  // A DATE field - FieldMark.date_picker / CustomField.date_picker, ticked once by an admin
  // in the Template Creation Wizard. Adds a calendar button at the right of the box; the box
  // itself is untouched and still typed into exactly as before.
  //
  // Deliberately NOT a replacement for the text box. An <input type="date"> can only display a
  // date it can parse, so a value this app cannot read - OCR noise like "15 MAR 26", a smudged
  // year, a blank where extraction found nothing - would render as an EMPTY calendar, which
  // reads as "there is nothing here" when there is in fact something here that needs fixing.
  // Keeping the text box means the operator always sees what the document actually said.
  //
  // Only ever on a plain text box: a dropdown, a multi-line box and the two search pickers all
  // own their own right-hand edge, and all three are the wrong shape for a date anyway.
  const dateField = !!fv.date_picker && !options && !multiline && !asyncSearchPicker
    && !comboOptions && !readOnly;

  const saveValue = async (value: string) => {
    if (readOnly) return;
    let transformed = transformBeforeSave ? transformBeforeSave(value) : value;
    // Admin-settable format check + auto-uppercase (FieldMark/CustomField.validation_pattern/
    // validation_uppercase) - applies to every field everywhere ExtractedField renders, same
    // enforcement point the earlier hand-coded TOI/CustomsHouseCode/Shipment Country Code
    // checks already use (onBeforeSave/transformBeforeSave), just driven by real data instead
    // of a per-field hardcoded check. A caller-provided transformBeforeSave/onBeforeSave (those
    // three fields, for now) still runs first/instead - this never overrides them.
    if (fv.validation_uppercase) transformed = transformed.trim().toUpperCase();
    if (onBeforeSave) {
      const proceed = await onBeforeSave(transformed);
      if (!proceed) return;
    } else if (fv.validation_pattern && transformed.trim()) {
      // Server-side already rejects an unparseable pattern at save time (see
      // _check_validation_pattern) - this try/catch only guards against something that was
      // somehow saved before that check existed, so a bad pattern fails OPEN (nothing blocked)
      // rather than crashing the save outright.
      try {
        if (!new RegExp(`^(?:${fv.validation_pattern})$`).test(transformed.trim())) {
          setFormatError(
            fv.validation_message || `${fieldLabelOverride(fv.display_label) ?? fv.label_name} does not match the required format.`,
          );
          return;
        }
        setFormatError(null);
      } catch {
        /* malformed pattern - treat as no restriction */
      }
    }
    setSaving(true);
    setFailed(false);
    try {
      // ONE line. This box used to carry what was typed to every other product line of the
      // invoice as well - see the note on the props above for why it no longer does, and
      // Apply CTH for how several lines are changed on purpose.
      await jobsApi.correctFieldValue(fv.id, transformed);
      // The box otherwise kept showing exactly what was typed (e.g. "fob") until a full
      // reload re-synced it from the server - transformBeforeSave's own upper-cased value
      // (e.g. "FOB") is what was actually saved, so show that immediately rather than make
      // the operator refresh the page to see it.
      if (transformed !== value) setDraft(transformed);
      setFormatError(null);
      await reload();
    } catch (err) {
      setFailed(true);
      // A save the server refused ON PURPOSE says why (e.g. "MAWB Date can only be filled when
      // MAWB Number has a value") - show that under the box instead of a bare "could not save".
      // 422 too: a CTH outside the Indian Customs Tariff is refused that way, and the operator
      // saw only "could not save" with the box still holding the typed code (JOB-34236C).
      if (axios.isAxiosError(err) && (err.response?.status === 400 || err.response?.status === 422)
          && typeof err.response.data?.detail === "string") {
        setFormatError(err.response.data.detail);
      }
    } finally {
      setSaving(false);
    }
  };

  const commit = async () => {
    if (!dirty || readOnly) return;
    // An incomplete tariff heading is not a different code, it is an unfinished one - and one
    // of those reached five product lines on JOB-3151A3 before anybody noticed. The box keeps
    // what was typed so the operator can finish it; nothing goes to the database until it is
    // whole. Clearing the box entirely is still allowed.
    // Said under the box - quietly keeping a 7-digit "6109200" looked like a save that did not
    // take (JOB-34236C).
    if (digitsOnly && draft !== "" && draft.length !== digitsOnly) {
      setFormatError(`${draft.length} of ${digitsOnly} digits - not saved until all ${digitsOnly} are typed.`);
      return;
    }
    await saveValue(draft);
  };

  const pickFromSearch = async (value: string) => {
    setSaving(true);
    setFailed(false);
    try {
      await asyncSearchPicker!.onPick(value);
    } catch {
      setFailed(true);
    } finally {
      setSaving(false);
    }
  };

  // A hardcoded ERP-entry field (origin "fixed" - CustomField.kind == "hardcoded") is never
  // read off a document, so there is no reading for the operator to have corrected: typing or
  // picking its value IS the normal flow and must never be flagged "edited", however often it
  // is changed. Found live on JOB-E7D0A0, where Bill of Entry Type (A), Duty Payment Method
  // (T), Destination (Chennai), ERP Consignee Country (INDIA), ERP Quotation Name and
  // Insurance Rate (1.125) each carried a corrected_value IDENTICAL to its extracted one -
  // the operator had simply re-picked the value already showing in each dropdown, and all six
  // lit up. Deliberately NOT "hide it whenever the value did not change": that would still
  // flag these the moment someone genuinely edits one, which is exactly what must not happen.
  // Every other field is untouched - a document mark the operator really did correct still
  // shows the badge, and so does an AI or lookup field (origin "computed"/"reference").
  const corrected =
    !neverEdited
    && fv.origin !== "fixed" && fv.corrected_value != null && fv.corrected_value !== "";
  // See EMPTY_PLACEHOLDER_BY_LABEL. Every field keeps "not found" unless it is listed there.
  const emptyPlaceholder = EMPTY_PLACEHOLDER_BY_LABEL[fv.label_name] ?? "not found";
  return (
    <div id={id} className={subgrid ? "row-span-2 grid min-w-0 grid-rows-subgrid" : "min-w-0"}>
      <div className={`mb-1 flex gap-1.5 ${subgrid ? "items-end" : "items-center"}`}>
        <p
          className={`${wrapLabel || !small ? "break-words" : "truncate"} font-semibold text-slate-900 dark:text-slate-100 ${
            small ? "text-[11px] font-medium text-slate-500 dark:text-slate-400" : "text-sm"
          }`}
        >
          {labelOverride ?? fv.label_name}
          {/* fv.mandatory - the mark/custom field's own ask_operator_required column, NOT
             ask_operator_required above (that one is zeroed for any field that isn't also an
             ask_operator item - see its own docstring in types/jobs.ts). Undefined means
             mandatory, only an explicit false means optional. */}
          {fv.mandatory !== false && (
            <span className="text-rose-600 dark:text-rose-400" aria-label="Mandatory">*</span>
          )}
        </p>
        {corrected && (
          <span className="shrink-0 rounded bg-amber-100 px-1 text-[10px] font-medium text-amber-700 dark:bg-amber-500/15 dark:text-amber-300">
            edited
          </span>
        )}
        {saving && <span className="shrink-0 text-[10px] text-slate-400">saving…</span>}
        {failed && (
          <span className="shrink-0 text-[10px] text-rose-600">could not save</span>
        )}
        {/* There was an "only this line" button here, back when typing in this box filled
            every product line. Every box is "only this line" now, so there is nothing to
            hold back and nothing to press. */}
        {headerExtra && <div className="ml-auto shrink-0">{headerExtra}</div>}
      </div>
      <div className="min-w-0">
      <div
        ref={boxWrapRef}
        className="relative"
        // Commits/closes the combo dropdown only once focus leaves this WHOLE box - the main
        // input, the panel's own search box, and every suggestion button all live inside this
        // div, so moving focus between them (e.g. the search box's own autoFocus stealing focus
        // the instant the panel opens) never counts as leaving the field. Found live: a combo
        // field that had failed its own format validation (CustomsHouseCode) re-ran that
        // validation - and re-showed the alert - the moment the operator clicked back in to
        // keep typing, because the search box's autoFocus blurred the main input before a single
        // new character landed, and blur used to commit unconditionally on the input itself.
        //
        // The panel itself now renders through FloatingPanel (a portal, so it can escape this
        // Card's own overflow-hidden instead of being clipped by it - see that component's own
        // docstring) - its search box and buttons are no longer DOM descendants of this div, so
        // e.currentTarget.contains() alone no longer sees focus moving into them. The
        // data-floating-panel-root marker FloatingPanel stamps on its own portaled root covers
        // that case too.
        onBlur={(e) => {
          if (!comboOptions) return;
          const related = e.relatedTarget as Node | null;
          if (
            e.currentTarget.contains(related) ||
            (related instanceof Element && related.closest("[data-floating-panel-root]"))
          ) {
            return;
          }
          setComboOpen(false);
          if (comboPickOnly) {
            setDraft(current);
            onDraftChange?.(current);
          } else {
            void commit();
          }
        }}
      >
      {(() => {
        const boxClassName = `w-full rounded-lg border px-3 py-2 text-sm transition-colors placeholder:italic placeholder:text-slate-400 focus:border-brand-400 focus:outline-none ${
          failed
            ? "border-rose-300 text-slate-700 dark:border-rose-500/40 dark:text-slate-200"
            : flagged
              ? "border-rose-300 bg-rose-50/60 text-rose-900 dark:border-rose-500/40 dark:bg-rose-500/10 dark:text-rose-200"
              : corrected
              ? // An operator's own correction outranks the source colour: what matters most
                // about this value is no longer where it came from, but that a person changed it.
                "border-amber-200 bg-amber-50/60 text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200"
              : !draft.trim()
                ? // Extraction found nothing for this field — flagged red so a blank box reads
                  // as "missing" rather than as "nothing to check," which the plain box before
                  // this let slide past unnoticed.
                  "border-rose-300 bg-rose-50/60 text-rose-900 dark:border-rose-500/40 dark:bg-rose-500/10 dark:text-rose-200"
                : tone === "reference"
                  ? "border-emerald-200 bg-emerald-50 text-emerald-900 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-200"
                  : tone === "document"
                    ? "border-cyan-200 bg-cyan-50 text-cyan-900 dark:border-cyan-500/30 dark:bg-cyan-500/10 dark:text-cyan-200"
                    : tone === "computed"
                      ? "border-violet-200 bg-violet-50 text-violet-900 dark:border-violet-500/30 dark:bg-violet-500/10 dark:text-violet-200"
                      : "border-slate-200 bg-white text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
        } ${readOnly ? "cursor-default" : ""} ${
          // Right-hand padding so the typed value never runs under whatever is drawn on top of
          // the box: the Save button, the calendar, or both at once.
          !readOnly && (dirty || corrected)
            ? (dateField ? "pr-24" : "pr-16")
            : (dateField ? "pr-10" : "")
        }`;

        return options ? (
          <select
            value={draft}
            disabled={readOnly}
            onFocus={() => onFocusField?.(fv)}
            onChange={async (e) => {
              const next = e.target.value;
              setDraft(next);
              onDraftChange?.(next);
              if (readOnly || next === current) return;
              setSaving(true);
              setFailed(false);
              try {
                await jobsApi.correctFieldValue(fv.id, next);
                await reload();
              } catch {
                setFailed(true);
              } finally {
                setSaving(false);
              }
            }}
            className={boxClassName}
          >
            {!hideBlankOption && <option value="">{emptyPlaceholder}</option>}
            {options.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
        ) : multiline ? (
          <textarea
            ref={multilineRef}
            value={draft}
            readOnly={readOnly}
            rows={2}
            onChange={(e) => setDraft(e.target.value)}
            onFocus={() => onFocusField?.(fv)}
            // Blur still saves, as a safety net for anyone who types and tabs away - same
            // pattern as the single-line input below.
            onBlur={commit}
            placeholder={emptyPlaceholder}
            // Grows to fit its own content (see the scrollHeight effect above) - resize-y is
            // still there so an operator can stretch it further by hand if they want, but
            // nothing has to drag it open just to see a long address's last line.
            className={`${boxClassName} resize-y overflow-hidden`}
          />
        ) : asyncSearchPicker ? (
          <>
            <input
              type="text"
              // While searching, the box shows what's being TYPED to search, not the saved
              // value underneath it - exactly like ReferenceSearchPicker's own separate box
              // used to, just inlined into this one instead of rendered as a second box below.
              value={searchOpen ? searchQuery : draft}
              readOnly={readOnly}
              onFocus={() => {
                onFocusField?.(fv);
                setSearchQuery("");
                setSearchOpen(true);
              }}
              onChange={(e) => setSearchQuery(e.target.value)}
              // A short delay so a click on a result (below) lands before the blur closes the
              // list. No commit here on purpose - only a clicked result ever saves (see
              // asyncSearchPicker's own docstring); typed-and-unpicked text is simply dropped.
              onBlur={() => setTimeout(() => setSearchOpen(false), 150)}
              placeholder={asyncSearchPicker.placeholder ?? "not found"}
              // Same right-side padding a native <select> gets automatically, so the typed/
              // shown text never runs under the dropdown chevron drawn on top of it below.
              className={`${boxClassName} pr-9`}
            />
            {/* A plain <input> draws no dropdown arrow on its own, unlike the <select> branch
                above (ERP Consignee Branch) - drawn here by hand so this box reads the same way
                as a dropdown at a glance, even though it opens a search panel, not a fixed list,
                because the underlying reference table is far too large for a real <select>. */}
            <svg
              className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400 dark:text-slate-500"
              viewBox="0 0 20 20"
              fill="currentColor"
              aria-hidden="true"
            >
              <path
                fillRule="evenodd"
                d="M5.23 7.21a.75.75 0 011.06.02L10 11.168l3.71-3.938a.75.75 0 111.08 1.04l-4.25 4.5a.75.75 0 01-1.08 0l-4.25-4.5a.75.75 0 01.02-1.06z"
                clipRule="evenodd"
              />
            </svg>
            {/* Opens as soon as the box is clicked/focused, not only once 2+ characters are
                typed - clicking the box must visibly show SOMETHING (a panel to type into),
                never silently do nothing. The actual server search still only fires once the
                operator has typed enough to search against - this panel just makes clicking
                in the first place look like it did something. */}
            <FloatingPanel
              anchorRef={boxWrapRef}
              open={searchOpen}
              className="z-50 mt-1 max-h-56 overflow-y-auto rounded-lg border border-slate-200 bg-white text-xs shadow-lg dark:border-slate-700 dark:bg-slate-800"
            >
              <>
                {asyncSearchPicker.country !== undefined && !asyncSearchPicker.country.trim() ? (
                  <p className="px-3 py-2 text-slate-400">Pick a country first.</p>
                ) : searchQuery.trim().length < 2 ? (
                  <p className="px-3 py-2 text-slate-400">Type at least 2 characters to search…</p>
                ) : searchLoading ? (
                  <p className="px-3 py-2 text-slate-400">Searching…</p>
                ) : searchResults.length === 0 ? (
                  <p className="px-3 py-2 text-slate-400">No matches.</p>
                ) : (
                  searchResults.map((r) => (
                    <button
                      key={r.value}
                      type="button"
                      disabled={saving}
                      onMouseDown={(e) => e.preventDefault()}
                      onClick={async () => {
                        setSearchOpen(false);
                        setSearchQuery("");
                        await pickFromSearch(r.value);
                      }}
                      className="block w-full whitespace-normal break-words px-3 py-2 text-left text-slate-700 hover:bg-brand-50 disabled:opacity-50 dark:text-slate-200 dark:hover:bg-brand-500/10"
                    >
                      {r.label}
                    </button>
                  ))
                )}
              </>
            </FloatingPanel>
          </>
        ) : (
          <>
            <input
              value={draft}
              readOnly={readOnly}
              inputMode={digitsOnly ? "numeric" : undefined}
              maxLength={digitsOnly ?? undefined}
              onChange={(e) => {
                // React fires onChange for a PASTE, a drag-and-drop and an autofill just as it
                // does for a keystroke, so sanitising here covers all of them - there is no
                // separate onPaste handler to keep in step, and nothing can get in behind it.
                const next = digitsOnly
                  ? e.target.value.replace(/\D/g, "").slice(0, digitsOnly)
                  : numericField
                    ? sanitizeNumericInput(e.target.value)
                    : e.target.value;
                setDraft(next);
                // Typing is how someone FIXES a rejected value, so the complaint goes away as
                // soon as they start, rather than sitting there contradicting the box.
                if (formatError) setFormatError(null);
                onDraftChange?.(next);
              }}
              onFocus={() => {
                onFocusField?.(fv);
                if (comboOptions) {
                  setComboQuery("");
                  setComboOpen(true);
                }
              }}
              // Blur still saves, as a safety net for anyone who types and tabs away. For a
              // comboOptions field, commit/revert is handled by the WRAPPING div's own onBlur
              // instead (see its comment) - this input's own blur fires the instant the combo
              // panel's search box steals focus via its autoFocus, which is not really leaving
              // the field, so this must not commit here or it re-validates/re-saves on every
              // click back into an already-failed field before a new keystroke ever lands.
              onBlur={() => {
                if (comboOptions) return;
                void commit();
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter") (e.target as HTMLInputElement).blur();
              }}
              placeholder={tariffSearch ? "type 4+ digits to search the tariff" : emptyPlaceholder}
              list={tariffSearch ? `tariff-${fv.id}` : undefined}
              // A box that opens a list keeps its text clear of the arrow drawn over it below.
              // Not while it is already padded for its own buttons (dirty / corrected) - two
              // right-padding classes on one element is whichever the stylesheet lists last.
              className={
                comboOptions && !(!readOnly && (dirty || corrected))
                  ? `${boxClassName} pr-9`
                  : boxClassName
              }
            />
            {tariffSearch && (
              <datalist id={`tariff-${fv.id}`}>
                {tariffHits.map((h) => (
                  <option key={h.cth} value={h.cth}>{[h.description, h.unit, h.rate].filter(Boolean).join(" · ")}</option>
                ))}
              </datalist>
            )}
            {/* The down arrow that says "this opens a list". A searchable dropdown is an <input>,
                and an <input> draws no arrow of its own - so beside a plain text box the two were
                indistinguishable until clicked, and an operator had no way to tell a field to
                PICK from a field to TYPE. Same glyph, size and place as a native <select>'s and
                as the search picker's above. Never clickable itself: the click falls through to
                the box, which is what opens the list. Steps aside for the Save button, which
                takes the same corner while a typed value is waiting to be saved. */}
            {comboOptions && !(dirty || saving) && (
              <svg
                className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400 dark:text-slate-500"
                viewBox="0 0 20 20"
                fill="currentColor"
                aria-hidden="true"
              >
                <path
                  fillRule="evenodd"
                  d="M5.23 7.21a.75.75 0 011.06.02L10 11.168l3.71-3.938a.75.75 0 111.08 1.04l-4.25 4.5a.75.75 0 01-1.08 0l-4.25-4.5a.75.75 0 01.02-1.06z"
                  clipRule="evenodd"
                />
              </svg>
            )}
            {/* Every known value, shown in full on open regardless of what's in the field above
                - a native <datalist> narrows itself to whatever matches the TYPED text as you
                type, which hid the very options an operator opens the list to compare against.
                This panel's own search box (separate from the field itself) narrows the list
                shown here instead; picking a suggestion sets the field outright (save path
                still remembers a genuinely new typed value for next time - correct_field_value). */}
            <FloatingPanel
              anchorRef={boxWrapRef}
              open={!!(comboOptions && comboOptions.length > 0 && comboOpen)}
              className="z-50 mt-1 overflow-hidden rounded-lg border border-slate-200 bg-white text-xs shadow-lg dark:border-slate-700 dark:bg-slate-800"
            >
              <>
                <input
                  type="text"
                  autoFocus
                  value={comboQuery}
                  onChange={(e) => setComboQuery(e.target.value)}
                  placeholder="Search…"
                  className="w-full border-b border-slate-200 px-3 py-2 text-xs focus:outline-none dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
                />
                <div className="max-h-56 overflow-y-auto">
                  {(comboOptions ?? [])
                    .filter((opt) => `${opt} ${comboLabels?.[opt] ?? ""}`.toLowerCase().includes(comboQuery.trim().toLowerCase()))
                    .map((opt) => (
                      <button
                        key={opt}
                        type="button"
                        onMouseDown={(e) => e.preventDefault()}
                        onClick={() => {
                          setDraft(opt);
                          onDraftChange?.(opt);
                          setComboOpen(false);
                          if (comboPickOnly) void saveValue(opt);
                        }}
                        className="block w-full truncate px-3 py-2 text-left text-slate-700 hover:bg-brand-50 dark:text-slate-200 dark:hover:bg-brand-500/10"
                      >
                        {comboLabels?.[opt] ? `${opt} — ${comboLabels[opt]}` : opt}
                      </button>
                    ))}
                </div>
              </>
            </FloatingPanel>
          </>
        );
      })()}
      {dateField && (
        <span
          className={`absolute top-1/2 h-7 w-7 -translate-y-1/2 ${
            // Steps aside when the Save button appears, rather than sitting under it.
            dirty || saving ? "right-14" : "right-1.5"
          }`}
        >
          {/* The real control, laid over the icon and invisible. Sized and positioned exactly
              where the icon is drawn, not parked off-screen, so the browser anchors its popup
              calendar to the field the operator just clicked.

              value is derived from the draft every render rather than held in its own state -
              type a date by hand and the calendar opens on it; the two can never disagree.
              A value this app cannot parse yields "", so the calendar simply opens on today
              instead of refusing to open. */}
          <input
            type="date"
            value={toInputDate(draft)}
            aria-label={`Pick a date for ${labelOverride ?? fv.label_name}`}
            title="Pick a date"
            // Chrome/Edge/Firefox/Safari only open the popup from the small indicator glyph,
            // which is invisible here - so ask for it explicitly. Wrapped because showPicker()
            // throws without a user gesture, and is missing entirely on older browsers; either
            // way the box above is still typed into, so nothing is lost.
            onClick={(e) => {
              const el = e.currentTarget as HTMLInputElement & { showPicker?: () => void };
              try {
                el.showPicker?.();
              } catch {
                /* no popup available - typing still works */
              }
            }}
            onChange={(e) => {
              // The whole point of fieldDates: a pick changes the DATE and nothing else. The
              // value is written back in whatever format this box already holds, so an ERP
              // script, the Excel export and the cross-document date check all keep reading it
              // exactly as they did before. See pickedDateToFieldValue.
              const next = pickedDateToFieldValue(e.target.value, draft, fv.date_format);
              setDraft(next);
              onDraftChange?.(next);
              if (next === current) return;
              void saveValue(next);
            }}
            className="absolute inset-0 z-10 h-full w-full cursor-pointer opacity-0"
          />
          <CalendarIcon className="pointer-events-none absolute inset-0 m-auto h-4 w-4 text-slate-400 dark:text-slate-500" />
        </span>
      )}
      {!readOnly && !options && (dirty || saving) && (
        <button
          type="button"
          // Keeps focus in the input, so pressing Save does not blur it first.
          onMouseDown={(e) => e.preventDefault()}
          onClick={commit}
          disabled={!dirty || saving}
          className={`absolute right-1.5 top-1/2 -translate-y-1/2 rounded px-2 py-1 text-[11px] font-semibold transition-colors ${
            dirty
              ? "bg-brand-600 text-white hover:bg-brand-500"
              : "cursor-default bg-transparent text-emerald-600 dark:text-emerald-400"
          }`}
        >
          {saving ? "…" : "Save"}
        </button>
      )}
      </div>
      {formatError && (
        <p className="mt-1 text-[11px] font-medium text-rose-700 dark:text-rose-400">
          {formatError}
        </p>
      )}
      {/* Indian Customs Tariff: the dump had no tariff code for this line, so the code in this
          box came from the tariff (backend customs_tariff_jobs) - say so until somebody changes it. */}
      {!(fv.corrected_value ?? "").trim() && (fv.extracted_value ?? "").trim() !== ""
        && (fv.value_source === "tariff_ai" || fv.value_source === "tariff_doc" || fv.value_source === "tariff_fallback") && (
        <p className="mt-1 text-[11px] font-medium text-amber-700 dark:text-amber-400">
          {fv.value_source === "tariff_ai"
            ? "CTH not found in the dump. AI filled it from the Indian Customs Tariff. Please double check."
            : fv.value_source === "tariff_doc"
              ? "Document CTH, found in the Indian Customs Tariff — not from the dump."
              : "Fallback: the subheading's \"Other\" code from the Indian Customs Tariff — not from the dump. Check it."}
        </p>
      )}
      {/* Fixed value skills (backend core/fixed_value_skills): the value came from an approved skill. */}
      {!(fv.corrected_value ?? "").trim() && fv.value_source === "skill" && (
        <p className="mt-1 text-[11px] font-medium text-brand-700" title={fv.source_note || undefined}>
          Fixed value skill
        </p>
      )}
      {note && <p className="mt-1 text-[11px] text-amber-700 dark:text-amber-400">{note}</p>}
      {flagged && flagNote && (
        <p className="mt-1 text-[11px] text-rose-700 dark:text-rose-400">{flagNote}</p>
      )}
      {hint && <p className="mt-1 text-[11px] font-medium text-slate-500 dark:text-slate-400">{hint}</p>}
      {after}
      </div>
    </div>
  );
}

/** A search-as-you-type picker for a reference-backed field too large to ever offer as a plain
 * dropdown (see SEARCHABLE_REFERENCE_FIELD_LABELS) - always available, not just while the field
 * is blank, so the operator can look one up or correct it at any time. Typing searches the
 * field's reference table server-side (reference-search), debounced so every keystroke doesn't
 * fire its own request; each result's own label (r.label - e.g. "Country City(CODE)" for a
 * port, a plain organization name for a consignee) is whatever the backend formats for THAT
 * field, so the operator can match it against whatever they see on the document. Picking a
 * result commits it as this field's corrected value exactly like any other correction. */
function ReferenceSearchPicker({
  jobId,
  customFieldId,
  label,
  displayName,
  readOnly,
  onPick,
}: {
  jobId: string;
  customFieldId: string;
  /** This field's own label (fv.label_name) - picks the right placeholder wording from
   *  REFERENCE_SEARCH_PLACEHOLDERS, since this one component serves several very different
   *  reference fields (a port code, a consignee name, ...). A KEY, never shown. */
  label: string;
  /** The field's name as the operator sees it (its template label) - used in the general hint. */
  displayName?: string;
  readOnly: boolean;
  /** The whole ROW, not just its value - the caller may fill other fields from the same row
   *  it was picked from (see REFERENCE_PICK_FILLS_FIELDS). */
  onPick: (picked: jobsApi.CustomFieldReferenceSearchResult) => Promise<void>;
}) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<jobsApi.CustomFieldReferenceSearchResult[]>([]);
  const [loading, setLoading] = useState(false);
  const [open, setOpen] = useState(false);
  const [picking, setPicking] = useState(false);
  const anchorRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (query.trim().length < 2) {
      setResults([]);
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    const handle = setTimeout(() => {
      jobsApi
        .searchCustomFieldReferenceValues(jobId, customFieldId, query.trim())
        .then((found) => {
          if (!cancelled) setResults(found);
        })
        .catch(() => {
          if (!cancelled) setResults([]);
        })
        .finally(() => {
          if (!cancelled) setLoading(false);
        });
    }, 300);
    return () => {
      cancelled = true;
      clearTimeout(handle);
    };
  }, [query, jobId, customFieldId]);

  if (readOnly) return null;

  return (
    <div ref={anchorRef} className="relative mt-1.5">
      <input
        type="text"
        value={query}
        onChange={(e) => {
          setQuery(e.target.value);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        // A short delay so a click on a result (below) lands before the blur closes the list.
        onBlur={() => setTimeout(() => setOpen(false), 150)}
        placeholder={REFERENCE_SEARCH_PLACEHOLDERS[label] ?? `Search to find or correct ${displayName ?? label}…`}
        className="w-full rounded-lg border border-dashed border-slate-300 px-3 py-2 text-xs italic text-slate-600 placeholder:text-slate-400 focus:border-brand-400 focus:not-italic focus:outline-none dark:border-slate-600 dark:bg-slate-900 dark:text-slate-300"
      />
      {
        // Locked to the input's own width (not wider, as this used to try) - found live: this
        // field sits in the RIGHT column of a 2-column grid, often close to the page's own
        // right edge, so a panel allowed to grow wider than its input could extend past the
        // visible area, leaving a result's text only reachable by scrolling the whole page
        // sideways. whitespace-normal + break-words still wraps a long result onto several
        // lines rather than ever clipping it - the trade this makes on purpose, so the full
        // text is always visible without scrolling anything. Rendered through FloatingPanel (a
        // portal) so it escapes this field's own Card's overflow-hidden instead of being
        // clipped by it - found live, under "ERP Reference Mapping": both this panel and ERP
        // Quotation Name's own search panel sat invisibly cut off the moment results reached
        // the Card's own bottom edge.
      }
      <FloatingPanel
        anchorRef={anchorRef}
        open={open && query.trim().length >= 2}
        className="z-50 mt-1 max-h-56 overflow-y-auto rounded-lg border border-slate-200 bg-white text-xs shadow-lg dark:border-slate-700 dark:bg-slate-800"
      >
          {loading ? (
            <p className="px-3 py-2 text-slate-400">Searching…</p>
          ) : results.length === 0 ? (
            <p className="px-3 py-2 text-slate-400">No matches.</p>
          ) : (
            results.map((r) => (
              <button
                key={r.value}
                type="button"
                disabled={picking}
                onMouseDown={(e) => e.preventDefault()}
                onClick={async () => {
                  setPicking(true);
                  try {
                    await onPick(r);
                    setQuery("");
                    setResults([]);
                    setOpen(false);
                  } finally {
                    setPicking(false);
                  }
                }}
                className="block w-full whitespace-normal break-words px-3 py-2 text-left not-italic text-slate-700 hover:bg-brand-50 disabled:opacity-50 dark:text-slate-200 dark:hover:bg-brand-500/10"
              >
                {r.label}
              </button>
            ))
          )}
      </FloatingPanel>
    </div>
  );
}

/** insurance_percentage and insurance_amount are mutually exclusive - BOTH fields show at once,
 *  each with its own checkbox beside it (radio-style: checking one unchecks the other; the
 *  already-checked one can't be unchecked on its own, since exactly one is always meant to be
 *  active). Only the checked field is editable - the other is shown read-only so it is obvious
 *  which one actually counts, without inviting an edit that would never be used.
 *
 *  Neither field's own stored value is ever touched by switching which is checked - an earlier
 *  version cleared the unchecked one's corrected_value outright, which permanently destroyed
 *  insurance_percentage's hardcoded tenant default the first time anyone checked "amount" and
 *  switched back. The ERP import stays exclusive by reading a separate, never-shown
 *  "insurance_mode" field instead (see switchInsuranceMode in JobRunPage, and
 *  entry_values_and_rows in jobs.py, which blanks whichever Excel column is inactive at read
 *  time). Used in both places insurance_percentage alone already showed (Additional Details,
 *  and the Custom document tab), with `percentageFv`/`amountFv` possibly undefined if this
 *  template has no such field at all, in which case this renders nothing. */
function InsuranceModeField({
  percentageFv,
  amountFv,
  mode,
  onToggle,
  readOnly,
  reload,
  labelOverridePercentage,
  labelOverrideAmount,
  onBeforeSave,
}: {
  percentageFv: JobFieldValue | undefined;
  amountFv: JobFieldValue | undefined;
  mode: "percentage" | "amount" | null;
  onToggle: (toAmount: boolean) => void;
  readOnly: boolean;
  reload: () => Promise<void>;
  labelOverridePercentage?: string;
  labelOverrideAmount?: string;
  onBeforeSave?: (value: string) => Promise<boolean>;
}) {
  if (!percentageFv && !amountFv) return null;
  // Only the active field's save is gated behind the insurance-certificate check - the
  // inactive one is read-only, so there is nothing for it to save in the first place.
  const row = (
    fv: JobFieldValue | undefined,
    isAmount: boolean,
    labelOverride: string | undefined,
  ) => {
    if (!fv) return null;
    const checked = mode === (isAmount ? "amount" : "percentage");
    return (
      <div>
        <label className="mb-1 flex items-center gap-1.5 text-[11px] font-medium text-slate-500 dark:text-slate-400">
          <input
            type="checkbox"
            checked={checked}
            onChange={() => {
              if (!checked) onToggle(isAmount);
            }}
            disabled={readOnly}
            className="h-3.5 w-3.5 rounded border-slate-300 text-brand-600 focus:ring-2 focus:ring-brand-500/40 dark:border-slate-600 dark:bg-slate-800"
          />
          Use this value
        </label>
        {/* Unchecked is read-only, but ExtractedField's own "blank = missing, flag it red"
            styling (see boxClassName above) has no idea this field is deliberately not the
            one being used - without dimming it, an untouched amount field would show the
            same alarming red "not found" box as a genuinely missing mandatory value. */}
        <div className={checked ? undefined : "opacity-40"}>
          <ExtractedField
            fv={fv}
            readOnly={readOnly || !checked}
            reload={reload}
            labelOverride={labelOverride}
            onBeforeSave={checked ? onBeforeSave : undefined}
          />
        </div>
        {fv.ask_operator_hint && (
          <p className="mt-1 text-[11px] text-slate-400">{fv.ask_operator_hint}</p>
        )}
      </div>
    );
  };
  return (
    <div className="grid gap-x-4 gap-y-3 sm:grid-cols-2">
      {row(percentageFv, false, labelOverridePercentage)}
      {row(amountFv, true, labelOverrideAmount)}
    </div>
  );
}

/** Any two already-configured custom fields paired together (see the backend's
 * CustomField.paired_custom_field_id) - exactly one is ever the real answer for one product
 * line, and picking one sets it as `primary`'s own corrected value, since that is the field
 * name whatever export reads was built against. `primary` is the field the pairing is
 * configured ON; `other` is whichever field it names in its own paired_custom_field_id.
 * `syncTargets` (primary's own sync_field_ids, resolved to this row's values) also get set
 * to the SAME picked value - e.g. RITC following a CTH pick, because the two usually carry
 * the same code but are tracked as separate fields.
 *
 * `primary`'s OWN value is captured ONCE, on mount, into a ref - never re-read from
 * extracted_value after that. A row's real answer can live entirely in corrected_value with
 * an EMPTY extracted_value (nothing in a reference sheet, backfilled by a manual correction
 * at some point) - picking `other` and then picking `primary` back, if that "restore" used
 * extracted_value, would silently overwrite the real answer with that empty string. Captured
 * once up front, switching back always restores the value this field actually held before
 * this picker ever touched it.
 *
 * When `other` has nothing for this line there is nothing to pick between, so the caller
 * renders `primary`'s own box alone and skips this entirely. */
/** A CTH (Customs Tariff Heading) is an eight-digit code. Not "up to eight" - exactly
 *  eight, which is why a shorter one is flagged rather than accepted as a different code. */
const CTH_LENGTH = 8;

/** How many product cards are built at once.
 *
 * Each card carries roughly twenty-three editable boxes, so a 144-line invoice is about
 * 3,300 of them - and the screen stayed on "Loading…" while every one was built, before any
 * of it could be painted. Nothing was broken and nothing errored; the page was simply doing
 * a few seconds of work with nothing to show for it. Small jobs were always fine, which is
 * exactly the shape of a volume problem rather than a bug.
 *
 * Twenty-five appears almost at once, and the rest arrive a press at a time. Deliberately
 * NOT virtualised scrolling: a half-filled CTH box that unmounts when it scrolls out of view
 * takes its unsaved draft with it, and these boxes are how a customs code gets typed. Cards
 * already built stay built. */
const PRODUCTS_PER_PAGE = 25;

function DualSourcePicker({
  primary,
  other,
  syncTargets,
  readOnly,
  reload,

  flagged,
  tariffOn = false,
}: {
  /** Indian Customs Tariff on for this template: the code box searches the tariff, and a
   *  code outside it is refused by the server (shown under the box). */
  tariffOn?: boolean;
  primary: JobFieldValue;
  other: JobFieldValue | undefined;
  syncTargets: JobFieldValue[];
  readOnly: boolean;
  reload: () => Promise<void>;
  /** The CTH layout only: the hidden CTH field's own "mandatory and still blank" state,
   *  passed through so hiding that box does not also hide its warning. */
  flagged?: boolean;
  /* A tick, and a code typed in this box, used to ripple to every other product line of the
   * invoice, with an "only this line" button to hold it back. Both are gone: one pick, one
   * line. Several lines at once is Apply CTH, where the operator says which lines they mean
   * - see the note on ExtractedField's props for what the ripple actually did. */
}) {
  const otherValue = (other?.corrected_value ?? other?.extracted_value ?? "").trim();
  const [saving, setSaving] = useState(false);
  // A save the server refused (a CTH outside the Indian Customs Tariff), shown under the box.
  const [saveError, setSaveError] = useState<string | null>(null);
  const refused = (err: unknown) => {
    setSaveError(axios.isAxiosError(err) ? err.response?.data?.detail ?? "Could not save." : "Could not save.");
  };

  const ownPrimaryValueRef = useRef<string | null>(null);
  if (ownPrimaryValueRef.current === null) {
    ownPrimaryValueRef.current = (primary.corrected_value ?? primary.extracted_value ?? "").trim();
  }
  const primaryValue = ownPrimaryValueRef.current;

  const currentPrimary = (primary.corrected_value ?? primary.extracted_value ?? "").trim();
  // What the big CTH box currently holds - the ANSWER, which is the only thing a tick writes.
  const answerValue = (
    syncTargets[0]?.corrected_value ?? syncTargets[0]?.extracted_value ?? ""
  ).trim();

  // WHICH candidate the answer currently matches, read off the values on every render rather
  // than frozen when the card first mounted.
  //
  // This was a useState initialiser, and an initialiser runs exactly once. Picking a side on
  // one line carries that choice to every other line and reloads - the database was right, and
  // the other cards even showed the new value - but their tick never moved, because those cards
  // were already mounted and the initialiser never ran again. "I press the document CTH and the
  // other products do not select it" was this, not a carry that failed to happen.
  //
  // It is read off the ANSWER box and not off the dump box, because a tick no longer writes
  // into the dump box at all. A code typed straight into the big box matches neither candidate,
  // and then NEITHER ticks - which is the honest answer: the operator overrode both.
  const derivedSelected: "primary" | "other" | null =
    answerValue === ""
      ? null
      : answerValue === currentPrimary
        ? "primary"
        : answerValue === otherValue
          ? "other"
          : null;
  // An optimistic override, so the tick moves on the click instead of after the round trip.
  // Cleared the moment the real values change underneath, handing it back to the derivation.
  const [pickedOverride, setPickedOverride] =
    useState<"primary" | "other" | null | undefined>(undefined);
  useEffect(() => setPickedOverride(undefined), [answerValue, currentPrimary, otherValue]);
  const selected = pickedOverride !== undefined ? pickedOverride : derivedSelected;
  const setSelected = setPickedOverride;

  // Each box is independently editable (not just pickable) - sometimes NEITHER the dump
  // lookup nor the document read is right, and the operator needs to type the real answer in
  // directly rather than only choosing between two wrong ones. Drafts are local so typing
  // doesn't round-trip through reload() on every keystroke; committed on blur/Enter, the same
  // pattern ExtractedField uses.
  const [primaryDraft, setPrimaryDraft] = useState(primaryValue);
  const [otherDraft, setOtherDraft] = useState(otherValue);
  useEffect(() => setOtherDraft(otherValue), [otherValue]);

  // The dump box needs no special display handling any more: nothing writes into it except an
  // operator typing in it, so what it holds IS the customer's master code. The workaround that
  // used to live here - showing extracted_value because a tick had overwritten the box - went
  // away with the overwrite.

  // "Only this line": the escape hatch from the carry-across.
  //
  // Carrying a pick, or a typed code, to every line is right for the common invoice, where
  // every line is the same commodity. It is wrong for the one line that differs - and when
  // all the lines already share a value, changing any one of them would take the other four
  // with it, since they all look like lines that were merely following along.
  //
  // So it is a deliberate, per-line choice rather than a guess. Switched on, this card saves
  // its own value and touches nothing else; every other line keeps what it has. It resets
  // when the card is re-rendered from scratch, because it describes one edit, not a setting.
  //
  // Declared up here, above the `if (!other)` bail-out further down, because it is a hook:
  // behind that return it would be a conditional one.

  // CTH layout only: follow a value written from ANOTHER product line's box.
  //
  // Typing a CTH on one line writes it to every other line and reloads, so this component
  // re-renders with the new value in its props - but primaryDraft is local state seeded
  // once, and ownPrimaryValueRef is captured once on purpose (see above), so nothing was
  // telling the box to show it. The data was right and every other line still looked empty,
  // which reads as the feature not working: reported four times on one job.
  //
  // Deliberately NOT applied to the checkbox pairing, which relies on that captured-once
  // value to restore what the field held before anything was picked.
  const incomingPrimary = (primary.corrected_value ?? primary.extracted_value ?? "").trim();
  const isCthPairing = syncTargets.some(
    (t) => (t.label_name ?? "").trim().toUpperCase() === "CTH",
  );
  useEffect(() => {
    if (!isCthPairing) return;
    // Only when it genuinely changed underneath us. A reload that brings back what this box
    // already committed must not reset what the operator has started typing since.
    if (incomingPrimary === ownPrimaryValueRef.current) return;
    ownPrimaryValueRef.current = incomingPrimary;
    setPrimaryDraft(incomingPrimary);
  }, [incomingPrimary, isCthPairing]);

  // The tariff search moved to the CTH box itself (ExtractedField tariffSearch, 2026-11-26):
  // the Dump CTH Number box only ever shows what the customer's dump gave.

  // `other` missing entirely (no such field on this row at all) is the only real bail-out -
  // guards the unconditional other.id/other.label_name reads below. A BLANK otherValue used
  // to bail out here too, which looked right (nothing to pick between) but actually broke
  // two things at once: the field vanished (see the parent's own pairedIds fix) AND, once
  // that was fixed to fall back to a plain box instead, typing a correction into it no longer
  // reached syncTargets (RITC No., etc.) the way commitPrimary below does - only this
  // component propagates a sync. Always rendering the picker, blank or not, is what keeps
  // sync working on every row, not just the ones where both sides happened to read something.
  if (!other) return null;

  const choose = async (which: "primary" | "other") => {
    if (readOnly || saving) return;
    if (which === selected) {
      // Clicking the already-selected box again unselects it - clears the saved answer so
      // the operator can pick again or type a fresh value, instead of being stuck once either
      // side has been chosen.
      // Unticking clears the ANSWER, so the operator can pick again or type their own. The
      // two candidate boxes keep their readings - they are what the document and the sheet
      // said, and that does not stop being true because nothing is chosen yet.
      setSaving(true);
      try {
        for (const target of syncTargets) {
          await jobsApi.correctFieldValue(target.id, "");
        }
        setSelected(null);
        await reload();
      } catch (err) {
        refused(err);
      } finally {
        setSaving(false);
      }
      return;
    }
    const value = which === "primary" ? primaryValue : otherValue;
    setSaving(true);
    try {
      setSelected(which);
      // THIS line's pairing and nothing else. A tick says which of the two candidates is
      // right for this product; it used to also say it for every other product on the
      // invoice, which is not a thing anyone can know from one line.
      const skipped: number[] = [];
      for (const target of syncTargets) {
        await jobsApi.correctFieldValue(target.id, value);
      }
      await reload();
      // Hand the tick back to the stored values now the write has been and gone. The optimistic
      // one exists only to cover the round trip; left standing afterwards it reports a choice
      // the database may not have taken, which is exactly how an empty pick looked like it had
      // worked. If the write landed, the derivation agrees and nothing moves.
      setPickedOverride(undefined);
      // A tick refused by the tariff check used to just jump back, with at most a pop-up the
      // browser may already be blocking (JOB-34236C, Document CTH 61092000). Said on the line.
      setSaveError(
        skipped.length
          ? `Not in the Indian Customs Tariff - left unchanged on line${skipped.length > 1 ? "s" : ""} ${skipped.join(", ")}. Type a tariff code in the CTH box instead.`
          : null,
      );
    } catch (err) {
      refused(err);
      setPickedOverride(undefined);
    } finally {
      setSaving(false);
    }
  };

  // Editing primary's OWN box: it is unconditionally the field exports actually read, so a
  // direct correction always carries the synced fields (CTH, RITC, etc.) along with it, the
  // same as picking it would.
  //
  // THIS line only. It used to carry the typed code to every other product line as well;
  // see the note on this component's props.
  const commitPrimary = async () => {
    if (readOnly || saving || primaryDraft === primaryValue) return;
    // Never save a half-typed heading. A CTH is eight digits; six is not a different code, it
    // is an unfinished one - and an unfinished one reached five product lines on JOB-3151A3
    // before anybody noticed. The box keeps what was typed so the operator can finish it;
    // nothing goes to the database until it is whole.
    if (isCthPairing && primaryDraft !== "" && primaryDraft.length !== CTH_LENGTH) {
      setSaveError(`${primaryDraft.length} of ${CTH_LENGTH} digits - not saved until all ${CTH_LENGTH} are typed.`);
      return;
    }
    setSaving(true);
    try {
      ownPrimaryValueRef.current = primaryDraft;
      await jobsApi.correctFieldValue(primary.id, primaryDraft);
      for (const target of syncTargets) await jobsApi.correctFieldValue(target.id, primaryDraft);
      await reload();
      setSaveError(null);
    } catch (err) {
      // Refused (e.g. not in the Indian Customs Tariff): the box keeps what was typed so it
      // can be fixed, and nothing counts as saved.
      ownPrimaryValueRef.current = primaryValue;
      refused(err);
    } finally {
      setSaving(false);
    }
  };

  // Editing the OTHER box corrects THAT field's own value outright. It only also flows into
  // primary (+ synced fields) when "other" is the currently picked source - editing a
  // reference value that isn't actively feeding the real field shouldn't silently start
  // feeding it.
  const commitOther = async () => {
    if (readOnly || !other || otherDraft === otherValue) return;
    setSaving(true);
    try {
      await jobsApi.correctFieldValue(other.id, otherDraft);
      if (selected === "other") {
        await jobsApi.correctFieldValue(primary.id, otherDraft);
        for (const target of syncTargets) await jobsApi.correctFieldValue(target.id, otherDraft);
      }
      await reload();
      setSaveError(null);
    } catch (err) {
      refused(err);
    } finally {
      setSaving(false);
    }
  };

  const boxClass = (id: "primary" | "other") =>
    `min-w-0 flex-1 rounded-lg border px-2 py-1 text-xs placeholder:italic placeholder:text-slate-400 focus:outline-none ${
      selected === id
        ? "border-brand-300 bg-brand-50 text-brand-900 dark:border-brand-500/40 dark:bg-brand-500/10 dark:text-brand-200"
        : "border-slate-200 bg-slate-50 text-slate-500 dark:border-slate-700 dark:bg-slate-800/50 dark:text-slate-400"
    } ${readOnly ? "cursor-default" : "focus:border-brand-400"}`;

  // Eight digits, and only eight. A CTH shorter than that is an incomplete tariff heading,
  // not a different one - found live on JOB-3151A3, where "1231342" (seven) had been typed
  // and then carried onto a second product line before anything noticed. Only meaningful on
  // a CTH pairing; a pairing that feeds something else may carry a code of any length.
  const cthIncomplete =
    isCthPairing && primaryDraft.length > 0 && primaryDraft.length < CTH_LENGTH;

  // Both sources are shown, and the operator picks between them.
  //
  // This was briefly ONE box - the dump's value, with the document's reading printed
  // underneath as a note - on the grounds that the sheet is the customer's own declared code
  // while the document's is only whatever the supplier happened to print. The people filing
  // on it asked for the two tick-boxes back: a note is something to read, and what they want
  // is something to CHOOSE, with the chosen source visible on the line at a glance.
  //
  // What the single box was right about is kept rather than thrown away with it: the
  // eight-digit guard above, and the carry-across to the other product lines with "only this
  // line" to escape it.

  return (
    <div>
      <div className="mb-1 flex items-center justify-between gap-1.5">
        <p className="truncate text-[11px] font-medium uppercase tracking-wider text-slate-400">
          {primary.picker_heading?.trim() || "Pick which one is right for this line"}
          {/* The CTH field itself is hidden on this card - the picker is what writes it - so
              its "mandatory and still blank" state has to surface HERE, or a job sits blocked
              from approval by a red field nobody can see. */}
          {flagged && (
            <span className="ml-1 text-rose-600 dark:text-rose-400" aria-label="Mandatory">
              *
            </span>
          )}
        </p>
      </div>
      <div className="flex flex-col gap-1.5">
        <label className={`flex items-center gap-2 ${readOnly ? "cursor-default" : "cursor-pointer"}`}>
          <input
            type="checkbox"
            checked={selected === "other"}
            // An empty box is not a candidate. Ticking one used to LOOK like it worked - the
            // tick moved, because it moves optimistically - while the save skipped the line
            // and nothing was written, on this product or any other. Reported as "I pressed
            // document CTH and it changed only this one, and the other product is still the
            // dump". Nothing had changed anywhere; only the tick had moved.
            disabled={readOnly || saving || !otherValue}
            title={!otherValue ? "Nothing read on this side for this line - there is no code here to choose" : undefined}
            onChange={() => void choose("other")}
          />
          <span className="w-28 shrink-0 truncate text-[11px] font-medium text-slate-500 dark:text-slate-400">
            {fieldLabelOverride(other.display_label) ?? other.label_name}
          </span>
          <input
            type="text"
            value={otherDraft}
            readOnly={readOnly}
            onChange={(e) => setOtherDraft(e.target.value)}
            onBlur={commitOther}
            onKeyDown={(e) => {
              if (e.key === "Enter") (e.target as HTMLInputElement).blur();
            }}
            placeholder="—"
            className={boxClass("other")}
          />
        </label>
        <label className={`flex items-center gap-2 ${readOnly ? "cursor-default" : "cursor-pointer"}`}>
          <input
            type="checkbox"
            checked={selected === "primary"}
            disabled={readOnly || saving || !primaryDraft}
            title={!primaryDraft ? "Nothing read on this side for this line - there is no code here to choose" : undefined}
            onChange={() => void choose("primary")}
          />
          <span className="w-28 shrink-0 truncate text-[11px] font-medium text-slate-500 dark:text-slate-400">
            {fieldLabelOverride(primary.display_label) ?? primary.label_name}
          </span>
          <input
            type="text"
            value={primaryDraft}
            readOnly={readOnly}
            // A CTH is exactly eight digits, so a paste of "8482 4000 90" or "8482400090.0"
            // out of a spreadsheet keeps its digits and drops the rest - silently keeping the
            // digits is what the operator meant every time. Filtered on the way IN rather
            // than validated on the way out, and only on a CTH pairing: a pairing that feeds
            // something else may legitimately carry a code with letters in it.
            inputMode={isCthPairing ? "numeric" : undefined}
            maxLength={isCthPairing ? CTH_LENGTH : undefined}
            onChange={(e) =>
              setPrimaryDraft(
                isCthPairing
                  ? e.target.value.replace(/\D/g, "").slice(0, CTH_LENGTH)
                  : e.target.value,
              )
            }
            onBlur={commitPrimary}
            onKeyDown={(e) => {
              if (e.key === "Enter") (e.target as HTMLInputElement).blur();
            }}
            placeholder="—"
            className={boxClass("primary")}
          />
        </label>
        {/* Indian Customs Tariff: where an automatic code came from, until the operator confirms
            it (a tick, or typing a code). Amber - it is a suggestion, not the customer's dump. */}
        {tariffOn && !(primary.corrected_value ?? "").trim() && primary.value_source && (
          <p className="-mt-0.5 pl-[1.65rem] text-[11px] font-medium text-amber-700 dark:text-amber-400">
            {primary.value_source === "tariff_ai"
              ? "CTH not found in the dump. AI filled it from the Indian Customs Tariff. Please double check, then tick."
              : primary.value_source === "tariff_doc"
                ? "Document CTH, found in the Indian Customs Tariff — not from the dump. Tick to confirm."
                : "Fallback: the subheading's \"Other\" code from the tariff — check it, then tick."}
          </p>
        )}
        {tariffOn && (primary.source_note ?? "").includes("is not in the Indian Customs Tariff") && (
          <p className="-mt-0.5 pl-[1.65rem] text-[11px] text-slate-500 dark:text-slate-400">
            {primary.source_note!.split(".")[0]}.
          </p>
        )}
        {saveError && (
          <p className="-mt-0.5 pl-[1.65rem] text-[11px] font-medium text-rose-600 dark:text-rose-400">{saveError}</p>
        )}
        {/* WHICH key of the customer's sheet produced this code, directly under the box it
            came from rather than adrift at the bottom of the card. Matched on the part number
            it is the precise answer; matched only on the wording it is worth a second look -
            and on these invoices the part code is often blank, so the wording was the only
            thing that could have matched at all. Shown only when the value really did come
            from the sheet that way (see JobFieldValueOut.lookup_source), never over a code
            typed by hand and never when the sheet had nothing for this line. */}
        {tariffOn && primary.value_source ? null : primary.lookup_source === "Previous entry" ? (
          /* NOT from the customer's sheet. The sheet had nothing for this line, so the code
             came from what an operator typed for this same part once before - a real answer,
             but a colleague's answer, not the customer's own declared classification. Said
             plainly and in amber because the box it sits under is labelled "Dump CTH Number",
             and without this it reads as the dump's word. Found on a Foxconn heat exchanger
             whose code was in no row of a 32,248-row master. */
          <p className="-mt-0.5 pl-[1.65rem] text-[11px] font-medium text-amber-700 dark:text-amber-400">
            (not from the dump — entered by hand for this part before)
          </p>
        ) : primary.lookup_source ? (
          <p className="-mt-0.5 pl-[1.65rem] text-[11px] text-slate-400 dark:text-slate-500">
            (matched on{" "}
            <span className="font-medium text-slate-500 dark:text-slate-400">
              {primary.lookup_source}
            </span>
            )
          </p>
        ) : null}
      </div>
      {cthIncomplete && (
        <p className="mt-1 text-[11px] font-medium text-amber-700 dark:text-amber-400">
          {primaryDraft.length} of {CTH_LENGTH} digits — not saved until all {CTH_LENGTH}
        </p>
      )}
      {saving && <p className="mt-1 text-[10px] text-slate-400">saving…</p>}
    </div>
  );
}

/** Data Extraction — the document on the left, what was read out of it on the right.
 *
 * Shows `extracted_value`: what the reader took OFF the page, before any operator
 * correction. Not `value`, which prefers a typed correction — the point of this screen is to
 * check the machine against the paper, and showing the human's own answer back to them would
 * defeat it. Read-only for the same reason; corrections belong on the entry screen.
 *
 * One panel per uploaded FILE, not per slot, so three invoices are three panels and each
 * sits beside its own pages.
 */
const ERP_FIX_NOTE = "ERP did not accept this value - see the ERP Submission tab for what it needs.";

/** A field's "show only when" (show_if - e.g. the DBK fields and Marks & Nos only for Scheme Code
 *  19 / 21 / RD): hidden, heading and all, unless the deciding field holds one of the values. A
 *  product-line field checks its OWN line, a job-level one any line. Same matching as the
 *  backend's app/core/show_if.py ("19", "19:19-DRAWBACK", "19-DRAWBACK" -> 19). */
/** A product-card group's "Add row" sets 2, 3, ... for one line (Job.line_extra_sets). Set 1 is
 *  the group's own boxes above; these hold only the repeating fields. Saved as a whole list on
 *  every change - a typed value when the box is left, a pick at once, add / remove at once. */
function LineExtraSets({
  jobId,
  group,
  setIndex,
  rowIndex,
  fields,
  sets,
  readOnly,
  reload,
}: {
  jobId: string;
  group: string;
  setIndex: number;
  rowIndex: number;
  fields: { label: string; title: string; options: string[] | null }[];
  sets: Record<string, string>[];
  readOnly: boolean;
  reload: () => Promise<void>;
}) {
  const [draft, setDraft] = useState<Record<string, string>[]>(sets);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const savedKey = JSON.stringify(sets);
  useEffect(() => {
    setDraft(JSON.parse(savedKey) as Record<string, string>[]);
  }, [savedKey]);

  const save = async (next: Record<string, string>[]) => {
    setDraft(next);
    setSaving(true);
    setError(null);
    try {
      await jobsApi.saveLineExtraSets(jobId, { group, set_index: setIndex, row_index: rowIndex, sets: next });
      await reload();
    } catch {
      setError("Could not save - try again.");
    } finally {
      setSaving(false);
    }
  };
  const blank = () => Object.fromEntries(fields.map((f) => [f.label, ""]));
  const edit = (k: number, label: string, value: string) =>
    draft.map((st, i) => (i === k ? { ...st, [label]: value } : st));
  const inputCls =
    "w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-800 focus:border-brand-400 focus:outline-none disabled:bg-slate-50 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-100";

  return (
    <div className="mt-3 flex flex-col gap-3">
      {draft.map((st, k) => (
        <div key={k} className="rounded-md border border-brand-100 bg-white/60 p-3 dark:border-brand-500/20 dark:bg-slate-900/40">
          <div className="mb-2 flex items-center justify-between">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-brand-700 dark:text-brand-300">
              Set {k + 2}
            </p>
            {!readOnly && (
              <button
                type="button"
                disabled={saving}
                onClick={() => void save(draft.filter((_, i) => i !== k))}
                className="rounded-md px-2 py-0.5 text-xs font-medium text-slate-400 hover:bg-rose-50 hover:text-rose-600 disabled:opacity-50 dark:hover:bg-rose-500/10 dark:hover:text-rose-400"
              >
                Remove
              </button>
            )}
          </div>
          <div className="grid gap-x-4 gap-y-3 sm:grid-cols-2">
            {fields.map((f) => (
              <label key={f.label} className="flex flex-col gap-1">
                <span className="text-xs font-medium text-slate-600 dark:text-slate-300">{f.title}</span>
                {f.options && f.options.length ? (
                  <select
                    className={inputCls}
                    value={st[f.label] ?? ""}
                    disabled={readOnly || saving}
                    onChange={(e) => void save(edit(k, f.label, e.target.value))}
                  >
                    <option value="">Select…</option>
                    {f.options.map((o) => (
                      <option key={o} value={o}>
                        {o}
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    className={inputCls}
                    value={st[f.label] ?? ""}
                    disabled={readOnly}
                    onChange={(e) => setDraft(edit(k, f.label, e.target.value))}
                    onBlur={() => {
                      if (JSON.stringify(draft) !== savedKey) void save(draft);
                    }}
                  />
                )}
              </label>
            ))}
          </div>
        </div>
      ))}
      {error && <p className="text-xs text-rose-600">{error}</p>}
      {!readOnly && (
        <div>
          <button
            type="button"
            disabled={saving}
            onClick={() => void save([...draft, blank()])}
            className="rounded-md border border-brand-200 bg-white px-3 py-1.5 text-xs font-semibold text-brand-700 hover:bg-brand-50 disabled:opacity-50 dark:border-brand-500/30 dark:bg-slate-900 dark:text-brand-300"
          >
            {saving ? "Saving…" : "+ Add row"}
          </button>
        </div>
      )}
    </div>
  );
}

function showIfMet(fv: JobFieldValue, all: JobFieldValue[]): boolean {
  const cond = fv.show_if;
  if (!cond || !cond.field) return true;
  const allowed = new Set(cond.in.map((x) => x.trim().toUpperCase()));
  const keys = (raw: string): string[] => {
    const v = raw.trim().toUpperCase();
    if (!v) return [];
    const out = [v, v.split(":")[0].trim(), v.split("-")[0].trim(), v.split(" ")[0].trim()];
    const m = v.match(/\(([^()]+)\)\s*$/);
    if (m) out.push(m[1].trim());
    return out;
  };
  let deciding = all.filter(
    (f) =>
      f.label_name === cond.field &&
      (fv.row_index == null || (f.row_index === fv.row_index && (f.set_index ?? 1) === (fv.set_index ?? 1))),
  );
  // A product-line field follows the deciding field on its OWN invoice when that invoice has
  // one. Two invoices on a job can both be set 1 / line 1 (JOB-00A886): without this, changing
  // invoice 1's Scheme Code away from 03 left its DEEC fields showing, because invoice 2's
  // line 1 was still 03.
  if (fv.row_index != null && fv.job_document_id) {
    const own = deciding.filter((f) => f.job_document_id === fv.job_document_id);
    if (own.length) deciding = own;
  }
  return deciding.some((f) =>
    keys(f.corrected_value != null ? f.corrected_value : f.extracted_value ?? "").some((k) => allowed.has(k)),
  );
}

/** One document's product lines, [product number, the values read for it] - the product
 *  cards' own list (a line's values carry its mark; looked-up values come from lookedUpForSet). */
function lineRowsFor(fieldValues: JobFieldValue[], docId: string): [number, JobFieldValue[]][] {
  const byRow = new Map<number, JobFieldValue[]>();
  for (const fv of fieldValues) {
    if (fv.row_index == null || fv.job_document_id !== docId || !fv.mark_id) continue;
    const arr = byRow.get(fv.row_index) ?? [];
    arr.push(fv);
    byRow.set(fv.row_index, arr);
  }
  return [...byRow.entries()].sort((a, b) => a[0] - b[0]);
}

/** The reference-sheet lookup and picker values of one invoice-set's product lines (CTH, Dump
 *  CTH, Document CTH ...), by product number - see lookedUpByRow in ExtractionReview. */
function lookedUpForSet(fieldValues: JobFieldValue[], setIndex: number): Map<number, JobFieldValue[]> {
  const rows = new Map<number, JobFieldValue[]>();
  // Group every per-row custom field by (set, row) FIRST, so a pairing can be resolved
  // within its own row before deciding what belongs on this card - "is this field the
  // OTHER half of some other field's pairing" can't be answered by looking at one field
  // alone.
  const bySetRow = new Map<string, JobFieldValue[]>();
  for (const fv of fieldValues) {
    if (!fv.custom_field_id || fv.row_index == null) continue;
    if ((fv.set_index ?? 1) !== setIndex) continue;
    const arr = bySetRow.get(String(fv.row_index)) ?? [];
    arr.push(fv);
    bySetRow.set(String(fv.row_index), arr);
  }
  for (const [rowPart, fvs] of bySetRow) {
    const byId = new Map(fvs.map((fv) => [fv.custom_field_id, fv]));
    const pairedIds = new Set<string>();
    for (const fv of fvs) {
      if (!fv.paired_custom_field_id) continue;
      pairedIds.add(fv.id);
      const other = byId.get(fv.paired_custom_field_id);
      if (other) pairedIds.add(other.id);
    }
    // A reference-sheet lookup (self_filled) or either half of a picker pairing belongs
    // here. A plain "ask the operator" per-row field with no pairing of its own (a duty
    // notification number, say) belongs ONLY on Additional Details' "One value per
    // product line" - showing it here too is the same box in two places. A field marked
    // hidden_from_capture (e.g. ContainerTypeCode, computed purely for an ERP script's own
    // mapping) never belongs anywhere on this screen at all.
    const belongs = fvs.filter(
      (fv) => !fv.hidden_from_capture && (fv.self_filled === true || pairedIds.has(fv.id)),
    );
    if (belongs.length) rows.set(Number(rowPart), belongs);
  }
  return rows;
}

// Per-product-line fields the operator types (asked on Additional Details, "one value per
// product line") that the Product Table also shows as a column, with a bulk update of their
// own - matched by the field's own name, compared without case, spaces or underscores.
// IGST_LevyNotnSrNo = ICEGATE ITEMS column AE (20 Dec 2026).
// DBK_Sr_No = the drawback serial, one number for the whole shipment on most jobs (21 Dec 2026).
const TABLE_LINE_FIELDS = ["igstlevynotnsrno", "dbksrno"];
const lineFieldKey = (label: string) => label.toLowerCase().replace(/[\s_]+/g, "");

/** Those typed per-line fields of one invoice-set, by product number. */
function askForSet(fieldValues: JobFieldValue[], setIndex: number): Map<number, JobFieldValue[]> {
  const rows = new Map<number, JobFieldValue[]>();
  for (const fv of fieldValues) {
    // A per-line box of either kind. IGST Levy Sr No is a custom field; DBK Sr No is a MARK on
    // the invoice, so requiring custom_field_id would have left it out. TABLE_LINE_FIELDS is
    // what decides membership either way, so nothing else is let through by this.
    if ((!fv.custom_field_id && !fv.mark_id) || fv.row_index == null || fv.hidden_from_capture) continue;
    if ((fv.set_index ?? 1) !== setIndex) continue;
    if (!TABLE_LINE_FIELDS.includes(lineFieldKey(fv.label_name ?? ""))) continue;
    // Hidden by its own show_if on this job - the DBK boxes only exist on a drawback scheme -
    // so the button is not offered for a box nobody can see.
    if (!showIfMet(fv, fieldValues)) continue;
    rows.set(fv.row_index, [...(rows.get(fv.row_index) ?? []), fv]);
  }
  return rows;
}

/** Every invoice of the job - each file of the same document kind as `active` (never a packing
 *  list next to an invoice) that has product lines - with its lines, for the bulk updates' "Apply
 *  to" and the Product Table's invoice list. A set's looked-up / typed values belong to the
 *  first file of that set only, so two files sharing a set are never changed twice. */
function invoicesOf(fieldValues: JobFieldValue[], files: JobDocument[], active: JobDocument | undefined): BulkInvoice[] {
  if (!active) return [];
  const usedSets = new Set<number>();
  const out: BulkInvoice[] = [];
  for (const f of files) {
    if (f.template_document_id !== active.template_document_id) continue;
    const rows = lineRowsFor(fieldValues, f.id);
    if (!rows.length || rows.every(([, cells]) => cells.every((fv) => fv.standalone_multi_value))) continue;
    const set = f.set_index ?? 1;
    const own = !usedSets.has(set);
    usedSets.add(set);
    const looked = own ? lookedUpForSet(fieldValues, set) : new Map<number, JobFieldValue[]>();
    const ask = own ? askForSet(fieldValues, set) : new Map<number, JobFieldValue[]>();
    // Shown by its invoice number (the document's own Invoice No box); the file name, without
    // its extension, when that is still empty.
    const noFv = fieldValues.find(
      (fv) => fv.job_document_id === f.id && fv.row_index == null && /^inv(oice)?\s*(no|number)$/i.test((fv.label_name ?? "").trim()),
    );
    let label = (noFv?.corrected_value ?? noFv?.extracted_value ?? "").trim()
      || (f.original_name || f.name).replace(/\.[a-z0-9]{2,5}$/i, "");
    if (out.some((i) => i.label === label)) label = `${label} (${out.length + 1})`;
    out.push({
      id: f.id,
      label,
      lines: rows.map(([n, cells]) => ({ n, cells, lookedUp: looked.get(n) ?? [], ask: ask.get(n) ?? [] })),
    });
  }
  return out;
}

function ExtractionReview({
  job,
  jobId,
  reload,
  readOnly,
  activeFileId,
  setActiveFileId,
  insuranceMode,
  onToggleInsuranceMode,
  erpFixIds,
  productTableOpen,
  onCloseProductTable,
}: {
  job: JobDetail;
  jobId: string;
  reload: () => Promise<void>;
  readOnly: boolean;
  // Which file is open — owned by JobRunPage now, not this component, so the rail's own
  // document checklist (under "Required Details Review") and this panel are always looking
  // at the same one instead of two separate ideas of "which file is open". Switching files
  // normally only happens from that checklist, but approving a document also advances here,
  // so the setter is passed down too.
  activeFileId: string | null;
  setActiveFileId: (id: string) => void;
  // insurance_percentage/insurance_amount's shared toggle state - owned by JobRunPage (see
  // switchInsuranceMode there) so this copy and Additional Details' own copy of the same field
  // never drift into two independent checkboxes. null = neither picked yet.
  insuranceMode: "percentage" | "amount" | null;
  onToggleInsuranceMode: (toAmount: boolean) => void;
  // Boxes the ERP refused, from the ERP Submission card's Fix button - outlined in red.
  erpFixIds?: Set<string>;
  // The header's Product Table popup (next to Print pages) - drawn here, where the lines are.
  productTableOpen: boolean;
  onCloseProductTable: () => void;
}) {
  // The hidden "Supplier Source" field (see SupplierSourceCheckbox) - present only on a template
  // set up for it. Its saved value is the label of the ticked name field; none yet = Shipper.
  const supplierSourceFv = job.field_values.find(
    (x) => x.row_index == null && x.label_name === SUPPLIER_SOURCE_LABEL,
  );
  const supplierSourceChoice =
    (supplierSourceFv?.corrected_value ?? supplierSourceFv?.extracted_value ?? "").trim()
    || SUPPLIER_SOURCE_NAME_LABELS[0];
  const files = useMemo(
    () =>
      // The order the API sends, which is the template's own — Bill of lading, Invoice,
      // Packing List, Freight Certificate. Sorting by name put "Fright Certificate" second,
      // alphabetically, which is not how anyone works through a shipment.
      // A document with no file that the template lets be entered by hand (manual_entry) gets a
      // tab too - no page image, its fields empty and typeable.
      (job.documents ?? []).filter((d) => d.is_uploaded || d.manual_entry),
    [job.documents],
  );
  // A hand-entry tab needs its empty boxes. Extraction creates them; a job that got here some
  // other way (extracted before the setting was turned on, or its file deleted afterwards) has
  // none yet, so ask for them once per document and reload.
  const askedManualFieldsFor = useRef<Set<string>>(new Set());
  useEffect(() => {
    if (readOnly) return;
    const missing = (job.documents ?? []).filter(
      (d) =>
        d.manual_entry &&
        !askedManualFieldsFor.current.has(d.id) &&
        !job.field_values.some((fv) => fv.job_document_id === d.id),
    );
    if (!missing.length) return;
    missing.forEach((d) => askedManualFieldsFor.current.add(d.id));
    void jobsApi.ensureManualEntryFields(jobId).then(reload).catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job.documents, job.field_values, jobId, readOnly]);
  const insurancePercentageFv = job.field_values.find(
    (fv) => fv.row_index == null && fv.label_name === "insurance_percentage",
  );
  const insuranceAmountFv = job.field_values.find(
    (fv) => fv.row_index == null && fv.label_name === "insurance_amount",
  );
  const { user } = useAuth();
  const isGk2 = user?.role === "gk2";
  // GK1 completes the review of each document; GK2 approves it.
  const proceedLabel = (name: string) => (isGk2 ? `Approve & Proceed — ${name}` : `Complete ${name} Review`);
  // GK2 re-reviews every document independently, on its own column — never GK1's.
  const isApproved = (d: JobDocument) => (isGk2 ? d.gk2_approved : d.approved);
  const active = files.find((f) => f.id === activeFileId) ?? files[0];
  const [approvingId, setApprovingId] = useState<string | null>(null);
  // Only a document that was actually uploaded has to be approved - a hand-entry tab never
  // blocks moving on (see blockedBecause("extraction"), which counts uploaded documents only).
  const mustApprove = files.filter((f) => f.is_uploaded);
  const approvedCount = mustApprove.filter(isApproved).length;
  // Approve-all. A job can genuinely hold dozens of documents now that an attachment of
  // several invoices is split into one document each - JOB-FDF01E arrived as
  // "INV 426120684-694,698-700.pdf", fourteen invoices in one PDF, and carries 39 documents.
  // Pressing through them one at a time is 39 presses for GK1 and 39 again for GK2, over
  // pages the operator has already read as a single file. The window names every one of
  // them before asking: the point is a reviewer who has looked, not a faster way of not
  // looking.
  const pendingApproval = mustApprove.filter((f) => !isApproved(f));
  const [approveAllOpen, setApproveAllOpen] = useState(false);
  const [approvingAll, setApprovingAll] = useState(false);

  // Delete/Reupload for the file on screen. Reupload is delete-then-upload into the SAME
  // slot rather than a raw upload over the existing file: the upload endpoint adds a new
  // file alongside whatever is already in a slot (a job can genuinely carry several files
  // per document type), so replacing the old one first is what makes this a true swap
  // rather than a second, duplicate file next to it.
  const [docActionBusy, setDocActionBusy] = useState(false);
  const [docActionError, setDocActionError] = useState<string | null>(null);
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);
  const reuploadInputRef = useRef<HTMLInputElement>(null);

  const deleteActiveDocument = async () => {
    if (!active) return;
    setDocActionError(null);
    setDocActionBusy(true);
    try {
      await jobsApi.deleteJobDocumentFile(jobId, active.id, true);
      await reload();
    } catch (err) {
      if (axios.isAxiosError(err)) setDocActionError(err.response?.data?.detail ?? "Could not delete that document.");
    } finally {
      setDocActionBusy(false);
      setConfirmDeleteOpen(false);
    }
  };

  const reuploadActiveDocument = async (file: File) => {
    if (!active) return;
    setDocActionError(null);
    setDocActionBusy(true);
    try {
      await jobsApi.deleteJobDocumentFile(jobId, active.id);
      await jobsApi.uploadJobDocument(jobId, active.template_document_id, file);
      await reload();
    } catch (err) {
      if (axios.isAxiosError(err)) setDocActionError(err.response?.data?.detail ?? "Reupload failed.");
    } finally {
      setDocActionBusy(false);
    }
  };

  // Which extracted value is focused, so the document preview can jump to and highlight its
  // mark. Cleared on switching documents — a field focused on one file's tab has no business
  // being drawn over a completely different file's page.
  const [focusedFv, setFocusedFv] = useState<JobFieldValue | null>(null);
  useEffect(() => {
    setFocusedFv(null);
  }, [active?.id]);
  // found_* (where this value's own text actually sits on THIS document) drives the
  // highlight, never mark_* (the template's static, one-time-drawn box) — every real
  // document has its own layout, so a fixed template position is only right by coincidence.
  // No found_* means no confident match was made; show no highlight rather than guess.
  const highlight: DocHighlight | null = useMemo(() => {
    if (!focusedFv || focusedFv.found_page == null) return null;
    return {
      fieldId: focusedFv.id,
      page: focusedFv.found_page,
      x: focusedFv.found_x ?? 0,
      y: focusedFv.found_y ?? 0,
      width: focusedFv.found_width ?? 0,
      height: focusedFv.found_height ?? 0,
    };
  }, [focusedFv]);

  const [approveError, setApproveError] = useState<string | null>(null);
  // Which fields are painted red right now, after a blocked "Submit for Approval" press - see
  // approveActive below. Cleared field-by-field, reactively, the moment each one actually gets
  // a value (the effect right after this one) - never all at once, so filling in 3 of 4 still
  // shows the 1 left, instead of the whole highlight vanishing only once every one is done.
  const [missingRequiredIds, setMissingRequiredIds] = useState<Set<string>>(new Set());
  useEffect(() => {
    setMissingRequiredIds((prev) => {
      if (prev.size === 0) return prev;
      const next = new Set(prev);
      for (const fv of job.field_values) {
        if (next.has(fv.id) && (fv.value ?? "").trim()) next.delete(fv.id);
      }
      return next.size === prev.size ? prev : next;
    });
  }, [job.field_values]);
  // Blocks the approval: shows the message as both the inline banner AND a native alert() (the
  // user wants it impossible to miss, not just a banner that can scroll out of view), flags
  // every listed field red, and scrolls/centers the FIRST one into view - "drag the user to
  // where the empty field is" rather than leaving them to hunt for it on a long document.
  const blockApproval = (message: string, ids: string[]) => {
    setApproveError(message);
    setMissingRequiredIds(new Set(ids));
    window.alert(message);
    const firstId = ids[0];
    if (firstId) {
      requestAnimationFrame(() => {
        document.getElementById(`field-${firstId}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
      });
    }
  };
  const approveActive = async () => {
    if (!active) return;
    const approving = !isApproved(active);
    // Insurance Rate (%) lives on this document (relocated here from Additional Details) and
    // is mandatory at the job level already (ask_operator_required) - but that check only ever
    // runs at the job's own Final Submit, long after this document is approved. Catching it
    // here too means the operator finds out right where the field actually is, not several
    // screens later.
    if (approving && active.doc_type === "Custom" && (insurancePercentageFv || insuranceAmountFv)) {
      if (insuranceMode === null) {
        blockApproval(
          "You need to choose either Insurance Rate (%) or Insurance Amount first.",
          [insurancePercentageFv, insuranceAmountFv].filter((fv): fv is JobFieldValue => !!fv).map((fv) => fv.id),
        );
        return;
      }
      // Whichever of the two the operator picked (see InsuranceModeField) - a percentage-mode
      // job must not be blocked over an amount that was never meant to be filled in, and vice
      // versa.
      const insuranceFv = insuranceMode === "amount" ? insuranceAmountFv : insurancePercentageFv;
      const insuranceValue = (insuranceFv?.corrected_value ?? insuranceFv?.extracted_value ?? "").trim();
      if (!insuranceValue) {
        blockApproval(
          "You need to select or enter the insurance value.",
          insuranceFv ? [insuranceFv.id] : [],
        );
        return;
      }
    }
    // Every OTHER mandatory field this document's own tab actually shows (the same two pools
    // renderField below draws from - a plain extracted mark, or a relocated custom field like
    // insurance_percentage above) - found live: an operator could press through to Cross Docs
    // Verification with a mandatory field left blank, only to be bounced back there by a
    // generic "N field(s) still need an answer" popup with no indication of WHERE on the actual
    // form. Catching it right here, on the exact document it belongs to, highlights the actual
    // box instead.
    if (approving) {
      const hidden = HIDDEN_DOCUMENT_FIELD_LABELS_BY_DOC_TYPE[active.doc_type];
      const markFields = job.field_values.filter((fv) => {
        if (fv.row_index != null || !fv.mark_id || hidden?.has(fv.label_name)) return false;
        return fv.job_document_id === active.id ||
          (!fv.job_document_id && fv.document_name === active.name);
      });
      const relocatedLabels = new Set(RELOCATED_FIELD_LABELS_BY_DOC_TYPE[active.doc_type] ?? []);
      const relocated = job.field_values.filter(
        (fv) =>
          fv.row_index == null &&
          (relocatedLabels.has(fv.label_name) || fv.display_document_id === active.template_document_id) &&
          // Only this document's own value, or the one job-level value - never another file's.
          // A consolidation has many invoices sharing one template, each with its own Product
          // Value; one blank on invoice 47 used to block approving invoice 1 (JOB-12B137).
          (!fv.job_document_id || fv.job_document_id === active.id),
      );
      // Insurance Rate (%) / Insurance Amount are a pair - only whichever one the operator
      // picked (see the check just above, which already returned early if nothing was picked
      // yet) is ever meant to be filled in. Left in the pool, the OTHER one - still blank,
      // still mandatory - got counted as a SECOND missing field right after the one actually
      // being asked for was satisfied: picking a mode and filling it in still refused to
      // progress, blaming the untouched other half.
      const insuranceOtherId = insuranceMode === "amount" ? insurancePercentageFv?.id
        : insuranceMode === "percentage" ? insuranceAmountFv?.id
        : undefined;
      const pool = [...markFields, ...relocated].filter((fv) => fv.id !== insuranceOtherId);
      // fv.mandatory, not ask_operator_required - a document-read mark is never an
      // "ask_operator" item, which silently zeroed ask_operator_required for every one of
      // them regardless of its own real mandatory setting (found live: every Bill of Lading
      // mark has ask_operator=false). mandatory reads the raw column directly instead.
      const missing = pool.filter(
        (fv) => fv.mandatory !== false && !(fv.value ?? "").trim(),
      );
      // Format, not blank/missing - Shipment Country Code's own save path already rejects an
      // invalid value (ExtractedField's onBeforeSave), but a value saved before that existed,
      // or written some other way, is still caught here rather than silently approved.
      const invalidFormat = pool.filter(
        (fv) =>
          (COUNTRY_CODE_FORMAT_FIELD_LABELS.has(fv.label_name) && fv.erp_master !== "country_name" &&
            countryCodeFormatError(fv.value ?? "") !== null) ||
          (CUSTOMS_HOUSE_CODE_FORMAT_FIELD_LABELS.has(fv.label_name) &&
            customsHouseCodeFormatError(fv.value ?? "") !== null) ||
          (TOI_FORMAT_FIELD_LABELS.has(fv.label_name) && toiFormatError(fv.value ?? "") !== null) ||
          // Admin-settable format check (see ExtractedField's own saveValue) - a value saved
          // before this existed, or saved some other way, is still caught here. Fails OPEN on
          // a malformed pattern, same reasoning as saveValue's own try/catch.
          (() => {
            if (!fv.validation_pattern) return false;
            const v = (fv.value ?? "").trim();
            if (!v) return false;
            try {
              return !new RegExp(`^(?:${fv.validation_pattern})$`).test(v);
            } catch {
              return false;
            }
          })(),
      );
      if (missing.length || invalidFormat.length) {
        const parts: string[] = [];
        if (missing.length) {
          parts.push(
            `${missing.length} mandatory field${missing.length === 1 ? "" : "s"} still need${
              missing.length === 1 ? "s" : ""
            } a value: ${[...new Set(missing.map((fv) => fv.label_name))].join(", ")}.`,
          );
        }
        if (invalidFormat.length) {
          parts.push(
            `${invalidFormat.length} field${invalidFormat.length === 1 ? "" : "s"} ${
              invalidFormat.length === 1 ? "has" : "have"
            } an invalid value: ${[...new Set(invalidFormat.map((fv) => fv.label_name))].join(", ")}.`,
          );
        }
        blockApproval(
          `This document can't be approved yet. ${parts.join(" ")}`,
          [...missing, ...invalidFormat].map((fv) => fv.id),
        );
        return;
      }
      // Container Detail's own standalone, per-row fields (container_number/container_type,
      // plus each row's own looked-up ContainerTypeCode/"CTR ISO CODE") - conditionally
      // mandatory, confirmed with the user: a row only needs validating once it actually
      // EXISTS (no container info on the document at all means nothing to check - an LCL
      // shipment is never blocked over containers it never had), but once a row exists, every
      // field on it that is itself marked mandatory must have a value.
      const standaloneRows = job.field_values.filter(
        (fv) => fv.row_index != null && fv.job_document_id === active.id && fv.standalone_multi_value,
      );
      if (standaloneRows.length) {
        const selfFilled = job.field_values.filter(
          (fv) => fv.row_index != null && fv.standalone_multi_value && fv.self_filled === true,
        );
        const missingContainer = [...standaloneRows, ...selfFilled].filter(
          (fv) => fv.mandatory !== false && !(fv.value ?? "").trim(),
        );
        if (missingContainer.length) {
          blockApproval(
            `This document can't be approved yet. ${missingContainer.length} container field${
              missingContainer.length === 1 ? "" : "s"
            } still need${missingContainer.length === 1 ? "s" : ""} a value: ${
              [...new Set(missingContainer.map((fv) => fv.label_name))].join(", ")
            }.`,
            missingContainer.map((fv) => fv.id),
          );
          return;
        }
      }
      // Ordinary per-row table fields - an invoice's own line items (Quantity, Description,
      // ...), one row per product. Found live: a mandatory per-row field left blank on just
      // ONE row out of 20 products let the Invoice get approved and the job move straight to
      // the next page anyway, since `pool` above only ever looks at row_index == null fields
      // and the standalone check just above this is container-specific. self_filled excluded -
      // a reference-sheet lookup (CTH) already has its own, job-wide gate on the Dump Data /
      // extraction stage; hidden_from_capture excluded - that field renders nowhere on this
      // screen, so blocking on it would ask for something there is no box to type into.
      // ...EXCEPT the answer field of a picker pairing, which is mandatory like any other box.
      //
      // "CTH" is self_filled (kind="lookup"), so the exclusion above swallowed it and a
      // document could be approved with that box reading "not found" while every other
      // mandatory field on the line was enforced. Reported from the floor exactly that way:
      // "all mandatory field is working except the cth field".
      //
      // Only the ANSWER, never the candidates. The measurements say why: of 240 "Dump CTH
      // Number" rows on this box, 215 are empty - the customer's sheet genuinely has no row
      // for most of these parts - so requiring the candidates too would block almost every
      // document on something no operator can supply. The candidates are evidence and may be
      // empty; the answer is the declaration and may not. Same rule the backend's own submit
      // gate uses for a sync target.
      const answerFieldIds = new Set<string>();
      for (const fv of job.field_values) {
        for (const id of fv.sync_field_ids ?? []) answerFieldIds.add(id);
      }
      // A per-row CUSTOM field has no document of its own - job_document_id is null on every
      // one of them, CTH included - so filtering on `job_document_id === active.id` alone drops
      // them before any other rule gets a look. That is why making CTH mandatory above did
      // nothing on its own: the row never reached the test.
      //
      // Pulled in by LINE instead: whichever document carries product lines (the invoice) also
      // owns the custom fields sitting on those same lines, which is exactly where the operator
      // sees them - on the product card, under that document. A document with no product lines
      // of its own (a bill of lading) matches nothing here and is not blocked by them.
      // ...but ONLY on a document that actually shows product cards.
      //
      // A Bill of Lading's container rows carry row_index 1, 2, ... exactly as an invoice's
      // product lines do. Matching on row_index alone therefore made the BL claim it had
      // "line 1", and then demand the INVOICE's CTH for it - on a screen that shows no CTH box
      // anywhere, so there was nothing the operator could do but stare at it. A real customer
      // sat unable to submit JOB-8BA341 because of this.
      //
      // The test is the one the screen itself makes before deciding to render product cards at
      // all (docIsStandalone further down): a document whose every row is part of a standalone
      // table - containers off a bill of lading - is its own table, not a line-item family, and
      // never joins the per-row reference lookup. The gate has to ask for exactly what the
      // screen shows, or it asks for something that cannot be given.
      const rowCells = new Map<number, JobFieldValue[]>();
      for (const fv of job.field_values) {
        if (fv.row_index == null || fv.job_document_id !== active.id) continue;
        const cells = rowCells.get(fv.row_index) ?? [];
        cells.push(fv);
        rowCells.set(fv.row_index, cells);
      }
      const activeDocIsStandalone =
        rowCells.size > 0 &&
        [...rowCells.values()].every((cells) => cells.every((fv) => fv.standalone_multi_value));
      const linesOnThisDocument = activeDocIsStandalone
        ? new Set<number>()
        : new Set(rowCells.keys());
      // A document with no lines of its own but per-row fields placed on it (the Packing List's
      // SQC boxes) is approved on those fields' lines - the same cards lineRows builds for it.
      if (!rowCells.size) {
        for (const fv of job.field_values) {
          if (fv.row_index != null && fv.custom_field_id && fv.display_document_id === active.template_document_id &&
              (fv.set_index ?? 1) === (active.set_index ?? 1)) {
            linesOnThisDocument.add(fv.row_index);
          }
        }
      }
      // ...and only THIS invoice's lines. On a job with two invoices, each has its own line 1,
      // 2, 3 - the per-row custom fields tell them apart only by set_index. Matching on the
      // line number alone made Invoice 1 demand Invoice 2's missing CTH (JOB-3FD847: Invoice
      // 1's CTHs were all filled from the Dump, Invoice 2 had one blank, and Invoice 1 could
      // not be approved). Same (set, row) rule - blank set = 1 - the product cards below
      // (lookedUpByRow) and the backend already use to decide which line a field belongs to.
      const activeSet = active.set_index ?? 1;
      // Per-row fields placed on a document (display_document_id) belong to that document's
      // approval only; a document with fields placed on it asks only for those - the same
      // rule as the product cards (lookedUpByRow).
      const activeTdoc = active.template_document_id;
      const placedOnActive = job.field_values.some(
        (fv) => fv.row_index != null && !!fv.custom_field_id && fv.display_document_id === activeTdoc,
      );
      const productRows = job.field_values.filter(
        (fv) =>
          fv.row_index != null &&
          (fv.job_document_id === active.id ||
            (fv.job_document_id == null &&
              (fv.set_index ?? 1) === activeSet &&
              linesOnThisDocument.has(fv.row_index) &&
              (placedOnActive ? fv.display_document_id === activeTdoc : !fv.display_document_id))) &&
          !fv.standalone_multi_value &&
          (fv.self_filled !== true ||
            (fv.custom_field_id != null && answerFieldIds.has(fv.custom_field_id))) &&
          !fv.hidden_from_capture,
      );
      const missingProductFields = productRows.filter(
        (fv) => fv.mandatory !== false && !(fv.value ?? "").trim(),
      );
      if (missingProductFields.length) {
        blockApproval(
          `This document can't be approved yet. ${missingProductFields.length} product line field${
            missingProductFields.length === 1 ? "" : "s"
          } still need${missingProductFields.length === 1 ? "s" : ""} a value: ${
            [...new Set(missingProductFields.map((fv) => fv.label_name))].join(", ")
          }.`,
          missingProductFields.map((fv) => fv.id),
        );
        return;
      }
    }
    setApproveError(null);
    setMissingRequiredIds(new Set());
    setApprovingId(active.id);
    try {
      await jobsApi.approveDocument(jobId, active.id, approving);
      await reload();
      // Only advance on an actual approve, never on "Undo". Approving the LAST uploaded
      // document (whichever one that is for THIS job - a 3-document job with no Freight
      // Certificate stops at Packing List, a 4-document job stops at Freight Certificate)
      // moves on to Additional Details, the next real step, instead of leaving the operator
      // sitting on a document that is already done.
      if (approving) {
        const currentIndex = files.findIndex((f) => f.id === active.id);
        const next = files[currentIndex + 1];
        if (next) setActiveFileId(next.id);
        else setActiveFileId(ADDITIONAL_DETAILS_ID);
      }
    } finally {
      setApprovingId(null);
    }
  };

  // Values for the file on screen. Older jobs — extracted before values recorded which file
  // they came from — fall back to matching on the document name, so they still display.
  // A field with a "show only when" setting (show_if - e.g. the DBK fields and Marks & Nos only
  // for Scheme Code 19 / 21 / RD) is hidden, heading and all, unless the deciding field holds
  // one of the values: a product-line field checks its OWN line, a job-level one any line. Same
  // matching as the backend's app/core/show_if.py ("19", "19:19-DRAWBACK", "19-DRAWBACK" -> 19).
  // Re-evaluated on every reload, so changing the Scheme Code shows / hides it straight away.
  const isShown = useCallback((fv: JobFieldValue) => showIfMet(fv, job.field_values), [job.field_values]);

  const fields = useMemo(() => {
    if (!active) return [];
    const mine = job.field_values.filter((fv) => fv.job_document_id === active.id);
    const rows = mine.length
      ? mine
      : job.field_values.filter(
          (fv) => !fv.job_document_id && fv.document_name === active.name,
        );
    // Only what was read off the page. A computed or looked-up field was never on the
    // document, so it has no business on the screen that checks the reading against it —
    // those belong to Dump Data.
    const hidden = HIDDEN_DOCUMENT_FIELD_LABELS_BY_DOC_TYPE[active.doc_type];
    return rows.filter(
      (fv) => fv.row_index == null && fv.mark_id && !hidden?.has(fv.label_name),
    );
  }, [job.field_values, active]);


  // Which document's copy of a field actually reaches the entry.
  //
  // A field marked on four documents is read from all four so they can be cross-checked, but
  // only ONE of those readings is used: the first non-empty one, in the template's order. The
  // rest exist to be compared against it. Without saying so, an operator correcting HBL No on
  // the Invoice tab would change a value that goes nowhere, and the entry would still carry
  // the Bill of Lading's — a correction that appears to have been made and has not.
  const usedFrom = useMemo(() => {
    const order = new Map(
      (job.documents ?? []).map((d, i) => [d.template_document_id, i] as const),
    );
    const winner = new Map<string, string>();
    const rows = job.field_values
      .filter((fv) => fv.row_index == null && fv.mark_id && (fv.value ?? "").trim())
      .sort(
        (a, b) =>
          (order.get(a.template_document_id ?? "") ?? 99) -
          (order.get(b.template_document_id ?? "") ?? 99),
      );
    for (const fv of rows) {
      if (!winner.has(fv.label_name)) winner.set(fv.label_name, fv.document_name);
    }
    return winner;
  }, [job.field_values, job.documents]);

  // Every marked field shows its own box on every document it's marked on - even one that came
  // back blank. This used to drop a cross-check copy that read nothing (the packing list has no
  // HBL number or gross weight) on the reasoning that there was nothing on the page to check
  // against it. But a blank box is not a dead end for the operator: ChatGPT returning nothing
  // doesn't mean the value doesn't exist anywhere - a call to the customer can still get it, and
  // with no box left to type it into, that answer had nowhere to go. The "Cross-check only"
  // note (see renderField's own `note` prop below) still says which document's copy the entry
  // actually uses, so a correction typed into a non-winning copy is never silently mistaken for
  // the one the entry reads.
  const visibleFields = fields;

  // Custom fields (no mark_id, so `fields` above never picks them up) relocated here from
  // Additional Details for display purposes only - see RELOCATED_FIELD_LABELS_BY_DOC_TYPE.
  // A field also lands here when its OWN display_document_id names this exact document (a
  // "Manual Entry" field created with a Screen picked in the ERP Script Recorder) - a real,
  // per-field, admin-set value rather than a hardcoded label list someone has to code for
  // per customer. Both checks stay, side by side: the old hardcoded list for every field that
  // predates this, the new column for every field created with it set.
  const relocatedFields = useMemo(() => {
    if (!active) return [];
    const labels = RELOCATED_FIELD_LABELS_BY_DOC_TYPE[active.doc_type];
    const wanted = labels && labels.length ? new Set(labels) : null;
    // Custom fields ONLY, and never a hidden one.
    //
    // This matched on the label alone, so the day "Product Value" (Total Invoice Value) became
    // a field read off each invoice FILE - one value per invoice instead of one per job - every
    // invoice tab pulled in all of them: a five-invoice job showed its own total, then all five
    // again, then the old job-wide total that had been hidden. A field marked on a document
    // already shows on its own document through `fields` above, which is scoped to the file
    // being looked at; relocating it as well can only ever duplicate it or bring in another
    // file's reading. And hidden_from_capture means "renders nowhere on this screen" everywhere
    // else it is checked - this was the one place that forgot.
    return job.field_values.filter(
      (fv) =>
        fv.row_index == null &&
        !fv.mark_id &&
        !fv.hidden_from_capture &&
        ((wanted && wanted.has(fv.label_name)) ||
          fv.display_document_id === active.template_document_id),
    );
  }, [job.field_values, active]);

  // Dropdown options for a DYNAMIC_REFERENCE_DROPDOWN_FILTER_BY field (e.g. CustomsHouseCode)
  // or a COMBOBOX_REFERENCE_FIELD_LABELS field relocated onto a document tab (Insurance Rate
  // (%), on Fright Certificate) - fetched once per custom_field_id rather than hardcoded, see
  // listCustomFieldReferenceOptions.
  const [dynamicReferenceOptions, setDynamicReferenceOptions] =
    useState<Record<string, jobsApi.CustomFieldReferenceOption[]>>({});
  useEffect(() => {
    const toFetch = relocatedFields.filter(
      (fv) =>
        (fv.label_name in DYNAMIC_REFERENCE_DROPDOWN_FILTER_BY ||
          COMBOBOX_REFERENCE_FIELD_LABELS.has(fv.label_name)) &&
        fv.custom_field_id &&
        !(fv.custom_field_id in dynamicReferenceOptions),
    );
    if (!toFetch.length) return;
    let cancelled = false;
    toFetch.forEach((fv) => {
      jobsApi
        .listCustomFieldReferenceOptions(jobId, fv.custom_field_id!)
        .then((options) => {
          if (cancelled) return;
          setDynamicReferenceOptions((prev) => ({ ...prev, [fv.custom_field_id!]: options }));
        })
        .catch(() => {
          if (!cancelled) setDynamicReferenceOptions((prev) => ({ ...prev, [fv.custom_field_id!]: [] }));
        });
    });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [relocatedFields, jobId]);
  // Suggested starting value for a SUGGESTED_VALUE_KEYED_ON_LABEL field relocated onto a
  // document tab - see suggestCustomFieldValue and JobRunPage's own copy of this same idea
  // (that one serves Additional Details fields; this component renders relocated ones instead,
  // so it needs its own state).
  const [suggestedValues, setSuggestedValues] = useState<Record<string, string | null>>({});
  useEffect(() => {
    const toFetch = relocatedFields.filter((fv) => {
      const keyedOn = SUGGESTED_VALUE_KEYED_ON_LABEL[fv.label_name];
      const current = fv.corrected_value ?? fv.extracted_value ?? "";
      return keyedOn && fv.custom_field_id && !current.trim() && !(fv.custom_field_id in suggestedValues);
    });
    if (!toFetch.length) return;
    let cancelled = false;
    toFetch.forEach((fv) => {
      jobsApi
        .suggestCustomFieldValue(jobId, fv.custom_field_id!, SUGGESTED_VALUE_KEYED_ON_LABEL[fv.label_name])
        .then((value) => {
          if (cancelled) return;
          setSuggestedValues((prev) => ({ ...prev, [fv.custom_field_id!]: value }));
        })
        .catch(() => {
          if (!cancelled) setSuggestedValues((prev) => ({ ...prev, [fv.custom_field_id!]: null }));
        });
    });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [relocatedFields, jobId]);

  // "ERP Importer Address / Branch Code"'s own options - deliberately NOT the generic
  // DYNAMIC_REFERENCE_DROPDOWN_FILTER_BY/dynamicReferenceOptions path CustomsHouseCode/
  // branch_name use (that one fetches a field's ENTIRE reference table once and filters it
  // client-side - fine at their scale, not at this one: one row per branch, ~31,000 total
  // across every consignee). Narrowed SERVER-SIDE instead (see listCustomFieldReferenceOptions'
  // own `key` param), refetched whenever the SAVED "ERP Consignee Name" value changes. Empty
  // while no consignee is picked yet, rather than falling back to "every row" the way the
  // generic path does for its own, much smaller tables - that fallback would mean fetching the
  // whole 31,000-row table, exactly what this is built to avoid.
  const savedConsigneeName = (
    job.field_values.find((fv) => fv.row_index == null && fv.label_name === "ERP Consignee Name")
      ?.corrected_value ??
    job.field_values.find((fv) => fv.row_index == null && fv.label_name === "ERP Consignee Name")
      ?.extracted_value ??
    ""
  ).trim();
  const consigneeBranchFieldId = job.field_values.find(
    (fv) => fv.row_index == null && fv.label_name === "ERP Importer Address / Branch Code",
  )?.custom_field_id;
  const savedConsigneeCountryForBranches = (() => {
    const fv = job.field_values.find(
      (f) => f.row_index == null && f.label_name === "ERP Consignee Country",
    );
    return (fv?.corrected_value ?? fv?.extracted_value ?? "").trim();
  })();
  const [consigneeBranchOptions, setConsigneeBranchOptions] =
    useState<jobsApi.CustomFieldReferenceOption[]>([]);
  useEffect(() => {
    if (!savedConsigneeName || !consigneeBranchFieldId) {
      setConsigneeBranchOptions([]);
      return;
    }
    let cancelled = false;
    jobsApi
      // The country goes with it: where the template asks for it, an Indian branch is listed
      // only once its GSTIN is in the dump, and the branch table alone cannot tell which
      // country it is being asked about.
      .listCustomFieldReferenceOptions(
        jobId, consigneeBranchFieldId, savedConsigneeName, savedConsigneeCountryForBranches,
      )
      .then((options) => {
        if (!cancelled) setConsigneeBranchOptions(options);
      })
      .catch(() => {
        if (!cancelled) setConsigneeBranchOptions([]);
      });
    return () => {
      cancelled = true;
    };
  }, [savedConsigneeName, savedConsigneeCountryForBranches, consigneeBranchFieldId, jobId]);

  // "ERP Branch Address" - narrowed server-side by the picked consignee exactly as the branch
  // list above it is (same `key` param, same reason: ~31,000 rows is far too many to ship to
  // the browser), then finished off here against the branch and the country. One organization
  // has a handful of branches, so what comes back is small enough to match client-side.
  const branchAddressFv = job.field_values.find(
    (fv) => fv.row_index == null && fv.label_name === BRANCH_ADDRESS_LABEL,
  );
  const branchAddressFieldId = branchAddressFv?.custom_field_id;
  const [branchAddressOptions, setBranchAddressOptions] = useState<
    jobsApi.CustomFieldReferenceOption[]
  >([]);
  useEffect(() => {
    if (!savedConsigneeName || !branchAddressFieldId) {
      setBranchAddressOptions([]);
      return;
    }
    let cancelled = false;
    jobsApi
      .listCustomFieldReferenceOptions(jobId, branchAddressFieldId, savedConsigneeName)
      .then((options) => {
        if (!cancelled) setBranchAddressOptions(options);
      })
      .catch(() => {
        if (!cancelled) setBranchAddressOptions([]);
      });
    return () => {
      cancelled = true;
    };
  }, [savedConsigneeName, branchAddressFieldId, jobId]);

  const savedConsigneeBranch = (
    job.field_values.find(
      (fv) => fv.row_index == null && fv.label_name === "ERP Importer Address / Branch Code",
    )?.corrected_value ??
    job.field_values.find(
      (fv) => fv.row_index == null && fv.label_name === "ERP Importer Address / Branch Code",
    )?.extracted_value ??
    ""
  ).trim();
  const savedBranchAddress = (
    branchAddressFv?.corrected_value ?? branchAddressFv?.extracted_value ?? ""
  ).trim();

  // ERP Consignee Country drives which country ERP Consignee Name's own search is scoped to
  // (see asyncSearchPicker.country) - read LIVE (not-yet-saved draft), same reasoning as
  // liveErpEntryName above: narrowing the Name search the instant the operator picks a
  // country, not only after that pick is itself saved.
  const consigneeNameFieldId = job.field_values.find(
    (fv) => fv.row_index == null && fv.label_name === "ERP Consignee Name",
  )?.custom_field_id;
  const savedConsigneeCountry = (
    job.field_values.find((fv) => fv.row_index == null && fv.label_name === "ERP Consignee Country")
      ?.corrected_value ??
    job.field_values.find((fv) => fv.row_index == null && fv.label_name === "ERP Consignee Country")
      ?.extracted_value ??
    ""
  ).trim();
  const [liveConsigneeCountry, setLiveConsigneeCountry] = useState(savedConsigneeCountry);
  useEffect(() => {
    setLiveConsigneeCountry(savedConsigneeCountry);
  }, [savedConsigneeCountry]);

  // Every address on file for the branch that is currently picked. Usually exactly one; a few
  // hundred branches in the sheet genuinely carry several (the same ABB office in Chennai is
  // recorded at four different streets), which is why match_value_4 exists on those rows and
  // why this is a list rather than a single answer.
  const branchAddressMatches = useMemo(() => {
    const branch = normalizeRefKey(savedConsigneeBranch);
    const country = normalizeRefKey(savedConsigneeCountry);
    if (!branch || !country) return [];
    return dedupe(
      branchAddressOptions
        .filter(
          (o) =>
            (o.match_values[1] ?? "") === branch && (o.match_values[2] ?? "") === country,
        )
        .map((o) => o.value),
    );
  }, [branchAddressOptions, savedConsigneeBranch, savedConsigneeCountry]);

  // Picking a branch IS picking its address - the operator should not have to go and find the
  // same row again by hand. Only ever overwrites a value this effect put there itself, so an
  // address corrected by hand is never clobbered, while changing the branch afterwards still
  // refreshes what the previous pick had filled.
  //
  // Except when the BRANCH itself changes: the address belongs to the branch, so a new branch
  // always replaces it, hand-typed or not, with that branch's address, or with nothing when
  // the sheet has none. Never keep the previous branch's address under a different branch.
  const autoFilledAddress = useRef<string | null>(null);
  const addressForBranch = useRef<string | null>(null);
  useEffect(() => {
    if (readOnly || !branchAddressFv) return;
    const branchChanged =
      addressForBranch.current !== null &&
      normalizeRefKey(addressForBranch.current) !== normalizeRefKey(savedConsigneeBranch);
    addressForBranch.current = savedConsigneeBranch;
    const next = branchAddressMatches[0] ?? "";
    if (savedBranchAddress === next) {
      autoFilledAddress.current = next || null;
      return;
    }
    if (!branchChanged) {
      if (!next) return;
      if (savedBranchAddress && savedBranchAddress !== autoFilledAddress.current) return;
    }
    let cancelled = false;
    void (async () => {
      try {
        await jobsApi.correctFieldValue(branchAddressFv.id, next);
        if (cancelled) return;
        autoFilledAddress.current = next || null;
        await reload();
      } catch {
        /* a failed auto-fill leaves the box empty for the operator - never blocks the job */
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [branchAddressMatches, savedBranchAddress, savedConsigneeBranch, branchAddressFv?.id, readOnly]);

  // Importer cascade: Country -> Name -> Branch -> Address. A child picked under one parent
  // means nothing under another, so changing a parent clears everything below it rather than
  // leaving a value the new parent's list does not even offer (it would still be saved and
  // still exported). Watches the SAVED values, so every way of picking (the country select,
  // the name search, the branch combobox) goes through this one place. The very first values
  // a job opens with are only recorded, never treated as a change.
  //   Country changed -> clear Name, Branch, Address
  //   Name changed    -> clear Branch, Address
  // (Branch changed -> Address is handled by the auto-fill effect just above.)
  const cascadeParents = useRef<{ country: string; name: string } | null>(null);
  useEffect(() => {
    const prev = cascadeParents.current;
    cascadeParents.current = { country: savedConsigneeCountry, name: savedConsigneeName };
    if (readOnly || !prev) return;
    const countryChanged = normalizeRefKey(prev.country) !== normalizeRefKey(savedConsigneeCountry);
    const nameChanged = normalizeRefKey(prev.name) !== normalizeRefKey(savedConsigneeName);
    if (!countryChanged && !nameChanged) return;
    const byLabel = (label: string) =>
      job.field_values.find((fv) => fv.row_index == null && fv.label_name === label);
    const children = [
      ...(countryChanged ? [byLabel("ERP Consignee Name")] : []),
      byLabel("ERP Importer Address / Branch Code"),
      branchAddressFv,
    ].filter(
      (fv): fv is NonNullable<typeof fv> =>
        !!fv && (fv.corrected_value ?? fv.extracted_value ?? "").trim() !== "",
    );
    if (children.length === 0) return;
    autoFilledAddress.current = null;
    let cancelled = false;
    void (async () => {
      try {
        for (const fv of children) await jobsApi.correctFieldValue(fv.id, "");
        if (!cancelled) await reload();
      } catch {
        /* a failed reset leaves the old values visible to the operator rather than half-cleared silently */
        if (!cancelled) await reload();
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [savedConsigneeCountry, savedConsigneeName, readOnly]);

  // The dropdown's own option list - every country ERP Consignee Name's reference table
  // actually has rows for, fetched once per field rather than hand-maintained separately (see
  // listCustomFieldReferenceCountries's own docstring).
  const [consigneeCountryOptions, setConsigneeCountryOptions] = useState<string[]>([]);
  useEffect(() => {
    if (!consigneeNameFieldId) {
      setConsigneeCountryOptions([]);
      return;
    }
    let cancelled = false;
    jobsApi
      .listCustomFieldReferenceCountries(jobId, consigneeNameFieldId)
      .then((countries) => {
        if (!cancelled) setConsigneeCountryOptions(countries);
      })
      .catch(() => {
        if (!cancelled) setConsigneeCountryOptions([]);
      });
    return () => {
      cancelled = true;
    };
  }, [consigneeNameFieldId, jobId]);

  // Insurance Rate (%)'s own save-gate: ExtractedField's onBeforeSave resolves this promise
  // once InsuranceCertificatePopup is answered (a file uploaded, a reason typed, or cancelled).
  const [insurancePopup, setInsurancePopup] =
    useState<{ customFieldId: string; resolve: (ok: boolean) => void } | null>(null);
  function requireInsuranceCertificate(customFieldId: string): Promise<boolean> {
    return new Promise((resolve) => setInsurancePopup({ customFieldId, resolve }));
  }

  // Named sections for the flat field grid above (visibleFields + relocatedFields combined),
  // grouped the way an operator reads a shipment's paperwork rather than whatever order marks
  // happen to be stored in. null when this doc_type has no grouping configured (every other
  // template) - the caller then falls back to the plain ungrouped grid, unchanged.
  //
  // A template can now set its own per-field heading (FieldMark.standalone_group_heading,
  // broadened beyond its original standalone-multi-value-only use - see that column's own
  // comment) through the Template Creation Wizard, with no code change or deploy needed. When
  // at least one field on this document carries one, that takes over completely for THIS
  // document - content and order come from what the admin actually configured, not a mix of
  // two sources of truth. A document where nothing has been set this way yet (every template
  // that hasn't adopted it) runs the exact old hardcoded-map code, byte-for-byte unchanged.
  // Super Admin -> Screen Designer layout for the document on screen, if one was saved. Only
  // documents that have one use it (the Sea Export pilot); every other document keeps the code
  // below exactly as it was.
  const activeLayout = active ? job.screen_layouts?.[active.template_document_id] ?? null : null;

  const groupedDocFields = useMemo(() => {
    if (!active) return null;
    // ... minus fields hidden by their show_if (see isShown).
    const all = [...visibleFields, ...relocatedFields].filter(isShown);
    if (activeLayout) {
      // Sections and their order straight from the layout. A placed job-level field (a custom
      // field with no box on any document) is shown here even when it is not otherwise on this
      // tab - placing it is how an admin moves it here. Anything on this tab the layout does
      // not place lands in "Other" at the bottom - never silently hidden.
      const byRef = new Map<string, JobFieldValue>();
      for (const fv of all) {
        const ref = screenLayoutRef(fv);
        if (ref && !byRef.has(ref)) byRef.set(ref, fv);
      }
      for (const fv of job.field_values) {
        // ... never one its show_if hides (Marks & Nos when no line's Scheme Code is 19 / 21 / RD).
        if (fv.row_index != null || fv.mark_id || !fv.custom_field_id || fv.hidden_from_capture || !isShown(fv)) continue;
        const ref = screenLayoutRef(fv);
        if (ref && !byRef.has(ref)) byRef.set(ref, fv);
      }
      const placed = new Set<string>();
      const sections = activeLayout.sections
        .map((section) => {
          const items: JobFieldValue[] = [];
          for (const ref of section.fields) {
            const fv = byRef.get(ref);
            if (fv && !placed.has(ref)) {
              items.push(fv);
              placed.add(ref);
            }
          }
          return { heading: section.title, items };
        })
        .filter((section) => section.items.length > 0);
      // ...except a field the layout hides on purpose (its "hidden" list) - kept, never shown.
      const hiddenRefs = new Set<string>(activeLayout.hidden ?? []);
      const leftover = all.filter((fv) => {
        const ref = screenLayoutRef(fv);
        return !ref || (!placed.has(ref) && !hiddenRefs.has(ref));
      });
      if (leftover.length) sections.push({ heading: "Other", items: leftover });
      return sections;
    }
    const hasCustomHeadings = all.some((fv) => (fv.standalone_group_heading ?? "").trim());
    if (hasCustomHeadings) {
      const order: string[] = [];
      const byHeading = new Map<string, JobFieldValue[]>();
      const other: JobFieldValue[] = [];
      for (const fv of all) {
        const heading = fv.standalone_group_heading?.trim();
        if (!heading) {
          other.push(fv);
          continue;
        }
        if (!byHeading.has(heading)) {
          byHeading.set(heading, []);
          order.push(heading);
        }
        byHeading.get(heading)!.push(fv);
      }
      // A heading that happens to match one of the old hardcoded sections (the backfill that
      // moved every existing template onto this mechanism copied those headings verbatim) keeps
      // reading in that section's own curated order - both which section comes first, and which
      // field comes first within it - instead of whatever order the fields happen to be stored
      // in. A genuinely new heading an admin makes up later (matching nothing hardcoded) has no
      // such precedent to follow, so it falls back to natural/first-seen order.
      //
      // An explicit FieldMark.field_order/CustomField.field_order (admin-settable through the
      // Wizard, no deploy needed) always wins over both of those when set, on a per-field
      // basis - a field moved this way sorts by its own number among its heading's siblings,
      // whatever the old hardcoded list or natural order would otherwise have put it at.
      const hardcodedGroups = FIELD_GROUPS_BY_DOC_TYPE[active.doc_type] ?? [];
      const headingRank = new Map(hardcodedGroups.map((g, i) => [g.heading, i]));
      const labelRankByHeading = new Map(
        hardcodedGroups.map((g) => [g.heading, new Map(g.labels.map((l, i) => [l, i]))]),
      );
      order.sort((a, b) => (headingRank.get(a) ?? Infinity) - (headingRank.get(b) ?? Infinity));
      const sections = order.map((heading) => {
        const items = byHeading.get(heading)!;
        const labelRank = labelRankByHeading.get(heading);
        items.sort((a, b) => {
          const aKey = a.field_order ?? labelRank?.get(a.label_name) ?? Infinity;
          const bKey = b.field_order ?? labelRank?.get(b.label_name) ?? Infinity;
          return aKey - bKey;
        });
        return { heading, items };
      });
      if (other.length) sections.push({ heading: "Other", items: other });
      return sections;
    }
    const groups = FIELD_GROUPS_BY_DOC_TYPE[active.doc_type];
    if (!groups) return null;
    const byLabel = new Map(all.map((fv) => [fv.label_name, fv] as const));
    const used = new Set<string>();
    const sections = groups
      .map(({ heading, labels }) => {
        const items = labels
          .map((label) => byLabel.get(label))
          .filter((fv): fv is JobFieldValue => !!fv);
        items.forEach((fv) => used.add(fv.label_name));
        return { heading, items };
      })
      .filter((section) => section.items.length > 0);
    const leftover = all.filter((fv) => !used.has(fv.label_name));
    if (leftover.length) sections.push({ heading: "Other", items: leftover });
    return sections;
  }, [active, visibleFields, relocatedFields, activeLayout, job.field_values, isShown]);

  const lineRows = useMemo(() => {
    if (!active) return [];
    const own = lineRowsFor(job.field_values, active.id);
    if (own.length) return own;
    // A document with no line items of its own, but per-row fields placed on it
    // (CustomField.display_document_id - 5WAY's Packing List SQC boxes, 24 Dec 2026): one card per
    // invoice product of the same set, holding just those fields (lookedUpByRow).
    const tdoc = active.template_document_id;
    const set = active.set_index ?? 1;
    const rows = new Set<number>();
    for (const fv of job.field_values) {
      if (fv.row_index != null && fv.custom_field_id && fv.display_document_id === tdoc && (fv.set_index ?? 1) === set) {
        rows.add(fv.row_index);
      }
    }
    return [...rows].sort((a, b) => a - b).map((n): [number, JobFieldValue[]] => [n, []]);
  }, [job.field_values, active]);
  // The invoice's description for a product card that has no cells of its own (see lineRows).
  const productDescriptionOf = (n: number): string => {
    const set = active?.set_index ?? 1;
    const fv = job.field_values.find(
      (f) => f.row_index === n && (f.set_index ?? 1) === set && f.label_name === "product_description" && (f.value ?? "").trim(),
    );
    return (fv?.value ?? "").trim();
  };

  // A standalone-row document (e.g. container numbers off the Bill of Lading) is its own
  // table, not a line-item family like the Invoice's products - it has no CTH/RITC to look
  // up and nothing to combine, so it gets its own heading instead of "Product N" and never
  // joins the cross-document reference-sheet lookup below.
  const docIsStandalone =
    lineRows.length > 0 &&
    lineRows.every(([, cells]) => cells.length > 0 && cells.every((fv) => fv.standalone_multi_value));
  // Wordable per tenant/template (FieldMark.standalone_group_heading) - "Container" for one
  // customer's Bill of Lading could be something else for another's. Falls back to the
  // field's own label_name when nothing was set.
  const standaloneHeading = docIsStandalone
    ? lineRows[0][1][0].standalone_group_heading?.trim() || lineRows[0][1][0].label_name
    : null;

  // The reference-sheet lookup for THIS SAME product line (the CTH/RITC code, keyed off the
  // part number sitting right there in the card above) - self_filled carries no mark and no
  // job_document_id of its own, only the row_index that ties it to one physical line, so it
  // has to be joined in here rather than by document. Shown alongside the line it was looked
  // up FOR instead of in a second, disconnected "Line 1" card further down the page under
  // Dump Data - a part code and the classification looked up for it belong on one card.
  const lookedUpByRow = useMemo(
    // A custom per-row field carries no job_document_id of its own (only set_index/row_index -
    // see the backend's own per-row write loop), so on a job with several invoices "row 1"
    // alone is ambiguous: set 1's row 1 and set 3's row 1 are two different products. Scoped
    // to the SAME invoice-set as the active document, the same normalization (blank = 1) the
    // backend itself uses when writing these rows.
    // A per-row field placed on a document (CustomField.display_document_id - 5WAY's SQC Qty /
    // SQC Unit on the Packing List, 24 Dec 2026) shows on THAT document's product cards only,
    // and that document then shows only the fields placed on it - not CTH and the notification
    // numbers a second time. Fields placed nowhere stay where they always were.
    () => {
      const all = lookedUpForSet(job.field_values, active?.set_index ?? 1);
      const tdoc = active?.template_document_id;
      const placedHere = !!tdoc && job.field_values.some(
        (fv) => fv.row_index != null && !!fv.custom_field_id && fv.display_document_id === tdoc,
      );
      const out = new Map<number, JobFieldValue[]>();
      for (const [n, fvs] of all) {
        out.set(n, fvs.filter((fv) => (placedHere ? fv.display_document_id === tdoc : !fv.display_document_id)));
      }
      return out;
    },
    [job.field_values, active],
  );

  // A product card writes its OWN line and no other. Typing a CTH, and ticking Document or
  // Dump, both used to apply to every product line of the invoice, with an "only this line"
  // button to hold them back. That is what turned 41 typed codes into 7,339 writes on
  // JOB-107320 - a carry leaves every line it touched holding the same value, so the next
  // correction found them all "following along" and took them all again, until 221 of 225
  // lines held whatever was typed last.
  //
  // Changing many lines at once is Apply CTH (ApplyCthModal): all products, a range of
  // product numbers, or every line currently on one code. There the operator says which
  // lines they mean, sees the count before it happens, and nothing moves on its own.

  // Removing a whole product line - every value read for it, plus its reference-sheet
  // lookups (CTH, RITC). For the rows an extraction finds that are not products at all: a
  // subtotal band, a header repeated on page 2, a note inside the goods table. Those demand
  // a CTH and a quantity like any real line and block submission over paperwork that does
  // not exist, and re-extracting the whole document was the only way out.
  // How many product cards are currently built. Grows on request, never shrinks, so a card
  // an operator has already typed into is never taken away from under them.
  const [shownProducts, setShownProducts] = useState(PRODUCTS_PER_PAGE);
  // Back to the first page when the operator switches to a different document - its own
  // lines are a different list, and carrying the previous document's count over would build
  // a hundred cards of a document nobody has looked at yet.
  useEffect(() => setShownProducts(PRODUCTS_PER_PAGE), [activeFileId]);

  const [deletingRow, setDeletingRow] = useState<number | null>(null);
  const [addingRow, setAddingRow] = useState(false);
  // null = at the end; a number = directly after that product. undefined = closed.
  const [addAfter, setAddAfter] = useState<number | null | undefined>(undefined);
  const [addCount, setAddCount] = useState("1");
  // The Product Table can delete / insert on any invoice of the job (docId); the card works on
  // the open one.
  const [addDocId, setAddDocId] = useState<string | null>(null);
  const handleDeleteRow = async (rowIndex: number, docId?: string) => {
    if (!active) return;
    if (
      !window.confirm(
        `Delete product ${rowIndex}?\n\n` +
          "Everything read for this line goes with it, including its CTH. The remaining " +
          "products are renumbered. This cannot be undone.",
      )
    ) {
      return;
    }
    setDeletingRow(rowIndex);
    try {
      await jobsApi.deleteJobDocumentRow(jobId, docId ?? active.id, rowIndex);
      await reload();
    } catch (err) {
      if (axios.isAxiosError(err)) {
        // Surfaced rather than swallowed: the server refuses the LAST remaining line on
        // purpose, and the operator needs to be told why rather than see nothing happen.
        window.alert(err.response?.data?.detail ?? "Could not delete that product line.");
      }
    } finally {
      setDeletingRow(null);
    }
  };

  // The reader does not always return every line. A dense, sideways invoice has come back
  // with its goods read correctly and one or three products simply missing, and re-extracting
  // the whole document to chase them costs a call, takes minutes, and may lose lines it found
  // the first time. The new line is added EMPTY at the end, with the same boxes the lines
  // already there carry, for the operator to type into.
  const openAddRows = (afterRow?: number, docId?: string) => {
    setAddDocId(docId ?? null);
    setAddAfter(afterRow ?? null);
    setAddCount("1");
  };

  const handleAddRow = async () => {
    if (!active || addAfter === undefined) return;
    const count = Number.parseInt(addCount, 10);
    if (!Number.isFinite(count) || count < 1) return;
    setAddingRow(true);
    try {
      await jobsApi.addJobDocumentRow(jobId, addDocId ?? active.id, { afterRow: addAfter, count });
      await reload();
      // New lines are no use if the list is still cut off at "Show more".
      setShownProducts((n) => Math.max(n, lineRows.length + count));
      setAddAfter(undefined);
    } catch (err) {
      if (axios.isAxiosError(err)) {
        window.alert(err.response?.data?.detail ?? "Could not add a product line.");
      }
    } finally {
      setAddingRow(false);
    }
  };


  // Combined Description Configuration - picking an ordered set of this template's own
  // per-line fields (Part No, Description, ...), each with its own separator, and joining them
  // into one "Combined Description"-style field for every product of a CONSIGNEE (not just
  // this job) - see CombinedDescriptionConfigModal. Replaced the job screen's older inline
  // "Combine fields" modal entirely (confirmed with the user) - saving there recomputes this
  // job immediately too, via the jobId passed below, so the change is visible right away.
  const [compositeOpen, setCompositeOpen] = useState(false);
  // The open invoice's own products, for the Combined Description window's Live Preview: each
  // line's values by field name (its own boxes and the looked-up ones - CTH, Dump CTH ...).
  const previewLines = useMemo(
    () => lineRows.map(([n, cells]) => {
      const out: Record<string, string> = {};
      for (const fv of [...(lookedUpByRow.get(n) ?? []), ...cells]) out[fv.label_name] = fv.value ?? "";
      return out;
    }),
    [lineRows, lookedUpByRow],
  );
  // The Combined Description builder offers EXACTLY the boxes of a product card - same fields,
  // same order, same names as the operator sees them (the document's line fields in the
  // template / Screen Designer order, then the looked-up ones like Customer Part Code and CTH).
  // Taken from the first product card, built the same way the cards below are.
  const compositeCardFields = useMemo(() => {
    if (!active || lineRows.length === 0) return undefined;
    const [firstRow, cells] = lineRows[0];
    if (cells.every((fv) => fv.standalone_multi_value)) return undefined;
    const visible = cells.filter((fv) => fv.label_name !== "Product Description Language" && !fv.standalone_multi_value);
    let ordered = visible.length > 0 && visible.every((fv) => fv.field_order != null)
      ? [...visible].sort((a, b) => (a.field_order as number) - (b.field_order as number))
      : visible;
    const layout = activeLayout?.product_card;
    if (layout) {
      const byRef = new Map<string, JobFieldValue>();
      for (const fv of visible) {
        const ref = screenLayoutRef(fv);
        if (ref) byRef.set(ref, fv);
      }
      const used = new Set<string>();
      const pick = (refs: string[]) => refs.flatMap((ref) => {
        const fv = byRef.get(ref);
        if (!fv || used.has(ref)) return [];
        used.add(ref);
        return [fv];
      });
      ordered = [...pick(layout.fields), ...layout.groups.flatMap((g) => pick(g.fields)),
        ...visible.filter((fv) => { const ref = screenLayoutRef(fv); return !ref || !used.has(ref); })];
    }
    const looked = (lookedUpByRow.get(firstRow) ?? [])
      .filter((fv) => !fv.standalone_multi_value)
      .slice()
      .sort((a, b) => (a.label_name ?? "").localeCompare(b.label_name ?? "", undefined, { sensitivity: "base" }));
    const seen = new Set<string>();
    const out: { label: string; name: string }[] = [];
    for (const fv of [...ordered, ...looked]) {
      if (seen.has(fv.label_name)) continue;
      seen.add(fv.label_name);
      out.push({ label: fv.label_name, name: fieldLabelOverride(fv.display_label, job.group_id, active.doc_type, fv.label_name) ?? fv.label_name });
    }
    return out;
  }, [active, lineRows, lookedUpByRow, activeLayout, job.group_id]);
  // Apply All Product Units - bulk-set a per-row "unit" field (PCS/BOX/KG/...) across some or
  // all of this document's product lines at once. See ProductQuantityUnitsModal.
  const [unitsOpen, setUnitsOpen] = useState(false);
  // Apply CTH - set the CTH box of all products, or change each CTH in use to another, at
  // once. Offered only when this document's products have a CTH box. See ApplyCthModal.
  const [cthOpen, setCthOpen] = useState(false);
  // Apply Country - the same, for the products' country of origin. See ApplyCountryModal.
  const [countryOpen, setCountryOpen] = useState(false);
  // Every invoice of the job (the open document's kind) with its product lines: what the bulk
  // updates reach ("Apply to", All invoices by default) and what the Product Table lists.
  const invoices = useMemo(() => invoicesOf(job.field_values, files, active), [job.field_values, files, active]);
  const invoiceLines = useMemo(() => invoices.flatMap((i) => i.lines), [invoices]);
  const hasCountryBox = useMemo(() => invoiceLines.some((l) => !!findCountryField(l.cells)), [invoiceLines]);
  // Where a bulk window opens: "all" from the job screen; the Product Table's own invoice
  // choice from there.
  const [bulkScope, setBulkScope] = useState("all");
  const openBulk = (open: () => void) => (scope = "all") => { setBulkScope(scope); open(); };
  const tableLineColumns = useMemo(() => {
    const seen = new Map<string, string>();
    for (const l of invoiceLines) for (const fv of l.ask) {
      if (!seen.has(fv.label_name)) seen.set(fv.label_name, fieldLabelOverride(fv.display_label) ?? fv.label_name);
    }
    return [...seen.entries()].map(([label, name]) => ({ label, name }));
  }, [invoiceLines]);
  // The bulk update window of one such field (only one today: IGST Levy Sr No).
  const [lineFieldOpen, setLineFieldOpen] = useState<string | null>(null);
  const hasCthBox = useMemo(
    () => invoiceLines.some((l) => !!findCthField(l.lookedUp)),
    [invoiceLines],
  );
  // The key a Combined Description format is remembered under - the same field as the backend's
  // _CONSIGNEE_LABELS: the job's ERP party ("ERP Consignee Name" = the ERP importer on imports,
  // the ERP exporter on exports), never the document's own consignee wording.
  // The job's ERP branch, marked in the Combined Description screen's Branch list.
  const jobErpBranch =
    job.field_values
      .filter((fv) => fv.row_index == null && fv.label_name.toLowerCase() === "erp importer address / branch code")
      .map((fv) => (fv.corrected_value ?? fv.extracted_value ?? "").trim())
      .find(Boolean) ?? "";
  const jobConsignee =
    ["ERP Consignee Name"]
      .map((label) =>
        job.field_values
          .filter((fv) => fv.row_index == null && fv.label_name === label)
          .map((fv) => (fv.corrected_value ?? fv.extracted_value ?? "").trim())
          .find(Boolean),
      )
      .find(Boolean) ?? "";

  if (!files.length) {
    return (
      <Card className="p-8 text-center">
        <p className="text-sm text-slate-500">
          Nothing has been uploaded yet. Add the documents on Document Capture, then run
          extraction.
        </p>
      </Card>
    );
  }

  // One product card - the Product Detail list below, and the Product Table popup's editor
  // (ProductTableView), draw the very same card, so a product is edited the same way in both.
  // Bulk Update PQU, Combined Description, Apply CTH - over Product Detail, and again on the
  // Product Table popup's top bar (the same buttons, opening the same dialogs).
  const productTools = (
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => openBulk(() => setUnitsOpen(true))()}
                          className="rounded-md border border-teal-200 bg-teal-50 px-2.5 py-1 text-xs font-medium text-teal-700 hover:bg-teal-100 dark:border-teal-500/20 dark:bg-teal-500/10 dark:text-teal-300 dark:hover:bg-teal-500/20"
                        >
                          📏 Bulk Update PQU
                        </button>
                        <button
                          type="button"
                          onClick={() => setCompositeOpen(true)}
                          className="rounded-md border border-teal-200 bg-teal-50 px-2.5 py-1 text-xs font-medium text-teal-700 hover:bg-teal-100 dark:border-teal-500/20 dark:bg-teal-500/10 dark:text-teal-300 dark:hover:bg-teal-500/20"
                        >
                          🧩 Combined Description
                        </button>
                        {hasCthBox && (
                          <Button size="sm" variant="secondary" onClick={() => openBulk(() => setCthOpen(true))()}>
                            Apply CTH
                          </Button>
                        )}
                        {hasCountryBox && (
                          <Button size="sm" variant="secondary" onClick={() => openBulk(() => setCountryOpen(true))()}>
                            Apply Country
                          </Button>
                        )}
                        {tableLineColumns.map((c) => (
                          <Button key={c.label} size="sm" variant="secondary" onClick={() => openBulk(() => setLineFieldOpen(c.label))()}>
                            Apply {c.name}
                          </Button>
                        ))}
                      </div>
  );
  const renderProductCard = ([n, cells]: [number, JobFieldValue[]]) => {
                      // A field keyed on a standalone mark (ContainerTypeCode, keyed on
                      // container_type) belongs on THAT mark's own card (Container Detail),
                      // never a product card and vice versa - see standalone_multi_value's
                      // own derivation (job-detail serialization, cf_standalone).
                      const lookedUp = (lookedUpByRow.get(n) ?? []).filter(isShown).filter((fv) =>
                        docIsStandalone ? fv.standalone_multi_value === true : !fv.standalone_multi_value,
                      );
                      // Any field whose own config names a pairing (primary) gets matched, on
                      // THIS row, to the field it names (other) and whatever it lists as sync
                      // targets - by custom_field_id, never by label text, since a Super Admin
                      // can name these fields however they like.
                      const byCustomFieldId = new Map(lookedUp.map((fv) => [fv.custom_field_id, fv]));
                      const pairs = lookedUp
                        .filter((fv) => fv.paired_custom_field_id)
                        .map((primary) => ({
                          primary,
                          other: byCustomFieldId.get(primary.paired_custom_field_id!),
                          syncTargets: (primary.sync_field_ids ?? [])
                            .map((id) => byCustomFieldId.get(id))
                            .filter((fv): fv is JobFieldValue => !!fv),
                        }));
                      // A pair whose `other` half genuinely exists on this row always goes
                      // through the picker below (DualSourcePicker renders it regardless of
                      // whether either side has a value yet - see its own comment) rather than
                      // falling back to a plain box here: typing a correction only reaches
                      // syncTargets (RITC No., etc.) through the picker's own commit handlers,
                      // so a plain box would silently drop that sync. `other` missing entirely
                      // (no such field on this row at all) is the one real case with nothing to
                      // pair against - that falls through to `rest` as an ordinary field.
                      const pairedIds = new Set<string>();
                      pairs.forEach(({ primary, other }) => {
                        if (!other) return;
                        pairedIds.add(primary.id);
                        pairedIds.add(other.id);
                        // The CTH itself stays VISIBLE, as its own box among the other fields,
                        // exactly as RITC No. is on the template whose pairing feeds that
                        // instead. It is what the picker WRITES: the operator ticks a source and
                        // watches the real customs code land in it, so hiding it took away the
                        // only confirmation that ticking had done anything at all.
                        //
                        // It was hidden while the picker was a single box that WAS the CTH,
                        // where showing it again really would have been the same value twice.
                        // With two tick-boxes above it that no longer holds - neither of them is
                        // the CTH, they are the two candidates for it.
                      });
                      // Sorted, because the order these arrive in is not stable from one row
                      // to the next: CTH sat left of Combined Product Description on product 2
                      // and right of it on product 3, so a column an operator had just learned
                      // to look at moved under them on every card. Nothing here carries a
                      // configured display order to honour, so any FIXED order beats an
                      // incidental one; the id is only a tie-break so two fields sharing a
                      // label can never swap either.
                      const rest = lookedUp
                        .filter((fv) => !pairedIds.has(fv.id))
                        .slice()
                        .sort(
                          (a, b) =>
                            (a.label_name ?? "").localeCompare(b.label_name ?? "", undefined, {
                              sensitivity: "base",
                            }) || a.id.localeCompare(b.id),
                        );
                      // Everything a Dump/Document pick WRITES - the CTH itself and whatever
                      // else the pairing syncs (RITC No.). Picking is the normal way these get
                      // their value, so a "corrected" flag on them says nothing about whether a
                      // human disagreed with a reading, which is the only thing the badge is
                      // for.
                      const pickerWrittenIds = new Set<string>(
                        pairs.flatMap(({ other, syncTargets }) =>
                          other ? syncTargets.map((t) => t.id) : [],
                        ),
                      );
                      // "Product Description Language" is still extracted (product_description's
                      // own prompt now refuses to translate and looks for an English column on
                      // the same row instead - see that prompt's own LANGUAGE paragraph), but it
                      // no longer drives a UI flag of its own: a translated-and-flagged value
                      // used to be the thing wrong with this field, and there is nothing left to
                      // warn about once nothing is ever translated. Still never shown as its own
                      // box on screen.
                      const visibleCells = cells.filter((fv) => fv.label_name !== "Product Description Language" && isShown(fv));
                      // A product card follows the template's own order (FieldMark.field_order)
                      // when EVERY field on it has one - otherwise the order values were saved in,
                      // which an edit changes: a corrected field was saved again and jumped to the
                      // end of the card (Scheme Code below its own DBK fields, Sea Export,
                      // 24 Nov 2026). Cards with no configured order are unchanged.
                      //
                      // A field with a heading of its own (standalone_group_heading - on a product
                      // line it names a group, e.g. "Scheme Details") sits in a box of its own
                      // under the card's other fields. Standalone tables (Container Detail) use
                      // that heading as the table's own name, so they are left exactly as before.
                      const orderedCells =
                        !docIsStandalone && visibleCells.length > 0 && visibleCells.every((fv) => fv.field_order != null)
                          ? [...visibleCells].sort((a, b) => (a.field_order as number) - (b.field_order as number))
                          : visibleCells;
                      let plainCells = docIsStandalone
                        ? orderedCells
                        : orderedCells.filter((fv) => !(fv.standalone_group_heading ?? "").trim());
                      const cellGroups: { heading: string; items: JobFieldValue[]; addRow?: string[] }[] = [];
                      // A Screen Designer layout (only documents that have one) decides the card:
                      // its fields in order, then its groups. A line field it does not place still
                      // shows, at the end of the main grid - never hidden.
                      const cardLayout = !docIsStandalone ? activeLayout?.product_card : undefined;
                      if (cardLayout) {
                        const byRef = new Map<string, JobFieldValue>();
                        for (const fv of visibleCells) {
                          const ref = screenLayoutRef(fv);
                          if (ref) byRef.set(ref, fv);
                        }
                        const used = new Set<string>();
                        const pick = (refs: string[]) =>
                          refs.flatMap((ref) => {
                            const fv = byRef.get(ref);
                            if (!fv || used.has(ref)) return [];
                            used.add(ref);
                            return [fv];
                          });
                        plainCells = pick(cardLayout.fields);
                        for (const group of cardLayout.groups) {
                          const items = pick(group.fields);
                          if (items.length) cellGroups.push({ heading: group.title, items, addRow: group.add_row_fields });
                        }
                        const hiddenRefs = new Set<string>(activeLayout?.hidden ?? []);
                        plainCells = plainCells.concat(
                          visibleCells.filter((fv) => {
                            const ref = screenLayoutRef(fv);
                            return !ref || (!used.has(ref) && !hiddenRefs.has(ref));
                          }),
                        );
                      } else if (!docIsStandalone) {
                        for (const fv of orderedCells) {
                          const heading = (fv.standalone_group_heading ?? "").trim();
                          if (!heading) continue;
                          let group = cellGroups.find((g) => g.heading === heading);
                          if (!group) {
                            group = { heading, items: [] };
                            cellGroups.push(group);
                          }
                          group.items.push(fv);
                        }
                      }
                      const renderCell = (fv: JobFieldValue) => (
                        <ExtractedField
                          key={fv.id}
                          id={`field-${fv.id}`}
                          fv={fv}
                          readOnly={readOnly}
                          reload={reload}
                          small
                          tone="document"
                          onFocusField={setFocusedFv}
                          labelOverride={active ? fieldLabelOverride(fv.display_label, job?.group_id, active.doc_type, fv.label_name) : undefined}
                          // A product-line field with its own list of choices (a
                          // quantity unit) is picked, not typed - see fixedChoiceProps.
                          {...fixedChoiceProps(fv)}
                          flagged={missingRequiredIds.has(fv.id) || !!erpFixIds?.has(fv.id)}
                          flagNote={
                            missingRequiredIds.has(fv.id)
                              ? "Mandatory — needs a value before this document can be approved."
                              : erpFixIds?.has(fv.id)
                                ? ERP_FIX_NOTE
                                : undefined
                          }
                        />
                      );
                      return (
                        <div
                          key={n}
                          className="rounded-lg border border-slate-200 p-3 dark:border-slate-700"
                        >
                          <div className="mb-2 flex items-center justify-between gap-2">
                            <p className="text-xs font-semibold text-slate-500">
                              {docIsStandalone
                                ? `${standaloneHeading} ${n} — ${cells[0].value || "not found"}`
                                : cells.length === 0 && productDescriptionOf(n)
                                  ? `Product ${n} — ${productDescriptionOf(n)}`
                                  : `Product ${n}`}
                            </p>
                            {/* Only while the job is still editable, and only when there is
                                more than one line - the server refuses to empty the table,
                                so offering the button on a single line would be a button
                                that only ever produces an error. A card made only of fields
                                placed on this document (no cells of its own) has no Delete:
                                the product is deleted from its invoice. */}
                            {!readOnly && lineRows.length > 1 && cells.length > 0 && (
                              <button
                                type="button"
                                onClick={() => void handleDeleteRow(n)}
                                disabled={deletingRow !== null}
                                title={`Delete ${docIsStandalone ? (standaloneHeading ?? "row").toLowerCase() : "product"} ${n}`}
                                className="shrink-0 rounded-md px-2 py-0.5 text-xs font-medium text-slate-400 hover:bg-rose-50 hover:text-rose-600 disabled:opacity-50 dark:hover:bg-rose-500/10 dark:hover:text-rose-400"
                              >
                                {deletingRow === n ? "Deleting…" : "Delete"}
                              </button>
                            )}
                            {/* Insert HERE rather than only at the end: a reader that drops
                                a line usually drops it in the middle, and the operator knows
                                which product it belongs after. */}
                            {!readOnly && (
                              <button
                                type="button"
                                onClick={() => openAddRows(n)}
                                disabled={addingRow}
                                title={`Insert after ${docIsStandalone ? (standaloneHeading ?? "row").toLowerCase() : "product"} ${n}`}
                                className="shrink-0 rounded-md px-2 py-0.5 text-xs font-medium text-slate-400 hover:bg-slate-100 hover:text-slate-700 disabled:opacity-50 dark:hover:bg-slate-700 dark:hover:text-slate-200"
                              >
                                + Insert below
                              </button>
                            )}
                          </div>
                          <div className="grid gap-x-4 gap-y-3 sm:grid-cols-2">
                            {plainCells.map(renderCell)}
                            {/* Looked up in the customer's own reference sheet by the part
                                code on this same line - left blank rather than guessed when
                                the sheet does not carry it, same as everywhere else this
                                colour appears. */}
                            {rest.map((fv) => (
                              <ExtractedField
                                key={fv.id}
                                id={`field-${fv.id}`}
                                fv={fv}
                                readOnly={readOnly}
                                reload={reload}
                                neverEdited={pickerWrittenIds.has(fv.id)}
                                digitsOnly={
                                  (fv.label_name ?? "").trim().toUpperCase() === "CTH"
                                    ? CTH_LENGTH
                                    : undefined
                                }
                                // The tariff search lives on the CTH box - that is where the
                                // tariff's code goes (Dump CTH Number only shows the dump).
                                tariffSearch={
                                  Boolean(job.customs_tariff_on)
                                    && (fv.label_name ?? "").trim().toUpperCase() === "CTH"
                                }
                                flagged={missingRequiredIds.has(fv.id) || !!erpFixIds?.has(fv.id)}
                                flagNote={
                                  missingRequiredIds.has(fv.id)
                                    ? "Mandatory — needs a value before this document can be approved."
                                    : erpFixIds?.has(fv.id)
                                      ? ERP_FIX_NOTE
                                      : undefined
                                }
                                small
                                tone="reference"
                                labelOverride={active ? fieldLabelOverride(fv.display_label, job?.group_id, active.doc_type, fv.label_name) : undefined}
                                options={FIELD_SELECT_OPTIONS[fv.label_name]}
                                multiline={MULTILINE_FIELD_LABELS.has(fv.label_name) || !!fv.multiline}
                              />
                            ))}
                          </div>
                          {/* The Document / Dump picker sits right under the main fields, next
                              to the CTH (HS Code) box it fills - not below the card's group
                              boxes (Item Details, Scheme Details), where it was out of sight. */}
                          {pairs.length > 0 && (
                            <div className="mt-3 flex flex-col gap-3">
                              {pairs.map(({ primary, other, syncTargets }) => (
                                <DualSourcePicker
                                  key={primary.id}
                                  primary={primary}
                                  other={other}
                                  syncTargets={syncTargets}
                                  readOnly={readOnly}
                                  reload={reload}
                                  tariffOn={Boolean(job.customs_tariff_on)}
                                  // The CTH field is hidden above when this pairing feeds
                                  // one, so its "mandatory and still blank" state has to
                                  // travel with it - otherwise a job is blocked from
                                  // approval by a red field nobody can see.
                                  flagged={syncTargets.some(
                                    (t) =>
                                      (t.label_name ?? "").trim().toUpperCase() === "CTH" &&
                                      (missingRequiredIds.has(t.id) || !!erpFixIds?.has(t.id)),
                                  )}
                                />
                              ))}
                            </div>
                          )}
                          {cellGroups.map((group) => (
                            <div
                              key={group.heading}
                              className="mt-3 rounded-md border border-brand-100 bg-brand-50/40 p-3 dark:border-brand-500/20 dark:bg-brand-500/5"
                            >
                              <p className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-brand-700 dark:text-brand-300">
                                {group.heading}
                              </p>
                              {/* With "Add row", the fields filled once per line (DEEC Regn No,
                                  Date, Export Item SNo, Export Qty) sit on top, and the repeating
                                  ones in a "Set 1" box shaped like Set 2, 3, ... under it. */}
                              {(() => {
                                const repeat = new Set(group.addRow ?? []);
                                const isRepeat = (fv: JobFieldValue) => repeat.has(screenLayoutRef(fv) ?? "");
                                const once = group.items.filter((fv) => !isRepeat(fv));
                                const set1 = group.items.filter(isRepeat);
                                if (!set1.length) {
                                  return (
                                    <div className="grid gap-x-4 gap-y-3 sm:grid-cols-2">
                                      {group.items.map(renderCell)}
                                    </div>
                                  );
                                }
                                return (
                                  <>
                                    {once.length > 0 && (
                                      <div className="grid gap-x-4 gap-y-3 sm:grid-cols-2">
                                        {once.map(renderCell)}
                                      </div>
                                    )}
                                    <div className="mt-3 rounded-md border border-brand-100 bg-white/60 p-3 dark:border-brand-500/20 dark:bg-slate-900/40">
                                      <p className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-brand-700 dark:text-brand-300">
                                        Set 1
                                      </p>
                                      <div className="grid gap-x-4 gap-y-3 sm:grid-cols-2">
                                        {set1.map(renderCell)}
                                      </div>
                                    </div>
                                  </>
                                );
                              })()}
                              {/* "Add row" (Screen Designer add_row_fields - DEEC Details): the
                                  group's repeating fields again as Set 2, 3, ...; each set is its
                                  own row on the Excel sheet. */}
                              {(() => {
                                const repeat = new Set(group.addRow ?? []);
                                const fields = group.items.filter((fv) => repeat.has(screenLayoutRef(fv) ?? ""));
                                if (!fields.length) return null;
                                const first = fields[0];
                                const setIndex = first.set_index ?? 1;
                                const rowIndex = first.row_index ?? n;
                                return (
                                  <LineExtraSets
                                    jobId={jobId}
                                    group={group.heading}
                                    setIndex={setIndex}
                                    rowIndex={rowIndex}
                                    fields={fields.map((fv) => ({
                                      label: fv.label_name,
                                      title: (active ? fieldLabelOverride(fv.display_label, job?.group_id, active.doc_type, fv.label_name) : undefined)
                                        || fv.display_label || fv.label_name,
                                      options: fv.fixed_options ?? null,
                                    }))}
                                    sets={job.line_extra_sets?.[group.heading]?.[`${setIndex}|${rowIndex}`] ?? []}
                                    readOnly={readOnly}
                                    reload={reload}
                                  />
                                );
                              })()}
                            </div>
                          ))}
                        </div>
                      );
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center justify-between rounded-lg border border-slate-200 bg-slate-50 px-4 py-2 text-xs dark:border-slate-700 dark:bg-slate-800/50">
        <span className="text-slate-500">
          {approvedCount} of {mustApprove.length} document{mustApprove.length === 1 ? "" : "s"} approved —
          every one needs "Approved and Proceed" before this can move to Cross Docs Verification.
        </span>
        {!readOnly && pendingApproval.length > 1 && (
          <button
            type="button"
            onClick={() => setApproveAllOpen(true)}
            className="shrink-0 rounded-lg border border-brand-300 px-3 py-1 text-xs font-medium text-brand-700 hover:bg-brand-50 dark:border-brand-500/40 dark:text-brand-300 dark:hover:bg-brand-500/10"
          >
            Approve all {pendingApproval.length} remaining
          </button>
        )}
      </div>

      <Modal
        open={approveAllOpen}
        onClose={() => setApproveAllOpen(false)}
        title={`Approve these ${pendingApproval.length} document(s)?`}
      >
        <p className="text-sm text-slate-600 dark:text-slate-300">
          Each one is recorded exactly as if you had opened it and pressed
          “Approved and Proceed”. Check the list before you approve.
        </p>
        <div className="mt-3 max-h-64 overflow-y-auto rounded-lg border border-slate-200 dark:border-slate-700">
          <table className="w-full text-left text-xs">
            <tbody>
              {pendingApproval.map((f, i) => (
                <tr key={f.id} className="border-b border-slate-100 last:border-0 dark:border-slate-800">
                  <td className="w-8 px-3 py-1.5 text-slate-400">{i + 1}</td>
                  <td className="px-3 py-1.5 font-medium text-slate-700 dark:text-slate-200">
                    {f.name}
                    {f.set_index != null && (
                      <span className="ml-1 text-slate-400">· invoice {f.set_index}</span>
                    )}
                  </td>
                  <td className="px-3 py-1.5 text-slate-500">{f.original_name ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="mt-4 flex items-center justify-between gap-3">
          <button
            type="button"
            onClick={() => setApproveAllOpen(false)}
            className="text-xs text-slate-500 hover:underline dark:text-slate-400"
          >
            Go back and check one
          </button>
          <Button
            isLoading={approvingAll}
            onClick={async () => {
              setApprovingAll(true);
              try {
                await jobsApi.approveAllDocuments(jobId);
                await reload();
                setApproveAllOpen(false);
              } catch {
                setApproveError("Could not approve those documents.");
              } finally {
                setApprovingAll(false);
              }
            }}
          >
            Approve all {pendingApproval.length}
          </Button>
        </div>
      </Modal>

      {/* The per-file switcher used to be a row of tabs here — it's the rail's own checklist
          under "Required Details Review" now (see stageNav in JobRunPage), so picking a
          document and seeing which ones are approved happens in one place, not two. */}

      <div className="grid items-start gap-4 lg:grid-cols-2">
        {/* Sticky: the fields column is longer than the page image, and checking a value
            against the document is impossible if the document scrolls away while you read
            the twentieth field. */}
        <Card className="p-5 lg:sticky lg:top-4">
          <div className="mb-3 flex items-center justify-between gap-3">
            <h2 className="font-semibold text-brand-600 dark:text-brand-400">
              Document Preview
            </h2>
            {!readOnly && active && active.is_uploaded && (
              <div className="flex items-center gap-2">
                <input
                  ref={reuploadInputRef}
                  type="file"
                  accept=".pdf,.png,.jpg,.jpeg,.tif,.tiff,.bmp,.gif,.webp,.doc,.docx,.xls,.xlsx"
                  className="hidden"
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    e.target.value = "";
                    if (file) void reuploadActiveDocument(file);
                  }}
                />
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={docActionBusy || job.status === "extracting"}
                  isLoading={docActionBusy}
                  onClick={() => reuploadInputRef.current?.click()}
                >
                  Reupload
                </Button>
                <Button
                  variant="danger"
                  size="sm"
                  disabled={docActionBusy || job.status === "extracting"}
                  onClick={() => setConfirmDeleteOpen(true)}
                >
                  Delete Document
                </Button>
              </div>
            )}
          </div>
          {docActionError && (
            <p className="mb-2 text-xs text-rose-600 dark:text-rose-400">{docActionError}</p>
          )}
          {active && active.is_uploaded && active.source_kind === "excel" && (
            <ExcelSheetViewer
              jobId={jobId}
              docId={active.id}
              title={active.original_name ?? "Excel sheet"}
              updatedAt={active.updated_at}
              focus={focusedFv && (focusedFv.value ?? "").trim()
                ? { fieldId: focusedFv.id, value: String(focusedFv.value), rowIndex: focusedFv.row_index ?? null }
                : null}
            />
          )}
          {active && active.is_uploaded && active.source_kind !== "excel" && (
            <DocViewer jobId={jobId} docId={active.id} pages={active.page_count} updatedAt={active.updated_at} highlight={highlight} />
          )}
          {/* No file for this document, and the template lets it be entered by hand: nothing to
              show here, so say so plainly instead of an empty or broken page image. */}
          {active && !active.is_uploaded && (
            <div className="flex min-h-[320px] flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-slate-300 bg-slate-50 px-6 text-center dark:border-slate-700 dark:bg-slate-800/40">
              <p className="text-sm font-semibold text-slate-700 dark:text-slate-200">
                No {active.name} was uploaded
              </p>
              <p className="max-w-sm text-xs text-slate-500 dark:text-slate-400">
                Enter its details by hand in the fields on the right. Nothing here is mandatory —
                fill what you have. To read them from a document instead, upload the {active.name} on
                Document Capture.
              </p>
            </div>
          )}
        </Card>

        {/* Adding lines by hand needs to say exactly WHERE they land, because inserting in the
            middle renumbers everything below it. A browser prompt could not: it asked "how
            many?" and left the operator to work out what that did to the numbering they were
            looking at. */}
        <Modal
          open={addAfter !== undefined}
          onClose={() => setAddAfter(undefined)}
          title={addAfter === null ? "Add product lines at the end" : `Insert product lines after product ${addAfter}`}
        >
          {(() => {
            // Captured once so TypeScript can narrow it - `open` already guarantees it is
            // not undefined, but that does not reach inside this block.
            const after = addAfter;
            if (after === undefined) return null;
            const total = lineRows.length;
            const n = Number.parseInt(addCount, 10);
            const valid = Number.isFinite(n) && n >= 1 && n <= 50;
            const firstNew = after === null ? total + 1 : after + 1;
            const lastNew = firstNew + (valid ? n : 1) - 1;
            const range = firstNew === lastNew ? `product ${firstNew}` : `products ${firstNew} to ${lastNew}`;
            return (
              <>
                <label className="block text-sm font-medium text-slate-700 dark:text-slate-200">
                  How many blank lines?
                  <input
                    type="number"
                    min={1}
                    max={50}
                    value={addCount}
                    autoFocus
                    onChange={(e) => setAddCount(e.target.value)}
                    className="mt-1 w-28 rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100"
                  />
                </label>
                <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 px-4 py-3 text-sm dark:border-slate-700 dark:bg-slate-800/60">
                  {!valid ? (
                    <p className="text-rose-600 dark:text-rose-400">Enter a number from 1 to 50.</p>
                  ) : (
                    <>
                      <p className="text-slate-700 dark:text-slate-200">
                        They become <span className="font-semibold">{range}</span>, blank, for you to fill in.
                      </p>
                      {after !== null && after < total && (
                        <p className="mt-1 text-slate-500 dark:text-slate-400">
                          What is product {after + 1} now becomes product {after + 1 + n}; everything
                          below it shifts down the same way. The job will have {total + n} lines.
                        </p>
                      )}
                      {after === null && (
                        <p className="mt-1 text-slate-500 dark:text-slate-400">
                          Nothing already on screen moves. The job will have {total + n} lines.
                        </p>
                      )}
                    </>
                  )}
                </div>
                <div className="mt-4 flex items-center justify-between gap-3">
                  <button
                    type="button"
                    onClick={() => setAddAfter(undefined)}
                    className="text-xs text-slate-500 hover:underline dark:text-slate-400"
                  >
                    Cancel
                  </button>
                  <Button onClick={() => void handleAddRow()} disabled={!valid || addingRow}>
                    {addingRow ? "Adding…" : `Add ${valid ? n : ""} line${valid && n === 1 ? "" : "s"}`}
                  </Button>
                </div>
              </>
            );
          })()}
        </Modal>

        <Modal
          open={confirmDeleteOpen}
          onClose={() => setConfirmDeleteOpen(false)}
          title="Delete this document?"
        >
          <p className="text-sm text-slate-600 dark:text-slate-300">
            This removes {active?.name ?? "this document"}'s uploaded file and every value read
            off it. Once a replacement is uploaded, re-run extraction to fill those values back
            in.
          </p>
          <div className="mt-4 flex items-center justify-end gap-3">
            <button
              type="button"
              onClick={() => setConfirmDeleteOpen(false)}
              className="text-xs text-slate-500 hover:underline dark:text-slate-400"
            >
              Cancel
            </button>
            <Button variant="danger" isLoading={docActionBusy} onClick={() => void deleteActiveDocument()}>
              Delete document
            </Button>
          </div>
        </Modal>

        <Card className="p-5">
          <h2 className="mb-1 font-semibold text-brand-600 dark:text-brand-400">
            Extracted Data
          </h2>
          <p className="mb-3 text-xs text-slate-400">
            The fields read out of this document. Check them against the page on the left and
            correct anything wrong — a line item's own reference-sheet lookup sits right on its
            card below; anything looked up for the whole job is further down, under Dump Data.
          </p>
          <div className="mb-4">
            <ColourKey />
          </div>
          {visibleFields.length === 0 && lineRows.length === 0 && relocatedFields.length === 0 ? (
            <p className="text-sm text-slate-400">
              Nothing was read from this document yet.
            </p>
          ) : (
            <>
              {(() => {
                const renderField = (fv: JobFieldValue) => {
                  // insurance_amount never renders on its own - it's shown (or not) from
                  // insurance_percentage's own slot below, via InsuranceModeField, so the toggle
                  // only ever appears once per section instead of as two separate rows.
                  if (fv.label_name === "insurance_amount") return null;
                  if (fv.label_name === "insurance_percentage") {
                    return (
                      <div key={fv.id} id={`field-${fv.id}`} className="row-span-2 pb-3 sm:col-span-12">
                        <InsuranceModeField
                          percentageFv={insurancePercentageFv}
                          amountFv={insuranceAmountFv}
                          mode={insuranceMode}
                          onToggle={onToggleInsuranceMode}
                          readOnly={readOnly}
                          reload={reload}
                          labelOverridePercentage={active ? fieldLabelOverride(fv.display_label, job?.group_id, active.doc_type, fv.label_name) : undefined}
                          labelOverrideAmount={active ? fieldLabelOverride(insuranceAmountFv?.display_label, job?.group_id, active.doc_type, "insurance_amount") : undefined}
                          onBeforeSave={
                            insuranceMode === "percentage" && insurancePercentageFv?.custom_field_id
                              ? () => requireInsuranceCertificate(insurancePercentageFv!.custom_field_id!)
                              : undefined
                          }
                        />
                      </div>
                    );
                  }
                  const from = usedFrom.get(fv.label_name);
                  const isMark = !!fv.mark_id;
                  const filterByLabel = DYNAMIC_REFERENCE_DROPDOWN_FILTER_BY[fv.label_name];
                  const dynamicRows =
                    filterByLabel && fv.custom_field_id
                      ? dynamicReferenceOptions[fv.custom_field_id]
                      : undefined;
                  let options: FieldSelectOption[] | undefined = FIELD_SELECT_OPTIONS[fv.label_name];
                  // A "Manual Entry" field's own admin-typed choices (CustomField.fixed_options),
                  // rendered one of three ways depending on CustomField.dropdown_style, set once
                  // in the Wizard's Custom Tag modal - no code change/deploy needed to pick
                  // between them:
                  //   null/"plain" (default, same as before this existed) - a plain closed
                  //     <select>, exactly these values and nothing else.
                  //   "search"      - a searchable combobox, still pick-only (comboPickOnly).
                  //   "search_free" - the same searchable combobox, but typing a value that
                  //     isn't in the list still saves it (comboPickOnly false).
                  let fixedChoiceComboOptions: string[] | undefined;
                  let fixedChoiceComboPickOnly = false;
                  if (fv.fixed_options && fv.fixed_options.length) {
                    const choice = fixedChoiceProps(fv);
                    if (choice.comboOptions) {
                      fixedChoiceComboOptions = choice.comboOptions;
                      fixedChoiceComboPickOnly = !!choice.comboPickOnly;
                    } else {
                      options = choice.options;
                    }
                  }
                  if (dynamicRows !== undefined) {
                    options = narrowDynamicDropdownOptions(fv.label_name, dynamicRows, job).map(
                      (v) => ({ value: v, label: v }),
                    );
                  }
                  // "ERP Importer Address / Branch Code" - narrowed to the picked consignee's
                  // own branches server-side (see consigneeBranchOptions above), not via the
                  // generic dynamicRows path above (too large a table for that - see its own
                  // comment). `options` left undefined (not []) until a consignee is picked -
                  // ExtractedField renders a plain text box for undefined, but an empty SELECT
                  // with nothing pickable for [] - "not found" text reads better than that.
                  if (fv.label_name === "ERP Importer Address / Branch Code") {
                    options = consigneeBranchOptions.length
                      ? dedupe(consigneeBranchOptions.map((o) => o.value)).map((v) => ({
                          value: v,
                          label: v,
                        }))
                      : undefined;
                  }
                  // ERP Consignee Country - a plain, hand-picked dropdown (not reference-backed
                  // itself), but its OWN option list is read off ERP Consignee Name's reference
                  // table (every country that table actually has rows for) rather than a
                  // separately hand-maintained list that could drift out of sync with it.
                  if (fv.label_name === "ERP Consignee Country") {
                    options = consigneeCountryOptions.map((v) => ({ value: v, label: v }));
                  }
                  // Both of these were plain closed <select>s. 169 countries and a long branch
                  // list are quicker to type two letters into than to scroll, so they render as
                  // the same searchable, pick-only combobox ERP Quotation Name/Branch already
                  // use - typing filters, only a value from the list ever saves. Their option
                  // lists are unchanged; this is how they are presented, not what they offer.
                  if (
                    (fv.label_name === "ERP Consignee Country" ||
                      fv.label_name === "ERP Importer Address / Branch Code") &&
                    options &&
                    options.length
                  ) {
                    fixedChoiceComboOptions = options.map((o) => o.value);
                    fixedChoiceComboPickOnly = true;
                    options = undefined;
                  }
                  // "ERP Branch Address" - filled from the branch above it (see
                  // branchAddressMatches). Never given `options`: that would render it as a
                  // one-line <select>, and an address needs the taller box that grows to fit
                  // what it holds. Where a branch has more than one address on file, the
                  // alternatives are offered beside the label instead (headerExtra below).
                  if (fv.label_name === BRANCH_ADDRESS_LABEL) {
                    options = undefined;
                  }
                  // Always offered, not just while blank - the operator can look up or correct
                  // Shipment Port Code at any time, the same way every other reference-backed
                  // field's own dropdown is always available regardless of its current value.
                  // ERP Consignee Name is NOT included here any more - it used to render as this
                  // separate dashed box below its own plain, freely-editable value box; it now
                  // renders as ONE merged search box via asyncSearchPicker below instead (by
                  // request - two stacked boxes for one field, with the top one a free-text box
                  // that could silently disagree with whatever the search below had found).
                  const showSearchFallback =
                    fv.label_name !== "ERP Consignee Name" &&
                    SEARCHABLE_REFERENCE_FIELD_LABELS.has(fv.label_name) && !!fv.custom_field_id;
                  const comboOptions = fixedChoiceComboOptions ?? (
                    COMBOBOX_REFERENCE_FIELD_LABELS.has(fv.label_name) && fv.custom_field_id
                      ? narrowDynamicDropdownOptions(
                          fv.label_name,
                          dynamicReferenceOptions[fv.custom_field_id] ?? [],
                          job,
                        )
                      : undefined
                  );
                  const suggestedDefault = fv.custom_field_id ? suggestedValues[fv.custom_field_id] : undefined;
                  // ...or, failing that, another field's own value on this same job - see
                  // DEFAULT_FROM_OTHER_FIELD_LABEL. Job-level (row_index == null): these
                  // describe the shipment, never one product line.
                  const mirrorLabel = DEFAULT_FROM_OTHER_FIELD_LABEL[fv.label_name];
                  const mirroredDefault = mirrorLabel
                    ? (() => {
                        const src = job.field_values.find(
                          (x) => x.row_index == null && x.label_name === mirrorLabel,
                        );
                        return (src?.corrected_value ?? src?.extracted_value ?? "").trim() || undefined;
                      })()
                    : undefined;
                  return (
                    <div
                      key={fv.id}
                      id={`field-${fv.id}`}
                      className={
                        `row-span-2 grid grid-rows-subgrid pb-3 ${
                          FULL_WIDTH_FIELD_LABELS.has(fv.label_name) || fv.full_width
                            ? "sm:col-span-12"
                            : fv.quarter_width
                            ? "sm:col-span-3"
                            : fv.third_width
                            ? "sm:col-span-4"
                            : "sm:col-span-6"
                        }`
                      }
                    >
                      <ExtractedField
                        subgrid
                        after={showSearchFallback && (
                        <ReferenceSearchPicker
                          jobId={jobId}
                          customFieldId={fv.custom_field_id!}
                          label={fv.label_name}
                          displayName={fieldLabelOverride(fv.display_label) ?? fv.label_name}
                          readOnly={readOnly}
                          onPick={async (picked) => {
                            await jobsApi.correctFieldValue(fv.id, picked.value);
                            // The row that gave us the code also describes it - fill the
                            // fields it answers rather than make the operator retype them off
                            // the same document. See REFERENCE_PICK_FILLS_FIELDS.
                            const fills = REFERENCE_PICK_FILLS_FIELDS[fv.label_name];
                            if (fills) {
                              const pairs: [string | undefined, string | undefined][] = [
                                [picked.match_1, fills.fromMatch1],
                                [picked.match_2, fills.fromMatch2],
                              ];
                              for (const [key, targetLabel] of pairs) {
                                if (!key?.trim() || !targetLabel) continue;
                                // Job-level only (row_index == null): these describe the
                                // shipment, never a single product line.
                                const target = job.field_values.find(
                                  (x) => x.row_index == null && x.label_name === targetLabel,
                                );
                                if (!target) continue;
                                await jobsApi.correctFieldValue(target.id, titleCasePlace(key));
                              }
                            }
                            await reload();
                          }}
                        />
                      )}
                        fv={fv}
                        // ERP Branch Address is read-only: it is always the address of the branch picked
                        // above it, never typed. To change it, pick a different branch.
                        readOnly={readOnly || fv.label_name === BRANCH_ADDRESS_LABEL}
                        reload={reload}
                        tone={isMark ? "document" : "computed"}
                        onFocusField={isMark ? setFocusedFv : undefined}
                        labelOverride={active ? fieldLabelOverride(fv.display_label, job?.group_id, active.doc_type, fv.label_name) : undefined}
                        options={options}
                        comboOptions={comboOptions}
                        comboPickOnly={fixedChoiceComboPickOnly}
                        asyncSearchPicker={
                          fv.label_name === "ERP Consignee Name" && fv.custom_field_id
                            ? {
                                jobId,
                                customFieldId: fv.custom_field_id,
                                placeholder: REFERENCE_SEARCH_PLACEHOLDERS[fv.label_name],
                                country: liveConsigneeCountry,
                                onPick: async (value: string) => {
                                  await jobsApi.correctFieldValue(fv.id, value);
                                  await reload();
                                },
                              }
                            : undefined
                        }
                        defaultValue={suggestedDefault ?? mirroredDefault ?? undefined}
                        onBeforeSave={
                          fv.label_name === "insurance_percentage" && fv.custom_field_id
                            ? () => requireInsuranceCertificate(fv.custom_field_id!)
                            : COUNTRY_CODE_FORMAT_FIELD_LABELS.has(fv.label_name) && fv.erp_master !== "country_name"
                            ? async (value: string) => {
                                const err = countryCodeFormatError(value);
                                if (err) {
                                  window.alert(err);
                                  return false;
                                }
                                return true;
                              }
                            : CUSTOMS_HOUSE_CODE_FORMAT_FIELD_LABELS.has(fv.label_name)
                            ? async (value: string) => {
                                const err = customsHouseCodeFormatError(value);
                                if (err) {
                                  window.alert(err);
                                  return false;
                                }
                                return true;
                              }
                            : TOI_FORMAT_FIELD_LABELS.has(fv.label_name)
                            ? async (value: string) => {
                                const err = toiFormatError(value);
                                if (err) {
                                  window.alert(err);
                                  return false;
                                }
                                return true;
                              }
                            : undefined
                        }
                        transformBeforeSave={
                          COUNTRY_CODE_FORMAT_FIELD_LABELS.has(fv.label_name) ||
                          CUSTOMS_HOUSE_CODE_FORMAT_FIELD_LABELS.has(fv.label_name) ||
                          TOI_FORMAT_FIELD_LABELS.has(fv.label_name)
                            ? (value: string) => value.trim().toUpperCase()
                            : undefined
                        }
                        multiline={MULTILINE_FIELD_LABELS.has(fv.label_name) || !!fv.multiline}
                        wrapLabel={WRAP_LABEL_FIELD_LABELS.has(fv.label_name)}
                        note={
                          isMark && from && from !== fv.document_name
                            ? `Cross-check only — the entry uses ${from}'s copy.`
                            : undefined
                        }
                        hint={FIELD_HINTS[fv.label_name]}
                        flagged={missingRequiredIds.has(fv.id) || !!erpFixIds?.has(fv.id)}
                        flagNote={missingRequiredIds.has(fv.id) ? "Mandatory — needs a value before this document can be approved." : erpFixIds?.has(fv.id) ? ERP_FIX_NOTE : undefined}
                        onDraftChange={
                          fv.label_name === "ERP Consignee Country" ? setLiveConsigneeCountry : undefined
                        }
                        headerExtra={
                          supplierSourceFv && SUPPLIER_SOURCE_NAME_LABELS.includes(fv.label_name)
                            ? (
                              <SupplierSourceCheckbox
                                checked={supplierSourceChoice === fv.label_name}
                                disabled={readOnly}
                                onPick={async () => {
                                  await jobsApi.correctFieldValue(supplierSourceFv.id, fv.label_name);
                                  await reload();
                                }}
                              />
                            )
                            : fv.label_name === BRANCH_ADDRESS_LABEL &&
                                branchAddressMatches.length > 1
                              ? (
                                // This branch is on file at more than one address, so there is
                                // no single right answer to fill in. The first is filled (see
                                // the auto-fill effect) and the rest are offered here, rather
                                // than silently picking one and showing nothing to say the
                                // others exist.
                                <select
                                  className="rounded border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-[11px] text-amber-900 dark:border-amber-500/40 dark:bg-amber-500/10 dark:text-amber-200"
                                  value={savedBranchAddress}
                                  disabled={readOnly}
                                  onChange={async (e) => {
                                    autoFilledAddress.current = e.target.value;
                                    await jobsApi.correctFieldValue(fv.id, e.target.value);
                                    await reload();
                                  }}
                                  title={`${branchAddressMatches.length} addresses on file for this branch`}
                                >
                                  {branchAddressMatches.map((a, i) => (
                                    <option key={a} value={a}>
                                      {`address ${i + 1} of ${branchAddressMatches.length}`}
                                    </option>
                                  ))}
                                </select>
                              )
                              : fv.label_name === "ERP Importer Address / Branch Code" &&
                                  branchSlNo(fv.corrected_value ?? fv.extracted_value)
                                ? (
                                  // The customs Branch Sl. No. inside the picked branch name
                                  // ("CHENGALPATTU (0)" -> 0) - what the BE / Shipping Bill files.
                                  <span
                                    className="rounded bg-brand-50 px-1.5 py-0.5 text-[11px] font-medium text-brand-700"
                                    title="Branch Sl. No. - the number customs files for this branch"
                                  >
                                    Branch Sl No {branchSlNo(fv.corrected_value ?? fv.extracted_value)}
                                  </span>
                                )
                                : undefined
                        }
                      />
                    </div>
                  );
                };

                return groupedDocFields ? (
                  <div className="flex flex-col gap-5">
                    {groupedDocFields.map(({ heading, items }, i) => (
                      <div
                        key={heading}
                        className={i > 0 ? "border-t border-slate-200 pt-5 dark:border-slate-700" : ""}
                      >
                        <p className="mb-3 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                          {heading}
                        </p>
                        <div className="grid gap-x-4 sm:grid-cols-12">
                          {items.map(renderField)}
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="grid gap-x-4 sm:grid-cols-12">
                    {visibleFields.map(renderField)}
                    {relocatedFields.map(renderField)}
                  </div>
                );
              })()}

              {lineRows.length > 0 && (
                <div className="mt-6">
                  <div className="mb-2 flex items-center justify-between">
                    <p className="text-xs font-medium uppercase tracking-wider text-slate-500">
                      {docIsStandalone ? `${standaloneHeading} Detail` : "Product Detail"}
                      {" · "}
                      {lineRows.length}
                    </p>
                    {!readOnly && !docIsStandalone && productTools}
                  </div>
                  <div className="flex flex-col gap-2">
                    {lineRows.slice(0, shownProducts).map(renderProductCard)}
                    {/* Only when there is something left to show. The count is spelled out
                        because "Show more" alone gives no sense of whether that is two more
                        cards or another hundred. */}
                    {lineRows.length > shownProducts && (
                      <div className="flex items-center justify-center gap-2 py-2">
                        <span className="text-xs text-slate-500 dark:text-slate-400">
                          Showing {shownProducts} of {lineRows.length} products
                        </span>
                        <button
                          type="button"
                          onClick={() =>
                            setShownProducts((n) => n + PRODUCTS_PER_PAGE)
                          }
                          className="rounded-md border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
                        >
                          Show {Math.min(PRODUCTS_PER_PAGE, lineRows.length - shownProducts)} more
                        </button>
                        <button
                          type="button"
                          onClick={() => setShownProducts(lineRows.length)}
                          className="rounded-md px-2.5 py-1 text-xs font-medium text-slate-500 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-800"
                        >
                          Show all {lineRows.length}
                        </button>
                      </div>
                    )}
                    {/* The counterpart of Delete on each card: a line the reader missed can
                        be put back by hand instead of re-extracting the whole document and
                        hoping the next reading finds it. */}
                    {!readOnly && lineRows.length > 0 && (
                      <div className="flex justify-center pt-1">
                        <button
                          type="button"
                          onClick={() => openAddRows()}
                          disabled={addingRow}
                          className="rounded-md border border-dashed border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-600 hover:border-slate-400 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-600 dark:text-slate-300 dark:hover:bg-slate-800"
                        >
                          {`+ Add ${docIsStandalone ? (standaloneHeading ?? "row").toLowerCase() : "product"}`}
                        </button>
                      </div>
                    )}
                  </div>
                </div>
              )}
            </>
          )}
        </Card>
      </div>

      {approveError && <Alert>{approveError}</Alert>}
      {!readOnly && active && (
        <div className="flex items-center justify-end gap-3 rounded-lg border border-slate-200 px-4 py-3 dark:border-slate-700">
          {isApproved(active) ? (
            <>
              <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-sm font-medium text-emerald-700 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-300">
                <CheckBadgeIcon className="h-4 w-4" />
                {isGk2 ? "Approved" : "Review complete"} — {active.name}
              </span>
              <button
                type="button"
                onClick={approveActive}
                disabled={approvingId === active.id}
                title="Mark this document as not reviewed again"
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm font-medium text-slate-600 shadow-sm transition-colors hover:bg-slate-50 disabled:cursor-wait disabled:opacity-60 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
              >
                <ArrowPathIcon className="h-4 w-4" />
                {approvingId === active.id ? "Undoing…" : "Undo"}
              </button>
            </>
          ) : (
            <button
              type="button"
              onClick={approveActive}
              disabled={approvingId === active.id}
              className="inline-flex items-center gap-2 whitespace-nowrap rounded-xl bg-emerald-600 px-5 py-2.5 text-sm font-semibold text-white shadow-sm shadow-emerald-600/25 transition-colors hover:bg-emerald-500 disabled:cursor-wait disabled:opacity-70"
            >
              <CheckCircleIcon className="h-5 w-5" />
              {approvingId === active.id ? "Saving…" : proceedLabel(active.name)}
            </button>
          )}
        </div>
      )}

      <CombinedDescriptionConfigModal
        open={compositeOpen}
        onClose={() => setCompositeOpen(false)}
        groupId={job.group_id}
        defaultConsignee={jobConsignee}
        jobBranch={jobErpBranch}
        jobId={jobId}
        productCount={lineRows.length}
        previewLines={previewLines}
        fieldName={compositeFieldNamer(job)}
        cardFields={compositeCardFields}
        onSaved={() => { void reload(); }}
      />
      {/* Product Details: every invoice's products (All invoices, or one); a click on a product of
          another invoice opens that invoice behind it, so its card is the job screen's own. */}
      {productTableOpen && active && invoiceLines.length > 1 && invoices.some((i) => i.id === active.id) && (
        <ProductTableView
          jobRef={job.reference ?? "—"}
          onClose={onCloseProductTable}
          invoices={invoices}
          activeInvoiceId={active.id}
          onOpenInvoice={setActiveFileId}
          columns={compositeCardFields ?? []}
          readOnly={readOnly}
          isFlagged={(fv) => missingRequiredIds.has(fv.id) || !!erpFixIds?.has(fv.id)}
          renderCard={renderProductCard}
          onDeleteRow={readOnly ? undefined : (inv, n) => void handleDeleteRow(n, inv)}
          onInsertBelow={readOnly ? undefined : (inv, n) => openAddRows(n, inv)}
          extraColumns={tableLineColumns}
          bulk={{
            pqu: openBulk(() => setUnitsOpen(true)),
            descriptions: () => setCompositeOpen(true),
            cth: hasCthBox ? openBulk(() => setCthOpen(true)) : undefined,
            country: hasCountryBox ? openBulk(() => setCountryOpen(true)) : undefined,
            lineFields: tableLineColumns.map((c) => ({ label: c.label, name: c.name, open: openBulk(() => setLineFieldOpen(c.label)) })),
          }}
          reload={reload}
        />
      )}
      <ProductQuantityUnitsModal
        open={unitsOpen}
        onClose={() => setUnitsOpen(false)}
        invoices={invoices}
        defaultScope={bulkScope}
        onApplied={reload}
        jobRef={job.reference}
        jobId={jobId}
      />
      <ApplyLineFieldModal
        open={lineFieldOpen !== null}
        onClose={() => setLineFieldOpen(null)}
        fieldName={tableLineColumns.find((c) => c.label === lineFieldOpen)?.name ?? lineFieldOpen ?? ""}
        fieldLabel={lineFieldOpen ?? ""}
        icon={<Hash className="h-6 w-6" />}
        invoices={invoices}
        defaultScope={bulkScope}
        onApplied={reload}
        jobRef={job.reference}
        jobId={jobId}
      />
      <ApplyCountryModal
        open={countryOpen}
        onClose={() => setCountryOpen(false)}
        invoices={invoices}
        defaultScope={bulkScope}
        onApplied={reload}
        jobRef={job.reference}
        jobId={jobId}
      />
      <ApplyCthModal
        open={cthOpen}
        onClose={() => setCthOpen(false)}
        invoices={invoices}
        defaultScope={bulkScope}
        tariffOn={Boolean(job.customs_tariff_on)}
        onApplied={reload}
        jobRef={job.reference}
        jobId={jobId}
      />
      {insurancePopup && (
        <InsuranceCertificatePopup
          jobId={jobId}
          customFieldId={insurancePopup.customFieldId}
          onResolve={(ok) => {
            insurancePopup.resolve(ok);
            setInsurancePopup(null);
          }}
        />
      )}
    </div>
  );
}

/** Insurance Rate (%)'s own save gate - exactly one of an uploaded insurance premium
 *  certificate or a typed reason for not having one, before the rate itself is allowed to
 *  save (see ExtractedField's onBeforeSave). Saved as an ordinary SupportingDocument, so it
 *  shows up on IRN Processing's own document list the same way any other attached file does. */
function InsuranceCertificatePopup({
  jobId,
  customFieldId,
  onResolve,
}: {
  jobId: string;
  customFieldId: string;
  onResolve: (ok: boolean) => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const canSubmit = Boolean(file) !== Boolean(reason.trim());

  async function submit() {
    if (!canSubmit) return;
    setBusy(true);
    setError(null);
    try {
      await jobsApi.uploadSupportingDocumentOrReason(
        jobId, customFieldId, "Insurance Premium Certificate",
        file ? { files: [file] } : { reason: reason.trim() },
      );
      onResolve(true);
    } catch (e: any) {
      setError(e?.response?.data?.detail ?? "Could not save this - try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={() => onResolve(false)} title="Insurance Premium Certificate" maxWidth="max-w-2xl">
      <p className="mb-4 text-sm text-slate-500 dark:text-slate-400">
        Upload the certificate, or say why there isn't one — exactly one of the two is needed
        before this rate can be saved.
      </p>
      <div className="grid gap-5 sm:grid-cols-2">
        <div>
          <label className="mb-1.5 block text-sm font-medium text-slate-700 dark:text-slate-300">
            Upload the insurance premium certificate
          </label>
          <input
            type="file"
            disabled={busy || Boolean(reason.trim())}
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className="block w-full text-sm text-slate-600 file:mr-3 file:rounded-lg file:border-0 file:bg-brand-50 file:px-3 file:py-2 file:text-sm file:font-medium file:text-brand-700 disabled:opacity-50 dark:text-slate-300 dark:file:bg-brand-500/10 dark:file:text-brand-300"
          />
          {file && <p className="mt-1.5 truncate text-xs text-slate-500">{file.name}</p>}
        </div>
        <div>
          <label className="mb-1.5 block text-sm font-medium text-slate-700 dark:text-slate-300">
            Reason for not uploading insurance premium certificate
          </label>
          <textarea
            rows={4}
            disabled={busy || Boolean(file)}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="e.g. covered under an annual blanket policy"
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm disabled:opacity-50 dark:border-slate-700 dark:bg-slate-800"
          />
        </div>
      </div>
      {error && <p className="mt-3 text-sm text-rose-600">{error}</p>}
      <div className="mt-5 flex justify-end gap-2">
        <Button variant="secondary" onClick={() => onResolve(false)} disabled={busy}>Cancel</Button>
        <Button onClick={submit} isLoading={busy} disabled={!canSubmit}>Save</Button>
      </div>
    </Modal>
  );
}

/** One page a smart-upload could not confidently place - a draggable card labelled with its
 *  own filename and page number, dropped by the operator onto the correct document type on
 *  the left (see the slot cards' own onDrop in the Document Capture tab). Native HTML5 drag
 *  and drop - no library exists anywhere in this frontend, and this is one list to another
 *  with no reordering, so adding one would be overkill. */
function UnclassifiedPageCard({
  jobId, page, busy, readOnly, onDragStart, onDragEnd, onView,
}: {
  jobId: string;
  page: jobsApi.UnclassifiedPage;
  busy: boolean;
  readOnly: boolean;
  onDragStart: () => void;
  onDragEnd: () => void;
  onView: () => void;
}) {
  const [url, setUrl] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    let created: string | null = null;
    (async () => {
      try {
        const u = await jobsApi.unclassifiedPageImageUrl(jobId, page.id);
        created = u;
        if (alive) setUrl(u);
        else URL.revokeObjectURL(u);
      } catch {
        /* no thumbnail - the label alone still lets the operator drag it */
      }
    })();
    return () => {
      alive = false;
      if (created) URL.revokeObjectURL(created);
    };
  }, [jobId, page.id]);

  return (
    <div
      draggable={!readOnly && !busy}
      onDragStart={(e) => { e.dataTransfer.setData("text/plain", page.id); onDragStart(); }}
      onDragEnd={onDragEnd}
      className={`flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-2 py-2 text-xs dark:border-amber-500/20 dark:bg-amber-500/10 ${
        readOnly || busy ? "" : "cursor-grab active:cursor-grabbing"
      } ${busy ? "opacity-50" : ""}`}
      title={readOnly ? undefined : "Drag onto the correct document type on the left"}
    >
      {url ? (
        <img src={url} alt="" className="h-12 w-9 shrink-0 rounded border border-amber-300 object-cover" />
      ) : (
        <div className="h-12 w-9 shrink-0 rounded border border-amber-300 bg-amber-100 dark:bg-amber-500/20" />
      )}
      <span className="min-w-0 truncate text-amber-800 dark:text-amber-300">
        {page.original_filename} — page {page.page_number}
      </span>
      {page.used_for && (
        <span
          className="shrink-0 rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300"
          title="Read for this field's values - see the field on the job screen"
        >
          {page.used_for}
        </span>
      )}
      {busy && <span className="shrink-0 text-amber-600">assigning…</span>}
      {!busy && url && (
        <button
          type="button"
          draggable={false}
          onMouseDown={(e) => e.stopPropagation()}
          onClick={(e) => { e.stopPropagation(); onView(); }}
          className="ml-auto shrink-0 rounded border border-amber-300 px-1.5 py-0.5 text-[11px] font-medium text-amber-700 hover:bg-amber-100 dark:border-amber-500/40 dark:text-amber-300 dark:hover:bg-amber-500/20"
        >
          View
        </button>
      )}
    </div>
  );
}

/** Full-screen, zoomable view of one unclassified page, with Prev/Next to step through the
 *  whole list without closing and reopening - so an operator can read small print and
 *  compare a run of pages before deciding which slot each one actually belongs in. Plain
 *  +/- buttons and Ctrl+scroll, no library - the rest of this file's zoom (JobDocPreview) is
 *  a simple click-to-fit view; this one additionally needs to zoom PAST fit-to-screen and
 *  step between pages. Portaled to <body> - see the fix note on the commit that added this,
 *  the header's backdrop-blur-sm otherwise traps a plain `fixed` overlay beneath it. */
function UnclassifiedPageViewer({
  jobId, pages, index, onIndexChange, onClose,
}: {
  jobId: string;
  pages: jobsApi.UnclassifiedPage[];
  index: number;
  onIndexChange: (i: number) => void;
  onClose: () => void;
}) {
  const page = pages[index];
  const [url, setUrl] = useState<string | null>(null);
  const [scale, setScale] = useState(1);
  const MIN_SCALE = 0.5;
  const MAX_SCALE = 4;
  const hasPrev = index > 0;
  const hasNext = index < pages.length - 1;

  useEffect(() => {
    let alive = true;
    let created: string | null = null;
    setUrl(null);
    setScale(1);
    (async () => {
      try {
        const u = await jobsApi.unclassifiedPageImageUrl(jobId, page.id);
        created = u;
        if (alive) setUrl(u);
        else URL.revokeObjectURL(u);
      } catch {
        /* nothing to show - the header/nav still work */
      }
    })();
    return () => {
      alive = false;
      if (created) URL.revokeObjectURL(created);
    };
  }, [jobId, page.id]);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
      else if (e.key === "ArrowLeft" && hasPrev) onIndexChange(index - 1);
      else if (e.key === "ArrowRight" && hasNext) onIndexChange(index + 1);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose, onIndexChange, index, hasPrev, hasNext]);

  return createPortal(
    <div
      className="fixed inset-0 z-50 flex flex-col bg-slate-900/85"
      onClick={onClose}
      onMouseDown={(e) => e.stopPropagation()}
    >
      <div className="flex items-center justify-between gap-3 px-4 py-3" onClick={(e) => e.stopPropagation()}>
        <span className="min-w-0 truncate text-sm text-slate-200">
          {page.original_filename} — page {page.page_number}
          <span className="ml-2 text-slate-400">({index + 1} of {pages.length})</span>
        </span>
        <div className="flex shrink-0 items-center gap-1.5">
          <button
            type="button"
            onClick={() => setScale((s) => Math.max(MIN_SCALE, s - 0.25))}
            className="rounded bg-slate-700 px-2.5 py-1 text-sm font-semibold text-white hover:bg-slate-600"
          >
            −
          </button>
          <span className="w-12 text-center text-xs text-slate-300">{Math.round(scale * 100)}%</span>
          <button
            type="button"
            onClick={() => setScale((s) => Math.min(MAX_SCALE, s + 0.25))}
            className="rounded bg-slate-700 px-2.5 py-1 text-sm font-semibold text-white hover:bg-slate-600"
          >
            +
          </button>
          <button
            type="button"
            onClick={() => setScale(1)}
            className="ml-1 rounded bg-slate-700 px-2 py-1 text-xs text-white hover:bg-slate-600"
          >
            Reset
          </button>
          <button
            type="button"
            onClick={onClose}
            className="ml-2 rounded bg-slate-700 px-2 py-1 text-xs text-white hover:bg-slate-600"
          >
            ✕ Close
          </button>
        </div>
      </div>
      <div
        className="relative flex-1 overflow-auto px-6 pb-6"
        onClick={(e) => e.stopPropagation()}
        onWheel={(e) => {
          if (!e.ctrlKey) return;
          e.preventDefault();
          setScale((s) => Math.min(MAX_SCALE, Math.max(MIN_SCALE, s + (e.deltaY < 0 ? 0.25 : -0.25))));
        }}
      >
        {hasPrev && (
          <button
            type="button"
            onClick={() => onIndexChange(index - 1)}
            title="Previous unclassified page"
            className="fixed left-4 top-1/2 z-10 flex h-10 w-10 -translate-y-1/2 items-center justify-center rounded-full bg-slate-700/90 text-lg text-white hover:bg-slate-600"
          >
            ‹
          </button>
        )}
        {hasNext && (
          <button
            type="button"
            onClick={() => onIndexChange(index + 1)}
            title="Next unclassified page"
            className="fixed right-4 top-1/2 z-10 flex h-10 w-10 -translate-y-1/2 items-center justify-center rounded-full bg-slate-700/90 text-lg text-white hover:bg-slate-600"
          >
            ›
          </button>
        )}
        {url ? (
          <img
            src={url}
            alt={`${page.original_filename} — page ${page.page_number}`}
            style={{ transform: `scale(${scale})`, transformOrigin: "top center" }}
            className="mx-auto max-h-[85vh] w-auto max-w-full rounded-lg shadow-2xl"
          />
        ) : (
          <p className="mt-16 text-center text-sm text-slate-400">Loading…</p>
        )}
      </div>
    </div>,
    document.body,
  );
}

function JobDocPreview({
  jobId, docId, pages, updatedAt, readOnly, onPageMenu,
}: {
  jobId: string; docId: string; pages: number; updatedAt?: string;
  readOnly?: boolean;
  /** Opens the Copy-to-another-slot menu scoped to just this one page (see docMenu's own
   *  `pageNumber` field) - 1-indexed, with the click's own position to anchor the menu. */
  onPageMenu?: (pageNumber: number, x: number, y: number) => void;
}) {
  const [urls, setUrls] = useState<string[]>([]);
  const [zoom, setZoom] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    const created: string[] = [];
    (async () => {
      const out: string[] = [];
      for (let p = 1; p <= Math.min(pages, 6); p++) {
        try {
          const u = await jobsApi.jobDocPageUrl(jobId, docId, p, updatedAt);
          created.push(u);
          out.push(u);
        } catch {
          /* skip a missing page */
        }
      }
      if (alive) setUrls(out);
      else created.forEach((u) => URL.revokeObjectURL(u));
    })();
    return () => {
      alive = false;
      created.forEach((u) => URL.revokeObjectURL(u));
    };
    // updatedAt isn't read in the body - it only forces a re-fetch when a same-slot
    // reupload leaves docId/pages unchanged (see DocViewer's identical comment).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId, docId, pages, updatedAt]);

  if (urls.length === 0) return null;
  return (
    <>
      <div className="mt-2 flex flex-wrap gap-2">
        {urls.map((u, i) => (
          <div key={i} className="group relative">
            <button type="button" onClick={() => setZoom(u)} className="block" title={`Page ${i + 1} — click to enlarge`}>
              <img src={u} alt={`page ${i + 1}`} className="h-28 w-auto rounded border border-slate-300 object-cover transition group-hover:brightness-75 hover:ring-2 hover:ring-brand-400 dark:border-slate-700" />
            </button>
            {!readOnly && onPageMenu && (
              // Hidden until the thumbnail is hovered, then a big, obvious circle - the earlier
              // small always-on corner mark was too easy to miss entirely.
              <button
                type="button"
                onClick={(e) => { e.stopPropagation(); onPageMenu(i + 1, e.clientX, e.clientY); }}
                title={`Copy or move page ${i + 1} to another document type`}
                className="absolute right-1 top-1 flex h-7 w-7 items-center justify-center rounded-full bg-slate-900/80 text-base font-bold leading-none text-white opacity-0 shadow-lg transition hover:bg-slate-900 focus-visible:opacity-100 group-hover:opacity-100"
              >
                ⋯
              </button>
            )}
          </div>
        ))}
      </div>
      {zoom && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/70 p-6" onClick={() => setZoom(null)}>
          <img src={zoom} alt="document page" className="max-h-[90vh] max-w-[90vw] rounded-lg shadow-2xl" />
        </div>
      )}
    </>
  );
}

const IMAGE_EXTENSIONS = [".jpg", ".jpeg", ".png", ".gif", ".webp"];

/** A Supporting Document's own file, previewed the same way Prealert now previews Document
 *  Capture's images - only for actual image files, since a PDF (the common case here) has no
 *  simple single-image thumbnail the way an OCR'd page does. Every other file type stays the
 *  plain click-to-open link this replaces, via isImageFile below. */
function SupportingDocFileThumb({
  jobId, docId, storedAs, name,
}: { jobId: string; docId: string; storedAs: string; name: string }) {
  const [url, setUrl] = useState<string | null>(null);
  const [zoom, setZoom] = useState(false);

  useEffect(() => {
    let alive = true;
    let created: string | null = null;
    (async () => {
      try {
        const u = await jobsApi.supportingDocumentFileUrl(jobId, docId, storedAs);
        created = u;
        if (alive) setUrl(u);
        else URL.revokeObjectURL(u);
      } catch {
        /* falls back to nothing - the plain link elsewhere still works */
      }
    })();
    return () => {
      alive = false;
      if (created) URL.revokeObjectURL(created);
    };
  }, [jobId, docId, storedAs]);

  if (!url) return <span className="text-xs text-slate-400">{name}…</span>;
  return (
    <>
      <button type="button" onClick={() => setZoom(true)} className="block" title={`${name} — click to enlarge`}>
        <img src={url} alt={name} className="h-20 w-auto rounded border border-slate-300 object-cover hover:ring-2 hover:ring-brand-400 dark:border-slate-700" />
      </button>
      {zoom && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/70 p-6" onClick={() => setZoom(false)}>
          <img src={url} alt={name} className="max-h-[90vh] max-w-[90vw] rounded-lg shadow-2xl" />
        </div>
      )}
    </>
  );
}


/** "All error codes": every ERP error code with its number and meaning, grouped by where the
 *  problem is (the hundreds) - so a code on the job can be understood without asking anyone.
 *  Loaded only when opened. */
function ErpErrorCodeList() {
  const [open, setOpen] = useState(false);
  const [data, setData] = useState<Awaited<ReturnType<typeof jobsApi.getErpErrorCodes>> | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!open || data) return;
    jobsApi.getErpErrorCodes().then(setData).catch(() => setFailed(true));
  }, [open, data]);
  return (
    <div className="mb-4 text-xs">
      <button type="button" className="font-medium text-brand-600 hover:underline" onClick={() => setOpen((v) => !v)}>
        {open ? "Hide error codes" : "All error codes"}
      </button>
      {open && (
        <div className="mt-2 rounded-lg border border-slate-200 bg-white p-3">
          {failed && <p className="text-rose-600">Could not load the error codes.</p>}
          {!data && !failed && <p className="text-slate-500">Loading...</p>}
          {data?.groups.map((g) => {
            const codes = data.codes.filter((c) => Math.floor(c.number / 100) * 100 === g.number);
            if (!codes.length) return null;
            return (
              <div key={g.number} className="mb-2 last:mb-0">
                <p className="font-semibold text-slate-700">{g.number === 900 ? "900" : `${g.number / 100}xx`} - {g.label}</p>
                <ul className="mt-1 space-y-0.5">
                  {codes.map((c) => (
                    <li key={c.code} className="flex gap-2 text-slate-600">
                      <span className="w-8 shrink-0 font-mono font-semibold text-slate-800">{c.number}</span>
                      <span className="font-medium text-slate-700">{c.label}</span>
                      <span className="text-slate-500">- {c.fix}</span>
                    </li>
                  ))}
                </ul>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
