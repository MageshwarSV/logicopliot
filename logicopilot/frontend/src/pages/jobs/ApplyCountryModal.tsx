import { useEffect, useMemo, useState } from "react";
import axios from "axios";
import * as jobsApi from "../../api/jobs";
import { getMasterList, type MasterEntry } from "../../api/erpRules";
import type { JobFieldValue } from "../../types/jobs";
import { Modal } from "../../components/ui/Modal";
import { Button } from "../../components/ui/Button";
import { Input, Select } from "../../components/ui/Input";
import { Alert } from "../../components/ui/Alert";
import { DataTable } from "../../components/ui/DataTable";
import { Globe, ListOrdered, Replace } from "lucide-react";
import { BulkChoice, BulkHeader, BulkHint, BulkStep, BulkSuccess } from "./BulkUpdateParts";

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
  /** This document's product lines, [product number, its values] (the product cards' lineRows). */
  lineRows: [number, JobFieldValue[]][];
  /** Parent's own full-job refetch, called once after a successful apply. */
  onApplied: () => Promise<void>;
}

interface CountryGroup {
  code: string;
  ids: string[];
}

interface RangeRow {
  id: string;
  from: string;
  to: string;
  code: string;
}

function newRangeRow(from = ""): RangeRow {
  return { id: Math.random().toString(36).slice(2), from, to: "", code: "" };
}

/** Apply Country - set the country of origin of all products, of product number ranges, or
 *  change each country in use to another, at once. The same three ways as Apply CTH; the
 *  country is picked from the ERP's own country list (the list the card's Country box offers),
 *  so only a code the ERP knows is saved. Each change is an ordinary correction of that box. */
