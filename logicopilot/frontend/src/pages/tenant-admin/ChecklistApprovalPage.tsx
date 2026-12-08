/** Checklist Approval: the checklist-for-approval mail the operator sends from Live IMPEX (the Cargora
 *  extension; until then the Test send here). Mail settings (Tenant Admin): the company mailbox, CC, the one
 *  common mail. Contacts: To / CC per client x branch x shipment type, most specific wins, Excel upload.
 *  Sent mails, and the 10-minute report (mail in -> in ERP -> checklist sent). Backend: app/api/v1/checklist_approval.py */
import { useEffect, useState } from "react";
import { Clock, Mail, Send, Settings2, Timer, Upload, Users } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Button } from "../../components/ui/Button";
import { Card, StatCard } from "../../components/ui/Card";
import { DataTable } from "../../components/ui/DataTable";
import { DateRangeFilter, FilterBar } from "../../components/ui/FilterBar";
import { Input } from "../../components/ui/Input";
import { SectionHeading } from "../../components/ui/SectionHeading";
import { Tabs } from "../../components/ui/Tabs";
import { Toggle } from "../../components/ui/Toggle";
import * as api from "../../api/checklistApproval";
import { apiError } from "../../api/onboardingTemplate";
import { useAuth } from "../../auth/useAuth";
import { formatDateTime } from "../../utils/dateTime";
import { presetRange } from "../../utils/dateRanges";

