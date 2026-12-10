import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import axios from "axios";
import { Link } from "react-router-dom";
import { Inbox, Play, RefreshCw, Trash2, Pencil, Plus } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Card } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Input, Select } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { Alert } from "../../components/ui/Alert";
import { Tabs } from "../../components/ui/Tabs";
import { Pill, type Tone } from "../../components/ui/StatusBadge";
import { EmptyState } from "../../components/ui/EmptyState";
import { SectionHeading } from "../../components/ui/SectionHeading";
import { Toggle } from "../../components/ui/Toggle";
import { DataTable, type Column } from "../../components/ui/DataTable";
import * as api from "../../api/mailIntake";
import * as emailPullerApi from "../../api/emailPullerMailboxes";
import * as tenantsApi from "../../api/tenants";
import type { Tenant } from "../../types/tenant";

/** Super Admin > Mail intake: a customer's own mailbox (e.g. airimport@...) is read every few minutes and
 *  each mail matching a rule is copied, unchanged, into one of Cargora's mailboxes - no forwarding by hand.
 *  Rules are plain words, no AI. A new source starts in Watch: it logs what it would copy, copies nothing. */

const MODE_TONE: Record<api.IntakeMode, Tone> = { watch: "amber", on: "emerald", paused: "slate" };
const MODE_LABEL: Record<api.IntakeMode, string> = { watch: "Watch only", on: "On", paused: "Paused" };
const DECISION_TONE: Record<string, Tone> = { forwarded: "emerald", watch: "amber", skipped: "slate", error: "rose" };
const DECISION_LABEL: Record<string, string> = { forwarded: "Forwarded", watch: "Would forward", skipped: "Skipped", error: "Error" };
const SUGGESTED_NEVER = ["RE:", "CHECKLIST FOR APPROVAL", "APPROVAL PENDING", "BOE COPY", "REVISED", "CORRECT INVOICE",
  "ADDRESS CONFIRMATION", "AUTOMATIC REPLY", "UNDELIVERABLE"];

function errText(e: unknown): string {
  if (axios.isAxiosError(e)) {
    const d = e.response?.data?.detail;
    return typeof d === "string" ? d : "The request failed.";
  }
  return "The request failed.";
}
const when = (iso: string | null | undefined) => (iso ? new Date(iso).toLocaleString() : "—");
const toList = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);
const fromList = (l: string[]) => l.join(", ");

type RuleForm = { name: string; destination_mailbox_id: string; must_contain: string; any_of: string; never_if: string;
  senders_allowed: string; senders_blocked: string; priority: string; active: boolean };
const EMPTY_RULE: RuleForm = { name: "", destination_mailbox_id: "", must_contain: "", any_of: "", never_if: fromList(SUGGESTED_NEVER),
  senders_allowed: "", senders_blocked: "", priority: "100", active: true };