export function ApplyCountryModal({ open, onClose, lineRows, onApplied }: Props) {
  const [mode, setMode] = useState<"choice" | "all" | "range" | "byCountry">("choice");
  const [allValue, setAllValue] = useState("");
  const [ranges, setRanges] = useState<RangeRow[]>([newRangeRow()]);
  const [changeTo, setChangeTo] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);
  const [countries, setCountries] = useState<MasterEntry[] | null>(null);

  useEffect(() => {
    if (!open || countries) return;
    getMasterList("country").then(setCountries).catch(() => setCountries([]));
  }, [open, countries]);
  const nameOf = useMemo(() => new Map((countries ?? []).map((c) => [c.code, c.name])), [countries]);
  const label = (code: string) => (nameOf.get(code) ? `${code} - ${nameOf.get(code)}` : code);

  const numbered = useMemo(
    () => [...lineRows]
      .sort(([a], [b]) => a - b)
      .flatMap(([n, cells]) => {
        const fv = findCountryField(cells);
        return fv ? [{ n, fv }] : [];
      }),
    [lineRows],
  );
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
    setMode("choice");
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
      for (const u of updates) {
        await jobsApi.correctFieldValue(u.id, u.value);
        done += 1;
      }
      if (done) await onApplied();
      setChangeTo({});
      setSuccessMsg(`Country changed on ${done} product${done === 1 ? "" : "s"}.`);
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
      const lastTo = Number(arr[arr.length - 1]?.to);
      return [...arr, newRangeRow(arr[arr.length - 1]?.to.trim() && Number.isFinite(lastTo) ? String(lastTo + 1) : "")];
    });
  }

  async function applyRanges() {
    const parsed: { from: number; to: number; code: string }[] = [];
    for (let i = 0; i < ranges.length; i++) {
      const r = ranges[i];
      if (!r.from.trim() && !r.to.trim() && !r.code) continue;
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
      parsed.push({ from, to, code: r.code });
    }
    if (!parsed.length) {
      setError("Add at least one range.");
      return;
    }
    const sorted = [...parsed].sort((a, b) => a.from - b.from);
    for (let i = 1; i < sorted.length; i++) {
      if (sorted[i].from <= sorted[i - 1].to) {
        setError(`Ranges overlap: ${sorted[i - 1].from}-${sorted[i - 1].to} and ${sorted[i].from}-${sorted[i].to}.`);
        return;
      }
    }
    const updates: { id: string; value: string }[] = [];
    for (const p of numbered) {
      const hit = parsed.find((r) => p.n >= r.from && p.n <= r.to);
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

  return (
    <Modal open={open} onClose={handleClose} title="Apply Country" maxWidth="max-w-2xl">
      <div className="flex flex-col gap-5">
        <BulkHeader icon={<Globe className="h-5 w-5" />} field="Country of origin" count={boxes.length}
          note="Picked from the ERP's own country list." />
        {error && <Alert>{error}</Alert>}
        {successMsg && <BulkSuccess>{successMsg}</BulkSuccess>}

        {mode === "choice" && (
          <div className="grid gap-3 sm:grid-cols-3">
            <BulkChoice icon={<Globe className="h-4 w-4" />} title="All products" text="One country on every product."
              onClick={() => { setError(null); setSuccessMsg(null); setMode("all"); }} />
            <BulkChoice icon={<ListOrdered className="h-4 w-4" />} title="Selected products"
              text="By product number ranges - e.g. 1-10 one country, 11-20 another."
              onClick={() => { setError(null); setSuccessMsg(null); setMode("range"); }} />
            <BulkChoice icon={<Replace className="h-4 w-4" />} title="Change by country"
              text="Each country in this invoice with its product count - change any of them."
              onClick={() => { setError(null); setSuccessMsg(null); setMode("byCountry"); }} />
          </div>
        )}

        {mode === "range" && (
          <div className="flex flex-col gap-4">
            <BulkStep title="Selected products" onBack={() => setMode("choice")} disabled={saving} />
            <BulkHint>
              From / To is the product's number - the same as on its "Product N" card. Ranges
              can't touch: use 1-10 then 11-20.
            </BulkHint>
            {ranges.map((r) => (
              <div key={r.id} className="grid grid-cols-1 items-end gap-2 sm:grid-cols-[1fr_1fr_3fr_auto]">
                <Input label="From" id={`cty-from-${r.id}`} type="number" min={1} value={r.from}
                  onChange={(e) => updateRange(r.id, { from: e.target.value })} placeholder="1" />
                <Input label="To" id={`cty-to-${r.id}`} type="number" min={1} value={r.to}
                  onChange={(e) => updateRange(r.id, { to: e.target.value })} placeholder="10" />
                {countrySelect(`cty-code-${r.id}`, "Country", r.code, (code) => updateRange(r.id, { code }))}
                <Button size="sm" variant="ghost" disabled={ranges.length === 1}
                  onClick={() => setRanges((arr) => arr.filter((x) => x.id !== r.id))}>
                  Remove
                </Button>
              </div>
            ))}
            <Button variant="secondary" size="sm" onClick={addRange} className="self-start">+ Add range</Button>
            <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
              <Button onClick={applyRanges} isLoading={saving}>Apply</Button>
            </div>
          </div>
        )}

        {mode === "all" && (
          <div className="flex flex-col gap-4">
            <BulkStep title="All products" onBack={() => setMode("choice")} disabled={saving} />
            {countrySelect("cty-all", "Country for every product", allValue, setAllValue)}
            <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
              <Button onClick={applyAll} isLoading={saving}>Apply</Button>
            </div>
          </div>
        )}

        {mode === "byCountry" && (
          <div className="flex flex-col gap-4">
            <BulkStep title="Change by country" onBack={() => setMode("choice")} disabled={saving} />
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
            <div className="flex items-center justify-end gap-2 border-t border-slate-100 pt-4">
              <Button onClick={applySelected} isLoading={saving} disabled={!pending}>
                Apply{pending ? ` to ${pending} product${pending === 1 ? "" : "s"}` : ""}
              </Button>
            </div>
          </div>
        )}
      </div>
    </Modal>
  );
}
