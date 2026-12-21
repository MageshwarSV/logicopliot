import { useEffect, useMemo, useState } from "react";
import axios from "axios";
import * as jobsApi from "../../api/jobs";
import { getMasterList, type MasterEntry } from "../../api/erpRules";
import type { JobFieldValue } from "../../types/jobs";
import { Button } from "../../components/ui/Button";
import { Input, Select } from "../../components/ui/Input";
import { DataTable } from "../../components/ui/DataTable";
import { Box, Globe, Layers, Share2, Trash2 } from "lucide-react";
import { BulkHint, BulkModal, perInvoice, useBulkScope, type BulkInvoice } from "./BulkUpdateParts";

/** The product line's country of origin box (CountryOfOriginCode / "Country of Origin Code"),
 *  found by the field's own name - its screen name can be anything ("Country"). */
export function findCountryField(cells: JobFieldValue[]): JobFieldValue | undefined {
  const norm = (x: string) => x.toLowerCase().replace(/[_\s]+/g, "");
  return cells.find((fv) => norm(fv.label_name ?? "") === "countryoforigincode");
}

function shown(fv: JobFieldValue): string {
  return (fv.corrected_value ?? fv.value ?? fv.extracted_value ?? "").trim();
}

interface Props {
  open: boolean;
  onClose: () => void;
  /** Every invoice of the job, with its product lines. */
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

interface CountryGroup {
  code: string;
  ids: string[];
}

interface RangeRow {
  id: string;
  /** The invoice this range is on - only asked when the update reaches all invoices. */
  inv: string;
  from: string;
  to: string;
  code: string;
}

function newRangeRow(from = "", inv = ""): RangeRow {
  return { id: Math.random().toString(36).slice(2), inv, from, to: "", code: "" };
}

/** Apply Country - set the country of origin of all products, of product number ranges, or
 *  change each country in use to another, at once. The same three ways as Apply CTH; the
 *  country is picked from the ERP's own country list (the list the card's Country box offers),
 *  so only a code the ERP knows is saved. Each change is an ordinary correction of that box. */
export function ApplyCountryModal({ open, onClose, invoices, defaultScope, onApplied, jobRef, jobId }: Props) {
  const [mode, setMode] = useState<"all" | "range" | "byCountry">("all");
  const [allValue, setAllValue] = useState("");
  const [ranges, setRanges] = useState<RangeRow[]>([newRangeRow()]);
  const [changeTo, setChangeTo] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);
  const [countries, setCountries] = useState<MasterEntry[] | null>(null);

  // The product Country box's own list: country NAMES where its ERP columns take names (eRoyal,
  // 5WAY - erp_master "country_name"), else the 2-letter codes.
  const listKind = useMemo(() => {
    for (const inv of invoices) {
      for (const l of inv.lines) {
        const fv = findCountryField(l.cells);
        if (fv) return fv.erp_master === "country_name" ? "country_name" : "country";
      }
    }
    return "country";
  }, [invoices]);
  useEffect(() => {
    if (!open) return;
    getMasterList(listKind).then(setCountries).catch(() => setCountries([]));
  }, [open, listKind]);
  const nameOf = useMemo(() => new Map((countries ?? []).map((c) => [c.code, c.name])), [countries]);
  const label = (code: string) => (nameOf.get(code) ? `${code} - ${nameOf.get(code)}` : code);

  const { scope, setScope, inScope, options, rangeNeedsInvoice } = useBulkScope(open, invoices, defaultScope);
  const numbered = useMemo(
    () => inScope.flatMap((inv) => inv.lines.flatMap((l) => {
      const fv = findCountryField(l.cells);
      return fv ? [{ inv: inv.id, invLabel: inv.label, n: l.n, fv }] : [];
    })),
    [inScope],
  );
  const labelOf = new Map(numbered.map((x) => [x.fv.id, x.invLabel]));
  const boxes = useMemo(() => numbered.map((r) => r.fv), [numbered]);
  const groups = useMemo(() => {
    const by = new Map<string, string[]>();
    for (const fv of boxes) {
      const k = shown(fv);
      by.set(k, [...(by.get(k) ?? []), fv.id]);
    }
    return [...by.entries()]
      .map(([code, ids]): CountryGroup => ({ code, ids }))
      .sort((a, b) => b.ids.length - a.ids.length || a.code.localeCompare(b.code));
  }, [boxes]);