export function MailIntakePage() {
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [tenantId, setTenantId] = useState("");
  const [sources, setSources] = useState<api.IntakeSource[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [tab, setTab] = useState("rules");
  const [rules, setRules] = useState<api.IntakeRule[]>([]);
  const [log, setLog] = useState<api.IntakeLog[]>([]);
  const [logFilter, setLogFilter] = useState("");
  const [logQuery, setLogQuery] = useState("");
  const [destinations, setDestinations] = useState<emailPullerApi.ConnectedMailbox[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [addOpen, setAddOpen] = useState(false);
  const [addEmail, setAddEmail] = useState("");
  const [addPassword, setAddPassword] = useState("");
  const [addMode, setAddMode] = useState<api.IntakeMode>("watch");
  const [addEvery, setAddEvery] = useState("0");
  const [addStart, setAddStart] = useState("");          // datetime-local; empty = from the first check
  const [startEdit, setStartEdit] = useState("");
  const [ruleOpen, setRuleOpen] = useState(false);
  const [ruleEditId, setRuleEditId] = useState<string | null>(null);
  const [ruleForm, setRuleForm] = useState<RuleForm>(EMPTY_RULE);
  const [testDays, setTestDays] = useState("30");
  const [master, setMaster] = useState<api.IntakeSwitch | null>(null);

  const selected = useMemo(() => sources.find((s) => s.id === selectedId) ?? null, [sources, selectedId]);

  const loadSources = useCallback(async (tid: string) => {
    if (!tid) return;
    const list = await api.listSources(tid);
    setSources(list);
    setSelectedId((cur) => (cur && list.some((s) => s.id === cur) ? cur : list[0]?.id ?? null));
  }, []);

  useEffect(() => {
    tenantsApi.listTenants().then((t) => {
      setTenants(t);
      if (t.length && !tenantId) setTenantId(t.find((x) => x.name.toLowerCase().startsWith("4s"))?.id ?? t[0].id);
    }).catch((e) => setError(errText(e)));
    emailPullerApi.listMailboxes().then(setDestinations).catch(() => setDestinations([]));
    api.getSwitch().then(setMaster).catch(() => setMaster(null));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { loadSources(tenantId).catch((e) => setError(errText(e))); }, [tenantId, loadSources]);

  useEffect(() => {
    if (!selectedId) { setRules([]); setLog([]); return; }
    api.listRules(selectedId).then(setRules).catch((e) => setError(errText(e)));
  }, [selectedId]);

  useEffect(() => {
    if (!selectedId || tab !== "log") return;
    api.listLog(selectedId, logFilter, logQuery).then(setLog).catch((e) => setError(errText(e)));
  }, [selectedId, tab, logFilter, logQuery]);

  // While a "test on past days" runs, look again every 5 seconds.
  useEffect(() => {
    if (!selected?.last_test?.running) return;
    const t = setTimeout(() => { loadSources(tenantId).catch(() => undefined); }, 5000);
    return () => clearTimeout(t);
  }, [selected, tenantId, loadSources]);

  const tenantDestinations = destinations.filter((d) => d.tenant_id === tenantId);

  async function run(label: string, fn: () => Promise<void>) {
    setBusy(label); setError(null); setNotice(null);
    try { await fn(); } catch (e) { setError(errText(e)); } finally { setBusy(null); }
  }

  async function handleAdd(e: FormEvent) {
    e.preventDefault();
    await run("add", async () => {
      const s = await api.addSource(tenantId, addEmail.trim(), addPassword, {
        mode: addMode, check_every_minutes: Number(addEvery), start_from: addStart ? new Date(addStart).toISOString() : null });
      setAddOpen(false); setAddEmail(""); setAddPassword(""); setAddMode("watch"); setAddEvery("0"); setAddStart("");
      await loadSources(tenantId);
      setSelectedId(s.id);
      setNotice(`${s.email} added (${MODE_LABEL[s.mode]}${s.start_from ? `, from ${when(s.start_from)}` : ""}) - add a rule, then use "Test on past days".`);
    });
  }

  function openRule(r?: api.IntakeRule) {
    setRuleEditId(r?.id ?? null);
    setRuleForm(r ? { name: r.name, destination_mailbox_id: r.destination_mailbox_id, must_contain: fromList(r.must_contain),
      any_of: fromList(r.any_of), never_if: fromList(r.never_if), senders_allowed: fromList(r.senders_allowed),
      senders_blocked: fromList(r.senders_blocked), priority: String(r.priority), active: r.active }
      : { ...EMPTY_RULE, destination_mailbox_id: tenantDestinations[0]?.id ?? "" });
    setRuleOpen(true);
  }

  async function saveRule(e: FormEvent) {
    e.preventDefault();
    if (!selected) return;
    const body = { source_id: selected.id, destination_mailbox_id: ruleForm.destination_mailbox_id, name: ruleForm.name.trim(),
      must_contain: toList(ruleForm.must_contain), any_of: toList(ruleForm.any_of), never_if: toList(ruleForm.never_if),
      senders_allowed: toList(ruleForm.senders_allowed), senders_blocked: toList(ruleForm.senders_blocked),
      priority: Number(ruleForm.priority) || 100, active: ruleForm.active };
    await run("rule", async () => {
      if (ruleEditId) await api.updateRule(ruleEditId, body); else await api.addRule(body);
      setRuleOpen(false);
      setRules(await api.listRules(selected.id));
      await loadSources(tenantId);
    });
  }

  const sourceColumns: Column<api.IntakeSource>[] = [
    { header: "Customer mailbox", render: (s) => <span className="font-medium text-ink">{s.email}</span> },
    { header: "Mode", render: (s) => <Pill tone={MODE_TONE[s.mode]}>{MODE_LABEL[s.mode]}</Pill> },
    { header: "Rules", render: (s) => s.rules },
    { header: "Last 24 h", render: (s) => (s.mode === "on" ? `${s.forwarded_today} forwarded` : `${s.watch_today} would forward`) },
    { header: "Last check", render: (s) => <span className="text-slate-600">{when(s.last_check_at)}</span> },
    { header: "Every", render: (s) => <span className="text-slate-600">{s.check_every_minutes ? `${s.check_every_minutes} min` : "Default"}</span> },
    { header: "Problem", render: (s) => (s.last_error ? <Pill tone="rose">{s.last_error.slice(0, 60)}</Pill> : <span className="text-slate-400">—</span>) },
  ];

  const ruleColumns: Column<api.IntakeRule>[] = [
    { header: "Rule", render: (r) => <span className="font-medium text-ink">{r.name}{!r.active && " (off)"}</span> },
    { header: "Goes to", render: (r) => r.destination_email ?? "—" },
    { header: "Subject must contain", render: (r) => fromList(r.must_contain) || "—" },
    { header: "Any of", render: (r) => fromList(r.any_of) || "—" },
    { header: "Senders", render: (r) => fromList(r.senders_allowed) || "any" },
    { header: "Order", render: (r) => r.priority },
    { header: "Actions", render: (r) => (
      <div className="flex gap-1">
        <Button size="sm" variant="ghost" onClick={() => openRule(r)} aria-label="Edit rule"><Pencil className="h-4 w-4" /></Button>
        <Button size="sm" variant="ghost" aria-label="Delete rule" onClick={() => run("delrule", async () => {
          await api.deleteRule(r.id); setRules(await api.listRules(r.source_id)); })}><Trash2 className="h-4 w-4" /></Button>
      </div>) },
  ];

  const logColumns: Column<api.IntakeLog>[] = [
    { header: "When", render: (l) => <span className="whitespace-nowrap text-slate-600">{when(l.created_at)}</span> },
    { header: "Result", render: (l) => <Pill tone={DECISION_TONE[l.decision]}>{DECISION_LABEL[l.decision]}</Pill> },
    { header: "From", render: (l) => <span className="text-slate-600">{l.sender}</span> },
    { header: "Subject", render: (l) => <span className="text-ink">{l.subject}</span> },
    { header: "Why", render: (l) => <span className="text-slate-600">{l.rule_name ? `${l.rule_name}: ` : ""}{l.reason}</span> },
  ];

  const test = selected?.last_test;

  return (
    <AppShell
      title="Mail intake"
      icon={<Inbox className="h-6 w-6" />}
      subtitle="Pre-alerts copied from the customer's own mailbox into Cargora - by rules, no forwarding by hand."
      actions={<Button onClick={() => setAddOpen(true)} disabled={!tenantId}><Plus className="h-4 w-4" /> Add customer mailbox</Button>}
    >
      {master && (
        <Card className={`p-5 ${master.on ? "" : "border-amber-200 bg-amber-50/40"}`}>
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <p className="text-base font-semibold text-ink">Mail intake is {master.on ? "on" : "off"}</p>
              <p className="mt-0.5 text-sm text-slate-600">
                {master.on
                  ? "Every customer mailbox below is read on its own interval, in its own mode."
                  : "No customer mailbox is read, whatever its mode. Pre-alerts must be forwarded by hand until it is on again."}
                {master.changed_at && <> Changed by {master.changed_by || "someone"} · {when(master.changed_at)}.</>}
                {master.every_minutes === 0 && <span className="text-amber-700"> Automatic checks are off on the server (MAIL_INTAKE_MINUTES = 0): only Check now works.</span>}
              </p>
            </div>
            <div className="flex items-center gap-2 text-sm font-medium text-ink">
              {master.on ? "On" : "Off"}
              <Toggle checked={master.on} disabled={busy === "master"} label="Mail intake on or off"
                onChange={() => run("master", async () => {
                  if (master.on && !window.confirm("Switch Mail intake off for every customer mailbox? Nothing will be copied until it is on again.")) return;
                  setMaster(await api.setSwitch(!master.on));
                })} />
            </div>
          </div>
        </Card>
      )}

      <Card className="p-5">
        <div className="flex flex-wrap items-end gap-4">
          <div className="w-72">
            <Select label="Customer" value={tenantId} onChange={(e) => setTenantId(e.target.value)}>
              {tenants.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </Select>
          </div>
          <p className="text-sm text-slate-600">
            Cargora's own mailboxes (where copies go) are on the <Link to="/super-admin/email-puller" className="font-medium text-brand-600 underline">Email Puller</Link> page.
          </p>
        </div>
      </Card>

      {error && <Alert>{error}</Alert>}
      {notice && <p className="rounded-lg bg-emerald-50 px-3.5 py-2.5 text-sm text-emerald-700">{notice}</p>}

      <Card>
        <DataTable columns={sourceColumns} rows={sources} keyFor={(s) => s.id} onRowClick={(s) => setSelectedId(s.id)}
          emptyMessage="No customer mailbox yet - press Add customer mailbox." />
      </Card>

      {selected && (
        <Card className="p-5">
          <SectionHeading icon={<Inbox className="h-5 w-5" />} title={selected.email}
            actions={
              <div className="flex flex-wrap items-center gap-2">
                <div className="w-40">
                  <Select label="Mode" value={selected.mode} onChange={(e) => run("mode", async () => {
                    await api.updateSource(selected.id, { mode: e.target.value as api.IntakeMode }); await loadSources(tenantId); })}>
                    <option value="watch">Watch only</option>
                    <option value="on">On (copy)</option>
                    <option value="paused">Paused</option>
                  </Select>
                </div>
                <div className="w-40">
                  <Select label="Check every" value={String(selected.check_every_minutes ?? 0)} onChange={(e) => run("every", async () => {
                    await api.updateSource(selected.id, { check_every_minutes: Number(e.target.value) }); await loadSources(tenantId); })}>
                    <option value="0">Default{master?.every_minutes ? ` (${master.every_minutes} min)` : ""}</option>
                    {api.CHECK_EVERY_CHOICES.map((m) => <option key={m} value={String(m)}>{m} min</option>)}
                  </Select>
                </div>
                <Button variant="secondary" isLoading={busy === "check"} disabled={selected.mode === "paused" || master?.on === false} onClick={() => run("check", async () => {
                  const r = await api.checkNow(selected.id); await loadSources(tenantId);
                  setNotice(r.started_at_uid != null ? "First check done - reading starts from now (old mail is never sent)."
                    : `Checked: ${r.looked ?? 0} new mail(s), ${r.forwarded ?? 0} forwarded, ${r.watch ?? 0} would forward, ${r.skipped ?? 0} skipped.`); })}>
                  <RefreshCw className="h-4 w-4" /> Check now
                </Button>
                <Button variant="ghost" onClick={() => run("delsrc", async () => {
                  if (!window.confirm(`Remove ${selected.email} with its rules and log? The mailbox itself is not touched.`)) return;
                  await api.deleteSource(selected.id); setSelectedId(null); await loadSources(tenantId); })}>
                  <Trash2 className="h-4 w-4" /> Remove
                </Button>
              </div>} />
          <div className="mb-3 flex flex-wrap items-end gap-3 text-sm">
            <span className="text-slate-600">Reads mail from: <b className="text-ink">{selected.start_from ? when(selected.start_from) : "the moment it was added"}</b></span>
            <div className="w-56"><Input label="Change start" type="datetime-local" value={startEdit} onChange={(e) => setStartEdit(e.target.value)} /></div>
            <Button size="sm" variant="secondary" disabled={!startEdit} isLoading={busy === "start"} onClick={() => run("start", async () => {
              await api.updateSource(selected.id, { start_from: new Date(startEdit).toISOString() }); setStartEdit(""); await loadSources(tenantId);
              setNotice("Start changed - the next check reads from then. Mail already copied is not copied again."); })}>Set start</Button>
          </div>
          <p className="mb-4 text-sm text-slate-600">
            {selected.mode === "watch" && "Watch only: every new mail is checked and logged, nothing is copied. Compare the log with what the team forwards by hand, then switch to On."}
            {selected.mode === "on" && "On: matching mails are copied into the Cargora mailbox as they arrive. Tell the team to stop forwarding these by hand."}
            {selected.mode === "paused" && "Paused: this mailbox is not read."}
          </p>

          <Tabs className="mb-4" value={tab} onChange={setTab}
            items={[{ key: "rules", label: "Rules", count: rules.length }, { key: "log", label: "Log" }, { key: "test", label: "Test on past days" }]} />

          {tab === "rules" && (
            <>
              <div className="mb-3 flex justify-end">
                <Button size="sm" onClick={() => openRule()} disabled={!tenantDestinations.length}><Plus className="h-4 w-4" /> Add rule</Button>
              </div>
              {!tenantDestinations.length && <Alert>This customer has no Cargora mailbox yet - connect one on the Email Puller page first.</Alert>}
              <DataTable columns={ruleColumns} rows={rules} keyFor={(r) => r.id}
                emptyMessage="No rule yet - nothing will be forwarded. Add one per customer and mode (e.g. Nokia - Air Import)." />
            </>
          )}

          {tab === "log" && (
            <>
              <div className="mb-3 flex flex-wrap items-end gap-3">
                <Tabs value={logFilter} onChange={setLogFilter}
                  items={[{ key: "", label: "All" }, { key: "forwarded", label: "Forwarded" }, { key: "watch", label: "Would forward" },
                    { key: "skipped", label: "Skipped" }, { key: "error", label: "Errors" }]} />
                <div className="w-64"><Input label="Search subject or sender" value={logQuery} onChange={(e) => setLogQuery(e.target.value)} /></div>
              </div>
              <DataTable columns={logColumns} rows={log} keyFor={(l) => l.id} emptyMessage="Nothing logged yet - the first check only marks where reading starts." />
            </>
          )}

          {tab === "test" && (
            <div className="flex flex-col gap-4">
              <div className="flex flex-wrap items-end gap-3">
                <div className="w-32">
                  <Select label="Days" value={testDays} onChange={(e) => setTestDays(e.target.value)}>
                    {["7", "14", "30", "60"].map((d) => <option key={d} value={d}>{d}</option>)}
                  </Select>
                </div>
                <Button isLoading={!!test?.running} onClick={() => run("test", async () => { await api.testPast(selected.id, Number(testDays)); await loadSources(tenantId); })}>
                  <Play className="h-4 w-4" /> Run test
                </Button>
                <p className="text-sm text-slate-600">Read-only: runs today's rules over past mail and compares with what was forwarded by hand. Nothing is copied.</p>
              </div>
              {test?.running && <p className="text-sm text-slate-600">Reading the mailbox… a month takes a few minutes.</p>}
              {test?.error && <Alert>{test.error}</Alert>}
              {test && !test.running && !test.error && test.inbox != null && (
                <>
                  <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                    {[["Mails read", test.inbox], ["Would forward", test.would_forward], ["Forwarded by hand", test.manual],
                      ["Of those, the rules catch", test.manual_caught]].map(([k, v]) => (
                      <div key={String(k)} className="rounded-xl border border-slate-200 p-4">
                        <p className="text-xs font-medium text-slate-500">{k}</p>
                        <p className="text-2xl font-semibold text-ink">{v ?? 0}</p>
                      </div>))}
                  </div>
                  <p className="text-sm text-slate-600">
                    Last {test.days} days, run {when(test.at)}. {test.forward_not_manual ?? 0} pre-alert(s) the rules would send were never forwarded by hand - jobs Cargora missed.
                  </p>
                  {!!test.manual_missed?.length && (
                    <div><p className="mb-1 text-sm font-medium text-ink">Forwarded by hand but not caught by the rules</p>
                      <ul className="list-disc pl-5 text-sm text-slate-600">{test.manual_missed.map((s, i) => <li key={i}>{s}</li>)}</ul></div>)}
                  {!!test.examples_forward?.length && (
                    <div><p className="mb-1 text-sm font-medium text-ink">Examples that would be forwarded</p>
                      <ul className="list-disc pl-5 text-sm text-slate-600">{test.examples_forward.map((x, i) => <li key={i}>{x.subject} <span className="text-slate-400">({x.rule})</span></li>)}</ul></div>)}
                  {!!test.examples_skipped_close?.length && (
                    <div><p className="mb-1 text-sm font-medium text-ink">Close, but skipped</p>
                      <ul className="list-disc pl-5 text-sm text-slate-600">{test.examples_skipped_close.map((x, i) => <li key={i}>{x.subject} <span className="text-slate-400">- {x.why}</span></li>)}</ul></div>)}
                </>
              )}
              {!test && <EmptyState icon={<Play className="h-6 w-6" />} title="No test run yet" text="Add a rule, then run a test on the last 30 days." />}
            </div>
          )}
        </Card>
      )}

      <Modal open={addOpen} onClose={() => setAddOpen(false)} title="Add customer mailbox" maxWidth="max-w-2xl">
        <form className="flex flex-col gap-4" onSubmit={handleAdd}>
          <Input label="Customer's mailbox" type="email" value={addEmail} onChange={(e) => setAddEmail(e.target.value)} placeholder="airimport@company.com" required />
          <Input label="App password" type="text" value={addPassword} onChange={(e) => setAddPassword(e.target.value)} placeholder="App password from Zoho / Google" required />
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <Select label="Mode" value={addMode} onChange={(e) => setAddMode(e.target.value as api.IntakeMode)}>
              <option value="watch">Watch only</option>
              <option value="on">On (copy)</option>
              <option value="paused">Paused (off)</option>
            </Select>
            <Select label="Check every" value={addEvery} onChange={(e) => setAddEvery(e.target.value)}>
              <option value="0">Default{master?.every_minutes ? ` (${master.every_minutes} min)` : ""}</option>
              {api.CHECK_EVERY_CHOICES.map((m) => <option key={m} value={String(m)}>{m} min</option>)}
            </Select>
            <Input label="Start from" type="datetime-local" value={addStart} onChange={(e) => setAddStart(e.target.value)} />
          </div>
          <p className="-mt-2 text-xs text-slate-500">Tested now. Start from empty = from the moment it is added; a time in the past also picks up the mail since then; a future time waits. Watch only logs and copies nothing. Reading never marks the customer's mail as read.</p>
          <Button type="submit" isLoading={busy === "add"}>Test and add</Button>
        </form>
      </Modal>

      <Modal open={ruleOpen} onClose={() => setRuleOpen(false)} title={ruleEditId ? "Edit rule" : "Add rule"} maxWidth="max-w-2xl">
        <form className="flex flex-col gap-4" onSubmit={saveRule}>
          <Input label="Name" value={ruleForm.name} onChange={(e) => setRuleForm({ ...ruleForm, name: e.target.value })} placeholder="Nokia - Air Import pre-alerts" required />
          <Select label="Copy into (Cargora mailbox)" value={ruleForm.destination_mailbox_id} onChange={(e) => setRuleForm({ ...ruleForm, destination_mailbox_id: e.target.value })}>
            {tenantDestinations.map((d) => <option key={d.id} value={d.id}>{d.email}{d.group_name ? ` - ${d.group_name}` : ""}</option>)}
          </Select>
          <Input label="Subject must contain (all of these, comma-separated)" value={ruleForm.must_contain} onChange={(e) => setRuleForm({ ...ruleForm, must_contain: e.target.value })} placeholder="NOKIA" />
          <Input label="Subject contains any of" value={ruleForm.any_of} onChange={(e) => setRuleForm({ ...ruleForm, any_of: e.target.value })} placeholder="PRE ALERT, PRE-ALERT, PREALERT, PRE ADVICE" />
          <Input label="Never if the subject contains" value={ruleForm.never_if} onChange={(e) => setRuleForm({ ...ruleForm, never_if: e.target.value })} />
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <Input label="Only these senders (part of the address)" value={ruleForm.senders_allowed} onChange={(e) => setRuleForm({ ...ruleForm, senders_allowed: e.target.value })} placeholder="any sender" />
            <Input label="Never these senders" value={ruleForm.senders_blocked} onChange={(e) => setRuleForm({ ...ruleForm, senders_blocked: e.target.value })} placeholder="@company.com (own staff)" />
          </div>
          <div className="grid grid-cols-2 gap-4">
            <Input label="Order (lower is checked first)" type="number" value={ruleForm.priority} onChange={(e) => setRuleForm({ ...ruleForm, priority: e.target.value })} />
            <Select label="Rule" value={ruleForm.active ? "1" : "0"} onChange={(e) => setRuleForm({ ...ruleForm, active: e.target.value === "1" })}>
              <option value="1">Active</option>
              <option value="0">Off</option>
            </Select>
          </div>
          <p className="text-xs text-slate-500">Matching ignores upper/lower case and extra spaces. A rule needs at least one word under "must contain" or "any of".</p>
          <Button type="submit" isLoading={busy === "rule"}>Save rule</Button>
        </form>
      </Modal>
    </AppShell>
  );
}
