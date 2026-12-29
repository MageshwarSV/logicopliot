/** Tenant Admin > Daily Status Report: the company's DSRs - one per customer and branch, each in that customer's own
 *  Excel layout, filled from the ERP and the Cargora job, with values your team types, and mailed to the customer.
 *  Backend: app/api/v1/dsr.py, app/core/dsr.py, dsr_mail.py. */
import { useCallback, useEffect, useState } from "react";
import { CheckCircle2, ClipboardList, Download, History, Mail, Plus, RefreshCw, Send, Settings, Trash2, TriangleAlert } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Alert, InfoNote } from "../../components/ui/Alert";
import { Button } from "../../components/ui/Button";
import { Card, StatCard } from "../../components/ui/Card";
import { DataTable } from "../../components/ui/DataTable";
import { EmptyState } from "../../components/ui/EmptyState";
import { Select } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { Pill, StatusBadge, type Tone } from "../../components/ui/StatusBadge";
import { Tabs } from "../../components/ui/Tabs";
import * as api from "../../api/dsr";
import { apiError } from "../../api/onboardingTemplate";
import { formatDateTime } from "../../utils/dateTime";
import { ReportTab } from "./dsr/ReportTab";
import { SettingsTab } from "./dsr/SettingsTab";

const NEW = "new";
const MAIL: Record<string, [string, Tone]> = {
  sent: ["Sent", "emerald"], review: ["Waiting for you", "amber"], held: ["Held", "amber"], no_jobs: ["No jobs", "slate"],
  error: ["Failed", "rose"], sending: ["Not known if it went", "rose"],
};
const MODE: Record<api.MailMode, string> = { off: "Mail off", review: "Mail: review", auto: "Mail: automatic" };

