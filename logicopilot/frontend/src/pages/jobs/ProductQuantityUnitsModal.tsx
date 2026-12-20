import { useMemo, useState } from "react";
import axios from "axios";
import * as jobsApi from "../../api/jobs";
import type { JobFieldValue } from "../../types/jobs";
import { Box, Layers, Ruler, Share2, Trash2 } from "lucide-react";
import { BulkHint, BulkModal, perInvoice, useBulkScope, type BulkInvoice } from "./BulkUpdateParts";
import { DataTable } from "../../components/ui/DataTable";
import { Button } from "../../components/ui/Button";
import { Input, Select } from "../../components/ui/Input";

// Bulk-set a per-row "unit" field (PCS/BOX/KG/...) across some or all of a document's product
// lines in one go, instead of typing it 36 times. Reuses correctFieldValue - the exact same
// PATCH every other per-row edit in this screen already goes through - rather than a new bulk
// endpoint, so there is nothing new for the backend to learn about a "bulk" operation at all.
//
// Which field is "the unit" is found by label pattern, not a hardcoded exact string - label
// wording is set per tenant/template (this one happens to call it "product quantity type";
// another customer's could read "UOM" or "Unit of Measure"), and the same patterns already
// exist in jobs.py's own _row_read_looks_broken for exactly this reason.
const UNIT_FIELD_PATTERN = /quantity.?type|unit.?of.?measure|\buom\b|quantity.?unit/i;

function findUnitField(cells: JobFieldValue[]): JobFieldValue | undefined {
  return cells.find((fv) => UNIT_FIELD_PATTERN.test(fv.label_name));
}

interface RangeRow {
  id: string;
  /** The invoice this range is on - only asked when the update reaches all invoices. */
  inv: string;
  from: string;
  to: string;
  unit: string;
}

function newRangeRow(): RangeRow {
  return { id: Math.random().toString(36).slice(2), inv: "", from: "", to: "", unit: "" };
}

interface Props {
  open: boolean;
  onClose: () => void;
  /** Every invoice of the job, with its product lines (each line's own values in `cells`). */
  invoices: BulkInvoice[];
  /** "all" (default) or the invoice to start on. */
  defaultScope?: string;
  /** Parent's own full-job refetch, called once after a successful apply. */
  onApplied: () => Promise<void>;
  /** The job's number, shown as the document line. */
  jobRef?: string;
  /** The job's id - every change is saved in one request (correctFieldValues). */
  jobId: string;
}

