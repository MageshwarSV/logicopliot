import { useEffect, useMemo, useState } from "react";
import axios from "axios";
import * as jobsApi from "../../api/jobs";
import { searchTariff } from "../../api/customsTariff";
import type { JobFieldValue } from "../../types/jobs";
import { Modal } from "../../components/ui/Modal";
import { Button } from "../../components/ui/Button";
import { Input, Select } from "../../components/ui/Input";
import { Alert } from "../../components/ui/Alert";
import { DataTable } from "../../components/ui/DataTable";

// Apply CTH (approved 14 Dec 2026): set the CTH box of many product lines at once.
//   - Apply for all products: one CTH on every product of this document.
//   - Apply for selected products: product number ranges (1-10, 11-20), the same way Bulk Update
//     PQU does it; per range a dropdown - Dump CTH / Document CTH (each product takes its OWN
//     value from that box, like the card's Dump / Document picker) or Type a CTH.
//   - Change by CTH: every CTH used on this document once, with how many products carry it, and
//     a "change to" box beside it - every product with that CTH gets the new one.
// Writes go through correctFieldValue, the same save the CTH box itself uses, so the server's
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

interface Props {
  open: boolean;
  onClose: () => void;
  /** This document's looked-up per-line fields by product number (the product cards' own
   *  lookedUpByRow), where the CTH box lives. */
  cthRows: Map<number, JobFieldValue[]>;
  /** The template takes only Indian Customs Tariff codes - a new code is checked against it
   *  before anything is saved. */
  tariffOn: boolean;
  /** Parent's own full-job refetch, called once after a successful apply. */
  onApplied: () => Promise<void>;
}

interface CthGroup {
  cth: string;
  ids: string[];
}

/** One "products From-To get this CTH" line - same idea as Bulk Update PQU's ranges. */
interface RangeRow {
  id: string;
  from: string;
  to: string;
  /** dump / document = each product takes its own Dump CTH or Document CTH; typed = `cth`. */
  source: "dump" | "document" | "typed";
  cth: string;
}

function newRangeRow(from = ""): RangeRow {
  return { id: Math.random().toString(36).slice(2), from, to: "", source: "dump", cth: "" };
}

const SOURCE_NAME = { dump: "Dump CTH", document: "Document CTH", typed: "typed CTH" } as const;