  function reset() {
    setMode("all");
    setAllValue("");
    setRanges([newRangeRow()]);
    setChangeTo({});
    setError(null);
    setSuccessMsg(null);
  }
  function handleClose() {
    if (saving) return;
    reset();
    onClose();
  }

  async function runApply(updates: { id: string; value: string }[]) {
    setSaving(true);
    setError(null);
    setSuccessMsg(null);
    let done = 0;
    try {
      done = await jobsApi.correctFieldValues(jobId, updates);
      if (done) await onApplied();
      setChangeTo({});
      setSuccessMsg(`Country changed on ${done} product${done === 1 ? "" : "s"}${perInvoice(updates.map((u) => labelOf.get(u.id) ?? ""))}.`);
    } catch (err) {
      const detail = axios.isAxiosError(err) ? (err.response?.data?.detail as string | undefined) : undefined;
      setError(`${detail ?? "Could not change the country."}${done ? ` ${done} product(s) were already changed.` : ""}`);
      if (done) await onApplied();
    } finally {
      setSaving(false);
    }
  }

  async function applyAll() {
    const value = allValue.trim();
    if (!value) {
      setError("Pick a country first.");
      return;
    }
    const updates = boxes.filter((fv) => shown(fv) !== value).map((fv) => ({ id: fv.id, value }));
    if (!updates.length) {
      setError(boxes.length ? `Every product already has ${label(value)}.` : "No product on this document has a country box.");
      return;
    }
    await runApply(updates);
  }

  function updateRange(id: string, patch: Partial<RangeRow>) {
    setRanges((arr) => arr.map((r) => (r.id === id ? { ...r, ...patch } : r)));
  }
  function addRange() {
    setRanges((arr) => {
      const last = arr[arr.length - 1];
      const lastTo = Number(last?.to);
      return [...arr, newRangeRow(last?.to.trim() && Number.isFinite(lastTo) ? String(lastTo + 1) : "", last?.inv ?? "")];
    });
  }

  async function applyRanges() {
    const parsed: { inv: string; from: number; to: number; code: string }[] = [];
    for (let i = 0; i < ranges.length; i++) {
      const r = ranges[i];
      if (!r.from.trim() && !r.to.trim() && !r.code) continue;
      const inv = rangeNeedsInvoice ? r.inv : scope === "all" ? invoices[0]?.id ?? "" : scope;
      if (!inv) {
        setError(`Line ${i + 1}: pick the invoice.`);
        return;
      }
      const from = Number(r.from);
      const to = Number(r.to);
      if (!r.from.trim() || !r.to.trim() || !r.code) {
        setError(`Line ${i + 1}: fill in From, To and Country, or remove the line.`);
        return;
      }
      if (!Number.isInteger(from) || !Number.isInteger(to) || from < 1 || from > to) {
        setError(`Line ${i + 1}: From and To are product numbers, From not greater than To.`);
        return;
      }
      parsed.push({ inv, from, to, code: r.code });
    }
    if (!parsed.length) {
      setError("Add at least one range.");
      return;
    }
    const sorted = [...parsed].sort((a, b) => a.inv.localeCompare(b.inv) || a.from - b.from);
    for (let i = 1; i < sorted.length; i++) {
      if (sorted[i].inv === sorted[i - 1].inv && sorted[i].from <= sorted[i - 1].to) {
        setError(`Ranges overlap: ${sorted[i - 1].from}-${sorted[i - 1].to} and ${sorted[i].from}-${sorted[i].to}.`);
        return;
      }
    }
    const updates: { id: string; value: string }[] = [];
    for (const p of numbered) {
      const hit = parsed.find((r) => r.inv === p.inv && p.n >= r.from && p.n <= r.to);
      if (hit && shown(p.fv) !== hit.code) updates.push({ id: p.fv.id, value: hit.code });
    }
    if (!updates.length) {
      setError("No product in these ranges needs a change.");
      return;
    }
    await runApply(updates);
  }

  async function applySelected() {
    const updates: { id: string; value: string }[] = [];
    for (const g of groups) {
      const value = (changeTo[g.code] ?? "").trim();
      if (!value || value === g.code) continue;
      for (const id of g.ids) updates.push({ id, value });
    }
    if (!updates.length) {
      setError("Pick a new country beside at least one country.");
      return;
    }
    await runApply(updates);
  }

  const pending = groups.reduce((n, g) => {
    const v = (changeTo[g.code] ?? "").trim();
    return v && v !== g.code ? n + g.ids.length : n;
  }, 0);

