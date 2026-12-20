import { useMemo, useState, type ReactNode } from "react";
import axios from "axios";
import { Box, Layers, Share2, Trash2 } from "lucide-react";
import * as jobsApi from "../../api/jobs";
import type { JobFieldValue } from "../../types/jobs";
import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import { DataTable } from "../../components/ui/DataTable";
import { BulkHint, BulkModal } from "./BulkUpdateParts";

interface RangeRow {
  id: string;
  from: string;
  to: string;
  value: string;
}
function newRangeRow(from = ""): RangeRow {
  return { id: Math.random().toString(36).slice(2), from, to: "", value: "" };
}
const shown = (fv: JobFieldValue) => (fv.corrected_value ?? fv.value ?? fv.extracted_value ?? "").trim();

/** Bulk update of ONE per-product-line field typed by the operator (e.g. IGST Levy Sr No,
 *  ITEMS column AE): the same three tabs as Apply CTH - one value on every product, product
 *  number ranges, or change each value in use to another. Each change is an ordinary correction
 *  of that product's box, the same save the Product Table cell and Additional Details make. */
export function ApplyLineFieldModal({ open, onClose, fieldName, icon, boxes, onApplied, jobRef, placeholder }: {
  open: boolean;
  onClose: () => void;
  /** The field's screen name ("IGST Levy Sr No"). */
  fieldName: string;
  icon: ReactNode;
  /** The field's box on each product line, by product number. */
  boxes: Map<number, JobFieldValue>;
  onApplied: () => Promise<void>;
  jobRef?: string;
  placeholder?: string;
}) {
  const [mode, setMode] = useState<"all" | "range" | "byValue">("all");
  const [allValue, setAllValue] = useState("");
  const [ranges, setRanges] = useState<RangeRow[]>([newRangeRow()]);
  const [changeTo, setChangeTo] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const numbered = useMemo(() => [...boxes.entries()].sort(([a], [b]) => a - b).map(([n, fv]) => ({ n, fv })), [boxes]);
  const groups = useMemo(() => {
    const by = new Map<string, string[]>();
    for (const { fv } of numbered) by.set(shown(fv), [...(by.get(shown(fv)) ?? []), fv.id]);
    return [...by.entries()]
      .map(([value, ids]) => ({ value, ids }))
      .sort((a, b) => b.ids.length - a.ids.length || a.value.localeCompare(b.value));
  }, [numbered]);
  const pending = groups.reduce((n, g) => {
    const v = (changeTo[g.value] ?? "").trim();
    return v && v !== g.value ? n + g.ids.length : n;
  }, 0);

  function handleClose() {
    if (saving) return;
    setMode("all");
    setAllValue("");
    setRanges([newRangeRow()]);
    setChangeTo({});
    setError(null);
    setSuccessMsg(null);
    onClose();
  }

  async function runApply(updates: { id: string; value: string }[]) {
    setSaving(true);
    setError(null);
    setSuccessMsg(null);
    let done = 0;
    try {
      for (const u of updates) {
        await jobsApi.correctFieldValue(u.id, u.value);
        done += 1;
      }
      await onApplied();
      setChangeTo({});
      setSuccessMsg(`${fieldName} changed on ${done} product${done === 1 ? "" : "s"}.`);
    } catch (err) {
      const detail = axios.isAxiosError(err) ? (err.response?.data?.detail as string | undefined) : undefined;
      setError(`${detail ?? `Could not change ${fieldName}.`}${done ? ` ${done} product(s) were already changed.` : ""}`);
      if (done) await onApplied();
    } finally {
      setSaving(false);
    }
  }

  async function applyAll() {
    const value = allValue.trim();
    if (!value) return setError(`Enter ${fieldName} first.`);
    const updates = numbered.filter(({ fv }) => shown(fv) !== value).map(({ fv }) => ({ id: fv.id, value }));
    if (!updates.length) return setError(numbered.length ? `Every product already has ${value}.` : `No product on this document has a ${fieldName} box.`);
    await runApply(updates);
  }

  function updateRange(id: string, patch: Partial<RangeRow>) {
    setRanges((arr) => arr.map((r) => (r.id === id ? { ...r, ...patch } : r)));
  }
  function addRange() {
    setRanges((arr) => {
      const lastTo = Number(arr[arr.length - 1]?.to);
      return [...arr, newRangeRow(arr[arr.length - 1]?.to.trim() && Number.isFinite(lastTo) ? String(lastTo + 1) : "")];
    });
  }
  async function applyRanges() {
    const parsed: { from: number; to: number; value: string }[] = [];
    for (let i = 0; i < ranges.length; i++) {
      const r = ranges[i];
      if (!r.from.trim() && !r.to.trim() && !r.value.trim()) continue;
      const from = Number(r.from);
      const to = Number(r.to);
      if (!r.from.trim() || !r.to.trim() || !r.value.trim()) return setError(`Line ${i + 1}: fill in From, To and ${fieldName}, or remove the line.`);
      if (!Number.isInteger(from) || !Number.isInteger(to) || from < 1 || from > to) return setError(`Line ${i + 1}: From and To are product numbers, From not greater than To.`);
      parsed.push({ from, to, value: r.value.trim() });
    }
    if (!parsed.length) return setError("Add at least one range.");
    const sorted = [...parsed].sort((a, b) => a.from - b.from);
    for (let i = 1; i < sorted.length; i++) {
      if (sorted[i].from <= sorted[i - 1].to) return setError(`Ranges overlap: ${sorted[i - 1].from}-${sorted[i - 1].to} and ${sorted[i].from}-${sorted[i].to}.`);
    }
    const updates: { id: string; value: string }[] = [];
    for (const { n, fv } of numbered) {
      const hit = parsed.find((r) => n >= r.from && n <= r.to);
      if (hit && shown(fv) !== hit.value) updates.push({ id: fv.id, value: hit.value });
    }
    if (!updates.length) return setError("No product in these ranges needs a change.");
    await runApply(updates);
  }
  async function applyByValue() {
    const updates: { id: string; value: string }[] = [];
    for (const g of groups) {
      const value = (changeTo[g.value] ?? "").trim();
      if (!value || value === g.value) continue;
      for (const id of g.ids) updates.push({ id, value });
    }
    if (!updates.length) return setError(`Type a new ${fieldName} beside at least one.`);
    await runApply(updates);
  }

  const n = numbered.length;
  const panel = {
    all: { icon: <Box className="h-5 w-5" />, title: "Apply for All Products", text: `Set one ${fieldName} for all ${n} products in this document.` },
    range: { icon: <Layers className="h-5 w-5" />, title: "Apply by Selection (Range)", text: `Give product number ranges their own ${fieldName} - e.g. 1-10 one value, 11-20 another.` },
    byValue: { icon: <Share2 className="h-5 w-5" />, title: `Change by Existing ${fieldName}`, text: `Each ${fieldName} in this document with its product count - type a new one beside any of them.` },
  }[mode];

  return (
    <BulkModal
      open={open}
      onClose={handleClose}
      icon={icon}
      title={`Apply ${fieldName}`}
      subtitle={`Update the ${fieldName} for products in this document.`}
      jobRef={jobRef}
      total={n}
      tabs={[
        { key: "all", label: "All Products", icon: <Box className="h-4 w-4" /> },
        { key: "range", label: "By Selection (Range)", icon: <Layers className="h-4 w-4" /> },
        { key: "byValue", label: `By Existing ${fieldName}`, icon: <Share2 className="h-4 w-4" /> },
      ]}
      tab={mode}
      onTab={(k) => { setError(null); setSuccessMsg(null); setMode(k); }}
      panelIcon={panel.icon}
      panelTitle={panel.title}
      panelText={panel.text}
      error={error}
      success={successMsg}
      applyLabel={mode === "byValue" && pending ? `Apply to ${pending}` : `Apply ${fieldName}`}
      onApply={() => void (mode === "all" ? applyAll() : mode === "range" ? applyRanges() : applyByValue())}
      applying={saving}
      applyDisabled={mode === "byValue" && !pending}
    >
      {mode === "all" && (
        <Input label={`${fieldName} *`} value={allValue} onChange={(e) => setAllValue(e.target.value)} placeholder={placeholder} autoFocus />
      )}
      {mode === "range" && (
        <div className="flex flex-col gap-3">
          <BulkHint>
            From / To is the product's number - the same as on its "Product N" card. Ranges can't
            touch: use 1-10 then 11-20.
          </BulkHint>
          {ranges.map((r) => (
            <div key={r.id} className="grid grid-cols-1 items-end gap-2 sm:grid-cols-[1fr_1fr_3fr_auto]">
              <Input label="From" id={`lf-from-${r.id}`} type="number" min={1} value={r.from}
                onChange={(e) => updateRange(r.id, { from: e.target.value })} placeholder="1" />
              <Input label="To" id={`lf-to-${r.id}`} type="number" min={1} value={r.to}
                onChange={(e) => updateRange(r.id, { to: e.target.value })} placeholder="10" />
              <Input label={fieldName} id={`lf-val-${r.id}`} value={r.value}
                onChange={(e) => updateRange(r.id, { value: e.target.value })} placeholder={placeholder} />
              <button type="button" disabled={ranges.length === 1} title="Remove this range"
                onClick={() => setRanges((arr) => arr.filter((x) => x.id !== r.id))}
                className="mb-1 rounded-lg p-2 text-slate-400 hover:bg-rose-50 hover:text-rose-600 disabled:opacity-30">
                <Trash2 className="h-4 w-4" />
              </button>
            </div>
          ))}
          <Button variant="secondary" size="sm" onClick={addRange} className="self-start">+ Add range</Button>
        </div>
      )}
      {mode === "byValue" && (
        <DataTable<{ value: string; ids: string[] }>
          rows={groups}
          keyFor={(g) => g.value || "(none)"}
          emptyMessage={`No product on this document has a ${fieldName} box.`}
          columns={[
            { header: `${fieldName} in this document`, render: (g) => g.value || <span className="text-slate-400">Not filled yet</span> },
            { header: "Products", render: (g) => g.ids.length },
            {
              header: "Change to",
              render: (g) => (
                <Input label={`New ${fieldName}`} id={`lf-to-${g.value || "none"}`} value={changeTo[g.value] ?? ""}
                  placeholder="leave blank to keep" onChange={(e) => setChangeTo((m) => ({ ...m, [g.value]: e.target.value }))} />
              ),
            },
          ]}
        />
      )}
    </BulkModal>
  );
}