export function ApplyCthModal({ open, onClose, cthRows, tariffOn, onApplied }: Props) {
  const [mode, setMode] = useState<"choice" | "all" | "range" | "byCth">("choice");
  const [allValue, setAllValue] = useState("");
  const [ranges, setRanges] = useState<RangeRow[]>([newRangeRow()]);
  const [changeTo, setChangeTo] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  // Each product's number (its "Product N" card) with its CTH box.
  const numbered = useMemo(
    () => [...cthRows.entries()]
      .sort(([a], [b]) => a - b)
      .flatMap(([n, cells]) => {
        const fv = findCthField(cells);
        return fv ? [{ n, fv, ...sourcesOf(cells, fv) }] : [];
      }),
    [cthRows],
  );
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
      for (const u of updates) {
        if (bad.has(u.value)) continue;
        await jobsApi.correctFieldValue(u.id, u.value);
        done += 1;
      }
      if (done) await onApplied();
      setChangeTo({});
      const notes = [opts.note,
        skipped.length ? `Left as they were (code not usable): ${skipped.map((u) => `product ${u.n} - ${bad.get(u.value)}`).join("; ")}.` : ""]
        .filter(Boolean).join(" ");
      setSuccessMsg(`CTH changed on ${done} product${done === 1 ? "" : "s"}.${notes ? ` ${notes}` : ""}`);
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
      const lastTo = Number(arr[arr.length - 1]?.to);
      return [...arr, newRangeRow(arr[arr.length - 1]?.to.trim() && Number.isFinite(lastTo) ? String(lastTo + 1) : "")];
    });
  }

  async function applyRanges() {
    const parsed: { from: number; to: number; source: RangeRow["source"]; cth: string }[] = [];
    for (let i = 0; i < ranges.length; i++) {
      const r = ranges[i];
      if (!r.from.trim() && !r.to.trim() && !r.cth.trim()) continue;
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
      parsed.push({ from, to, source: r.source, cth: r.cth.trim() });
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
    const updates: { id: string; value: string; n: number; picked: boolean }[] = [];
    const empty: string[] = [];
    for (const p of numbered) {
      const hit = parsed.find((r) => p.n >= r.from && p.n <= r.to);
      if (!hit) continue;
      // dump / document: this product's OWN box; nothing there = the product keeps its CTH
      const value = hit.source === "typed" ? hit.cth : hit.source === "dump" ? p.dump : p.document;
      if (!value) {
        empty.push(`${p.n} (no ${SOURCE_NAME[hit.source]})`);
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

  return (
    <Modal open={open} onClose={handleClose} title="Apply CTH" maxWidth="max-w-2xl">
      <div className="flex flex-col gap-5">
        <p className="text-sm text-slate-500">
          Changes the <span className="font-medium text-slate-700">CTH</span> box of this document's
          products · {boxes.length} product{boxes.length === 1 ? "" : "s"}
          {tariffOn ? " · only Indian Customs Tariff codes are accepted" : ""}
        </p>
        {error && <Alert>{error}</Alert>}
        {successMsg && <p className="text-sm font-medium text-emerald-700">{successMsg}</p>}

        {mode === "choice" && (
          <div className="grid gap-3 sm:grid-cols-3">
            <Button variant="secondary" className="h-auto flex-col items-start gap-1 p-4 text-left"
              onClick={() => { setError(null); setSuccessMsg(null); setMode("all"); }}>
              <span className="font-medium text-slate-800">Apply for all products</span>
              <span className="text-xs font-normal text-slate-500">One CTH on every product.</span>
            </Button>
            <Button variant="secondary" className="h-auto flex-col items-start gap-1 p-4 text-left"
              onClick={() => { setError(null); setSuccessMsg(null); setMode("range"); }}>
              <span className="font-medium text-slate-800">Apply for selected products</span>
              <span className="text-xs font-normal text-slate-500">
                By product number ranges (e.g. 1-10 one CTH, 11-20 another).
              </span>
            </Button>
            <Button variant="secondary" className="h-auto flex-col items-start gap-1 p-4 text-left"
              onClick={() => { setError(null); setSuccessMsg(null); setMode("byCth"); }}>
              <span className="font-medium text-slate-800">Change by CTH</span>
              <span className="text-xs font-normal text-slate-500">
                Each CTH in this document with its product count - change any of them.
              </span>
            </Button>
          </div>
        )}

        {mode === "range" && (
          <div className="flex flex-col gap-4">
            <p className="text-xs text-slate-500">
              From / To is the product's number - the same as on its "Product N" card. Ranges
              can't touch: use 1-10 then 11-20.
            </p>
            {ranges.map((r) => (
              <div key={r.id} className="grid grid-cols-1 items-end gap-2 sm:grid-cols-[1fr_1fr_2fr_2fr_auto]">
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
                <Button size="sm" variant="ghost" disabled={ranges.length === 1}
                  onClick={() => setRanges((arr) => arr.filter((x) => x.id !== r.id))}>
                  Remove
                </Button>
              </div>
            ))}
            <Button variant="secondary" size="sm" onClick={addRange} className="self-start">+ Add range</Button>
            <div className="flex justify-between gap-2 border-t border-slate-100 pt-4">
              <Button variant="secondary" onClick={() => setMode("choice")} disabled={saving}>← Back</Button>
              <Button onClick={applyRanges} isLoading={saving}>Apply</Button>
            </div>
          </div>
        )}

        {mode === "all" && (
          <div className="flex flex-col gap-4">
            <Input label="CTH for every product" value={allValue} inputMode="numeric" maxLength={CTH_LENGTH}
              onChange={(e) => setAllValue(e.target.value.replace(/\D/g, ""))} placeholder="e.g. 85177990" autoFocus />
            <div className="flex justify-between gap-2 border-t border-slate-100 pt-4">
              <Button variant="secondary" onClick={() => setMode("choice")} disabled={saving}>← Back</Button>
              <Button onClick={applyAll} isLoading={saving}>Apply</Button>
            </div>
          </div>
        )}

        {mode === "byCth" && (
          <div className="flex flex-col gap-4">
            <DataTable<CthGroup>
              rows={shownGroups}
              keyFor={(g) => g.cth || "(none)"}
              emptyMessage="No product on this document has a CTH box."
              columns={[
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
            <div className="flex items-center justify-between gap-2 border-t border-slate-100 pt-4">
              <Button variant="secondary" onClick={() => setMode("choice")} disabled={saving}>← Back</Button>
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
