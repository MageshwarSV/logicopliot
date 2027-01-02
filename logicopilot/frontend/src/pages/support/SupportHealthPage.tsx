/** Production Support - Application Health (S2) and alert settings (S5): every part of the
 *  system, the queues and servers, the SLA minutes and who gets alert emails. */
import { useCallback, useEffect, useState } from "react";
import axios from "axios";
import { Card } from "../../components/ui/Card";
import { Alert } from "../../components/ui/Alert";
import { Toggle } from "../../components/ui/Toggle";
import * as supportApi from "../../api/support";
import type { ManagerMail, SupportActivity, SupportHealth, SupportSettings } from "../../api/support";
import { MonitorIcon } from "../../components/ui/icons";
import { PrintingMonitorPanel } from "../../components/PrintingMonitorPanel";
import { ActivityList, Badge, SectionCard, STATUS_STYLE, formatWhen, SupportFrame } from "./supportUi";

function errText(err: unknown, fallback: string): string {
  return axios.isAxiosError(err) && typeof err.response?.data?.detail === "string" ? err.response.data.detail : fallback;
}

/** The Cc box is typed as text. */
function toDraft(saved: Record<string, ManagerMail> | undefined) {
  return Object.fromEntries(Object.entries(saved ?? {}).map(([id, m]) => [id, { mode: m.mode, cc: m.cc.join(", ") }]));
}

