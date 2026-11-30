import { useCallback, useEffect, useMemo, useState } from "react";
import axios from "axios";
import * as jobsApi from "../../api/jobs";
import type { AutoErpItem } from "../../api/jobs";

/** Auto ERP submission checklist (2026-11-30): what Auto ERP filled in, one row per field,
 *  grouped by how sure it was - so an operator sees at once what to check, and fixes it here.
 *  Replaces the one-paragraph note; that note is still shown when a job has no items (sent
 *  before this existed, or held). Labels are the template's field names, as stored. */
const LOOK: Record<AutoErpItem["status"], { label: string; chip: string; dot: string }> = {
  confirm: { label: "Needs confirmation", chip: "bg-rose-50 text-rose-700 ring-rose-200 dark:bg-rose-500/10 dark:text-rose-300 dark:ring-rose-500/30", dot: "bg-rose-500" },
  default: { label: "Defaulted", chip: "bg-amber-50 text-amber-800 ring-amber-200 dark:bg-amber-500/10 dark:text-amber-300 dark:ring-amber-500/30", dot: "bg-amber-500" },
  suggested: { label: "AI-suggested", chip: "bg-violet-50 text-violet-700 ring-violet-200 dark:bg-violet-500/10 dark:text-violet-300 dark:ring-violet-500/30", dot: "bg-violet-500" },
  matched: { label: "Matched", chip: "bg-emerald-50 text-emerald-700 ring-emerald-200 dark:bg-emerald-500/10 dark:text-emerald-300 dark:ring-emerald-500/30", dot: "bg-emerald-500" },
};

