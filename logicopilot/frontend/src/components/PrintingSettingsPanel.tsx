/** Office printing settings for one customer (2026-11-29, P2) - shared by the Tenant Admin
 *  (Printers page) and the SaaS Admin (Tenants > Printing, `canAllow`).
 *
 *  The SaaS Admin's "Allow" gates everything. Under it: automatic printing on/off, the cover
 *  sheet, the print agents (office PCs) with their one-time pairing codes, the printers each
 *  agent reaches (with Test print), and the latest prints. */
import { useCallback, useEffect, useState } from "react";
import axios from "axios";
import * as api from "../api/printing";
import type { OfficePrinter, PrintAgent, PrintJobRow, PrintSettings, PrinterInput } from "../api/printing";
import { Modal } from "./ui/Modal";
import { Toggle } from "./ui/Toggle";
import { PrintPeopleSection } from "./PrintPeopleSection";
import { PrintingMonitorPanel } from "./PrintingMonitorPanel";
import { formatDateTime } from "../utils/dateTime";

function errText(e: unknown) {
  return axios.isAxiosError(e) && typeof e.response?.data?.detail === "string" ? e.response.data.detail : "Could not save. Try again.";
}

const STATUS_TONE: Record<string, string> = {
  queued: "bg-sky-100 text-sky-800 dark:bg-sky-500/15 dark:text-sky-300",
  printing: "bg-indigo-100 text-indigo-800 dark:bg-indigo-500/15 dark:text-indigo-300",
  printed: "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300",
  failed: "bg-rose-100 text-rose-800 dark:bg-rose-500/15 dark:text-rose-300",
  expired: "bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300",
  cancelled: "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300",
};
const KIND_LABEL: Record<string, string> = {
  test: "Test", manual: "Sent by hand", ready_for_review: "Auto · ready for review", after_erp: "Auto · after ERP",
};
const EMPTY_PRINTER: PrinterInput = { agent_id: "", name: "", location: "", device: "", copies: 1, duplex: false, tray: "", staple: false, active: true };