export function DsrPage() {
  const [common, setCommon] = useState<api.DsrList | null>(null);
  const [id, setId] = useState("");
  const [dsr, setDsr] = useState<api.DsrDetail | null>(null);
  const [format, setFormat] = useState("");
  const [tab, setTab] = useState("report");
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const [busy, setBusy] = useState("");
  const [ask, setAsk] = useState<"" | "send" | "delete">("");
  const [hold, setHold] = useState("");

  const loadList = useCallback(async () => {
    try { const l = await api.listDsrs(); setCommon(l); return l; }
    catch (e) { setError(apiError(e, "Could not load the DSRs.")); return null; }
  }, []);
  const loadOne = useCallback(async (which: string) => {
    try { const d = await api.getDsr(which); setDsr(d); } catch (e) { setError(apiError(e, "Could not load the DSR.")); }
  }, []);
  useEffect(() => { void loadList().then((l) => setId(l?.profiles[0]?.id ?? "")); }, [loadList]);
  useEffect(() => { setDsr(null); if (id && id !== NEW) void loadOne(id); }, [id, loadOne]);

  const choose = (v: string) => { setId(v); setTab("report"); setError(""); setInfo(""); };
  const say = (text: string) => { setInfo(text); setError(""); };
  const act = async (name: string, what: () => Promise<void>, failed: string) => {
    setBusy(name);
    try { await what(); } catch (e) { setError(apiError(e, failed)); setInfo(""); } finally { setBusy(""); }
  };
  const send = (anyway: boolean) => act("send", async () => {
    const r = await api.sendDsr(id, anyway);
    if (r.hold) { setHold(r.hold); return; }
    setAsk(""); setHold("");
    if (r.status === "sent") say("The report was sent."); else setError(r.reason || "The report was not sent.");
    await loadOne(id);
  }, "Could not send the report.");
  const remove = () => act("delete", async () => {
    await api.deleteDsr(id);
    setAsk("");
    const l = await loadList();
    choose(l?.profiles[0]?.id ?? "");
    say("The DSR was removed.");
  }, "Could not remove the DSR.");

  const p = dsr?.profile;
  const start = common?.formats.find((f) => f.key === (format || common.formats[0]?.key))?.start;
  const shut = () => { setAsk(""); setHold(""); };

  return (
    <AppShell title="Daily Status Report" icon={<ClipboardList className="h-6 w-6" />}
      subtitle="Each customer's shipments in their own Excel layout - filled from the ERP, mailed by itself if you want.">
      <div className="grid gap-6">
        {error && !ask && <Alert>{error}</Alert>}
        {info && <p className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800">{info}</p>}

        {common && common.profiles.length === 0 && id !== NEW && (
          <Card><EmptyState icon={<ClipboardList />} title="No Daily Status Report yet" text="Make one per customer and branch. Pick the layout nearest to the customer's own and change what you need."
            action={<Button onClick={() => choose(NEW)}><Plus className="h-4 w-4" /> Add DSR</Button>} /></Card>
        )}

        {common && (common.profiles.length > 0 || id === NEW) && (
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div className="flex flex-wrap items-end gap-3">
              <div className="w-72">
                <Select label="DSR" id="dsr-pick" value={id} onChange={(e) => choose(e.target.value)}>
                  {common.profiles.map((x) => <option key={x.id} value={x.id}>{x.name} - {x.stream}{x.branches.length ? `, ${x.branches.join(", ")}` : ""}</option>)}
                  {id === NEW && <option value={NEW}>New DSR</option>}
                </Select>
              </div>
              {id !== NEW && <Button variant="secondary" onClick={() => choose(NEW)}><Plus className="h-4 w-4" /> Add DSR</Button>}
            </div>
            {p && (
              <div className="flex flex-wrap items-center gap-2">
                <Pill tone={p.enabled ? "emerald" : "slate"}>{p.enabled ? `Night read ${p.run_time}` : "Night read off"}</Pill>
                <Pill tone={p.mail_mode === "off" ? "slate" : "emerald"}>{MODE[p.mail_mode]}{p.mail_mode === "off" ? "" : ` ${p.send_time}`}</Pill>
                <Button variant="secondary" isLoading={busy === "read"} onClick={() => void act("read", async () => {
                  await api.readNow(id);
                  say("Asked for a read of the open jobs - it starts within a minute when the robot is free.");
                  await loadList();
                }, "Could not start a read.")}><RefreshCw className="h-4 w-4" /> Read now</Button>
                <Button variant="secondary" isLoading={busy === "excel"} onClick={() => void act("excel", () => api.downloadDsr(id), "Could not make the Excel.")}><Download className="h-4 w-4" /> Excel</Button>
                <Button onClick={() => { setError(""); setInfo(""); setAsk("send"); }}><Send className="h-4 w-4" /> Send now</Button>
              </div>
            )}
          </div>
        )}

        {common && id === NEW && start && (
          <>
            <Card className="flex flex-wrap items-end gap-4 p-5">
              <div className="w-72">
                <Select label="Start from the layout of" id="dsr-format" value={format || common.formats[0].key} onChange={(e) => setFormat(e.target.value)}>
                  {common.formats.map((f) => <option key={f.key} value={f.key}>{f.label}</option>)}
                </Select>
              </div>
              <p className="pb-2 text-sm text-slate-600">Its headings, sheets and job choice are filled in below. Nothing is read or mailed until you switch it on.</p>
            </Card>
            <SettingsTab start={start} common={common} onError={setError}
              onSaved={(saved) => { void loadList().then(() => { choose(saved.id ?? ""); say("The DSR was made."); }); }} />
          </>
        )}

        {common && dsr && p && (
          <>
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <StatCard tinted tone="brand" label="Open jobs" value={dsr.live.toLocaleString("en-IN")} icon={<ClipboardList className="h-5 w-5" />} />
              <StatCard tinted tone="emerald" label="Read from the ERP" value={dsr.read.toLocaleString("en-IN")} icon={<CheckCircle2 className="h-5 w-5" />} />
              <StatCard tinted tone="amber" label="Last read failed" value={dsr.failed.toLocaleString("en-IN")} icon={<TriangleAlert className="h-5 w-5" />} />
              <StatCard tinted tone="cyan" label="Cleared" value={dsr.cleared.toLocaleString("en-IN")} icon={<CheckCircle2 className="h-5 w-5" />} />
            </div>

            <Tabs value={tab} onChange={(k) => { setTab(k); setInfo(""); }} items={[
              { key: "report", label: "Report", icon: <ClipboardList className="h-4 w-4" /> },
              { key: "mails", label: "Mails", icon: <Mail className="h-4 w-4" />, badge: dsr.mail_log.some((m) => m.status === "review") ? <Pill tone="amber">Waiting</Pill> : undefined },
              { key: "reads", label: "ERP reads", icon: <History className="h-4 w-4" /> },
              { key: "settings", label: "Settings", icon: <Settings className="h-4 w-4" /> },
            ]} />

            {tab === "report" && <ReportTab dsr={dsr} onError={setError} onChanged={() => loadOne(id)} />}

            {tab === "mails" && (
              <Card className="p-5">
                <DataTable rows={dsr.mail_log} keyFor={(m) => m.id} emptyMessage="No mail of this DSR yet."
                  columns={[
                    { header: "When", render: (m) => formatDateTime(m.sent_at ?? m.created_at ?? "") },
                    { header: "How", render: (m) => (m.sent_by ? m.sent_by : "By itself") },
                    { header: "Result", render: (m) => <Pill tone={MAIL[m.status]?.[1] ?? "slate"}>{MAIL[m.status]?.[0] ?? m.status}</Pill> },
                    { header: "To", render: (m) => <span title={m.cc ? `CC: ${m.cc}` : undefined}>{m.to}</span> },
                    { header: "Subject", render: (m) => m.subject },
                    { header: "Jobs", render: (m) => m.jobs },
                    { header: "Note", className: "whitespace-normal", render: (m) => <span className="text-xs text-slate-500">{m.reason}</span> },
                  ]} />
              </Card>
            )}

            {tab === "reads" && (
              <Card className="p-5">
                <DataTable rows={common.runs} keyFor={(r) => r.id} emptyMessage="No read yet."
                  columns={[
                    { header: "Started", render: (r) => (r.created_at ? formatDateTime(r.created_at) : "") },
                    { header: "How", render: (r) => (r.trigger === "manual" ? "Read now" : "Night read") },
                    { header: "Result", render: (r) => <StatusBadge status={r.status === "done" ? "Done" : r.status === "failed" ? "Failed" : r.status === "running" ? "Running" : "Waiting"} /> },
                    { header: "Jobs", render: (r) => <span className="text-slate-600">{r.counts.jobs !== undefined ? `${r.counts.read ?? 0} of ${r.counts.jobs} read` : ""}</span> },
                    { header: "Note", className: "whitespace-normal", render: (r) => <span className="text-xs text-slate-500">{r.error}</span> },
                  ]} />
              </Card>
            )}

            {tab === "settings" && (
              <>
                <SettingsTab start={p} common={common} onError={setError}
                  onSaved={() => { say("Settings saved."); void loadList(); void loadOne(id); }} />
                <div><Button variant="ghost" onClick={() => { setError(""); setAsk("delete"); }}><Trash2 className="h-4 w-4" /> Remove this DSR</Button></div>
              </>
            )}

            <Modal open={ask === "send"} onClose={shut} title="Send the report now">
              <div className="grid gap-4 text-sm text-slate-700">
                {error && <Alert>{error}</Alert>}
                {dsr.mail_not_ready ? <InfoNote>{dsr.mail_not_ready} Set it under Settings first.</InfoNote> : (
                  <p>The {p.name} report goes to <span className="font-medium text-ink">{p.mail_to}</span>{p.mail_cc && <> with <span className="font-medium text-ink">{p.mail_cc}</span> in CC</>}. It cannot be taken back.</p>
                )}
                {hold && <InfoNote>{hold} Send it anyway?</InfoNote>}
                <div className="flex justify-end gap-2">
                  <Button variant="secondary" onClick={shut}>Cancel</Button>
                  <Button isLoading={busy === "send"} disabled={Boolean(dsr.mail_not_ready)} onClick={() => void send(Boolean(hold))}>{hold ? "Send anyway" : "Send"}</Button>
                </div>
              </div>
            </Modal>
            <Modal open={ask === "delete"} onClose={shut} title="Remove this DSR">
              <div className="grid gap-4 text-sm text-slate-700">
                {error && <Alert>{error}</Alert>}
                <p>{p.name} is removed with every value your team typed on it. Jobs and the ERP are not touched. This cannot be undone.</p>
                <div className="flex justify-end gap-2">
                  <Button variant="secondary" onClick={shut}>Cancel</Button>
                  <Button variant="danger" isLoading={busy === "delete"} onClick={() => void remove()}>Remove</Button>
                </div>
              </div>
            </Modal>
          </>
        )}
      </div>
    </AppShell>
  );
}
