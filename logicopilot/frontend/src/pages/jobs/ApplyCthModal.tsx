import { useEffect, useMemo, useState } from "react";
import axios from "axios";
import * as jobsApi from "../../api/jobs";
import { searchTariff } from "../../api/customsTariff";
import type { JobFieldValue } from "../../types/jobs";
import { Button } from "../../components/ui/Button";
import { Input, Select } from "../../components/ui/Input";
import { DataTable } from "../../components/ui/DataTable";
import { Box, Layers, Search, Share2, Trash2 } from "lucide-react";
import { BulkHint, BulkModal, perInvoice, useBulkScope, type BulkInvoice } from "./BulkUpdateParts";

// Apply CTH (approved 14 Dec 2026): set the CTH box of many product lines at once.
//   - Apply for all products: one CTH on every product of this document.
//   - Apply for selected products: product number ranges (1-10, 11-20), the same way Bulk Update
//     PQU does it; per range a dropdown - Dump CTH / Document CTH (each product takes its OWN
//     value from that box, like the card's Dump / Document picker) or Type a CTH.
//   - Change by CTH: every CTH used on this document once, with how many products carry it, and
//     a "change to" box beside it - every product with that CTH gets the new one.
// Writes go through correctFieldValues (one request, the same checks as the CTH box's own save), so the server's
// Indian Customs Tariff check (check_correction) and the "Previous entry" memory (only on a
// line the dump had nothing for) apply as they do to a code typed by hand. Only the CTH answer box changes - "Dump CTH Number" keeps what
// the customer's dump gave.

const CTH_LENGTH = 8;

/** The product line's CTH answer box - the per-line box labelled "CTH" (the one the tariff
 *  search and the Dump / Document picker feed), never "Dump CTH Number". */
export function findCthField(cells: JobFieldValue[]): JobFieldValue | undefined {
  return cells.find((fv) => (fv.label_name ?? "").trim().toUpperCase() === "CTH");
}

/** The line's own Dump CTH and Document CTH - the two sides of the Dump / Document picker that
 *  feeds its CTH box (the picker's field names its pair and lists the CTH box among its sync
 *  fields). Read the way the picker's own pick reads them (backend carry_across_rows). */
function sourcesOf(cells: JobFieldValue[], cth: JobFieldValue): { dump: string; document: string } {
  const primary = cells.find((fv) => fv.paired_custom_field_id
    && !!cth.custom_field_id && (fv.sync_field_ids ?? []).includes(cth.custom_field_id));
  if (!primary) return { dump: "", document: "" };
  const other = cells.find((fv) => fv.custom_field_id === primary.paired_custom_field_id);
  return {
    dump: (primary.extracted_value || primary.corrected_value || "").trim(),
    document: ((other?.corrected_value || other?.extracted_value) ?? "").trim(),
  };
}

function shown(fv: JobFieldValue): string {
  return (fv.corrected_value ?? fv.value ?? fv.extracted_value ?? "").trim();
}

/** The product line's description as read from the document (the "product_description" field),
 *  so the operator can tell which products sit under a CTH. Blank when the line has none. */
function descriptionOf(line: { cells: JobFieldValue[]; lookedUp: JobFieldValue[] }): string {
  const fv = [...line.cells, ...line.lookedUp].find((c) => (c.label_name ?? "").trim().toLowerCase() === "product_description");
  return fv ? shown(fv) : "";
}

interface Props {
  open: boolean;
  onClose: () => void;
  /** Every invoice of the job, with its product lines (the CTH box lives in each line's
   *  `lookedUp`, the product cards' own lookedUpByRow). */
  invoices: BulkInvoice[];
  /** "all" (default) or the invoice to start on. */
  defaultScope?: string;
  /** The template takes only Indian Customs Tariff codes - a new code is checked against it
   *  before anything is saved. */
  tariffOn: boolean;
  /** Parent's own full-job refetch, called once after a successful apply. */
  onApplied: () => Promise<void>;
  /** The job's number, shown as the document line. */
  jobRef?: string;
  /** The job's id - every change is saved in one request (correctFieldValues). */
  jobId: string;
}

interface CthGroup {
  cth: string;
  ids: string[];
}

