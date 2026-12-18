import { Fragment, useCallback, useEffect, useState } from "react";
import { ChevronDown, ChevronRight, ListChecks } from "lucide-react";
import { Card } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Pill, type Tone } from "../../components/ui/StatusBadge";
import { SectionHeading } from "../../components/ui/SectionHeading";
import * as api from "../../api/mailTableRuns";

const TONE: Record<string, Tone> = {
  waiting: "slate", running: "brand", done: "emerald", failed: "rose", skipped: "violet", stuck: "amber",
  check: "amber",
};
const LABEL: Record<string, string> = { check: "check ERP" };

function when(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString() : "";
}

/** Super Admin → Email Puller → Ex-Bond runs: every mail whose table is being entered into the
 *  ERP (one ERP run per BOE), what is waiting / running / done / failed / stuck, the job numbers,
 *  and the buttons to run failed or stuck BOEs again and to send the answer mail again. */
export function MailTableRunsCard() {
  const [data, setData] = useState<Awaited<ReturnType<typeof api.listTableRuns>> | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [detail, setDetail] = useState<Awaited<ReturnType<typeof api.getTableRun>> | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [shot, setShot] = useState<string | null>(null);
  // job numbers being typed in, per group
  const [typed, setTyped] = useState<Record<string, string>>({});

  const load = useCallback(async () => {
    try {
      setData(await api.listTableRuns());
      if (open) setDetail(await api.getTableRun(open));
    } catch {
      /* the next refresh tries again */
    }
  }, [open]);

  useEffect(() => {
    load();
    const t = setInterval(load, 15000);
    return () => clearInterval(t);
  }, [load]);

  async function toggle(id: string) {
    if (open === id) { setOpen(null); setDetail(null); return; }
    setOpen(id);
    setDetail(await api.getTableRun(id));
  }

  async function retry(runId: string, itemIds?: string[]) {
    setBusy(true); setMessage(null);
    try {
      const r = await api.retryTableRun(runId, itemIds);
      setMessage(r.queued ? `${r.queued} BOE(s) queued again.` : "Nothing failed or stuck to run again.");
      await load();
    } finally { setBusy(false); }
  }

  async function saveResult(itemId: string) {
    const value = (typed[itemId] ?? "").trim();
    if (!value) return;
    setBusy(true); setMessage(null);
    try {
      await api.setTableRunItemResult(itemId, value);
      setTyped((t) => ({ ...t, [itemId]: "" }));
      setMessage(`Job number ${value} saved — the reply goes again when nothing is left running.`);
      await load();
    } catch (err: any) {
      setMessage(err?.response?.data?.detail ?? "Could not save the job number.");
    } finally { setBusy(false); }
  }

  async function readAgain(runId: string) {
    setBusy(true); setMessage(null);
    try {
      const r = await api.readTableRunAgain(runId);
      setMessage(r.groups_total ? `Read again: ${r.groups_total} BOE(s) found.` : `Read again: ${r.note ?? "no table found."}`);
      setOpen(null); setDetail(null);
      await load();
    } catch (err: any) {
      setMessage(err?.response?.data?.detail ?? "The mail could not be read again.");
    } finally { setBusy(false); }
  }

  async function resend(runId: string) {
    setBusy(true); setMessage(null);
    try {
      const r = await api.resendTableRunReply(runId);
      setMessage(r.reply_error ? `Reply not sent: ${r.reply_error}` : "Reply sent again.");
      await load();
    } catch (err: any) {
      setMessage(err?.response?.data?.detail ?? "Reply could not be sent.");
    } finally { setBusy(false); }
  }

  const runs = data?.runs ?? [];
  return (
    <Card className="mt-6 p-5">
      <SectionHeading icon={<ListChecks />} title="Ex-Bond runs — mail tables entered into the ERP" />
      <p className="mb-3 text-xs text-slate-500">
        Each Ex-Bond mail's table, one ERP run per BOE. Refreshes every 15 seconds.
        {data && data.queue.redis ? ` Queue: ${data.queue.waiting} waiting, ${data.queue.running} running.` : ""}
      </p>
      {message && <p className="mb-2 text-xs text-slate-700">{message}</p>}
      {runs.length === 0 ? (
        <p className="text-sm text-slate-500">No Ex-Bond mail has been entered yet.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-slate-200 text-xs text-slate-500">
                <th className="px-2 py-2" />
                <th className="px-2 py-2">Received</th>
                <th className="px-2 py-2">Mail</th>
                <th className="px-2 py-2">Status</th>
                <th className="px-2 py-2">BOEs</th>
                <th className="px-2 py-2">Reply</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {runs.map((r) => (
                <Fragment key={r.id}>
                  <tr className="cursor-pointer hover:bg-slate-50" onClick={() => toggle(r.id)}>
                    <td className="px-2 py-2 text-slate-400">
                      {open === r.id ? <ChevronDown size={16} strokeWidth={1.75} /> : <ChevronRight size={16} strokeWidth={1.75} />}
                    </td>
                    <td className="whitespace-nowrap px-2 py-2 text-xs text-slate-500">{when(r.created_at)}</td>
                    <td className="px-2 py-2">
                      <p className="max-w-md truncate text-slate-800">{r.subject}</p>
                      <p className="text-xs text-slate-500">{r.sender}{r.dry_run ? " · dry run" : ""}</p>
                    </td>
                    <td className="px-2 py-2">
                      <div className="flex flex-wrap gap-1">
                        <Pill tone={TONE[r.status] ?? "slate"}>{r.status}</Pill>
                        {r.stuck > 0 && <Pill tone="amber">{r.stuck} stuck</Pill>}
                      </div>
                    </td>
                    <td className="whitespace-nowrap px-2 py-2 text-xs text-slate-600">
                      {(r.counts.done ?? 0) + (r.counts.skipped ?? 0)} / {r.groups_total} done
                      {r.counts.check ? ` · ${r.counts.check} check ERP` : ""}
                      {r.counts.failed ? ` · ${r.counts.failed} failed` : ""}
                      {r.counts.running ? ` · ${r.counts.running} running` : ""}
                      {r.counts.waiting ? ` · ${r.counts.waiting} waiting` : ""}
                    </td>
                    <td className="whitespace-nowrap px-2 py-2 text-xs">
                      {r.replied_at ? <span className="text-emerald-700">sent {when(r.replied_at)}</span>
                        : r.reply_error ? <span className="text-rose-700">not sent</span>
                        : r.reply_waiting ? <span className="text-amber-700">waiting – not all job numbers</span>
                        : <span className="text-slate-400">—</span>}
                    </td>
                  </tr>
                  {open === r.id && detail && (
                    <tr>
                      <td colSpan={6} className="bg-slate-50 px-4 py-3">
                        {detail.note && (
                          <p className={`mb-2 text-xs ${detail.status === "failed" ? "text-rose-700" : "text-slate-600"}`}>{detail.note}</p>
                        )}
                        {detail.reply_error && <p className="mb-2 text-xs text-rose-700">Reply: {detail.reply_error}</p>}
                        <div className="mb-2 flex flex-wrap gap-2">
                          {r.groups_total === 0 && r.status === "failed" && (
                            <Button size="sm" variant="secondary" disabled={busy} onClick={() => readAgain(r.id)}>
                              Read the mail again (with today's setup)
                            </Button>
                          )}
                          <Button size="sm" variant="secondary" disabled={busy} onClick={() => retry(r.id)}>
                            Run failed / stuck BOEs again (not "check ERP")
                          </Button>
                          <Button size="sm" variant="secondary" disabled={busy} onClick={() => resend(r.id)}>
                            {r.replied_at ? "Send the reply again" : "Send the reply now"}
                          </Button>
                        </div>
                        <table className="w-full text-left text-xs">
                          <thead>
                            <tr className="text-slate-500">
                              <th className="px-2 py-1">BOE</th>
                              <th className="px-2 py-1">Lines</th>
                              <th className="px-2 py-1">Status</th>
                              <th className="px-2 py-1">Job no / reason</th>
                              <th className="px-2 py-1" />
                            </tr>
                          </thead>
                          <tbody>
                            {detail.items.map((it) => (
                              <tr key={it.id} className="border-t border-slate-200 align-top">
                                <td className="px-2 py-1 font-medium text-slate-800">{it.group_key}</td>
                                <td className="px-2 py-1 text-slate-600">
                                  {it.lines} · {(it.rows["Part No"] ?? []).join(", ")}
                                </td>
                                <td className="px-2 py-1">
                                  <Pill tone={TONE[it.stuck ? "stuck" : it.status] ?? "slate"}>
                                    {it.stuck ? "stuck" : LABEL[it.status] ?? it.status}
                                  </Pill>
                                  {it.attempts > 1 && <span className="ml-1 text-slate-400">try {it.attempts}</span>}
                                </td>
                                <td className="max-w-md px-2 py-1">
                                  {it.result && <span className="font-medium text-emerald-700">{it.result}</span>}
                                  {it.error && <span className="block whitespace-normal text-rose-700">{it.error}</span>}
                                  {(it.status === "check" || it.status === "failed") && (
                                    <span className="mt-1 flex items-center gap-1">
                                      <input
                                        aria-label={`Job number for ${it.group_key}`}
                                        value={typed[it.id] ?? ""}
                                        onChange={(e) => setTyped((t) => ({ ...t, [it.id]: e.target.value }))}
                                        placeholder="job no from the ERP"
                                        className="w-44 rounded border border-slate-300 px-2 py-1 text-xs"
                                      />
                                      <Button size="sm" variant="secondary" disabled={busy || !(typed[it.id] ?? "").trim()}
                                        onClick={() => saveResult(it.id)}>
                                        Save job no
                                      </Button>
                                    </span>
                                  )}
                                </td>
                                <td className="whitespace-nowrap px-2 py-1">
                                  {it.has_screenshot && (
                                    <Button size="sm" variant="ghost" onClick={async () => setShot(await api.tableRunScreenshot(it.id))}>
                                      Screen
                                    </Button>
                                  )}
                                  {(it.status === "failed" || it.stuck) && (
                                    <Button size="sm" variant="ghost" disabled={busy} onClick={() => retry(r.id, [it.id])}>
                                      Retry
                                    </Button>
                                  )}
                                  {it.status === "check" && (
                                    <Button size="sm" variant="ghost" disabled={busy}
                                      title="Only when this BOE is NOT in the ERP - otherwise it is filed twice"
                                      onClick={() => retry(r.id, [it.id])}>
                                      Run again – not in ERP
                                    </Button>
                                  )}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {shot && (
        <div className="mt-3">
          <div className="mb-1 flex justify-end">
            <Button size="sm" variant="ghost" onClick={() => setShot(null)}>Close screen</Button>
          </div>
          <img src={shot} alt="The ERP screen at the end of this BOE's run" className="w-full rounded-lg border border-slate-200" />
        </div>
      )}
    </Card>
  );
}