function Section({ title, hint, action, children }: { title: string; hint?: string; action?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="font-semibold text-slate-900 dark:text-slate-50">{title}</h3>
          {hint && <p className="mt-0.5 text-xs text-slate-500">{hint}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}

const btn = "rounded-lg border border-slate-200 px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800";
const btnPrimary = "rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50";
const field = "w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm focus:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-100 dark:border-slate-700 dark:bg-slate-900 dark:focus:ring-indigo-500/20";

export function PrintingSettingsPanel({ tenantId, canAllow }: { tenantId?: string; canAllow: boolean }) {
  const [settings, setSettings] = useState<PrintSettings | null>(null);
  const [agents, setAgents] = useState<PrintAgent[]>([]);
  const [printers, setPrinters] = useState<OfficePrinter[]>([]);
  const [jobs, setJobs] = useState<PrintJobRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [pairing, setPairing] = useState<{ name: string; code: string; minutes: number } | null>(null);
  const [newAgent, setNewAgent] = useState<string | null>(null);
  const [editing, setEditing] = useState<{ id: string | null; form: PrinterInput } | null>(null);

  const loadAll = useCallback(async () => {
    try {
      const s = await api.getSettings(tenantId);
      setSettings(s);
      if (s.allowed) {
        const [a, p, j] = await Promise.all([api.listAgents(tenantId), api.listPrinters(tenantId), api.listPrintJobs(tenantId)]);
        setAgents(a);
        setPrinters(p);
        setJobs(j);
      }
    } catch (e) {
      setError(errText(e));
    }
  }, [tenantId]);

  useEffect(() => {
    loadAll();
    const t = window.setInterval(loadAll, 15000);
    return () => window.clearInterval(t);
  }, [loadAll]);

  async function run(key: string, fn: () => Promise<unknown>, done?: string) {
    setBusy(key);
    setError(null);
    setNote(null);
    try {
      await fn();
      if (done) setNote(done);
      await loadAll();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(null);
    }
  }

  if (!settings) return <p className="text-sm text-slate-400">{error ?? "Loading…"}</p>;
  const agentName = (id: string) => agents.find((a) => a.id === id)?.name ?? "—";
  const printerName = (id: string) => printers.find((p) => p.id === id)?.name ?? "—";
  const liveAgents = agents.filter((a) => !a.revoked);

  return (
    <div className="space-y-5">
      {/* Customer switch */}
      <div className={`flex items-center gap-4 rounded-2xl border p-4 ${settings.allowed
        ? "border-emerald-200 bg-emerald-50/70 dark:border-emerald-500/30 dark:bg-emerald-500/10"
        : "border-slate-200 bg-slate-50 dark:border-slate-700 dark:bg-slate-800/40"}`}>
        <div className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl text-lg ${settings.allowed
          ? "bg-emerald-100 dark:bg-emerald-500/20" : "bg-slate-200 dark:bg-slate-700"}`}>🖨</div>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <p className="font-semibold text-slate-900 dark:text-slate-50">Office printing for {settings.tenant_name}</p>
            <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${settings.allowed
              ? "bg-emerald-600 text-white" : "bg-slate-300 text-slate-700 dark:bg-slate-600 dark:text-slate-100"}`}>
              {settings.allowed ? "Allowed" : "Not allowed"}
            </span>
          </div>
          <p className="mt-0.5 text-xs text-slate-600 dark:text-slate-400">
            {canAllow
              ? "SaaS Admin switch. Turning it off stops all printing for this customer (waiting prints are cancelled); agents and printers are kept."
              : settings.allowed ? "Allowed by the SaaS Admin." : "Ask the SaaS Admin to allow office printing for your company."}
          </p>
        </div>
        {canAllow && (
          <Toggle checked={settings.allowed} disabled={busy === "allowed"} label="Allow office printing"
            onChange={() => run("allowed", () => api.setAllowed(settings.tenant_id, !settings.allowed))} />
        )}
      </div>

      {error && <p className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">{error}</p>}
      {note && <p className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800 dark:bg-emerald-500/10 dark:text-emerald-300">{note}</p>}

      {settings.allowed && (
        <>
          {!tenantId && <PrintingMonitorPanel allCustomers={false} compact />}
          <Section title="Printing options">
            <div className="divide-y divide-slate-100 dark:divide-slate-800">
              <div className="flex items-center gap-4 py-3 first:pt-0">
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-medium text-slate-900 dark:text-slate-100">Automatic printing</p>
                  <p className="text-xs text-slate-500">Each job prints by itself, once, on its assigned user’s printer at the moment set in “Who prints what” below (ready for review, or after the ERP entry). Only jobs from the moment you switch this on.</p>
                </div>
                <Toggle checked={settings.auto_print_enabled} disabled={busy === "auto"} label="Automatic printing"
                  onChange={() => run("auto", () => api.saveSettings({ auto_print_enabled: !settings.auto_print_enabled }, tenantId))} />
              </div>
              <div className="flex items-center gap-4 py-3 last:pb-0">
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-medium text-slate-900 dark:text-slate-100">Cover sheet</p>
                  <p className="text-xs text-slate-500">A first page with the assigned user&apos;s name in large letters and the job, so printed sets are easy to sort and hand out.</p>
                </div>
                <Toggle checked={settings.cover_sheet} disabled={busy === "cover"} label="Cover sheet"
                  onChange={() => run("cover", () => api.saveSettings({ cover_sheet: !settings.cover_sheet }, tenantId))} />
              </div>
            </div>
          </Section>

          <Section title="Print agents" hint="A print agent is a small program on an always-on office PC or Raspberry Pi. It collects Cargora's prints over the internet and sends them to your printers - nothing is opened on your network."
            action={<button className={btnPrimary} onClick={() => setNewAgent("")}>+ Add agent</button>}>
            {liveAgents.length === 0 ? (
              <p className="text-sm text-slate-500">No agent yet. Add one, then install it on the office computer with the pairing code.</p>
            ) : (
              <ul className="divide-y divide-slate-100 dark:divide-slate-800">
                {liveAgents.map((a) => (
                  <li key={a.id} className="flex flex-wrap items-center gap-3 py-3">
                    <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${a.online ? "bg-emerald-500" : a.paired ? "bg-rose-500" : "bg-slate-300"}`} />
                    <div className="min-w-0 flex-1">
                      <p className="text-sm font-medium text-slate-900 dark:text-slate-100">{a.name}</p>
                      <p className="text-xs text-slate-500">
                        {!a.paired ? "Waiting to be installed (pairing code issued)"
                          : a.online ? `Online · ${a.platform} · agent ${a.version}`
                          : `Offline · last seen ${a.last_seen_at ? formatDateTime(a.last_seen_at) : "never"}`}
                        {a.printers_seen.length > 0 && ` · sees ${a.printers_seen.length} printer${a.printers_seen.length > 1 ? "s" : ""}`}
                      </p>
                    </div>
                    <button className={btn} disabled={busy !== null}
                      onClick={() => run(`code-${a.id}`, async () => {
                        const r = await api.newPairingCode(a.id, tenantId);
                        setPairing({ name: a.name, code: r.pairing_code, minutes: r.valid_minutes });
                      })}>New pairing code</button>
                    <button className={`${btn} text-rose-700 dark:text-rose-300`} disabled={busy !== null}
                      onClick={() => { if (window.confirm(`Revoke "${a.name}"? It stops printing at once.`)) run(`rev-${a.id}`, () => api.revokeAgent(a.id, tenantId), "Agent revoked."); }}>Revoke</button>
                  </li>
                ))}
              </ul>
            )}
          </Section>

          <Section title="Printers" hint="The printers each agent can reach. Use a name people recognise, e.g. “1st floor – Canon”."
            action={<button className={btnPrimary} disabled={liveAgents.length === 0}
              onClick={() => setEditing({ id: null, form: { ...EMPTY_PRINTER, agent_id: liveAgents[0]?.id ?? "" } })}>+ Add printer</button>}>
            {printers.length === 0 ? (
              <p className="text-sm text-slate-500">{liveAgents.length === 0 ? "Add an agent first." : "No printer yet."}</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
                    <tr className="border-b border-slate-200 dark:border-slate-700"><th className="py-2">Printer</th><th>Agent</th><th>Settings</th><th /></tr>
                  </thead>
                  <tbody>
                    {printers.map((p) => (
                      <tr key={p.id} className={`border-b border-slate-100 dark:border-slate-800 ${p.active ? "" : "opacity-50"}`}>
                        <td className="py-2.5">
                          <p className="font-medium text-slate-900 dark:text-slate-100">{p.name}{!p.active && " (off)"}</p>
                          <p className="text-xs text-slate-500">{[p.location, p.device].filter(Boolean).join(" · ")}</p>
                        </td>
                        <td className="text-slate-600 dark:text-slate-300">{agentName(p.agent_id)}</td>
                        <td className="text-xs text-slate-500">{p.copies} cop{p.copies > 1 ? "ies" : "y"} · {p.duplex ? "double-sided" : "single-sided"}{p.staple ? " · staple" : ""}{p.tray ? ` · tray ${p.tray}` : ""}</td>
                        <td className="whitespace-nowrap py-2 text-right">
                          <button className={`${btn} mr-1`} disabled={busy !== null || !p.active}
                            onClick={() => run(`test-${p.id}`, async () => {
                              const r = await api.testPrint(p.id, tenantId);
                              setNote(r.agent_online ? `Test print sent to ${p.name}.` : `Test print queued for ${p.name} - its agent is offline, it prints when the agent is back.`);
                            })}>{busy === `test-${p.id}` ? "Sending…" : "Test print"}</button>
                          <button className={`${btn} mr-1`} onClick={() => setEditing({ id: p.id, form: { ...p } })}>Edit</button>
                          {p.active && (
                            <button className={`${btn} text-rose-700 dark:text-rose-300`} disabled={busy !== null}
                              onClick={() => { if (window.confirm(`Turn off "${p.name}"? Waiting prints for it are cancelled.`)) run(`rm-${p.id}`, () => api.removePrinter(p.id, tenantId), "Printer turned off."); }}>Turn off</button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Section>

          <PrintPeopleSection tenantId={tenantId} printers={printers} autoPrintEnabled={settings.auto_print_enabled} />

          <Section title="Recent prints" hint="Refreshes every 15 seconds.">
            {jobs.length === 0 ? <p className="text-sm text-slate-500">Nothing printed yet.</p> : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
                    <tr className="border-b border-slate-200 dark:border-slate-700"><th className="py-2">When</th><th>What</th><th>Printer</th><th>Status</th><th /></tr>
                  </thead>
                  <tbody>
                    {jobs.map((j) => (
                      <tr key={j.id} className="border-b border-slate-100 align-top dark:border-slate-800">
                        <td className="whitespace-nowrap py-2 text-xs text-slate-500">{formatDateTime(j.created_at)}</td>
                        <td className="py-2">
                          <p className="text-slate-800 dark:text-slate-100">{j.title}</p>
                          <p className="text-xs text-slate-500">{KIND_LABEL[j.kind] ?? j.kind} · {j.pages} page{j.pages === 1 ? "" : "s"}{j.copies > 1 ? ` × ${j.copies}` : ""}</p>
                        </td>
                        <td className="py-2 text-slate-600 dark:text-slate-300">{printerName(j.printer_id)}</td>
                        <td className="py-2">
                          <span className={`rounded-md px-2 py-0.5 text-[11px] font-semibold ${STATUS_TONE[j.status] ?? STATUS_TONE.cancelled}`}>{j.status}</span>
                          {j.possibly_duplicate && <span className="ml-1 rounded-md bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800" title="Sent again after the agent lost contact - it may have printed twice">may be twice</span>}
                          {j.error && <p className="mt-1 max-w-xs text-xs text-rose-600 dark:text-rose-400">{j.error}</p>}
                        </td>
                        <td className="whitespace-nowrap py-2 text-right">
                          {j.status === "failed" && <button className={btn} disabled={busy !== null} onClick={() => run(`retry-${j.id}`, () => api.retryPrintJob(j.id, tenantId), "Sent again.")}>Retry</button>}
                          {(j.status === "queued" || j.status === "printing") && <button className={btn} disabled={busy !== null} onClick={() => run(`cancel-${j.id}`, () => api.cancelPrintJob(j.id, tenantId))}>Cancel</button>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Section>
        </>
      )}

      {/* Add agent */}
      <Modal open={newAgent !== null} onClose={() => setNewAgent(null)} title="Add a print agent">
        <form className="space-y-4" onSubmit={(e) => {
          e.preventDefault();
          const name = (newAgent ?? "").trim();
          if (!name) return;
          run("add-agent", async () => {
            const r = await api.addAgent(name, tenantId);
            setNewAgent(null);
            setPairing({ name, code: r.pairing_code, minutes: r.valid_minutes });
          });
        }}>
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200">Name
            <input autoFocus className={`${field} mt-1`} value={newAgent ?? ""} maxLength={120} placeholder="e.g. Chennai office PC"
              onChange={(e) => setNewAgent(e.target.value)} />
          </label>
          <div className="flex justify-end gap-2">
            <button type="button" className={btn} onClick={() => setNewAgent(null)}>Cancel</button>
            <button type="submit" className={btnPrimary} disabled={!newAgent?.trim() || busy === "add-agent"}>Add and get code</button>
          </div>
        </form>
      </Modal>

      {/* Pairing code - shown once */}
      <Modal open={pairing !== null} onClose={() => setPairing(null)} title={`Pairing code · ${pairing?.name ?? ""}`}>
        {pairing && (
          <div className="space-y-4 text-sm">
            <div className="rounded-xl bg-indigo-50 py-5 text-center dark:bg-indigo-500/10">
              <p className="font-mono text-3xl font-bold tracking-[0.3em] text-indigo-700 dark:text-indigo-300">{pairing.code}</p>
              <p className="mt-1 text-xs text-slate-500">Works once, for {pairing.minutes} minutes. It is not shown again.</p>
            </div>
            <button type="button" className={btn} onClick={() => navigator.clipboard?.writeText(pairing.code)}>Copy code</button>
            <div className="space-y-1 text-slate-600 dark:text-slate-300">
              <p className="font-medium text-slate-900 dark:text-slate-100">On the office computer</p>
              <p>1. Copy the Cargora Print Agent folder there (Python 3 needed; on Windows also SumatraPDF.exe).</p>
              <p>2. Run:</p>
              <pre className="overflow-x-auto rounded-lg bg-slate-900 p-3 text-xs text-slate-100">python cargora_print_agent.py --server {window.location.origin} --pair {pairing.code}</pre>
              <p>3. Set it to start with the computer (see the agent&apos;s README), then add the printer here and press Test print.</p>
            </div>
            <div className="flex justify-end"><button type="button" className={btnPrimary} onClick={() => setPairing(null)}>Done</button></div>
          </div>
        )}
      </Modal>

      {/* Add / edit printer */}
      <Modal open={editing !== null} onClose={() => setEditing(null)} title={editing?.id ? "Edit printer" : "Add a printer"} maxWidth="max-w-lg">
        {editing && (() => {
          const f = editing.form;
          const set = (patch: Partial<PrinterInput>) => setEditing({ ...editing, form: { ...f, ...patch } });
          const seen = agents.find((a) => a.id === f.agent_id)?.printers_seen ?? [];
          return (
            <form className="space-y-3" onSubmit={(e) => {
              e.preventDefault();
              run("save-printer", async () => {
                if (editing.id) await api.editPrinter(editing.id, f, tenantId);
                else await api.addPrinter(f, tenantId);
                setEditing(null);
              }, editing.id ? "Printer saved." : "Printer added - press Test print to check it.");
            }}>
              {!editing.id && (
                <label className="block text-sm font-medium text-slate-700 dark:text-slate-200">Agent (the computer that reaches it)
                  <select className={`${field} mt-1`} value={f.agent_id} onChange={(e) => set({ agent_id: e.target.value })}>
                    {liveAgents.map((a) => <option key={a.id} value={a.id}>{a.name}{a.online ? "" : " (offline)"}</option>)}
                  </select>
                </label>
              )}
              <label className="block text-sm font-medium text-slate-700 dark:text-slate-200">Name
                <input className={`${field} mt-1`} required maxLength={120} value={f.name} placeholder="1st floor – Canon iR-ADV" onChange={(e) => set({ name: e.target.value })} />
              </label>
              <label className="block text-sm font-medium text-slate-700 dark:text-slate-200">Location
                <input className={`${field} mt-1`} maxLength={120} value={f.location} placeholder="Chennai, 1st floor" onChange={(e) => set({ location: e.target.value })} />
              </label>
              <label className="block text-sm font-medium text-slate-700 dark:text-slate-200">Device
                <input className={`${field} mt-1 font-mono`} required maxLength={255} value={f.device} list="printers-seen"
                  placeholder="Printer name on that computer, or socket://192.168.1.50:9100" onChange={(e) => set({ device: e.target.value })} />
                <datalist id="printers-seen">{seen.map((p) => <option key={p.name} value={p.name} />)}</datalist>
                <span className="mt-1 block text-xs font-normal text-slate-500">
                  {seen.length ? `This agent sees: ${seen.map((p) => p.name).join(", ")}` : "The printer's name as the computer shows it, or socket://<ip>:9100 for a network printer that prints PDF directly."}
                </span>
              </label>
              <div className="grid grid-cols-2 gap-3">
                <label className="block text-sm font-medium text-slate-700 dark:text-slate-200">Copies
                  <input type="number" min={1} max={10} className={`${field} mt-1`} value={f.copies} onChange={(e) => set({ copies: Math.max(1, Math.min(10, Number(e.target.value) || 1)) })} />
                </label>
                <label className="block text-sm font-medium text-slate-700 dark:text-slate-200">Paper tray
                  <input className={`${field} mt-1`} maxLength={60} value={f.tray} placeholder="(printer default)" onChange={(e) => set({ tray: e.target.value })} />
                </label>
              </div>
              <div className="flex flex-wrap gap-5 pt-1 text-sm text-slate-700 dark:text-slate-200">
                <label className="flex items-center gap-2"><input type="checkbox" checked={f.duplex} onChange={(e) => set({ duplex: e.target.checked })} /> Double-sided</label>
                <label className="flex items-center gap-2"><input type="checkbox" checked={f.staple} onChange={(e) => set({ staple: e.target.checked })} /> Staple each set</label>
                {editing.id && <label className="flex items-center gap-2"><input type="checkbox" checked={f.active} onChange={(e) => set({ active: e.target.checked })} /> On</label>}
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button type="button" className={btn} onClick={() => setEditing(null)}>Cancel</button>
                <button type="submit" className={btnPrimary} disabled={busy === "save-printer" || !f.agent_id}>Save</button>
              </div>
            </form>
          );
        })()}
      </Modal>
    </div>
  );
}