  const countrySelect = (id: string, lbl: string, value: string, onPick: (code: string) => void, blank = "Pick a country") => (
    <Select label={lbl} id={id} value={value} onChange={(e) => onPick(e.target.value)} disabled={!countries}>
      <option value="">{countries ? blank : "Loading countries…"}</option>
      {(countries ?? []).map((c) => (
        <option key={c.code} value={c.code}>
          {c.code} - {c.name}
        </option>
      ))}
    </Select>
  );

  const n = boxes.length;
  const panel = {
    all: { icon: <Box className="h-5 w-5" />, title: "Apply for All Products", text: `Set one country for all ${n} products${inScope.length > 1 ? ` of ${inScope.length} invoices` : " in this invoice"}.` },
    range: { icon: <Layers className="h-5 w-5" />, title: "Apply by Selection (Range)", text: "Give product number ranges their own country - e.g. 1-10 one country, 11-20 another." },
    byCountry: { icon: <Share2 className="h-5 w-5" />, title: "Change by Country", text: "Each country in this document with its product count - pick a new one beside any of them." },
  }[mode];

  return (
    <BulkModal
      open={open}
      onClose={handleClose}
      icon={<Globe className="h-6 w-6" />}
      title="Apply Country"
      subtitle="Update the country of origin for products in this document."
      jobRef={jobRef}
      total={n}
      scopeOptions={options}
      scope={scope}
      onScope={(v) => { setError(null); setSuccessMsg(null); setChangeTo({}); setScope(v); }}
      tabs={[
        { key: "all", label: "All Products", icon: <Box className="h-4 w-4" /> },
        { key: "range", label: "By Selection (Range)", icon: <Layers className="h-4 w-4" /> },
        { key: "byCountry", label: "By Country", icon: <Share2 className="h-4 w-4" /> },
      ]}
      tab={mode}
      onTab={(k) => { setError(null); setSuccessMsg(null); setMode(k); }}
      panelIcon={panel.icon}
      panelTitle={panel.title}
      panelText={panel.text}
      error={error}
      success={successMsg}
      applyLabel={mode === "byCountry" && pending ? `Apply Country to ${pending}` : "Apply Country"}
      onApply={() => void (mode === "all" ? applyAll() : mode === "range" ? applyRanges() : applySelected())}
      applying={saving}
      applyDisabled={mode === "byCountry" && !pending}
    >
      {mode === "all" && countrySelect("cty-all", "Country of Origin *", allValue, setAllValue)}

      {mode === "range" && (
        <div className="flex flex-col gap-3">
          <BulkHint>
            From / To is the product's number - the same as on its "Product N" card. Ranges can't
            touch: use 1-10 then 11-20.
          </BulkHint>
          {ranges.map((r) => (
            <div key={r.id} className={`grid grid-cols-1 items-end gap-2 ${rangeNeedsInvoice ? "sm:grid-cols-[3fr_1fr_1fr_3fr_auto]" : "sm:grid-cols-[1fr_1fr_3fr_auto]"}`}>
              {rangeNeedsInvoice && (
                <Select label="Invoice" id={`cty-inv-${r.id}`} value={r.inv} onChange={(e) => updateRange(r.id, { inv: e.target.value })}>
                  <option value="">Pick invoice</option>
                  {invoices.map((i) => <option key={i.id} value={i.id}>{i.label}</option>)}
                </Select>
              )}
              <Input label="From" id={`cty-from-${r.id}`} type="number" min={1} value={r.from}
                onChange={(e) => updateRange(r.id, { from: e.target.value })} placeholder="1" />
              <Input label="To" id={`cty-to-${r.id}`} type="number" min={1} value={r.to}
                onChange={(e) => updateRange(r.id, { to: e.target.value })} placeholder="10" />
              {countrySelect(`cty-code-${r.id}`, "Country", r.code, (code) => updateRange(r.id, { code }))}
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

      {mode === "byCountry" && (
        <DataTable<CountryGroup>
          rows={groups}
          keyFor={(g) => g.code || "(none)"}
          emptyMessage="No product on this document has a country box."
          columns={[
            {
              header: "Country in this document",
              render: (g) => (g.code ? label(g.code) : <span className="text-slate-400">No country yet</span>),
            },
            { header: "Products", render: (g) => g.ids.length },
            {
              header: "Change to",
              render: (g) => countrySelect(`cty-to-${g.code || "none"}`, "New country", changeTo[g.code] ?? "",
                (code) => setChangeTo((m) => ({ ...m, [g.code]: code })), "keep as it is"),
            },
          ]}
        />
      )}
    </BulkModal>
  );
}