/** One "products From-To get this CTH" line - same idea as Bulk Update PQU's ranges. */
interface RangeRow {
  id: string;
  /** The invoice this range is on - only asked when the update reaches all invoices. */
  inv: string;
  from: string;
  to: string;
  /** dump / document = each product takes its own Dump CTH or Document CTH; typed = `cth`. */
  source: "dump" | "document" | "typed";
  cth: string;
}

function newRangeRow(from = "", inv = ""): RangeRow {
  return { id: Math.random().toString(36).slice(2), inv, from, to: "", source: "dump", cth: "" };
}

const SOURCE_NAME = { dump: "Dump CTH", document: "Document CTH", typed: "typed CTH" } as const;

export function ApplyCthModal({ open, onClose, invoices, defaultScope, tariffOn, onApplied, jobRef, jobId }: Props) {
  const [mode, setMode] = useState<"all" | "range" | "byCth">("all");
  const [allValue, setAllValue] = useState("");
  const [ranges, setRanges] = useState<RangeRow[]>([newRangeRow()]);
  const [changeTo, setChangeTo] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  // Each product's number (its "Product N" card) with its CTH box.
  const { scope, setScope, inScope, multi, options, rangeNeedsInvoice } = useBulkScope(open, invoices, defaultScope);
  const numbered = useMemo(
    () => inScope.flatMap((inv) => inv.lines.flatMap((l) => {
      const fv = findCthField(l.lookedUp);
      return fv ? [{ inv: inv.id, invLabel: inv.label, n: l.n, fv, desc: descriptionOf(l), ...sourcesOf(l.lookedUp, fv) }] : [];
    })),
    [inScope],
  );
  const labelOf = new Map(numbered.map((x) => [x.fv.id, x.invLabel]));
  const lineOf = new Map(numbered.map((x) => [x.fv.id, x]));
  // By Existing CTH: each different description under a CTH once, with its product numbers.
  const materialsOf = (g: CthGroup) => {
    const by = new Map<string, string[]>();
    for (const id of g.ids) {
      const x = lineOf.get(id);
      if (!x) continue;
      const num = multi ? `${x.n} of ${x.invLabel}` : String(x.n);
      by.set(x.desc, [...(by.get(x.desc) ?? []), num]);
    }
    return [...by.entries()].map(([desc, nums]) => ({ desc, nums }));
  };
  const productName = (id: string, n?: number) => `product ${n}${multi ? ` of ${labelOf.get(id)}` : ""}`;
  const boxes = useMemo(() => numbered.map((r) => r.fv), [numbered]);
  // Each CTH on this document once, most-used first; products with no CTH yet form their own row.
  const groups = useMemo(() => {
    const by = new Map<string, string[]>();
    for (const fv of boxes) {
      const k = shown(fv);
      by.set(k, [...(by.get(k) ?? []), fv.id]);
    }
    return [...by.entries()]
      .map(([cth, ids]): CthGroup => ({ cth, ids }))
      .sort((a, b) => b.ids.length - a.ids.length || a.cth.localeCompare(b.cth));
  }, [boxes]);

  // Change by CTH: which of the document's CTHs are NOT in the Indian Customs Tariff - each gets
  // a note under it, and they come first, so the operator sees what to change (the job's Submit
  // refuses them anyway - customs_tariff_jobs.submit_problems).
  const [notInTariff, setNotInTariff] = useState<Set<string>>(new Set());
  useEffect(() => {
    if (!open || mode !== "byCth" || !tariffOn) {
      setNotInTariff(new Set());
      return;
    }
    let live = true;
    void Promise.all(groups.filter((g) => g.cth).map(async (g) => {
      const r = await searchTariff({ q: g.cth, page: 1, page_size: 5 }).catch(() => null);
      return r && !r.rows.some((t) => t.cth === g.cth && t.is_active) ? g.cth : null;
    })).then((bad) => {
      if (live) setNotInTariff(new Set(bad.filter((c): c is string => !!c)));
    });
    return () => { live = false; };
  }, [open, mode, tariffOn, groups]);
  const shownGroups = useMemo(
    () => [...groups].sort((a, b) => Number(notInTariff.has(b.cth)) - Number(notInTariff.has(a.cth))),
    [groups, notInTariff],
  );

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

  /** null = fine; otherwise why the code cannot be used. */
  async function problemWith(code: string): Promise<string | null> {
    if (!/^\d+$/.test(code) || code.length !== CTH_LENGTH) return `${code}: a CTH is exactly ${CTH_LENGTH} digits.`;
    if (!tariffOn) return null;
    const r = await searchTariff({ q: code, page: 1, page_size: 5 });
    return r.rows.some((t) => t.cth === code && t.is_active)
      ? null
      : `${code} is not in the Indian Customs Tariff.`;
  }

  /** `picked`: a code taken from a product's own Dump / Document box that cannot be used only
   *  leaves THAT product as it is (named in the message); a typed code that cannot be used
   *  stops the whole apply before anything is saved. */
  async function runApply(updates: { id: string; value: string; n?: number; picked?: boolean }[],
                          opts: { note?: string } = {}) {
    setSaving(true);
    setError(null);
    setSuccessMsg(null);
    let done = 0;
    try {
      const bad = new Map<string, string>();
      for (const code of new Set(updates.map((u) => u.value))) {
        const problem = await problemWith(code);
        if (problem && updates.some((u) => u.value === code && !u.picked)) {
          setError(problem);
          return;
        }
        if (problem) bad.set(code, problem);
      }
      const skipped = updates.filter((u) => bad.has(u.value));
      const toSave = updates.filter((u) => !bad.has(u.value));
      if (toSave.length) done = await jobsApi.correctFieldValues(jobId, toSave);
      if (done) await onApplied();
      setChangeTo({});
      const notes = [opts.note,
        skipped.length ? `Left as they were (code not usable): ${skipped.map((u) => `${productName(u.id, u.n)} - ${bad.get(u.value)}`).join("; ")}.` : ""]
        .filter(Boolean).join(" ");
      setSuccessMsg(`CTH changed on ${done} product${done === 1 ? "" : "s"}${perInvoice(updates.filter((u) => !bad.has(u.value)).map((u) => labelOf.get(u.id) ?? ""))}.${notes ? ` ${notes}` : ""}`);
    } catch (err) {
      const detail = axios.isAxiosError(err) ? (err.response?.data?.detail as string | undefined) : undefined;
      setError(`${detail ?? "Could not change the CTH."}${done ? ` ${done} product(s) were already changed.` : ""}`);
      if (done) await onApplied();
    } finally {
      setSaving(false);
    }
  }

  async function applyAll() {
    const value = allValue.trim();
    if (!value) {
      setError("Enter a CTH first.");
      return;
    }
    const updates = boxes.filter((fv) => shown(fv) !== value).map((fv) => ({ id: fv.id, value }));
    if (!updates.length) {
      setError(boxes.length ? `Every product already has ${value}.` : "No product on this document has a CTH box.");
      return;
    }
    await runApply(updates);
  }

  function updateRange(id: string, patch: Partial<RangeRow>) {
    setRanges((arr) => arr.map((r) => (r.id === id ? { ...r, ...patch } : r)));
  }
  function addRange() {
    // the next line starts right after the last one's To (1-10 -> 11)
    setRanges((arr) => {
      const last = arr[arr.length - 1];
      const lastTo = Number(last?.to);
      return [...arr, newRangeRow(last?.to.trim() && Number.isFinite(lastTo) ? String(lastTo + 1) : "", last?.inv ?? "")];
    });
  }

  async function applyRanges() {
    const parsed: { inv: string; from: number; to: number; source: RangeRow["source"]; cth: string }[] = [];
    for (let i = 0; i < ranges.length; i++) {
      const r = ranges[i];
      if (!r.from.trim() && !r.to.trim() && !r.cth.trim()) continue;
      const inv = rangeNeedsInvoice ? r.inv : scope === "all" ? invoices[0]?.id ?? "" : scope;
      if (!inv) {
        setError(`Line ${i + 1}: pick the invoice.`);
        return;
      }
      const from = Number(r.from);
      const to = Number(r.to);
      if (!r.from.trim() || !r.to.trim() || (r.source === "typed" && !r.cth.trim())) {
        setError(`Line ${i + 1}: fill in From, To${r.source === "typed" ? " and CTH" : ""}, or remove the line.`);
        return;
      }
      if (!Number.isInteger(from) || !Number.isInteger(to) || from < 1 || from > to) {
        setError(`Line ${i + 1}: From and To are product numbers, From not greater than To.`);
        return;
      }
      parsed.push({ inv, from, to, source: r.source, cth: r.cth.trim() });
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
    const updates: { id: string; value: string; n: number; picked: boolean }[] = [];
    const empty: string[] = [];
    for (const p of numbered) {
      const hit = parsed.find((r) => r.inv === p.inv && p.n >= r.from && p.n <= r.to);
      if (!hit) continue;
      // dump / document: this product's OWN box; nothing there = the product keeps its CTH
      const value = hit.source === "typed" ? hit.cth : hit.source === "dump" ? p.dump : p.document;
      if (!value) {
        empty.push(`${p.n}${multi ? ` of ${p.invLabel}` : ""} (no ${SOURCE_NAME[hit.source]})`);
        continue;
      }
      if (shown(p.fv) !== value) updates.push({ id: p.fv.id, value, n: p.n, picked: hit.source !== "typed" });
    }
    const note = empty.length ? `Left as they were: product ${empty.join(", ")}.` : "";
    if (!updates.length) {
      setError(`No product in these ranges needs a change.${note ? ` ${note}` : ""}`);
      return;
    }
    await runApply(updates, { note });
  }

  async function applySelected() {
    const updates: { id: string; value: string }[] = [];
    for (const g of groups) {
      const value = (changeTo[g.cth] ?? "").trim();
      if (!value || value === g.cth) continue;
      for (const id of g.ids) updates.push({ id, value });
    }
    if (!updates.length) {
      setError("Type a new CTH beside at least one CTH.");
      return;
    }
    await runApply(updates);
  }

  const pending = groups.reduce((n, g) => {
    const v = (changeTo[g.cth] ?? "").trim();
    return v && v !== g.cth ? n + g.ids.length : n;
  }, 0);

  const n = boxes.length;
  const panel = {
    all: { icon: <Box className="h-5 w-5" />, title: "Apply for All Products", text: `Set one CTH for all ${n} products${inScope.length > 1 ? ` of ${inScope.length} invoices` : " in this invoice"}.` },
    range: { icon: <Layers className="h-5 w-5" />, title: "Apply by Selection (Range)", text: "Give product number ranges their own CTH - typed, or each product's own Dump or Document CTH." },
    byCth: { icon: <Share2 className="h-5 w-5" />, title: "Change by Existing CTH", text: "Each CTH in this document with its product count - type a new one beside any of them." },
  }[mode];

  return (
    <BulkModal
      open={open}
      onClose={handleClose}
      icon={<Layers className="h-6 w-6" />}
      title="Apply CTH"
      wide
      subtitle={`Update the CTH for products in this document.${tariffOn ? " Only Indian Customs Tariff codes are accepted." : ""}`}
      jobRef={jobRef}
      total={n}
      scopeOptions={options}
      scope={scope}
      onScope={(v) => { setError(null); setSuccessMsg(null); setChangeTo({}); setScope(v); }}
      tabs={[
        { key: "all", label: "All Products", icon: <Box className="h-4 w-4" /> },
        { key: "range", label: "By Selection (Range)", icon: <Layers className="h-4 w-4" /> },
        { key: "byCth", label: "By Existing CTH", icon: <Share2 className="h-4 w-4" /> },
      ]}
      tab={mode}
      onTab={(k) => { setError(null); setSuccessMsg(null); setMode(k); }}
      panelIcon={panel.icon}
      panelTitle={panel.title}
      panelText={panel.text}
      error={error}
      success={successMsg}
      applyLabel={mode === "byCth" && pending ? `Apply CTH to ${pending}` : "Apply CTH"}
      onApply={() => void (mode === "all" ? applyAll() : mode === "range" ? applyRanges() : applySelected())}
      applying={saving}
      applyDisabled={mode === "byCth" && !pending}
    >
      {mode === "all" && (
        <div className="relative">
          <Input label="CTH Code *" value={allValue} inputMode="numeric" maxLength={CTH_LENGTH}
            onChange={(e) => setAllValue(e.target.value.replace(/\D/g, ""))} placeholder="e.g. 85177990" autoFocus />
          <Search className="pointer-events-none absolute bottom-3 right-3 h-4 w-4 text-slate-400" />
        </div>
      )}

      {mode === "range" && (
        <div className="flex flex-col gap-3">
          <BulkHint>
            From / To is the product's number - the same as on its "Product N" card. Ranges can't
            touch: use 1-10 then 11-20.
          </BulkHint>
          {ranges.map((r) => (
            <div key={r.id} className={`grid grid-cols-1 items-end gap-2 ${rangeNeedsInvoice ? "sm:grid-cols-[2fr_1fr_1fr_2fr_2fr_auto]" : "sm:grid-cols-[1fr_1fr_2fr_2fr_auto]"}`}>
              {rangeNeedsInvoice && (
                <Select label="Invoice" id={`cth-inv-${r.id}`} value={r.inv} onChange={(e) => updateRange(r.id, { inv: e.target.value })}>
                  <option value="">Pick invoice</option>
                  {invoices.map((i) => <option key={i.id} value={i.id}>{i.label}</option>)}
                </Select>
              )}
              <Input label="From" id={`cth-from-${r.id}`} type="number" min={1} value={r.from}
                onChange={(e) => updateRange(r.id, { from: e.target.value })} placeholder="1" />
              <Input label="To" id={`cth-to-n-${r.id}`} type="number" min={1} value={r.to}
                onChange={(e) => updateRange(r.id, { to: e.target.value })} placeholder="10" />
              <Select label="Take CTH from" id={`cth-src-${r.id}`} value={r.source}
                onChange={(e) => updateRange(r.id, { source: e.target.value as RangeRow["source"] })}>
                <option value="dump">Dump CTH</option>
                <option value="document">Document CTH</option>
                <option value="typed">Type a CTH</option>
              </Select>
              {r.source === "typed" ? (
                <Input label="CTH" id={`cth-range-${r.id}`} value={r.cth} inputMode="numeric" maxLength={CTH_LENGTH}
                  onChange={(e) => updateRange(r.id, { cth: e.target.value.replace(/\D/g, "") })} placeholder="e.g. 85177990" />
              ) : (
                <p className="pb-2.5 text-xs text-slate-500">
                  Each product takes its own {SOURCE_NAME[r.source]}.
                </p>
              )}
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

      {mode === "byCth" && (
        <DataTable<CthGroup>
          rows={shownGroups}
          keyFor={(g) => g.cth || "(none)"}
          emptyMessage="No product on this document has a CTH box."
          columns={[
            {
              header: "Material Name",
              render: (g) => (
                <ul className="flex flex-col gap-1">
                  {materialsOf(g).map(({ desc, nums }) => (
                    <li key={desc || "(none)"} className="text-sm">
                      {desc || <span className="text-slate-400">—</span>}{" "}
                      <span className="text-slate-500">({nums.join(", ")})</span>
                    </li>
                  ))}
                </ul>
              ),
            },
            {
              header: "CTH in this document",
              render: (g) => (
                <div className="flex flex-col gap-0.5">
                  <span>{g.cth || <span className="text-slate-400">No CTH yet</span>}</span>
                  {notInTariff.has(g.cth) && (
                    <span className="text-xs font-medium text-rose-600">
                      Not in the Indian Customs Tariff - change it, or the job cannot be submitted.
                    </span>
                  )}
                </div>
              ),
            },
            { header: "Products", render: (g) => g.ids.length },
            {
              header: "Change to",
              render: (g) => (
                <Input label="New CTH" id={`cth-to-${g.cth || "none"}`}
                  value={changeTo[g.cth] ?? ""} inputMode="numeric" maxLength={CTH_LENGTH} placeholder="leave blank to keep"
                  onChange={(e) => setChangeTo((m) => ({ ...m, [g.cth]: e.target.value.replace(/\D/g, "") }))} />
              ),
            },
          ]}
        />
      )}
    </BulkModal>
  );
}