export function AutoErpChecklist({ jobId, note, held, canEdit, onChanged }: {
  jobId: string;
  /** The old one-line note - shown as it was when there are no items. */
  note: string;
  held: boolean;
  canEdit: boolean;
  /** Re-read the job after a value changed, so the rest of the screen shows it. */
  onChanged: () => void;
}) {
  const [items, setItems] = useState<AutoErpItem[] | null>(null);
  const [showAll, setShowAll] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [options, setOptions] = useState<string[]>([]);
  const [choice, setChoice] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try { setItems((await jobsApi.getAutoErpItems(jobId)).items); } catch { setItems([]); }
  }, [jobId]);
  useEffect(() => { void load(); }, [load]);

  const counts = useMemo(() => {
    const c = { confirm: 0, default: 0, suggested: 0, matched: 0 } as Record<AutoErpItem["status"], number>;
    (items ?? []).forEach((i) => { c[i.status] += 1; });
    return c;
  }, [items]);
  const open = (items ?? []).filter((i) => !i.checked && (i.status === "confirm" || i.status === "default")).length;

  if (items === null) return null;
  if (items.length === 0) {
    return (
      <div className={`mb-4 rounded-lg border px-4 py-3 text-sm ${held
        ? "border-amber-200 bg-amber-50 text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200"
        : "border-violet-200 bg-violet-50 text-violet-900 dark:border-violet-500/30 dark:bg-violet-500/10 dark:text-violet-200"}`}>
        <span className="font-medium">{held ? "Auto ERP Submission held" : "Auto ERP Submission"}</span>{" · "}{note}
      </div>
    );
  }

  // Matched rows are folded away until asked for - they need nothing.
  const shown = showAll ? items : items.filter((i) => i.status !== "matched");

  async function startEdit(it: AutoErpItem) {
    setError(null);
    setEditing(it.key);
    setChoice(it.current);
    setOptions([]);
    try { setOptions(await jobsApi.getAutoErpItemOptions(jobId, it.key)); } catch { setOptions([]); }
  }
  async function save(it: AutoErpItem) {
    if (!choice.trim()) return;
    setBusy(it.key);
    setError(null);
    try {
      for (const id of it.fv_ids) await jobsApi.correctFieldValue(id, choice.trim());
      setEditing(null);
      await load();
      onChanged();
    } catch (err) {
      setError(axios.isAxiosError(err) ? err.response?.data?.detail ?? "Could not save the value." : "Could not save the value.");
    } finally { setBusy(null); }
  }
  async function confirm(it: AutoErpItem) {
    setBusy(it.key);
    setError(null);
    try { await jobsApi.confirmAutoErpItem(jobId, it.key); await load(); } catch (err) {
      setError(axios.isAxiosError(err) ? err.response?.data?.detail ?? "Could not confirm it." : "Could not confirm it.");
    } finally { setBusy(null); }
  }

  return (
    <section className="mb-4 rounded-xl border border-violet-200 bg-white shadow-sm dark:border-violet-500/30 dark:bg-slate-900">
      <div className="flex flex-wrap items-center gap-3 border-b border-violet-100 px-4 py-3 dark:border-violet-500/20">
        <div className="min-w-0 flex-1">
          <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-50">Auto ERP Submission checklist</h3>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Sent to the ERP automatically after extraction. {open > 0
              ? `${open} value${open === 1 ? "" : "s"} to check${canEdit ? " - change or confirm each one here, then retry." : "."}`
              : "Every value that needed a look has been checked."}
          </p>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {(["confirm", "default", "suggested", "matched"] as const).filter((s) => counts[s] > 0).map((s) => (
            <span key={s} className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ${LOOK[s].chip}`}>
              <span className={`h-1.5 w-1.5 rounded-full ${LOOK[s].dot}`} />{counts[s]} {LOOK[s].label}
            </span>
          ))}
        </div>
      </div>
      {error && <p className="mx-4 mt-3 rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">{error}</p>}
      <ul className="divide-y divide-slate-100 dark:divide-slate-800">
        {shown.map((it) => (
          <li key={it.key} className={`flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-2.5 ${it.checked ? "opacity-70" : ""}`}>
            <span className={`inline-flex w-40 shrink-0 items-center gap-1.5 text-xs font-medium ${it.checked ? "text-emerald-700 dark:text-emerald-400" : ""}`}>
              {it.checked ? <>✓ {it.changed ? "Changed" : "Confirmed"}</> : (
                <span className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 ring-1 ${LOOK[it.status].chip}`}>
                  <span className={`h-1.5 w-1.5 rounded-full ${LOOK[it.status].dot}`} />{LOOK[it.status].label}
                </span>
              )}
            </span>
            <div className="min-w-[12rem] flex-1">
              <div className="text-sm text-slate-900 dark:text-slate-100">
                <span className="font-medium">{it.label}</span>
                {it.where && <span className="ml-1.5 text-xs text-slate-400">· {it.where}</span>}
              </div>
              {editing === it.key ? (
                <div className="mt-1.5 flex flex-wrap items-center gap-2">
                  <input list={`opts-${it.key}`} value={choice} onChange={(e) => setChoice(e.target.value)} autoFocus
                    className="w-full max-w-md rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
                    placeholder={options.length ? "Pick or type a value" : "Type the value"} aria-label={`New value for ${it.label}`} />
                  <datalist id={`opts-${it.key}`}>{options.map((o) => <option key={o} value={o} />)}</datalist>
                  <button type="button" onClick={() => save(it)} disabled={busy === it.key || !choice.trim()}
                    className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50">{busy === it.key ? "Saving…" : "Save"}</button>
                  <button type="button" onClick={() => setEditing(null)} className="text-xs text-slate-500 hover:underline">Cancel</button>
                  {options.length > 0 && <span className="w-full text-[11px] text-slate-400">{options.length} choices - start typing to narrow them</span>}
                </div>
              ) : (
                <div className="text-xs text-slate-600 dark:text-slate-300">
                  {it.kind === "field" && <span className="font-mono text-[13px] text-slate-800 dark:text-slate-100">{it.current || "—"}</span>}
                  {it.kind === "field" && it.changed && it.value !== it.current && (
                    <span className="ml-2 text-slate-400 line-through">{it.value}</span>
                  )}
                  <span className={`${it.kind === "field" ? "ml-2 " : ""}text-slate-500 dark:text-slate-400`}>{it.kind === "field" ? `— ${it.how}` : it.how}</span>
                  {it.confirmed_by && <span className="ml-2 text-emerald-700 dark:text-emerald-400">confirmed by {it.confirmed_by}</span>}
                </div>
              )}
            </div>
            {canEdit && editing !== it.key && it.kind !== "note" && (
              <div className="flex shrink-0 gap-2">
                {it.kind === "field" && it.fv_ids.length > 0 && (
                  <button type="button" onClick={() => startEdit(it)} disabled={busy !== null}
                    className="rounded-lg border border-slate-200 px-3 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800">Change</button>
                )}
                {!it.checked && it.status !== "matched" && (
                  <button type="button" onClick={() => confirm(it)} disabled={busy !== null}
                    className="rounded-lg border border-emerald-200 px-3 py-1 text-xs font-medium text-emerald-700 hover:bg-emerald-50 disabled:opacity-50 dark:border-emerald-500/30 dark:text-emerald-300 dark:hover:bg-emerald-500/10">
                    {busy === it.key ? "…" : "Confirm"}</button>
                )}
              </div>
            )}
          </li>
        ))}
      </ul>
      {counts.matched > 0 && (
        <button type="button" onClick={() => setShowAll((v) => !v)}
          className="w-full border-t border-slate-100 px-4 py-2 text-left text-xs font-medium text-indigo-600 hover:bg-slate-50 dark:border-slate-800 dark:text-indigo-400 dark:hover:bg-slate-800/50">
          {showAll ? "Hide matched values" : `Show ${counts.matched} matched value${counts.matched === 1 ? "" : "s"}`}
        </button>
      )}
    </section>
  );
}
