import { useMemo, useState } from "react";
import axios from "axios";
import * as jobsApi from "../../api/jobs";
import { searchTariff } from "../../api/customsTariff";
import type { JobFieldValue } from "../../types/jobs";
import { Modal } from "../../components/ui/Modal";
import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import { Alert } from "../../components/ui/Alert";
import { DataTable } from "../../components/ui/DataTable";

// Apply CTH (approved 14 Dec 2026): set the CTH box of many product lines at once.
//   - Apply for all products: one CTH on every product of this document.
//   - Apply for selected products: every CTH used on this document once, with how many products
//     carry it, and a "change to" box beside it - every product with that CTH gets the new one.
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

export function ApplyCthModal({ open, onClose, cthRows, tariffOn, onApplied }: Props) {
  const [mode, setMode] = useState<"choice" | "all" | "selected">("choice");
  const [allValue, setAllValue] = useState("");
  const [changeTo, setChangeTo] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const boxes = useMemo(
    () => [...cthRows.entries()]
      .sort(([a], [b]) => a - b)
      .map(([, cells]) => findCthField(cells))
      .filter((fv): fv is JobFieldValue => !!fv),
    [cthRows],
  );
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

  function reset() {
    setMode("choice");
    setAllValue("");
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

  async function runApply(updates: { id: string; value: string }[]) {
    setSaving(true);
    setError(null);
    setSuccessMsg(null);
    let done = 0;
    try {
      // Every new code is checked first, so a bad one stops the apply before anything is saved.
      for (const code of new Set(updates.map((u) => u.value))) {
        const problem = await problemWith(code);
        if (problem) {
          setError(problem);
          return;
        }
      }
      for (const u of updates) {
        await jobsApi.correctFieldValue(u.id, u.value);
        done += 1;
      }
      await onApplied();
      setChangeTo({});
      setSuccessMsg(`CTH changed on ${done} product${done === 1 ? "" : "s"}.`);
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
          <div className="grid gap-3 sm:grid-cols-2">
            <Button variant="secondary" className="h-auto flex-col items-start gap-1 p-4 text-left"
              onClick={() => { setError(null); setSuccessMsg(null); setMode("all"); }}>
              <span className="font-medium text-slate-800">Apply for all products</span>
              <span className="text-xs font-normal text-slate-500">One CTH on every product.</span>
            </Button>
            <Button variant="secondary" className="h-auto flex-col items-start gap-1 p-4 text-left"
              onClick={() => { setError(null); setSuccessMsg(null); setMode("selected"); }}>
              <span className="font-medium text-slate-800">Apply for selected products</span>
              <span className="text-xs font-normal text-slate-500">
                Each CTH in this document with its product count - change any of them.
              </span>
            </Button>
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

        {mode === "selected" && (
          <div className="flex flex-col gap-4">
            <DataTable<CthGroup>
              rows={groups}
              keyFor={(g) => g.cth || "(none)"}
              emptyMessage="No product on this document has a CTH box."
              columns={[
                { header: "CTH in this document", render: (g) => g.cth || <span className="text-slate-400">No CTH yet</span> },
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
