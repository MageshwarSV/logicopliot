/** "Who prints what" (office printing P3): every operator / GK2 user plus the company's
 *  "Unassigned" row, with their own print settings - set by the Tenant Admin only. Inline edits
 *  save straight away; tick several rows to set the printer, auto print or timing for all of them. */
import { useCallback, useEffect, useMemo, useState } from "react";
import axios from "axios";
import * as api from "../api/printing";
import type { OfficePrinter, PersonRow, PrintProfile } from "../api/printing";
import { Toggle } from "./ui/Toggle";

function errText(e: unknown) {
  return axios.isAxiosError(e) && typeof e.response?.data?.detail === "string" ? e.response.data.detail : "Could not save. Try again.";
}

const cell = "rounded-md border border-slate-200 bg-white px-1.5 py-1 text-[13px] focus:border-indigo-400 focus:outline-none dark:border-slate-700 dark:bg-slate-900";
const btn = "rounded-lg border border-slate-200 px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800";

export function PrintPeopleSection({ tenantId, printers, autoPrintEnabled }: {
  tenantId?: string; printers: OfficePrinter[]; autoPrintEnabled: boolean;
}) {
  const [rows, setRows] = useState<PersonRow[]>([]);
  const [q, setQ] = useState("");
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [error, setError] = useState<string | null>(null);
  const [savedKey, setSavedKey] = useState<string | null>(null);
  const [bulk, setBulk] = useState<{ printer_id: string; auto: "" | "on" | "off"; when: string }>({ printer_id: "", auto: "", when: "" });
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => api.listPeople(tenantId).then((r) => setRows(r.rows)).catch((e) => setError(errText(e))), [tenantId]);
  useEffect(() => { load(); }, [load]);

  const activePrinters = printers.filter((p) => p.active);
  const shown = useMemo(() => rows.filter((r) => !q || `${r.name} ${r.email} ${r.desk}`.toLowerCase().includes(q.toLowerCase())), [rows, q]);

  async function save(row: PersonRow, patch: Partial<PrintProfile>) {
    setError(null);
    const before = rows;
    setRows(rows.map((r) => (r.key === row.key ? { ...r, ...patch } : r)));
    try {
      const saved = await api.savePerson(row.key, patch, tenantId);
      setRows((cur) => cur.map((r) => (r.key === row.key ? { ...r, ...saved } : r)));
      setSavedKey(row.key);
      window.setTimeout(() => setSavedKey((k) => (k === row.key ? null : k)), 1500);
    } catch (e) {
      setRows(before);
      setError(`${row.name}: ${errText(e)}`);
    }
  }

  async function applyBulk() {
    const body: Parameters<typeof api.savePeopleBulk>[1] = {};
    if (bulk.printer_id) body.printer_id = bulk.printer_id;
    if (bulk.auto) body.auto_print = bulk.auto === "on";
    if (bulk.when) body.print_when = bulk.when as PrintProfile["print_when"];
    if (Object.keys(body).length === 0) { setError("Choose what to change for the ticked people."); return; }
    setBusy(true);
    setError(null);
    try {
      await api.savePeopleBulk([...picked], body, tenantId);
      setPicked(new Set());
      setBulk({ printer_id: "", auto: "", when: "" });
      await load();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }

  const allShownPicked = shown.length > 0 && shown.every((r) => picked.has(r.key));
  const togglePick = (key: string) => {
    const n = new Set(picked);
    if (n.has(key)) n.delete(key); else n.add(key);
    setPicked(n);
  };

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="font-semibold text-slate-900 dark:text-slate-50">Who prints what</h3>
          <p className="mt-0.5 text-xs text-slate-500">
            A job prints automatically, once, with its <b>assigned user&apos;s</b> settings - or the <b>Unassigned</b> row when nobody is assigned.
            {!autoPrintEnabled && " Automatic printing is switched off above, so nothing prints automatically yet."}
          </p>
        </div>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a user or desk…"
          className="w-56 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-900" />
      </div>

      {picked.size > 0 && (
        <div className="mb-3 flex flex-wrap items-center gap-2 rounded-xl bg-indigo-50 px-3 py-2 text-sm dark:bg-indigo-500/10">
          <span className="font-semibold text-indigo-900 dark:text-indigo-200">{picked.size} ticked - set:</span>
          <select className={cell} value={bulk.printer_id} onChange={(e) => setBulk({ ...bulk, printer_id: e.target.value })}>
            <option value="">Printer (no change)</option>
            {activePrinters.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
          <select className={cell} value={bulk.auto} onChange={(e) => setBulk({ ...bulk, auto: e.target.value as "" | "on" | "off" })}>
            <option value="">Auto print (no change)</option>
            <option value="on">Auto print on</option>
            <option value="off">Auto print off</option>
          </select>
          <select className={cell} value={bulk.when} onChange={(e) => setBulk({ ...bulk, when: e.target.value })}>
            <option value="">When (no change)</option>
            {Object.entries(api.PRINT_WHEN_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <button className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50" disabled={busy} onClick={applyBulk}>
            {busy ? "Saving…" : "Apply"}
          </button>
          <button className={btn} onClick={() => setPicked(new Set())}>Clear</button>
        </div>
      )}

      {error && <p className="mb-3 rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">{error}</p>}

      <div className="max-h-[32rem] overflow-auto">
        <table className="w-full text-sm">
          <thead className="sticky top-0 z-10 bg-white text-left text-xs font-semibold uppercase tracking-wide text-slate-500 dark:bg-slate-900">
            <tr className="border-b border-slate-200 dark:border-slate-700">
              <th className="w-8 py-2 pr-2"><input type="checkbox" checked={allShownPicked} aria-label="Tick all shown"
                onChange={() => setPicked(allShownPicked ? new Set() : new Set(shown.map((r) => r.key)))} /></th>
              <th className="pr-3">User</th><th className="pr-2">Auto</th><th className="pr-2">When</th><th className="pr-2">Printer</th><th className="pr-2">Desk / location</th><th className="pr-2">Copies</th><th>Print hours</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((r) => (
              <tr key={r.key} className={`border-b border-slate-100 dark:border-slate-800 ${r.key === "unassigned" ? "bg-amber-50/50 dark:bg-amber-500/5" : ""} ${r.active ? "" : "opacity-50"}`}>
                <td className="py-2 pr-2"><input type="checkbox" checked={picked.has(r.key)} onChange={() => togglePick(r.key)} aria-label={`Tick ${r.name}`} /></td>
                <td className="min-w-[8rem] py-2 pr-3">
                  <p className="font-medium text-slate-900 dark:text-slate-100">
                    {r.name}{savedKey === r.key && <span className="ml-2 text-xs font-normal text-emerald-600">✓ saved</span>}
                  </p>
                  <p className="text-xs text-slate-500">{r.key === "unassigned" ? "Jobs with no assigned user" : `${r.role === "gk2" ? "Gate Keeper 2" : "Operator"}${r.active ? "" : " · disabled"}`}</p>
                </td>
                <td className="pr-2"><Toggle checked={r.auto_print} label={`Auto print for ${r.name}`} onChange={() => save(r, { auto_print: !r.auto_print })} /></td>
                <td className="pr-2">
                  <select className={`${cell} w-36`} value={r.print_when} onChange={(e) => save(r, { print_when: e.target.value as PrintProfile["print_when"] })}>
                    {Object.entries(api.PRINT_WHEN_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                </td>
                <td className="pr-2">
                  <select className={`${cell} w-40`} value={r.printer_id ?? ""} onChange={(e) => save(r, { printer_id: e.target.value || null })}>
                    <option value="">— none —</option>
                    {activePrinters.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                  </select>
                </td>
                <td className="pr-2">
                  <input className={`${cell} w-36`} defaultValue={r.desk} maxLength={120} key={`${r.key}-${r.desk}`}
                    placeholder={r.key === "unassigned" ? "Give to team lead" : "1st floor, Row B"}
                    onBlur={(e) => { if (e.target.value.trim() !== r.desk) save(r, { desk: e.target.value }); }} />
                </td>
                <td className="pr-2">
                  <select className={`${cell} w-[5.5rem]`} value={r.copies ?? ""} onChange={(e) => save(r, { copies: e.target.value ? Number(e.target.value) : null })}>
                    <option value="">Default</option>
                    {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}</option>)}
                  </select>
                </td>
                <td className="whitespace-nowrap">
                  <input type="time" className={`${cell} w-[5.8rem]`} defaultValue={r.hours_from} key={`${r.key}-f-${r.hours_from}`}
                    onBlur={(e) => { if (e.target.value !== r.hours_from) save(r, { hours_from: e.target.value }); }} />
                  <span className="mx-0.5 text-slate-400">–</span>
                  <input type="time" className={`${cell} w-[5.8rem]`} defaultValue={r.hours_to} key={`${r.key}-t-${r.hours_to}`}
                    onBlur={(e) => { if (e.target.value !== r.hours_to) save(r, { hours_to: e.target.value }); }} />
                </td>
              </tr>
            ))}
            {shown.length === 0 && <tr><td colSpan={8} className="py-6 text-center text-slate-400">No one matches.</td></tr>}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-xs text-slate-500">Copies “Default” = the printer’s own setting. Empty print hours = any time. Only the Tenant Admin can change these; users see their own setting in Print pages.</p>
    </section>
  );
}