export function SupportHealthPage() {
  const [health, setHealth] = useState<SupportHealth | null>(null);
  const [settings, setSettings] = useState<SupportSettings | null>(null);
  const [alerts, setAlerts] = useState<SupportActivity[]>([]);
  const [emails, setEmails] = useState("");
  const [sla, setSla] = useState<Record<string, number>>({});
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [recover, setRecover] = useState<string[]>([]);
  const [retry, setRetry] = useState<string[]>([]);
  const [archiveDups, setArchiveDups] = useState(true);
  const [archiveMissing, setArchiveMissing] = useState<string[]>([]);
  const [managerMail, setManagerMail] = useState<Record<string, { mode: ManagerMail["mode"]; cc: string }>>({});

  const load = useCallback(async () => {
    setError(null);
    try {
      const [h, s, a] = await Promise.all([supportApi.getHealth(), supportApi.getSettings(), supportApi.getActivity({ kind: "alert", limit: 20 })]);
      setHealth(h);
      setAlerts(a);
      setSettings((prev) => {
        if (!prev) {
          setEmails(s.alert_emails.join(", "));
          setSla(s.sla);
          setRecover(s.auto_recover_tenants ?? []);
          setRetry(s.auto_retry_tenants ?? []);
          setArchiveDups(s.auto_archive_duplicates ?? true);
          setArchiveMissing(s.archive_missing_docs_tenants ?? []);
          setManagerMail(toDraft(s.manager_mail));
        }
        return s;
      });
    } catch (err) {
      setError(errText(err, "Could not load health."));
    }
  }, []);

  useEffect(() => {
    load();
    const t = window.setInterval(load, 30000);
    return () => window.clearInterval(t);
  }, [load]);

  async function save() {
    setBusy(true);
    setNote(null);
    setError(null);
    try {
      const s = await supportApi.saveSettings({
        sla, alert_emails: emails.split(/[,\s;]+/).map((e) => e.trim()).filter(Boolean), auto_recover_tenants: recover, auto_retry_tenants: retry,
        auto_archive_duplicates: archiveDups, archive_missing_docs_tenants: archiveMissing,
        manager_mail: Object.fromEntries(Object.entries(managerMail).map(([id, m]) => [id, { mode: m.mode, cc: m.cc.split(/[,\s;]+/).filter(Boolean) }])),
      });
      setSettings(s);
      setEmails(s.alert_emails.join(", "));
      setSla(s.sla);
      setRecover(s.auto_recover_tenants ?? []);
      setRetry(s.auto_retry_tenants ?? []);
      setArchiveDups(s.auto_archive_duplicates ?? true);
      setArchiveMissing(s.archive_missing_docs_tenants ?? []);
      setManagerMail(toDraft(s.manager_mail));
      setNote("Saved.");
    } catch (err) {
      setError(errText(err, "Could not save."));
    } finally {
      setBusy(false);
    }
  }

  async function test() {
    setBusy(true);
    setNote(null);
    setError(null);
    try {
      const r = await supportApi.testAlert();
      setNote(`Test email sent to ${r.sent_to.join(", ")}.`);
    } catch (err) {
      setError(errText(err, "Could not send the test email."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <SupportFrame title="Application Health" icon={<MonitorIcon className="h-6 w-6" />} subtitle="Every part of Cargora, checked every 30 seconds.">
      <div className="space-y-5">
        {error && <Alert>{error}</Alert>}
        <SectionCard title="Systems" icon={<MonitorIcon className="h-5 w-5" />}
          extra={<>
            {health && <Badge tone={STATUS_STYLE[health.status].tone}>{health.status === "ok" ? "All systems healthy" : STATUS_STYLE[health.status].label}</Badge>}
            <span className="text-xs text-slate-500">Checked {formatWhen(health?.checked_at ?? null)}</span>
          </>}>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
            {(health?.components ?? []).map((c) => (
              <div key={c.key} className={`rounded-xl border-l-4 border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900 ${
                c.status === "ok" ? "border-l-emerald-500" : c.status === "down" ? "border-l-rose-500 bg-rose-50/40" : c.status === "warn" ? "border-l-amber-400" : "border-l-slate-300"}`}>
                <div className="flex items-center justify-between gap-2">
                  <span className="flex items-center gap-2 font-semibold text-slate-900 dark:text-slate-50">
                    <span className={`h-2.5 w-2.5 rounded-full ${STATUS_STYLE[c.status].dot}`} />
                    {c.label}
                  </span>
                  <Badge tone={STATUS_STYLE[c.status].tone} dot={false}>{STATUS_STYLE[c.status].label}</Badge>
                </div>
                <p className="mt-1.5 text-sm text-slate-600 dark:text-slate-300">{c.detail}</p>
              </div>
            ))}
          </div>
        </SectionCard>

        <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
          <Card className="p-5">
            <h2 className="mb-3 font-semibold text-slate-900 dark:text-slate-50">Queues</h2>
            {(health?.queues ?? []).length === 0 ? (
              <p className="text-sm text-slate-500">No Redis queues on this server.</p>
            ) : (
              <table className="w-full text-sm">
                <thead className="text-left text-slate-500"><tr><th>Queue</th><th className="text-right">Waiting</th><th className="text-right">Running</th><th className="text-right">Oldest wait</th></tr></thead>
                <tbody>
                  {health!.queues.map((q) => (
                    <tr key={q.name} className={`border-t border-slate-100 dark:border-slate-800 ${q.stale ? "text-rose-700 dark:text-rose-300" : ""}`}>
                      <td className="py-1.5">{q.label}</td>
                      <td className="text-right tabular-nums">{q.waiting}</td>
                      <td className="text-right tabular-nums">{q.running}</td>
                      <td className="text-right tabular-nums">{q.oldest_wait_seconds != null ? `${Math.round(q.oldest_wait_seconds / 60)} min` : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <h3 className="mb-2 mt-5 text-sm font-semibold text-slate-900 dark:text-slate-50">Servers reporting</h3>
            {(health?.servers ?? []).length === 0 ? (
              <p className="text-sm text-slate-500">No heartbeats (needs Redis).</p>
            ) : (
              <ul className="space-y-1 text-sm">
                {health!.servers.map((s) => (
                  <li key={`${s.host}-${s.role}`} className="flex justify-between">
                    <span>{s.host} <span className="text-slate-500">({s.role})</span></span>
                    <span className="text-slate-500">seen {s.seen_seconds_ago}s ago</span>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card className="p-5">
            <h2 className="mb-1 font-semibold text-slate-900 dark:text-slate-50">Alerts &amp; SLA</h2>
            <p className="mb-3 text-xs text-slate-500">
              Checked every 5 minutes: a part down, a stuck queue, new failed jobs, jobs past the SLA. Each alert shows below and is emailed (once an hour at most per problem).
            </p>
            {settings && !settings.email_configured && (
              <p className="mb-3 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:bg-amber-500/10 dark:text-amber-200">
                Email is not set up on the server yet (SMTP settings). Alerts are still listed here.
              </p>
            )}
            <label className="block text-sm font-medium text-slate-700 dark:text-slate-300">Alert emails (comma separated)</label>
            <textarea value={emails} onChange={(e) => setEmails(e.target.value)} rows={2}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-900" placeholder="support@axioralabs.ai" />
            <div className="mt-3 grid grid-cols-2 gap-3">
              {Object.keys(settings?.defaults ?? {}).map((k) => (
                <label key={k} className="text-sm">
                  <span className="text-slate-700 dark:text-slate-300">{settings?.labels?.[k] ?? k} (min)</span>
                  <input type="number" min={1} value={sla[k] ?? ""} onChange={(e) => setSla({ ...sla, [k]: Number(e.target.value) })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 dark:border-slate-700 dark:bg-slate-900" />
                </label>
              ))}
            </div>
            <div className="mt-4 rounded-lg border border-slate-200 p-3">
              <p className="text-sm font-semibold text-ink">Auto-recover stuck jobs</p>
              <p className="mb-2 text-xs text-slate-500">
                Every 5 minutes: a job stuck for 3 x its SLA is put back in its queue once; if it sticks again it goes to a
                person (reading back to draft, ERP marked failed) and an alert is raised. A job that already has its ERP job
                number is never run again. Every action shows in Activity.
              </p>
              <div className="flex flex-wrap gap-x-4 gap-y-1.5">
                {(settings?.customers ?? []).map((c) => (
                  <label key={c.id} className="flex items-center gap-2 text-sm text-slate-700">
                    <input type="checkbox" className="h-4 w-4 rounded border-slate-300 text-brand-600" checked={recover.includes(c.id)}
                      onChange={(e) => setRecover(e.target.checked ? [...recover, c.id] : recover.filter((x) => x !== c.id))} />
                    {c.name}
                  </label>
                ))}
              </div>
            </div>
            <div className="mt-3 rounded-lg border border-slate-200 p-3">
              <p className="text-sm font-semibold text-ink">Retry temporary ERP failures</p>
              <p className="mb-2 text-xs text-slate-500">
                A login drop, a server restart, a pop-up, the robot stuck with no message or a timeout is retried by itself up to
                2 times (after 2 and 10 minutes) - only when the job has no ERP job number and the ERP job register does not show
                it. A refused value, a missing quotation or similar always goes to a person. Every retry shows in Activity.
              </p>
              <div className="flex flex-wrap gap-x-4 gap-y-1.5">
                {(settings?.customers ?? []).map((c) => (
                  <label key={c.id} className="flex items-center gap-2 text-sm text-slate-700">
                    <input type="checkbox" className="h-4 w-4 rounded border-slate-300 text-brand-600" checked={retry.includes(c.id)}
                      onChange={(e) => setRetry(e.target.checked ? [...retry, c.id] : retry.filter((x) => x !== c.id))} />
                    {c.name}
                  </label>
                ))}
              </div>
            </div>
            <div className="mt-3 flex items-start justify-between gap-3 rounded-lg border border-slate-200 p-3">
              <div>
                <p className="text-sm font-semibold text-ink">Archive duplicate jobs by themselves</p>
                <p className="text-xs text-slate-500">
                  A job Cargora marks as a possible duplicate is archived when its first job is fine (still there, not failed):
                  hidden from the customer's Jobs list, kept with its link, and can be restored from Job Monitoring &gt; Duplicate jobs.
                  If the first job is deleted later, its archived copies come back on the list. Duplicate jobs are never counted as jobs.
                </p>
              </div>
              <Toggle checked={archiveDups} onChange={() => setArchiveDups(!archiveDups)} label="Archive duplicate jobs by themselves" />
            </div>
            <div className="mt-3 rounded-lg border border-slate-200 p-3">
              <p className="text-sm font-semibold text-ink">Archive jobs without the invoice, waybill and packing list</p>
              <p className="mb-2 text-xs text-slate-500">
                A job made from a mail that, after its first read, would wait under Missing Documents for an invoice, bill of
                lading / air waybill or packing list is archived instead: hidden from the Jobs lists, nothing deleted. Jobs a person
                made or re-read, and jobs waiting for a zip password, are left alone. The job's history says why.
              </p>
              <div className="flex flex-wrap gap-x-4 gap-y-1.5">
                {(settings?.customers ?? []).map((c) => (
                  <label key={c.id} className="flex items-center gap-2 text-sm text-slate-700">
                    <input type="checkbox" className="h-4 w-4 rounded border-slate-300 text-brand-600" checked={archiveMissing.includes(c.id)}
                      onChange={(e) => setArchiveMissing(e.target.checked ? [...archiveMissing, c.id] : archiveMissing.filter((x) => x !== c.id))} />
                    {c.name}
                  </label>
                ))}
              </div>
            </div>
            <div className="mt-3 rounded-lg border border-slate-200 p-3">
              <p className="text-sm font-semibold text-ink">Alert mails to the customer's managers</p>
              <p className="mb-2 text-xs text-slate-500">
                OOC / LEO copies that did not go out, and documents that could not be attached in the ERP. Each manager hears about
                the shipment types and branches set under Users &amp; Access &gt; Looks after, in one mail an hour at most, each item once.
                Test sends the same mails to the alert emails above instead.
              </p>
              <div className="space-y-2">
                {(settings?.customers ?? []).map((c) => {
                  const m = managerMail[c.id] ?? { mode: "off" as const, cc: "" };
                  return (
                    <div key={c.id} className="flex flex-wrap items-center gap-2 text-sm text-slate-700">
                      <span className="w-40 truncate" title={c.name}>{c.name}</span>
                      <select value={m.mode} aria-label={`Manager mails for ${c.name}`}
                        onChange={(e) => setManagerMail({ ...managerMail, [c.id]: { ...m, mode: e.target.value as ManagerMail["mode"] } })}
                        className="rounded-lg border border-slate-300 px-2 py-1 dark:border-slate-700 dark:bg-slate-900">
                        <option value="off">Off</option>
                        <option value="test">Test</option>
                        <option value="on">On</option>
                      </select>
                      {m.mode !== "off" && (
                        <input value={m.cc} onChange={(e) => setManagerMail({ ...managerMail, [c.id]: { ...m, cc: e.target.value } })}
                          placeholder="Cc (comma separated)" aria-label={`Cc for ${c.name}`}
                          className="min-w-0 flex-1 rounded-lg border border-slate-300 px-2 py-1 dark:border-slate-700 dark:bg-slate-900" />
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
            <div className="mt-4 flex items-center gap-2">
              <button type="button" onClick={save} disabled={busy} className="rounded-lg bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-500 disabled:opacity-60">Save</button>
              <button type="button" onClick={test} disabled={busy} className="rounded-lg border border-slate-300 px-4 py-2 text-sm font-semibold hover:bg-slate-50 disabled:opacity-60 dark:border-slate-700 dark:hover:bg-slate-800">Send test email</button>
              {note && <span className="text-sm text-emerald-700 dark:text-emerald-300">{note}</span>}
            </div>
          </Card>
        </div>

        <PrintingMonitorPanel allCustomers />

        <Card className="p-5">
          <h2 className="mb-2 font-semibold text-slate-900 dark:text-slate-50">Recent alerts</h2>
          <ActivityList items={alerts} empty="No alerts raised." />
        </Card>
      </div>
    </SupportFrame>
  );
}