const area = "w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-ink outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-500/30";
const list = (xs: string[]) => xs.join(", ");
const mins = (m: number | null) => (m == null ? "—" : m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${Math.round(m % 60)} min`);

function MailSettingsTab({ canEdit }: { canEdit: boolean }) {
  const [s, setS] = useState<api.MailSettings | null>(null);
  const [password, setPassword] = useState("");
  const [ccDefault, setCcDefault] = useState("");
  const [ccBranch, setCcBranch] = useState("");
  const [testTo, setTestTo] = useState("");
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const fill = (x: api.MailSettings) => {
    setS(x); setCcDefault(list(x.cc_default));
    setCcBranch(Object.entries(x.cc_by_branch).map(([b, e]) => `${b}: ${list(e)}`).join("\n"));
  };
  useEffect(() => { api.getMailSettings().then(fill).catch((e) => setError(apiError(e, "Could not load."))); }, []);
  if (!s) return error ? <p className="text-sm text-rose-600">{error}</p> : null;
  const set = (k: keyof api.MailSettings, v: unknown) => setS({ ...s, [k]: v } as api.MailSettings);

  const save = async (enabled = s.enabled) => {
    setBusy(true); setError(""); setMsg("");
    const byBranch: Record<string, string[]> = {};
    ccBranch.split("\n").forEach((line) => {
      const [b, rest] = line.split(":");
      if (b?.trim() && rest?.trim()) byBranch[b.trim()] = rest.split(/[,;\s]+/).filter(Boolean);
    });
    try {
      const x = await api.saveMailSettings({ ...s, enabled, password: password || undefined, cc_default: ccDefault.split(/[,;\s]+/).filter(Boolean), cc_by_branch: byBranch });
      fill(x); setPassword(""); setMsg("Saved.");
    } catch (e) { setError(apiError(e, "Could not save.")); } finally { setBusy(false); }
  };
  const test = async () => {
    setBusy(true); setError(""); setMsg("");
    try { const r = await api.testMail(testTo); setMsg(r.result); void api.getMailSettings().then(fill); }
    catch (e) { setError(apiError(e, "Test failed.")); } finally { setBusy(false); }
  };

  return (
    <div className="grid gap-5 lg:grid-cols-2">
      <Card className="p-5">
        <SectionHeading icon={<Mail />} title="Company mailbox"
          actions={<div className="flex items-center gap-2 text-sm font-medium text-ink">Sending {s.enabled ? "on" : "off"}
            <Toggle checked={s.enabled} disabled={!canEdit || busy} onChange={() => void save(!s.enabled)} label="Sending on or off" /></div>} />
        <p className="mb-4 text-sm text-slate-600">The checklist mail is sent from this email id, and the client's reply comes back to it. For Zoho: SMTP smtp.zoho.in (465), IMAP imap.zoho.in (993), and an app password.</p>
        <fieldset disabled={!canEdit} className="grid gap-3 sm:grid-cols-2">
          <Input label="Email id" id="from-email" value={s.from_email} onChange={(e) => set("from_email", e.target.value)} placeholder="checklist@yourcompany.com" />
          <Input label="Name shown" id="from-name" value={s.from_name} onChange={(e) => set("from_name", e.target.value)} placeholder="4S Logistics" />
          <Input label="SMTP server (send)" id="smtp-host" value={s.smtp_host} onChange={(e) => set("smtp_host", e.target.value)} placeholder="smtp.zoho.in" />
          <Input label="SMTP port" id="smtp-port" type="number" value={String(s.smtp_port)} onChange={(e) => set("smtp_port", Number(e.target.value))} />
          <Input label="IMAP server (replies)" id="imap-host" value={s.imap_host} onChange={(e) => set("imap_host", e.target.value)} placeholder="imap.zoho.in" />
          <Input label="IMAP port" id="imap-port" type="number" value={String(s.imap_port)} onChange={(e) => set("imap_port", Number(e.target.value))} />
          <Input label="Login (if not the email id)" id="mail-user" value={s.username} onChange={(e) => set("username", e.target.value)} />
          <Input label={s.has_password ? "Password (saved - type to change)" : "Password / app password"} id="mail-pass" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" />
        </fieldset>
      </Card>

      <Card className="p-5">
        <SectionHeading icon={<Users />} title="CC" />
        <fieldset disabled={!canEdit} className="grid gap-3">
          <Input label="Always CC" id="cc-default" value={ccDefault} onChange={(e) => setCcDefault(e.target.value)} placeholder="ops@yourcompany.com, manager@yourcompany.com" />
          <label className="grid gap-1.5 text-sm font-medium text-slate-700">CC per branch <span className="font-normal text-slate-500">(one line each - Branch: emails)</span>
            <textarea className={area} rows={4} value={ccBranch} onChange={(e) => setCcBranch(e.target.value)} placeholder={"Chennai: maa-ops@yourcompany.com\nBangalore: blr-ops@yourcompany.com"} />
          </label>
        </fieldset>
        <SectionHeading icon={<Settings2 />} title="The mail (one for all clients)" className="mb-2 mt-5" />
        <fieldset disabled={!canEdit} className="grid gap-3">
          <Input label="Subject" id="subject" value={s.subject_template} onChange={(e) => set("subject_template", e.target.value)} />
          <label className="grid gap-1.5 text-sm font-medium text-slate-700">Text
            <textarea className={area} rows={9} value={s.body_template} onChange={(e) => set("body_template", e.target.value)} />
          </label>
          <p className="text-xs text-slate-500">Filled in for each job: {s.placeholders.map((p) => `{${p}}`).join("  ")}</p>
        </fieldset>
      </Card>

      <Card className="p-5 lg:col-span-2">
        <div className="flex flex-wrap items-end gap-3">
          {canEdit && <Button onClick={() => void save()} isLoading={busy}>Save</Button>}
          {canEdit && (
            <>
              <div className="w-72"><Input label="Send a test to" id="test-to" value={testTo} onChange={(e) => setTestTo(e.target.value)} placeholder="you@yourcompany.com" /></div>
              <Button variant="secondary" disabled={!testTo || busy} onClick={() => void test()}><Send className="h-4 w-4" /> Send test</Button>
            </>
          )}
          {s.last_test_at && <span className="text-xs text-slate-500">Last test {formatDateTime(s.last_test_at)}: {s.last_test_result}</span>}
        </div>
        {msg && <p className="mt-3 rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800">{msg}</p>}
        {error && <p className="mt-3 text-sm text-rose-600">{error}</p>}
      </Card>
    </div>
  );
}

function ContactsTab() {
  const [rows, setRows] = useState<api.ApprovalContact[]>([]);
  const [form, setForm] = useState({ id: "", client: "", branch: "", stream: "", to: "", cc: "" });
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");
  const load = () => api.getContacts().then(setRows).catch((e) => setError(apiError(e, "Could not load contacts.")));
  useEffect(() => { void load(); }, []);
  const save = async () => {
    setError(""); setMsg("");
    try { await api.saveContact({ ...form, id: form.id || undefined }); setForm({ id: "", client: "", branch: "", stream: "", to: "", cc: "" }); setMsg("Saved."); void load(); }
    catch (e) { setError(apiError(e, "Could not save.")); }
  };
  const upload = async (f: File | undefined) => {
    if (!f) return;
    setError(""); setMsg("");
    try { const r = await api.uploadContacts(f); setMsg(`${r.saved} contacts saved.${r.problems.length ? ` Skipped: ${r.problems.join("; ")}` : ""}`); void load(); }
    catch (e) { setError(apiError(e, "Could not read the file.")); }
  };
  return (
    <div className="grid gap-5">
      <Card className="p-5">
        <SectionHeading icon={<Users />} title={form.id ? "Change contact" : "Add a contact"}
          actions={<label className="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50">
            <Upload className="h-4 w-4" /> Upload Excel
            <input type="file" accept=".xlsx,.csv" className="hidden" onChange={(e) => { void upload(e.target.files?.[0]); e.target.value = ""; }} />
          </label>} />
        <p className="mb-3 text-sm text-slate-600">Leave Client, Branch or Shipment type empty for "any". The most specific row that fits a job is used (a named client first). Excel: the first row Client, Branch, Shipment type, To, CC.</p>
        <div className="grid gap-3 md:grid-cols-3">
          <Input label="Client (importer / exporter)" id="c-client" value={form.client} onChange={(e) => setForm({ ...form, client: e.target.value })} />
          <Input label="Branch" id="c-branch" value={form.branch} onChange={(e) => setForm({ ...form, branch: e.target.value })} placeholder="Chennai or MAA" />
          <Input label="Shipment type" id="c-stream" value={form.stream} onChange={(e) => setForm({ ...form, stream: e.target.value })} placeholder="Air Import" />
          <Input label="To" id="c-to" value={form.to} onChange={(e) => setForm({ ...form, to: e.target.value })} placeholder="imports@client.com" />
          <Input label="CC" id="c-cc" value={form.cc} onChange={(e) => setForm({ ...form, cc: e.target.value })} />
          <div className="flex items-end gap-2">
            <Button onClick={() => void save()} disabled={!form.to}>{form.id ? "Save change" : "Add"}</Button>
            {form.id && <Button variant="secondary" onClick={() => setForm({ id: "", client: "", branch: "", stream: "", to: "", cc: "" })}>Cancel</Button>}
          </div>
        </div>
        {msg && <p className="mt-3 rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800">{msg}</p>}
        {error && <p className="mt-3 text-sm text-rose-600">{error}</p>}
      </Card>
      <Card className="p-5">
        <DataTable rows={rows} keyFor={(c) => c.id} emptyMessage="No contacts yet."
          columns={[
            { header: "Client", render: (c) => c.client || <span className="text-slate-400">Any</span> },
            { header: "Branch", render: (c) => c.branch || <span className="text-slate-400">Any</span> },
            { header: "Shipment type", render: (c) => c.stream || <span className="text-slate-400">Any</span> },
            { header: "To", render: (c) => <span className="text-slate-700">{list(c.to)}</span> },
            { header: "CC", render: (c) => <span className="text-slate-500">{list(c.cc)}</span> },
            { header: "From", render: (c) => <span className="text-xs text-slate-500">{c.source}</span> },
            { header: "", render: (c) => (
              <div className="flex justify-end gap-2">
                <Button size="sm" variant="secondary" onClick={() => setForm({ id: c.id, client: c.client, branch: c.branch, stream: c.stream, to: list(c.to), cc: list(c.cc) })}>Edit</Button>
                <Button size="sm" variant="ghost" onClick={() => void api.deleteContact(c.id).then(load)}>Delete</Button>
              </div>) },
          ]} />
      </Card>
    </div>
  );
}

function SentTab() {
  const [rows, setRows] = useState<api.ChecklistSend[]>([]);
  const [jobNo, setJobNo] = useState("");
  const [pv, setPv] = useState<api.Preview | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [to, setTo] = useState("");
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const load = () => api.getSends().then(setRows).catch(() => undefined);
  useEffect(() => { void load(); }, []);
  const look = async () => {
    setError(""); setMsg("");
    try { const p = await api.getPreview(jobNo.trim()); setPv(p); setTo(p.to.join(", ")); } catch (e) { setError(apiError(e, "Could not find the job.")); }
  };
  const send = async () => {
    if (!file || !pv) return;
    setBusy(true); setError(""); setMsg("");
    try {
      const r = await api.sendChecklist(jobNo.trim(), file, pv.needs_contact || to !== pv.to.join(", ") ? to : "", "", pv.needs_contact);
      setMsg(`Sent to ${r.to.join(", ")}${r.cc.length ? ` (CC ${r.cc.join(", ")})` : ""}.`); setPv(null); setFile(null); void load();
    } catch (e) { setError(apiError(e, "Could not send.")); } finally { setBusy(false); }
  };
  return (
    <div className="grid gap-5">
      <Card className="p-5">
        <SectionHeading icon={<Send />} title="Send a checklist (test, until the extension has the button)" />
        <div className="flex flex-wrap items-end gap-3">
          <div className="w-72"><Input label="ERP job no." id="send-job" value={jobNo} onChange={(e) => setJobNo(e.target.value)} placeholder="MAA/AI/04512/26-27" /></div>
          <Button variant="secondary" disabled={!jobNo.trim()} onClick={() => void look()}>Look up</Button>
        </div>
        {pv && (
          <div className="mt-4 grid gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm">
            <p><b className="text-ink">{pv.facts.client || "Client not known"}</b> · {pv.facts.shipment_type} · {pv.facts.branch} · Inv {pv.facts.invoice_no || "—"}</p>
            {!pv.ready && <p className="text-amber-700">Sending is switched off in Mail settings.</p>}
            <Input label={pv.needs_contact ? "To (no contact saved - it will be remembered for this client)" : "To"} id="send-to" value={to} onChange={(e) => setTo(e.target.value)} />
            <p className="text-slate-600">CC: {list(pv.cc) || "—"}</p>
            <p className="text-slate-600">Subject: {pv.subject}</p>
            <label className="text-slate-700">Checklist PDF <input type="file" accept="application/pdf" className="ml-2" onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></label>
            <div><Button onClick={() => void send()} disabled={!file || !to || busy || !pv.ready} isLoading={busy}><Send className="h-4 w-4" /> Send for approval</Button></div>
          </div>
        )}
        {msg && <p className="mt-3 rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800">{msg}</p>}
        {error && <p className="mt-3 text-sm text-rose-600">{error}</p>}
      </Card>
      <Card className="p-5">
        <SectionHeading icon={<Mail />} title="Mails sent" />
        <DataTable rows={rows} keyFor={(r) => r.id} emptyMessage="No checklist mails yet."
          columns={[
            { header: "Sent", render: (r) => <span className="text-slate-600">{r.sent_at ? formatDateTime(r.sent_at) : ""}</span> },
            { header: "Job", render: (r) => <span className="font-mono text-xs">{r.erp_job_no}</span> },
            { header: "Client", render: (r) => r.client },
            { header: "To", render: (r) => <span className="text-slate-600">{list(r.to)}</span> },
            { header: "By", render: (r) => r.sent_by },
            { header: "Status", render: (r) => r.status === "sent"
              ? <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-xs font-semibold text-emerald-700">Sent</span>
              : <span className="rounded-full bg-rose-50 px-2 py-0.5 text-xs font-semibold text-rose-700" title={r.error}>Failed</span> },
          ]} />
      </Card>
    </div>
  );
}

function ReportTab() {
  const [range, setRange] = useState(() => { const r = presetRange("this_week") ?? ["", ""]; return { from: r[0], to: r[1], preset: "this_week" }; });
  const [d, setD] = useState<api.TimingReport | null>(null);
  const [error, setError] = useState("");
  const load = (f = range.from, t = range.to) => api.getTimingReport(f, t).then(setD).catch((e) => setError(apiError(e, "Could not load the report.")));
  useEffect(() => { void load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const o = d?.overall;
  return (
    <div className="grid gap-5">
      <FilterBar>
        <DateRangeFilter inline from={range.from} to={range.to} preset={range.preset}
          onChange={(f, t, p) => { setRange({ from: f, to: t, preset: p }); if (p !== "custom") void load(f, t); }} />
        <Button onClick={() => void load()}>Show</Button>
      </FilterBar>
      {error && <p className="text-sm text-rose-600">{error}</p>}
      {o && (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <StatCard tinted tone="brand" icon={<Mail className="h-6 w-6" />} label="Jobs came in" value={o.jobs} />
            <StatCard tinted tone="cyan" icon={<Clock className="h-6 w-6" />} label="Mail in → ERP (median)" value={mins(o.median_to_erp_min)} />
            <StatCard tinted tone="accent" icon={<Timer className="h-6 w-6" />} label="Mail in → checklist sent (median)" value={mins(o.median_to_sent_min)} />
            <StatCard tinted tone="emerald" icon={<Send className="h-6 w-6" />} label={`Sent within ${d!.target_min} min`} value={`${o.within_target} of ${o.sent}`} badge={<span className="text-emerald-700">{o.within_target_pct}%</span>} />
          </div>
          <Card className="p-5">
            <SectionHeading icon={<Users />} title="By operator" />
            <DataTable rows={d!.by_operator} keyFor={(r) => r.owner} emptyMessage="No jobs in these dates."
              columns={[
                { header: "Operator", render: (r) => <span className="font-medium text-ink">{r.owner}</span> },
                { header: "Jobs", render: (r) => r.jobs },
                { header: "In ERP", render: (r) => r.in_erp },
                { header: "Checklist sent", render: (r) => r.sent },
                { header: "To ERP (median)", render: (r) => mins(r.median_to_erp_min) },
                { header: "To checklist (median)", render: (r) => mins(r.median_to_sent_min) },
                { header: `Within ${d!.target_min} min`, render: (r) => `${r.within_target} (${r.within_target_pct}%)` },
              ]} />
          </Card>
          <Card className="p-5">
            <SectionHeading icon={<Timer />} title="Jobs (newest first)" />
            <DataTable rows={d!.jobs} keyFor={(j) => j.id} emptyMessage="No jobs."
              columns={[
                { header: "Came in", render: (j) => <span className="text-slate-600">{j.came_in ? formatDateTime(j.came_in) : ""}</span> },
                { header: "Job", render: (j) => <span className="font-mono text-xs">{j.erp_job_no || j.reference}</span> },
                { header: "Client", render: (j) => j.client },
                { header: "Operator", render: (j) => j.owner },
                { header: "To ERP", render: (j) => mins(j.to_erp_min) },
                { header: "To checklist", render: (j) => j.to_sent_min == null ? "—"
                  : <span className={j.to_sent_min <= d!.target_min ? "font-semibold text-emerald-700" : "font-semibold text-amber-700"}>{mins(j.to_sent_min)}</span> },
              ]} />
          </Card>
        </>
      )}
    </div>
  );
}

export function ChecklistApprovalPage() {
  const { user } = useAuth();
  const [tab, setTab] = useState("report");
  return (
    <AppShell title="Checklist Approval" subtitle="The checklist mail to the client for approval: the company mailbox, who gets it, the mails sent, and the 10-minute report.">
      <div className="grid gap-5">
        <Tabs value={tab} onChange={setTab} items={[
          { key: "report", label: "10-minute report", icon: <Timer className="h-4 w-4" /> },
          { key: "sent", label: "Mails sent", icon: <Send className="h-4 w-4" /> },
          { key: "contacts", label: "Contacts", icon: <Users className="h-4 w-4" /> },
          { key: "settings", label: "Mail settings", icon: <Settings2 className="h-4 w-4" /> },
        ]} />
        {tab === "report" && <ReportTab />}
        {tab === "sent" && <SentTab />}
        {tab === "contacts" && <ContactsTab />}
        {tab === "settings" && <MailSettingsTab canEdit={user?.role === "tenant_admin"} />}
      </div>
    </AppShell>
  );
}