export function ProductQuantityUnitsModal({ open, onClose, invoices, defaultScope, onApplied, jobRef, jobId }: Props) {
  const [mode, setMode] = useState<"all" | "selected" | "byUnit">("all");
  // By Existing Unit: each unit on this document -> the unit it should become.
  const [changeTo, setChangeTo] = useState<Record<string, string>>({});
  const [allValue, setAllValue] = useState("");
  const [ranges, setRanges] = useState<RangeRow[]>([newRangeRow()]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const { scope, setScope, inScope, options, rangeNeedsInvoice } = useBulkScope(open, invoices, defaultScope);
  // Every product line the update reaches: [invoice, product number, its values].
  const scopedRows = useMemo(
    () => inScope.flatMap((inv) => inv.lines.map((l) => ({ inv: inv.id, invLabel: inv.label, n: l.n, cells: l.cells }))),
    [inScope],
  );
  const allCells = useMemo(() => invoices.flatMap((i) => i.lines.map((l) => l.cells)), [invoices]);
  const labelOf = useMemo(() => {
    const m = new Map<string, string>();
    for (const r of scopedRows) { const fv = findUnitField(r.cells); if (fv) m.set(fv.id, r.invLabel); }
    return m;
  }, [scopedRows]);
  const spread = (ids: { id: string }[]) => perInvoice(ids.map((u) => labelOf.get(u.id) ?? ""));
  const unitFieldLabel = useMemo(() => {
    for (const cells of allCells) {
      const fv = findUnitField(cells);
      if (fv) return fv.display_label?.trim() || fv.label_name;
    }
    return null;
  }, [allCells]);
  // How many products are actually on this document - shown so the operator knows the total
  // before picking a range (e.g. whether "1-10, 11-20" already covers everything, or there is
  // a 21st product still left out).
  const totalProducts = scopedRows.length;

  function reset() {
    setMode("all");
    setChangeTo({});
    setAllValue("");
    setRanges([newRangeRow()]);
    setError(null);
    setSuccessMsg(null);
  }
  function handleClose() {
    if (saving) return;
    reset();
    onClose();
  }

  function updateRange(id: string, patch: Partial<RangeRow>) {
    setRanges((arr) => arr.map((r) => (r.id === id ? { ...r, ...patch } : r)));
  }
  function removeRange(id: string) {
    setRanges((arr) => (arr.length > 1 ? arr.filter((r) => r.id !== id) : arr));
  }
  function addRange() {
    setRanges((arr) => {
      // Picks up right where the LAST row's own To Count left off - e.g. a row already
      // reading 1-10 gets a fresh row starting at 11, instead of an empty box the operator
      // has to work out and retype by hand every time. Only when that last row actually has
      // a valid To Count of its own; a wholly blank or non-numeric last row leaves the new
      // row's From Count blank too, same as before.
      const last = arr[arr.length - 1];
      const lastTo = last ? Number(last.to) : NaN;
      const nextFrom = last && last.to.trim() !== "" && Number.isFinite(lastTo) ? String(lastTo + 1) : "";
      return [...arr, { ...newRangeRow(), from: nextFrom, inv: last?.inv ?? "" }];
    });
  }

  async function runApply(updates: { id: string; value: string }[], summary: string) {
    setSaving(true);
    setError(null);
    setSuccessMsg(null);
    try {
      await jobsApi.correctFieldValues(jobId, updates);
      await onApplied();
      setSuccessMsg(summary);
    } catch (err) {
      setError(
        axios.isAxiosError(err)
          ? (err.response?.data?.detail as string | undefined) ?? "Could not apply the unit to every product."
          : "Could not apply the unit to every product.",
      );
    } finally {
      setSaving(false);
    }
  }

  async function applyAll() {
    const value = allValue.trim();
    if (!value) {
      setError("Enter a unit first.");
      return;
    }
    const updates = scopedRows
      .map((r) => findUnitField(r.cells))
      .filter((fv): fv is JobFieldValue => !!fv)
      .map((fv) => ({ id: fv.id, value }));
    if (!updates.length) {
      setError("No product rows have a quantity-unit field on this document.");
      return;
    }
    await runApply(updates, `Applied "${value}" to ${updates.length} product${updates.length === 1 ? "" : "s"}${spread(updates)}.`);
  }

  function validateRanges(): { inv: string; from: number; to: number; unit: string }[] | null {
    const parsed: { inv: string; from: number; to: number; unit: string }[] = [];
    for (let i = 0; i < ranges.length; i++) {
      const r = ranges[i];
      if (!r.from.trim() && !r.to.trim() && !r.unit.trim()) continue; // a wholly untouched extra row is just ignored
      const inv = rangeNeedsInvoice ? r.inv : scope === "all" ? invoices[0]?.id ?? "" : scope;
      if (!inv) {
        setError(`Row ${i + 1}: pick the invoice.`);
        return null;
      }
      if (!r.from.trim() || !r.to.trim() || !r.unit.trim()) {
        setError(`Row ${i + 1}: fill in From Count, To Count and Unit, or remove the row.`);
        return null;
      }
      const from = Number(r.from);
      const to = Number(r.to);
      if (!Number.isFinite(from) || !Number.isFinite(to)) {
        setError(`Row ${i + 1}: From Count and To Count must be numbers.`);
        return null;
      }
      if (from > to) {
        setError(`Row ${i + 1}: From Count must not be greater than To Count.`);
        return null;
      }
      parsed.push({ inv, from, to, unit: r.unit.trim() });
    }
    if (!parsed.length) {
      setError("Add at least one range.");
      return null;
    }
    const sorted = [...parsed].sort((a, b) => a.inv.localeCompare(b.inv) || a.from - b.from);
    for (let i = 1; i < sorted.length; i++) {
      // Both ends inclusive (1-10 means products 1 through 10, 10 products) - so the next
      // range has to start strictly after this one ends, e.g. 11-20 right after 1-10. A
      // touching boundary (1-10 then 10-20) is treated as a real overlap, not allowed - "10"
      // would otherwise match two rows at once with no way to say which one wins.
      if (sorted[i].inv === sorted[i - 1].inv && sorted[i].from <= sorted[i - 1].to) {
        setError(
          `Ranges overlap: ${sorted[i - 1].from}-${sorted[i - 1].to} and ${sorted[i].from}-${sorted[i].to}.`,
        );
        return null;
      }
    }
    return parsed;
  }

  async function applySelected() {
    const parsed = validateRanges();
    if (!parsed) return;
    const updates: { id: string; value: string }[] = [];
    // "Count" is the product's own position - the same number shown as "Product N" on its
    // card (FieldMark.row_index) - not its Item Quantity value. Confirmed live: a 144-line
    // invoice with real quantities in the thousands matched nothing when this used to read
    // the quantity value instead.
    for (const row of scopedRows) {
      const unitFv = findUnitField(row.cells);
      if (!unitFv) continue;
      const match = parsed.find((r) => r.inv === row.inv && row.n >= r.from && row.n <= r.to);
      if (!match) continue;
      updates.push({ id: unitFv.id, value: match.unit });
    }
    if (!updates.length) {
      setError("No product's position falls inside any of these ranges - nothing to apply.");
      return;
    }
    await runApply(
      updates,
      `Applied a unit to ${updates.length} product${updates.length === 1 ? "" : "s"} matching a range${spread(updates)}.`,
    );
  }

  // The unit field's own list of choices, when the template gives one ("PCS: Pieces" or "PCS").
  const unitOptions = useMemo(() => {
    for (const cells of allCells) {
      const fv = findUnitField(cells);
      if (fv?.fixed_options?.length) {
        return fv.fixed_options.map((o) => {
          const k = o.indexOf(":");
          return k === -1 ? { value: o.trim(), label: o.trim() } : { value: o.slice(0, k).trim(), label: `${o.slice(0, k).trim()} - ${o.slice(k + 1).trim()}` };
        });
      }
    }
    return null;
  }, [allCells]);
  const unitBoxes = useMemo(
    () => scopedRows.map((r) => findUnitField(r.cells)).filter((fv): fv is JobFieldValue => !!fv),
    [scopedRows],
  );
  const unitGroups = useMemo(() => {
    const by = new Map<string, string[]>();
    for (const fv of unitBoxes) {
      const k = (fv.value ?? "").trim();
      by.set(k, [...(by.get(k) ?? []), fv.id]);
    }
    return [...by.entries()]
      .map(([unit, ids]) => ({ unit, ids }))
      .sort((a, b) => b.ids.length - a.ids.length || a.unit.localeCompare(b.unit));
  }, [unitBoxes]);
  const pending = unitGroups.reduce((n, g) => {
    const v = (changeTo[g.unit] ?? "").trim();
    return v && v !== g.unit ? n + g.ids.length : n;
  }, 0);
  async function applyByUnit() {
    const updates: { id: string; value: string }[] = [];
    for (const g of unitGroups) {
      const value = (changeTo[g.unit] ?? "").trim();
      if (!value || value === g.unit) continue;
      for (const id of g.ids) updates.push({ id, value });
    }
    if (!updates.length) {
      setError("Give a new unit beside at least one unit.");
      return;
    }
    await runApply(updates, `Unit changed on ${updates.length} product${updates.length === 1 ? "" : "s"}${spread(updates)}.`);
    setChangeTo({});
  }

  const unitInput = (id: string, label: string, value: string, onChange: (v: string) => void, placeholder: string) =>
    unitOptions ? (
      <Select label={label} id={id} value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">{placeholder}</option>
        {unitOptions.map((o) => (
          <option key={o.value} value={o.value}>{o.label}</option>
        ))}
      </Select>
    ) : (
      <Input label={label} id={id} value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} />
    );

  const panel = {
    all: { icon: <Box className="h-5 w-5" />, title: "Apply for All Products", text: `Set one unit for all ${totalProducts} products${inScope.length > 1 ? ` of ${inScope.length} invoices` : " in this invoice"}.` },
    selected: { icon: <Layers className="h-5 w-5" />, title: "Apply by Selection (Range)", text: "Give product number ranges their own unit - e.g. 1-10 get PCS, 11-20 get BOX." },
    byUnit: { icon: <Share2 className="h-5 w-5" />, title: "Change by Existing Unit", text: "Each unit in this document with its product count - give a new one beside any of them." },
  }[mode];

  return (
    <BulkModal
      open={open}
      onClose={handleClose}
      icon={<Ruler className="h-6 w-6" />}
      title="Bulk Update PQU (Unit)"
      subtitle={`Update the ${unitFieldLabel ?? "unit"} for products in this document.`}
      jobRef={jobRef}
      total={totalProducts}
      scopeOptions={options}
      scope={scope}
      onScope={(v) => { setError(null); setSuccessMsg(null); setChangeTo({}); setScope(v); }}
      tabs={[
        { key: "all", label: "All Products", icon: <Box className="h-4 w-4" /> },
        { key: "selected", label: "By Selection (Range)", icon: <Layers className="h-4 w-4" /> },
        { key: "byUnit", label: "By Existing Unit", icon: <Share2 className="h-4 w-4" /> },
      ]}
      tab={mode}
      onTab={(k) => { setError(null); setSuccessMsg(null); setMode(k); }}
      panelIcon={panel.icon}
      panelTitle={panel.title}
      panelText={panel.text}
      error={error}
      success={successMsg}
      applyLabel={mode === "byUnit" && pending ? `Apply Unit to ${pending}` : "Apply Unit"}
      onApply={() => void (mode === "all" ? applyAll() : mode === "selected" ? applySelected() : applyByUnit())}
      applying={saving}
      applyDisabled={mode === "byUnit" && !pending}
    >
      {mode === "all" && unitInput("pqu-all", "Unit (PQU) *", allValue, setAllValue, "Select unit (e.g. PCS)")}

      {mode === "selected" && (
        <div className="flex flex-col gap-3">
          <BulkHint>
            From / To is each product's own number - the same as on its "Product N" card - not its
            Item Quantity. Ranges can't touch: use 1-10 then 11-20, not 1-10 then 10-20.
          </BulkHint>
          {ranges.map((r) => (
            <div key={r.id} className={`grid grid-cols-1 items-end gap-2 ${rangeNeedsInvoice ? "sm:grid-cols-[3fr_1fr_1fr_3fr_auto]" : "sm:grid-cols-[1fr_1fr_3fr_auto]"}`}>
              {rangeNeedsInvoice && (
                <Select label="Invoice" id={`pqu-inv-${r.id}`} value={r.inv} onChange={(e) => updateRange(r.id, { inv: e.target.value })}>
                  <option value="">Pick invoice</option>
                  {invoices.map((i) => <option key={i.id} value={i.id}>{i.label}</option>)}
                </Select>
              )}
              <Input label="From" id={`pqu-from-${r.id}`} type="number" value={r.from}
                onChange={(e) => updateRange(r.id, { from: e.target.value })} placeholder="1" />
              <Input label="To" id={`pqu-to-${r.id}`} type="number" value={r.to}
                onChange={(e) => updateRange(r.id, { to: e.target.value })} placeholder="10" />
              {unitInput(`pqu-unit-${r.id}`, "Unit", r.unit, (unit) => updateRange(r.id, { unit }), "PCS")}
              <button type="button" onClick={() => removeRange(r.id)} disabled={ranges.length === 1} title="Remove this range"
                className="mb-1 rounded-lg p-2 text-slate-400 hover:bg-rose-50 hover:text-rose-600 disabled:opacity-30">
                <Trash2 className="h-4 w-4" />
              </button>
            </div>
          ))}
          <Button variant="secondary" size="sm" onClick={addRange} className="self-start">+ Add range</Button>
        </div>
      )}

      {mode === "byUnit" && (
        <DataTable<{ unit: string; ids: string[] }>
          rows={unitGroups}
          keyFor={(g) => g.unit || "(none)"}
          emptyMessage="No product on this document has a unit box."
          columns={[
            { header: "Unit in this document", render: (g) => g.unit || <span className="text-slate-400">No unit yet</span> },
            { header: "Products", render: (g) => g.ids.length },
            {
              header: "Change to",
              render: (g) => unitInput(`pqu-to-${g.unit || "none"}`, "New unit", changeTo[g.unit] ?? "",
                (v) => setChangeTo((m) => ({ ...m, [g.unit]: v })), "keep as it is"),
            },
          ]}
        />
      )}
    </BulkModal>
  );
}
