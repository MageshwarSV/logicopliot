import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import axios from "axios";
import { Building2, CalendarClock, CalendarDays, CalendarRange, CheckCircle2, Clock, Download, FileCheck2, FileSearch, FlaskConical, History, Inbox, Mail, MapPin, PauseCircle, ScrollText, XCircle, Pause, Pencil, Play, Plus, RefreshCw, RotateCcw, Search, Send, Settings2, Trash2, Users } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Card, StatCard } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Input, Select } from "../../components/ui/Input";
import { Alert, InfoNote } from "../../components/ui/Alert";
import { Pagination } from "../../components/ui/Pagination";
import { Toggle } from "../../components/ui/Toggle";
import { FilterBar, FilterField, FilterSelect } from "../../components/ui/FilterBar";
import { Modal } from "../../components/ui/Modal";
import { Tabs } from "../../components/ui/Tabs";
import { EmptyState } from "../../components/ui/EmptyState";
import { SectionHeading } from "../../components/ui/SectionHeading";
import { Pill, type Tone } from "../../components/ui/StatusBadge";
import { DataTable, type Column } from "../../components/ui/DataTable";
import { listTenants } from "../../api/tenants";
import type { Tenant } from "../../types/tenant";
import * as api from "../../api/oocCopies";

/** Super Admin > OOC / LEO Copy Forwarding (was OOC Copy Automation). OOC has its OWN mailboxes (e.g. imp1@4slogistics.com for 4S), added,
 *  logged in, watched, paused and switched on here - separate from Mail intake, which never sees them.
 *  ICEGATE mails the final OOC copy of each Bill of Entry; Cargora takes the BE number and date from the
 *  subject, finds the ERP job in the ERP job register, takes the job's ERP quotation name + branch (read from
 *  Live IMPEX by the quotation read robot) and forwards the mail with its PDF to the emails set here for that
 *  quotation name + branch. Waiting copies are matched again after every read.
 *  Two tabs (29 Dec 2026): OOC = import; LEO = export, ICEGATE's final LEO copy matched by the Shipping Bill number.
 *  Each has its own mailboxes, copies, customer emails and sent log. */

type Words = { copy: string; no: string; noLong: string; title: string; empty: string; placeholder: string };
const WORDS: Record<api.CopyKind, Words> = {
  ooc: { copy: "OOC", no: "BE", noLong: "BE", title: "OOC (Import)", empty: "E.g. imp1@4slogistics.com for 4S.", placeholder: "imp1@customer.com" },
  leo: { copy: "LEO", no: "SB", noLong: "Shipping Bill", title: "LEO (Export)", empty: "The mailbox where ICEGATE sends the final LEO copies.", placeholder: "exp1@customer.com" },
};
const KIND_KEY = "ooc-copies-kind";

const STORE_KEY: Record<api.CopyKind, string> = { ooc: "ooc-copies-mailbox", leo: "leo-copies-mailbox" };
const MODE_LABEL: Record<api.OocMode, string> = { watch: "Watch only", test: "Test - to the test email only", on: "On - sending", paused: "Paused" };
const MODE_TONE: Record<api.OocMode, Tone> = { watch: "amber", test: "brand", on: "emerald", paused: "slate" };
const MODE_SHORT: Record<api.OocMode, string> = { watch: "Watch only", test: "Test mode", on: "Live", paused: "Paused" };
const MODE_HELP: Record<api.OocMode, string> = {
  watch: "Watch only: reads the copies and shows who it would send to - nothing is sent.",
  test: "Test: forwards every matched copy to the test email only, marked [TEST] - customers get nothing.",
  on: "Go live: every matched copy goes to its customer by itself.",
  paused: "Paused: the mailbox is not read.",
};
const STATUS_LABEL: Record<string, string> = {
  would_send: "Would send", test_sent: "Test sent", sent: "Sent", no_pdf: "No PDF", no_job: "No ERP job", hbl_differs: "HBL differs",
  two_jobs: "Two ERP jobs - held", no_quotation: "Waiting for quotation", no_email: "No customer email", error: "Send failed",
  duplicate: "Duplicate - already sent", no_chain: "No mail found", pick_chain: "Pick the mail", branch_off: "Branch: don't send",
};
const STATUS_TONE: Record<string, Tone> = {
  would_send: "amber", test_sent: "brand", sent: "emerald", no_pdf: "rose", no_job: "amber", hbl_differs: "rose",
  two_jobs: "rose", no_quotation: "amber", no_email: "violet", error: "rose", duplicate: "slate",
  no_chain: "amber", pick_chain: "violet", branch_off: "slate",
};
/** The copies grouped by what a person does next. Only the first group waits for someone here. */
const COPY_GROUPS: { key: string; label: string; statuses: string[] }[] = [
  { key: "action", label: "Needs action", statuses: ["pick_chain", "error", "no_email", "hbl_differs", "two_jobs", "no_pdf"] },
  { key: "waiting", label: "Waiting", statuses: ["no_quotation", "no_chain", "no_job", "would_send", "branch_off"] },
  { key: "sent", label: "Sent", statuses: ["sent", "test_sent", "duplicate"] },
];
const COPIES_PER_PAGE = 50;
const FROM_LABEL: Record<string, string> = { register: "read from Live IMPEX", cargora_job: "Cargora job" };

function when(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }) : "-";
}

function toLocalInput(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function errText(e: unknown): string {
  if (axios.isAxiosError(e)) return (e.response?.data as { detail?: string } | undefined)?.detail ?? e.message;
  return e instanceof Error ? e.message : "Something went wrong";
}

export function OocCopiesPage() {
  const [kind, setKind] = useState<api.CopyKind>(() => (localStorage.getItem(KIND_KEY) === "leo" ? "leo" : "ooc"));
  return (
    <AppShell
      title="OOC / LEO Copy Forwarding"
      icon={<FileCheck2 className="h-6 w-6" />}
      subtitle="ICEGATE's final OOC copy (import) and LEO copy (export), matched to the ERP job and sent to the customer."
    >
      <div className="flex flex-col gap-5">
        <Tabs value={kind} onChange={(k) => { setKind(k as api.CopyKind); localStorage.setItem(KIND_KEY, k); }} items={[
          { key: "ooc", label: WORDS.ooc.title, icon: <FileCheck2 className="h-4 w-4" /> },
          { key: "leo", label: WORDS.leo.title, icon: <Send className="h-4 w-4" /> },
        ]} />
        <CopyKindView key={kind} kind={kind} />
      </div>
    </AppShell>
  );
}

function CopyKindView({ kind }: { kind: api.CopyKind }) {
  const w = WORDS[kind];
  const [mailboxes, setMailboxes] = useState<api.OocMailbox[] | null>(null);
  const [selected, setSelected] = useState<string | null>(() => localStorage.getItem(STORE_KEY[kind]));
  const [tab, setTab] = useState("copies");
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");

  const load = useCallback(async () => {
    try {
      setMailboxes(await api.listMailboxes(kind));
    } catch (e) {
      setError(errText(e));
    }
  }, [kind]);

  useEffect(() => { void load(); }, [load]);

  const mailbox = mailboxes?.find((m) => m.id === selected) ?? mailboxes?.[0] ?? null;
  const pick = (id: string) => {
    setSelected(id);
    setError("");
    setInfo("");
    localStorage.setItem(STORE_KEY[kind], id);
  };
  const changed = async (m?: api.OocMailbox) => {
    if (m) pick(m.id);
    await load();
  };

  return (
    <>
      <div className="flex flex-col gap-5">
        <Card className="flex flex-wrap items-center gap-4 px-5 py-4">
          <span className="flex h-10 w-10 items-center justify-center rounded-lg bg-brand-50 text-brand-600"><Mail className="h-5 w-5" /></span>
          <div className="min-w-72">
            <Select label={`${w.copy} mailbox`} value={mailbox?.id ?? ""} onChange={(e) => pick(e.target.value)} disabled={!mailboxes?.length}>
              {!mailboxes?.length && <option value="">No {w.copy} mailbox yet</option>}
              {(mailboxes ?? []).map((m) => (
                <option key={m.id} value={m.id}>{m.email}{m.tenant ? ` - ${m.tenant}` : ""} ({MODE_SHORT[m.mode]})</option>
              ))}
            </Select>
          </div>
          {mailbox && (
            <div className="flex items-center gap-1.5 self-end pb-1">
              <Pill tone={mailbox.mode === "paused" ? "slate" : "emerald"}>{mailbox.mode === "paused" ? "Paused" : "Active"}</Pill>
              {mailbox.mode !== "paused" && <Pill tone={MODE_TONE[mailbox.mode]}>{MODE_SHORT[mailbox.mode]}</Pill>}
            </div>
          )}
          <InfoNote className="min-w-64 flex-1">
            {w.copy} mailboxes are separate from Mail intake: their mails never become pre-alert jobs. Mails are read without
            changing the mailbox (they stay unread).
          </InfoNote>
          <Button onClick={() => setAdding(true)}><Plus className="h-4 w-4" /> Add mailbox</Button>
        </Card>

        {error && <Alert>{error}</Alert>}
        {info && <Card className="border-emerald-200 bg-emerald-50 px-4 py-2.5 text-sm text-emerald-800">{info}</Card>}

        {mailboxes && !mailbox ? (
          <Card className="px-5 py-4">
            <EmptyState icon={<Inbox className="h-6 w-6" />} title="Add the customer's ICEGATE mailbox"
              text={`${w.empty} It starts in Watch only: Cargora shows who it would send to, and sends nothing.`} />
          </Card>
        ) : mailbox ? (
          <>
            <Tabs value={tab} onChange={setTab} items={[
              { key: "copies", label: `${w.copy} copies`, icon: <FileCheck2 className="h-4 w-4" />, count: Object.values(mailbox.counts ?? {}).reduce((a, b) => a + b, 0) || undefined },
              { key: "emails", label: "Customer emails", icon: <Mail className="h-4 w-4" /> },
              { key: "log", label: "Sent log", icon: <ScrollText className="h-4 w-4" /> },
              { key: "settings", label: "Mailbox settings", icon: <Settings2 className="h-4 w-4" /> },
            ]} />
            {tab === "copies" && <CopiesTab key={mailbox.id} mailbox={mailbox} onError={setError} onInfo={setInfo} onChanged={changed} />}
            {tab === "emails" && <EmailsTab key={mailbox.tenant_id} mailbox={mailbox} onError={setError} onInfo={setInfo} onChanged={changed} />}
            {tab === "log" && <SendLogTab key={mailbox.id} mailbox={mailbox} onError={setError} onInfo={setInfo} onChanged={changed} />}
            {tab === "settings" && <SettingsTab key={mailbox.id} mailbox={mailbox} onError={setError} onInfo={setInfo} onChanged={changed} />}
          </>
        ) : null}
      </div>
      <AddMailboxModal kind={kind} open={adding} onClose={() => setAdding(false)} onError={setError} onInfo={setInfo}
        onAdded={(m) => { setAdding(false); void changed(m); }} />
    </>
  );
}

type TabProps = {
  mailbox: api.OocMailbox; onError: (s: string) => void; onInfo: (s: string) => void;
  onChanged: (m?: api.OocMailbox) => Promise<void>;
};

function AddMailboxModal({ kind, open, onClose, onAdded, onError, onInfo }: {
  kind: api.CopyKind; open: boolean; onClose: () => void; onAdded: (m: api.OocMailbox) => void; onError: (s: string) => void; onInfo: (s: string) => void;
}) {
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [form, setForm] = useState({ tenant_id: "", email: "", app_password: "", name: "", test_email: "", start: "", every: 5 });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    if (!open) return;
    setErr("");
    setForm({ tenant_id: "", email: "", app_password: "", name: "", test_email: "", start: "", every: 5 });
    listTenants().then(setTenants).catch((e) => onError(errText(e)));
  }, [open, onError]);

  const save = async (ev: FormEvent) => {
    ev.preventDefault();
    setBusy(true);
    setErr("");
    try {
      const m = await api.addMailbox({
        copy_kind: kind, tenant_id: form.tenant_id, email: form.email, app_password: form.app_password, name: form.name, mode: "watch",
        start_from: form.start ? new Date(form.start).toISOString() : null, check_every_minutes: form.every,
        test_email: form.test_email,
      });
      onInfo(`${m.email}: login OK, added in Watch only.`);
      onAdded(m);
    } catch (e) {
      setErr(errText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal open={open} onClose={onClose} title={`Add ${WORDS[kind].copy} mailbox`} maxWidth="max-w-lg">
      <form className="flex flex-col gap-4" onSubmit={(e) => void save(e)}>
        {err && <Alert>{err}</Alert>}
        <Select label="Customer" value={form.tenant_id} required onChange={(e) => setForm({ ...form, tenant_id: e.target.value })}>
          <option value="">Choose the customer</option>
          {tenants.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
        </Select>
        <Input label="Mailbox email" type="email" value={form.email} required placeholder={WORDS[kind].placeholder}
          onChange={(e) => setForm({ ...form, email: e.target.value })} />
        <Input label="App password" type="password" value={form.app_password} required autoComplete="new-password"
          onChange={(e) => setForm({ ...form, app_password: e.target.value })} />
        <Input label="Name (optional)" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
        <Input label="Test email (for testing before going live)" value={form.test_email} placeholder="you@yourcompany.com"
          onChange={(e) => setForm({ ...form, test_email: e.target.value })} />
        <div className="grid gap-4 sm:grid-cols-2">
          <Input label="Read mails from" type="datetime-local" value={form.start} onChange={(e) => setForm({ ...form, start: e.target.value })} />
          <Input label="Read every (minutes)" type="number" min={1} max={120} value={form.every}
            onChange={(e) => setForm({ ...form, every: Number(e.target.value) || 5 })} />
        </div>
        <p className="text-sm text-slate-500">The login is tested before the mailbox is added. It starts in Watch only.</p>
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="submit" disabled={busy}>{busy ? "Testing login..." : "Add"}</Button>
        </div>
      </form>
    </Modal>
  );
}

function CopiesTab({ mailbox, onError, onInfo, onChanged }: TabProps) {
  const w = WORDS[mailbox.copy_kind];
  const [data, setData] = useState<api.OocCopyList | null>(null);
  const [group, setGroup] = useState("action");
  const [filter, setFilter] = useState("");
  const [typed, setTyped] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [busy, setBusy] = useState("");
  const loadNo = useRef(0);
  const groupStatuses = COPY_GROUPS.find((g) => g.key === group)?.statuses;

  const load = useCallback(async () => {
    const mine = ++loadNo.current;
    const statuses = filter ? [filter] : COPY_GROUPS.find((g) => g.key === group)?.statuses;
    try {
      const d = await api.listCopies(mailbox.id, { statuses, search, page, pageSize: COPIES_PER_PAGE });
      if (mine !== loadNo.current) return;   // a slower, older answer never replaces a newer one
      setData(d);
      if (!d.rows.length && page > 1) setPage(1);
    } catch (e) {
      if (mine === loadNo.current) onError(errText(e));
    }
  }, [mailbox.id, group, filter, search, page, onError]);

  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (typed.trim() === search) return;
    const t = window.setTimeout(() => { setSearch(typed.trim()); setPage(1); }, 400);
    return () => window.clearTimeout(t);
  }, [typed, search]);

  const check = async () => {
    setBusy("check");
    onError("");
    try {
      const counts = await api.checkNow(mailbox.id);
      const parts = Object.entries(counts).map(([k, n]) => `${n} ${STATUS_LABEL[k] ?? k}`);
      onInfo(parts.length ? `Read now: ${parts.join(", ")}.` : `Read now: no new ${w.copy} copy.`);
      await Promise.all([load(), onChanged()]);
    } catch (e) {
      onError(errText(e));
    } finally {
      setBusy("");
    }
  };

  const send = async (row: api.OocCopy) => {
    if (!window.confirm(`Send the ${w.copy} copy of ${w.noLong} ${row.be_no} to ${row.emails || "the customer"}?`)) return;
    setBusy(row.id);
    onError("");
    try {
      const r = await api.sendCopy(row.id);
      onInfo(r.status === "sent" ? `${w.no} ${r.be_no}: sent to ${r.emails}.` : `${w.no} ${r.be_no}: ${r.reason}`);
      await load();
    } catch (e) {
      onError(errText(e));
    } finally {
      setBusy("");
    }
  };

  const readQuotation = async (row: api.OocCopy) => {
    setBusy(row.id);
    onError("");
    try {
      await api.readQuotationNow(row.id);
      onInfo(`${row.erp_job_no}: the quotation read robot reads it from Live IMPEX at its next turn; the copy is matched again then.`);
    } catch (e) {
      onError(errText(e));
    } finally {
      setBusy("");
    }
  };

  const checkAgain = async () => {
    setBusy("rematch");
    onError("");
    try {
      const counts = await api.rematchNow(mailbox.id);
      const parts = Object.entries(counts).map(([k, n]) => `${n} ${STATUS_LABEL[k] ?? k}`);
      onInfo(parts.length ? `Matched again: ${parts.join(", ")}.` : "No copy is waiting.");
      await Promise.all([load(), onChanged()]);
    } catch (e) {
      onError(errText(e));
    } finally {
      setBusy("");
    }
  };

  const [testFrom, setTestFrom] = useState("2026-12-07");
  const testAll = async () => {
    setBusy("test-since");
    onError("");
    try {
      const r = await api.testSince(mailbox.id, testFrom);
      const parts = Object.entries(r.done).map(([k, n]) => `${n} ${STATUS_LABEL[k] ?? k}`);
      onInfo(`${parts.length ? `Test from ${testFrom}: ${parts.join(", ")}.` : `Test from ${testFrom}: no copy is ready yet.`}`
        + (r.left ? ` ${r.left} more ready - press again.` : " None left that are ready; the rest wait for their quotation."));
      await load();
    } catch (e) {
      onError(errText(e));
    } finally {
      setBusy("");
    }
  };

  const sendTest = async (row: api.OocCopy) => {
    setBusy(row.id);
    onError("");
    try {
      const r = await api.testCopy(row.id);
      onInfo(r.status === "test_sent" || r.test_sent_at ? `${w.no} ${r.be_no}: test sent to ${mailbox.test_email}.` : `${w.no} ${r.be_no}: ${r.reason}`);
      await load();
    } catch (e) {
      onError(errText(e));
    } finally {
      setBusy("");
    }
  };

  const [open, setOpen] = useState<api.OocCopy | null>(null);
  const pick = async (row: api.OocCopy, chain: string) => {
    setBusy(row.id);
    onError("");
    try {
      const r = await api.pickChain(row.id, chain);
      onInfo(`${w.no} ${r.be_no}: conversation picked. Nothing was sent.`);
      setOpen(null);
      await load();
    } catch (e) {
      onError(errText(e));
    } finally {
      setBusy("");
    }
  };

  const mode = mailbox.mode;
  const replying = mailbox.copy_kind === "leo";
  const canTest = (r: api.OocCopy) => Boolean(mailbox.test_email) && ["would_send", "test_sent", "error", "sent"].includes(r.status);
  const counts = data?.counts ?? {};
  const sum = (keys: string[]) => keys.reduce((n, k) => n + (counts[k] ?? 0), 0);
  const total = sum(Object.keys(counts));
  const columns: Column<api.OocCopy>[] = [
    { header: "Status", render: (r) => <Pill tone={STATUS_TONE[r.status] ?? "slate"}>{STATUS_LABEL[r.status] ?? r.status}</Pill> },
    { header: `${w.no} No / date`, render: (r) => <div><p className="font-medium text-ink">{r.be_no || "-"}</p><p className="text-xs text-slate-500">{r.be_date}</p></div> },
    { header: "ERP job", render: (r) => <div className="text-xs"><p className="font-medium text-ink">{r.erp_job_no || "-"}</p><p className="text-slate-500">{[r.mode, r.port_code].filter(Boolean).join(" · ")}</p></div> },
    ...(replying ? [{ header: "Goes to", render: (r: api.OocCopy) => <ReplyCell row={r} onOpen={() => setOpen(r)} /> }] : [{ header: "Quotation / branch", render: (r: api.OocCopy) => (
      <div className="max-w-64 whitespace-normal break-words text-xs">
        <p className="text-ink">{r.quotation || "-"}</p>
        <p className="text-slate-500">{[r.quotation_branch, FROM_LABEL[r.quotation_from] ?? r.quotation_from].filter(Boolean).join(" · ")}</p>
        {r.party_name && <p className="text-slate-400">{r.party_name}</p>}
      </div>
    ) }]),
    { header: "To", render: (r) => <span className="block max-w-48 whitespace-normal break-words text-xs text-slate-600">{r.emails || "-"}</span> },
    { header: "What happened", render: (r) => <div className="min-w-48 max-w-72 whitespace-normal break-words text-xs text-slate-600"><p>{r.reason}</p><p className="text-slate-400">{r.sent_at ? `Sent ${when(r.sent_at)}` : `Mail of ${when(r.received_at)}`}</p></div> },
    { header: "", render: (r) => (
      <div className="flex justify-end gap-1">
        {canTest(r) && (
          <Button size="sm" variant="ghost" disabled={busy === r.id} onClick={() => void sendTest(r)} title={`Send to ${mailbox.test_email} only`}>
            <FlaskConical className="h-4 w-4" /> Send test
          </Button>
        )}
        {r.status === "no_quotation" && r.erp_job_no && mailbox.copy_kind === "ooc" && (
          <Button size="sm" variant="ghost" disabled={busy === r.id} onClick={() => void readQuotation(r)} title="Read this job's quotation from Live IMPEX now">
            <FileSearch className="h-4 w-4" /> Read quotation now
          </Button>
        )}
        {mode === "on" && r.status !== "sent" && (
          <Button size="sm" variant="secondary" disabled={busy === r.id} onClick={() => void send(r)}><Send className="h-4 w-4" /> Send</Button>
        )}
      </div>
    ) },
  ];

  return (
    <Card>
      <div className="flex flex-wrap items-center gap-3 px-5 pt-4">
        <Pill tone={MODE_TONE[mode]}>{MODE_LABEL[mode]}</Pill>
        <span className="text-sm text-slate-500">
          {mailbox.last_check_at ? `Last read ${when(mailbox.last_check_at)}` : "Not read yet"}
          {mailbox.last_error ? ` · ${mailbox.last_error}` : ""}
        </span>
        <div className="ml-auto flex items-center gap-2">
          <Button variant="secondary" className="self-end" disabled={busy === "check" || mode === "paused"} onClick={() => void check()}>
            <RefreshCw className="h-4 w-4" /> Read now
          </Button>
          <div className="w-40">
            <Input label="Test from" type="date" value={testFrom} onChange={(e) => setTestFrom(e.target.value)} />
          </div>
          <Button variant="secondary" className="self-end" disabled={busy === "test-since" || !mailbox.test_email || !testFrom}
            onClick={() => void testAll()} title={mailbox.test_email ? `Send the ready copies since this date to ${mailbox.test_email} only` : "Set a test email in Mailbox settings first"}>
            <FlaskConical className="h-4 w-4" /> {busy === "test-since" ? "Sending tests…" : "Test from date"}
          </Button>
          <Button variant="secondary" className="self-end" disabled={busy === "rematch"} onClick={() => void checkAgain()}
            title="Match the waiting copies (No ERP job, Waiting for quotation, No customer email) again now">
            <RotateCcw className="h-4 w-4" /> Check again
          </Button>
        </div>
      </div>
      {mode === "paused" && <p className="px-5 pt-3 text-sm text-amber-700">This mailbox is Paused. Switch it to Watch only, Test or On under Mailbox settings.</p>}
      {mode === "test" && <p className="px-5 pt-3 text-sm text-slate-600">Test mode: every matched {w.copy} copy goes to {mailbox.test_email} only, marked [TEST]. Customers get nothing.</p>}
      <div className="mt-4 flex flex-wrap items-end justify-between gap-3 border-t border-slate-100 px-5 pt-4">
        <Tabs value={group} onChange={(k) => { setGroup(k); setFilter(""); setPage(1); }}
          items={[...COPY_GROUPS.map((g) => ({ key: g.key, label: g.label, count: sum(g.statuses) })), { key: "all", label: "All", count: total }]} />
        <div className="flex flex-wrap items-end gap-2">
          <div className="w-56">
            <Select label="Status" value={filter} onChange={(e) => { setFilter(e.target.value); setPage(1); }}>
              <option value="">Every status here</option>
              {(groupStatuses ?? Object.keys(counts)).filter((k) => counts[k]).map((k) => <option key={k} value={k}>{STATUS_LABEL[k] ?? k} ({counts[k]})</option>)}
            </Select>
          </div>
          <div className="w-72">
            <Input label="Search" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder={`${w.no}, job, party, quotation or email`}
              trailingAdornment={<Search className="h-4 w-4 text-slate-400" />} />
          </div>
        </div>
      </div>
      <div className="mt-3">
        <DataTable columns={columns} rows={data?.rows ?? []} keyFor={(r) => r.id}
          emptyMessage={!data ? "Loading…" : search ? "No copy matches this search." : group === "action" ? "Nothing needs action." : `No ${w.copy} copy here.`} />
        {data && data.total > COPIES_PER_PAGE && (
          <Pagination page={page} pageSize={COPIES_PER_PAGE} total={data.total} onPageChange={setPage} noun="copies" showEnds />
        )}
      </div>
      <Modal open={open !== null} onClose={() => setOpen(null)} title={open ? `${w.no} ${open.be_no}: mail conversations` : ""} maxWidth="max-w-3xl">
        {open && <ChainList row={open} busy={busy === open.id} onPick={(k) => void pick(open, k)} />}
      </Modal>
    </Card>
  );
}

const CHECKLIST_LABEL: Record<api.MailChain["checklist"], string> = {
  sent: "Checklist sent here", mentioned: "Customer wrote about the checklist", "": "No checklist",
};

const HOW_LABEL: Record<api.SendHow, string> = {
  reply: "Reply-all in the pre-alert mail",
  emails: "Emails by quotation name",
  off: "Don't send",
};
const HOW_ASK: Record<"reply" | "emails", string> = {
  reply: "send its copies as a reply-all in the job's own mail?",
  emails: "send its copies to the customer emails set for the quotation name + branch?",
};

/** The mail a LEO copy replies to, in the table. */
function ReplyCell({ row, onOpen }: { row: api.OocCopy; onOpen: () => void }) {
  const chains = row.reply?.chains ?? [];
  const chosen = chains.find((c) => c.key === row.reply?.chain);
  if (!row.reply) {       // a branch that sends by quotation, or one that does not send
    return (
      <div className="max-w-64 whitespace-normal break-words text-xs">
        <p className="text-ink">{row.quotation || "-"}</p>
        {row.quotation_branch && <p className="text-slate-500">{row.quotation_branch}</p>}
        {row.party_name && <p className="text-slate-400">{row.party_name}</p>}
      </div>
    );
  }
  return (
    <div className="max-w-72 whitespace-normal break-words text-xs">
      <p className="text-ink">{chosen?.subject ?? "-"}</p>
      {chosen && <p className="text-slate-500">{CHECKLIST_LABEL[chosen.checklist]}</p>}
      {row.party_name && <p className="text-slate-400">{row.party_name}</p>}
      {chains.length > 0 && (
        <button type="button" className="font-medium text-brand-600 hover:text-brand-700" onClick={onOpen}>
          {chosen ? `See mail (${chains.length})` : `Pick from ${chains.length} mails`}
        </button>
      )}
    </div>
  );
}

/** Every conversation found for a copy: who would get the reply, and a button to pick another one. */
function ChainList({ row, busy, onPick }: { row: api.OocCopy; busy: boolean; onPick: (key: string) => void }) {
  const done = row.status === "sent";
  return (
    <div className="flex flex-col gap-3">
      <InfoNote>The copy is a reply-all to the last mail with the customer on it. Internal mails after it are not used and not quoted.</InfoNote>
      {(row.reply?.chains ?? []).map((c) => {
        const chosen = c.key === row.reply?.chain;
        return (
          <div key={c.key} className={`rounded-lg border p-3.5 text-sm ${chosen ? "border-brand-300 bg-brand-50" : "border-slate-200"}`}>
            <div className="flex items-start gap-3">
              <p className="min-w-0 flex-1 break-words font-medium text-ink">{c.subject}</p>
              {chosen ? <Pill tone="brand">Chosen</Pill>
                : !done && <Button size="sm" variant="secondary" disabled={busy} onClick={() => onPick(c.key)}>Use this</Button>}
            </div>
            <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-slate-500">
              <Pill tone={c.checklist === "sent" ? "emerald" : c.checklist ? "amber" : "slate"}>{CHECKLIST_LABEL[c.checklist]}</Pill>
              <span>{c.mails} {c.mails === 1 ? "mail" : "mails"} · last on {when(c.last_at)} from {c.from}</span>
            </div>
            <p className="mt-2 break-words text-xs text-slate-600"><span className="font-medium text-ink">To:</span> {c.to.join(", ") || "-"}</p>
            <p className="mt-1 break-words text-xs text-slate-600"><span className="font-medium text-ink">Cc:</span> {c.cc.join(", ") || "-"}</p>
          </div>
        );
      })}
    </div>
  );
}

type EmailEdit = { quotation: string; branch: string; emails: string; note: string; active: boolean };

function EmailsTab({ mailbox, onError, onInfo }: TabProps) {
  return <OocCustomerEmails kind={mailbox.copy_kind} tenantId={mailbox.tenant_id} tenantName={mailbox.tenant} onError={onError} onInfo={onInfo} />;
}

/** The OOC customer emails of one customer: Super Admin's Customer emails tab, and the Tenant Admin's own OOC
 *  Copy Forwarding page. Every quotation name + branch is listed (Quotation Master + the ones the robot read on
 *  ERP jobs), not active by default: fill the emails and switch it on (16 Dec 2026). */
export function OocCustomerEmails({ kind = "ooc", tenantId, tenantName, onError, onInfo }: {
  kind?: api.CopyKind; tenantId: string; tenantName: string; onError: (s: string) => void; onInfo: (s: string) => void;
}) {
  const copy = WORDS[kind].copy;
  const [data, setData] = useState<api.QuotationEmails | null>(null);
  const [edit, setEdit] = useState<EmailEdit | null>(null);
  const [q, setQ] = useState("");
  const [show, setShow] = useState("all");
  const [page, setPage] = useState(1);
  const [per, setPer] = useState(25);

  const load = useCallback(async () => {
    try {
      setData(await api.listQuotationEmails(tenantId, kind));
    } catch (e) {
      onError(errText(e));
    }
  }, [tenantId, kind, onError]);

  useEffect(() => { void load(); }, [load]);

  const put = async (r: EmailEdit, done: string) => {
    onError("");
    try {
      await api.setQuotationEmail({ copy_kind: kind, tenant_id: tenantId, ...r });
      onInfo(done);
      await load();
      return true;
    } catch (e) {
      onError(errText(e));
      return false;
    }
  };

  const save = async (ev: FormEvent) => {
    ev.preventDefault();
    if (edit && await put(edit, `Saved: ${edit.quotation} / ${edit.branch || "-"} - ${edit.active ? "active" : "not active"}.`)) setEdit(null);
  };

  const flip = (r: api.QuotationEmail) => {
    if (!r.active && !r.emails) {                       // switching on needs an email: open the form
      setEdit({ quotation: r.quotation, branch: r.branch, emails: "", note: r.note, active: true });
      return;
    }
    if (!r.active && !window.confirm(`Switch on "${r.quotation}" / "${r.branch}"? Its ${copy} copies will be forwarded to ${r.emails}.`)) return;
    void put({ quotation: r.quotation, branch: r.branch, emails: r.emails, note: r.note, active: !r.active },
      `${r.quotation} / ${r.branch || "-"}: ${r.active ? "not active" : "active"}.`);
  };

  const clear = async (r: api.QuotationEmail) => {
    if (!window.confirm(`Clear the emails of "${r.quotation}" / "${r.branch}"? It goes back to Not active - its ${copy} copies are not forwarded.`)) return;
    await put({ quotation: r.quotation, branch: r.branch, emails: "", note: "", active: false }, `${r.quotation} / ${r.branch || "-"}: cleared.`);
  };

  const all = data?.rows ?? [];
  const rows = useMemo(() => {
    const t = q.trim().toUpperCase();
    return all.filter((r) => (show === "all" || (show === "active" && r.active) || (show === "off" && !r.active) || (show === "waiting" && r.waiting > 0))
      && (!t || `${r.quotation} ${r.branch} ${r.emails} ${r.note}`.toUpperCase().includes(t)));
  }, [all, q, show]);
  useEffect(() => { setPage(1); }, [q, per, show]);
  const shown = rows.slice((page - 1) * per, page * per);
  const active = data?.active ?? 0;

  const waitingPairs = all.filter((r) => r.waiting > 0).length;
  const columns: Column<api.QuotationEmail>[] = [
    { header: "#", render: (r) => (
      <span className="flex h-7 w-7 items-center justify-center rounded-full bg-slate-100 text-xs font-semibold text-slate-600">{rows.indexOf(r) + 1}</span>
    ) },
    { header: "ERP quotation name", render: (r) => (
      <div className="max-w-md whitespace-normal"><p className="font-semibold text-ink">{r.quotation}</p>
        {r.saved && !r.in_master && <p className="text-xs text-slate-500">Found on ERP jobs (not in the Quotation Master)</p>}</div>
    ) },
    { header: "Branch", render: (r) => <BranchPill branch={r.branch} /> },
    { header: "Customer emails", render: (r) => <EmailChips emails={r.emails} /> },
    { header: `${copy} waiting`, className: "text-center", render: (r) => r.waiting
      ? <Pill tone="violet">{r.waiting}</Pill> : <span className="text-slate-300">—</span> },
    { header: "Note", render: (r) => <span className="block max-w-48 truncate text-sm text-slate-500" title={r.note}>{r.note || "—"}</span> },
    { header: "Status", render: (r) => (
      <div className="flex items-center gap-2">
        <Toggle checked={r.active} onChange={() => flip(r)} label={r.active ? "Switch off" : "Switch on"} />
        {r.active ? <Pill tone="emerald">Active</Pill> : <Pill>Not active</Pill>}
      </div>
    ) },
    { header: "Actions", className: "text-right", render: (r) => (
      <div className="flex justify-end gap-1">
        <Button size="sm" variant="secondary" title="Edit the emails" onClick={() => setEdit({ quotation: r.quotation, branch: r.branch, emails: r.emails, note: r.note, active: r.saved ? r.active : true })}><Pencil className="h-4 w-4" /></Button>
        {r.saved && <Button size="sm" variant="secondary" title="Clear the emails" onClick={() => void clear(r)}><Trash2 className="h-4 w-4" /></Button>}
      </div>
    ) },
  ];
  const pick = (k: string) => setShow(show === k ? "all" : k);

  return (
    <div className="flex flex-col gap-4">
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <StatCard tinted tone="brand" icon={<Users className="h-5 w-5" />} label={tenantName ? `Customers - ${tenantName}` : "Customers"}
          value={all.length} onClick={() => setShow("all")} active={show === "all"} />
        <StatCard tinted tone="emerald" icon={<CheckCircle2 className="h-5 w-5" />} label="Active" value={active} onClick={() => pick("active")} active={show === "active"} />
        <StatCard tinted tone="amber" icon={<PauseCircle className="h-5 w-5" />} label="Not active" value={all.length - active} onClick={() => pick("off")} active={show === "off"} />
        <StatCard tinted tone="violet" icon={<Clock className="h-5 w-5" />} label={`${copy} waiting`} value={data?.waiting ?? 0}
          valueCaption={`${waitingPairs} quotations`} onClick={() => pick("waiting")} active={show === "waiting"} />
      </div>
      <Card>
        <InfoNote className="mx-5 mt-4">
          Every quotation name + branch of the customer is listed - from the Quotation Master and the ERP jobs the robot read.
          Each starts Not active. Fill in the customer emails and switch it on: only active ones are forwarded. The others'{" "}
          {copy} copies are only listed ("No customer email").
        </InfoNote>
        <div className="flex flex-wrap items-end gap-3 px-5 pt-3">
          <Tabs value={show} onChange={setShow} items={[
            { key: "all", label: "All", count: all.length },
            { key: "active", label: "Active", count: active },
            { key: "off", label: "Not active", count: all.length - active },
            { key: "waiting", label: `${copy} waiting`, count: waitingPairs },
          ]} />
          <div className="ml-auto w-80">
            <Input label="Search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Quotation, branch or email"
              trailingAdornment={<Search className="h-4 w-4 text-slate-400" />} />
          </div>
        </div>
        <div className="mt-3">
          <DataTable columns={columns} rows={shown} keyFor={(r) => r.id}
            emptyMessage={all.length ? "No quotation matches." : "No quotation name + branch yet - the Quotation Master is empty and the robot has read none."} />
        </div>
        {rows.length > 0 && (
          <div className="px-5 pb-4">
            <Pagination page={page} pageSize={per} total={rows.length} onPageChange={setPage} noun="quotations" showEnds
              extra={<label className="mr-3 flex items-center gap-2 text-xs text-slate-500">Rows per page
                <FilterSelect value={per} onChange={(e) => setPer(Number(e.target.value))} className="py-1">
                  {[10, 25, 50, 100].map((n) => <option key={n} value={n}>{n}</option>)}</FilterSelect></label>} />
          </div>
        )}
      </Card>
      <Modal open={edit !== null} onClose={() => setEdit(null)} title="Customer emails" maxWidth="max-w-lg">
        {edit && <EmailForm copy={copy} edit={edit} setEdit={setEdit} onSubmit={save} />}
      </Modal>
    </div>
  );
}

/** A branch name in a small pill with a pin. */
function BranchPill({ branch }: { branch: string }) {
  if (!branch) return <span className="text-slate-300">—</span>;
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-white px-2.5 py-0.5 text-xs font-medium text-slate-700">
      <MapPin className="h-3.5 w-3.5 text-slate-400" />{branch}
    </span>
  );
}

/** Customer emails as chips: the first 3, then "+N more" (all of them on hover / when opened). */
function EmailChips({ emails, max = 3 }: { emails: string; max?: number }) {
  const [open, setOpen] = useState(false);
  const list = emails.split(/[,;]\s*/).filter(Boolean);
  if (!list.length) return <span className="inline-flex items-center gap-1.5 text-sm italic text-slate-400"><Mail className="h-4 w-4" /> Not set</span>;
  const shown = open ? list : list.slice(0, max);
  return (
    <div className="flex items-start gap-2">
      <Mail className="mt-1 h-4 w-4 shrink-0 text-brand-500" />
      <div className="flex flex-col items-start gap-1">
        {shown.map((e) => <span key={e} className="rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-xs text-slate-700">{e}</span>)}
        {list.length > max && (
          <button type="button" className="text-xs font-medium text-brand-600 hover:text-brand-700" title={list.join(", ")}
            onClick={() => setOpen(!open)}>{open ? "Show less" : `+${list.length - max} more`}</button>
        )}
      </div>
    </div>
  );
}

function EmailForm({ copy, edit, setEdit, onSubmit }: {
  copy: string; edit: EmailEdit; setEdit: (e: EmailEdit | null) => void; onSubmit: (ev: FormEvent) => void;
}) {
  return (
    <form className="flex flex-col gap-4" onSubmit={onSubmit}>
      <div className="text-sm">
        <p className="font-medium text-ink">{edit.quotation}</p>
        <p className="text-slate-500">Branch: {edit.branch || "-"}</p>
      </div>
      <Input label="Customer emails" value={edit.emails} required={edit.active} placeholder="name@customer.com, other@customer.com"
        onChange={(e) => setEdit({ ...edit, emails: e.target.value })} />
      <Input label="Note (optional)" value={edit.note} onChange={(e) => setEdit({ ...edit, note: e.target.value })} />
      <div className="flex items-center justify-between gap-3 rounded-lg border border-slate-200 p-3.5">
        <span className="text-sm">
          <span className="block font-medium text-ink">Active</span>
          <span className="text-xs text-slate-500">{edit.active ? `Its ${copy} copies are forwarded to these emails.` : "Saved, but nothing is forwarded yet."}</span>
        </span>
        <Toggle checked={edit.active} onChange={() => setEdit({ ...edit, active: !edit.active })} label="Active" />
      </div>
      <div className="flex justify-end gap-2">
        <Button type="button" variant="secondary" onClick={() => setEdit(null)}>Cancel</Button>
        <Button type="submit">Save</Button>
      </div>
    </form>
  );
}

function SettingsTab({ mailbox, onError, onInfo, onChanged }: TabProps) {
  const w = WORDS[mailbox.copy_kind];
  const [name, setName] = useState(mailbox.name);
  const [start, setStart] = useState(toLocalInput(mailbox.start_from));
  const [liveFrom, setLiveFrom] = useState(toLocalInput(mailbox.live_from));
  const [every, setEvery] = useState(mailbox.check_every_minutes);
  const [password, setPassword] = useState("");
  const [testEmail, setTestEmail] = useState(mailbox.test_email);
  const [replyTo, setReplyTo] = useState(mailbox.reply_to);
  const [footerText, setFooterText] = useState(mailbox.footer_text || mailbox.footer_default);
  const [busy, setBusy] = useState(false);

  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    onError("");
    try {
      await fn();
    } catch (e) {
      onError(errText(e));
    } finally {
      setBusy(false);
    }
  };

  const setMode = (mode: api.OocMode) => run(async () => {
    if (mode === "on" && !window.confirm(`Go live with ${mailbox.email}? ${w.copy} copies will be forwarded to the customers in the list automatically.`)) return;
    const m = await api.updateMailbox(mailbox.id, { mode });
    onInfo(`${m.email}: ${MODE_LABEL[m.mode]}.`);
    await onChanged(m);
  });

  const save = (ev: FormEvent) => {
    ev.preventDefault();
    void run(async () => {
      const startIso = start ? new Date(start).toISOString() : null;
      const startChanged = start !== toLocalInput(mailbox.start_from);
      const liveChanged = liveFrom !== toLocalInput(mailbox.live_from);
      if (liveChanged && liveFrom && !window.confirm(`Live from ${liveFrom.replace("T", " ")}: while the mailbox is On, every ${w.copy} copy received since then goes to its customer once the quotation is active - also the ones that came in Watch. Continue?`)) return;
      const m = await api.updateMailbox(mailbox.id, {
        name, check_every_minutes: every, test_email: testEmail, reply_to: replyTo, footer_text: footerText,
        ...(startChanged ? (startIso ? { start_from: startIso } : { clear_start: true }) : {}),
        ...(liveChanged ? (liveFrom ? { live_from: new Date(liveFrom).toISOString() } : { clear_live_from: true }) : {}),
        ...(password ? { app_password: password } : {}),
      });
      setPassword("");
      onInfo(`Saved: ${m.email}${password ? " (new password: login OK)" : ""}.`);
      await onChanged(m);
    });
  };

  const setBranch = (branch: string, how: api.SendHow) => run(async () => {
    if (how !== "off" && !window.confirm(`${branch}: ${HOW_ASK[how]}${mailbox.mode === "on"
      ? " This mailbox is On, so its copies of the last 3 days that are ready go to the customers too." : ""}`)) return;
    const m = await api.updateMailbox(mailbox.id, { branch_how: { [branch]: how } });
    onInfo(`${branch}: ${HOW_LABEL[how]}.`);
    await onChanged(m);
  });

  const setSendFrom = (send_from: "own" | "cargora") => run(async () => {
    if (send_from === "cargora" && !window.confirm(`Send ${w.copy} copies from Cargora AI (as the customer via Cargora AI, replies going to the customer)? Only after the customer has agreed.`)) return;
    const m = await api.updateMailbox(mailbox.id, { send_from });
    onInfo(`${m.email}: ${w.copy} copies are sent from ${m.send_from === "cargora" ? "Cargora AI" : "this mailbox"}.`);
    await onChanged(m);
  });

  const remove = () => run(async () => {
    if (!window.confirm(`Remove ${mailbox.email} and its ${w.copy} copy list? The mailbox itself is not changed.`)) return;
    await api.deleteMailbox(mailbox.id);
    onInfo(`Removed ${mailbox.email}.`);
    await onChanged();
  });

  const modeBtn = (mode: api.OocMode, icon: ReactNode, label: string, extra: { disabled?: boolean; title?: string } = {}) => (
    <Button variant={mailbox.mode === mode ? "primary" : "secondary"} disabled={busy || mailbox.mode === mode || extra.disabled}
      title={extra.title} onClick={() => void setMode(mode)}>
      {icon} {label}{mailbox.mode === mode && <CheckCircle2 className="h-4 w-4" />}
    </Button>
  );
  const next = mailbox.last_check_at && mailbox.mode !== "paused"
    ? new Date(new Date(mailbox.last_check_at).getTime() + mailbox.check_every_minutes * 60_000).toISOString() : null;
  const read = Object.values(mailbox.counts ?? {}).reduce((a, b) => a + b, 0);
  const statusRows: [ReactNode, string, ReactNode][] = [
    [<CheckCircle2 key="s" className="h-4 w-4 text-emerald-600" />, "Status",
      <Pill key="v" tone={mailbox.mode === "paused" ? "slate" : MODE_TONE[mailbox.mode]}>{mailbox.mode === "paused" ? "Paused" : `Active (${MODE_SHORT[mailbox.mode]})`}</Pill>],
    [<Clock key="s" className="h-4 w-4 text-slate-500" />, "Check interval", `Every ${mailbox.check_every_minutes} minutes`],
    [<CalendarClock key="s" className="h-4 w-4 text-slate-500" />, "Next check at", next ? when(next) : "-"],
    [<History key="s" className="h-4 w-4 text-slate-500" />, "Last check at", when(mailbox.last_check_at)],
    [<Mail key="s" className="h-4 w-4 text-slate-500" />, `${w.copy} copies read`, read],
    [<Send key="s" className="h-4 w-4 text-slate-500" />, "Sent from", mailbox.send_from === "cargora" ? "Cargora AI" : "Own mailbox"],
  ];

  return (
    <div className="grid gap-5 lg:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
      <Card className="px-5 py-4">
        <SectionHeading icon={<Mail className="h-5 w-5" />} title="Mailbox configuration"
          actions={<Pill tone="brand"><Building2 className="h-3.5 w-3.5" /> {mailbox.tenant}</Pill>} />
        <p className="mb-2 text-sm font-medium text-ink">Mode</p>
        <div className="mb-3 flex flex-wrap gap-2">
          {modeBtn("watch", <Inbox className="h-4 w-4" />, "Watch only")}
          {modeBtn("test", <FlaskConical className="h-4 w-4" />, "Test", { disabled: !mailbox.test_email, title: mailbox.test_email ? "" : "Set and save a test email first" })}
          {modeBtn("on", <Play className="h-4 w-4" />, "Go live (On)")}
          {modeBtn("paused", <Pause className="h-4 w-4" />, "Pause")}
        </div>
        <InfoNote className="mb-5">{MODE_HELP[mailbox.mode]}</InfoNote>
        {mailbox.copy_kind === "leo" && (
          <div className="mb-5">
            <p className="mb-2 text-sm font-medium text-ink">How each branch sends</p>
            <div className="grid gap-3 sm:grid-cols-2">
              {mailbox.branches.map((b) => (
                <Select key={b} label={b} value={mailbox.branch_how[b] ?? mailbox.send_how} disabled={busy}
                  onChange={(e) => void setBranch(b, e.target.value as api.SendHow)}>
                  {(Object.keys(HOW_LABEL) as api.SendHow[]).map((h) => <option key={h} value={h}>{HOW_LABEL[h]}</option>)}
                </Select>
              ))}
            </div>
            {mailbox.branches.length === 0 && <p className="text-sm text-slate-500">No export jobs of this customer in the ERP job register yet.</p>}
            <p className="mt-2 text-xs text-slate-500">
              Saved at once. Customer emails: the robot does not read the quotation of export jobs yet, so those copies wait on "Waiting for quotation".
            </p>
          </div>
        )}
        <div className="mb-5 flex flex-wrap items-center gap-2">
          <span className="mr-1 text-sm font-medium text-ink">Send from</span>
          <Button size="sm" variant={mailbox.send_from === "own" ? "primary" : "secondary"} disabled={busy || mailbox.send_from === "own"}
            onClick={() => void setSendFrom("own")}>
            <Mail className="h-4 w-4" /> Own mailbox ({mailbox.email}){mailbox.send_from === "own" && <CheckCircle2 className="h-4 w-4" />}
          </Button>
          <Button size="sm" variant={mailbox.send_from === "cargora" ? "primary" : "secondary"}
            disabled={busy || mailbox.send_from === "cargora" || !mailbox.cargora_sender_ready}
            title={mailbox.cargora_sender_ready ? "" : "Cargora's sending account is not set up yet"}
            onClick={() => void setSendFrom("cargora")}>
            <Send className="h-4 w-4" /> Cargora AI ({mailbox.tenant} via Cargora AI){mailbox.send_from === "cargora" && <CheckCircle2 className="h-4 w-4" />}
          </Button>
        </div>
        <form className="grid gap-4 sm:grid-cols-2" onSubmit={save}>
          <Input label="Name" value={name} onChange={(e) => setName(e.target.value)} />
          <Input label="New app password (only to change it)" type="password" value={password} autoComplete="new-password"
            onChange={(e) => setPassword(e.target.value)} />
          <div className="sm:col-span-2">
            <Input label="Test email (Test mode and Send test go only here)" value={testEmail} placeholder="you@yourcompany.com"
              onChange={(e) => setTestEmail(e.target.value)} />
          </div>
          <div className="sm:col-span-2">
            <Input label="Reply-To (empty = the mailbox itself)" value={replyTo} placeholder={mailbox.email}
              onChange={(e) => setReplyTo(e.target.value)} />
          </div>
          <Input label="Read mails from" type="datetime-local" value={start} onChange={(e) => setStart(e.target.value)} />
          <Input label="Read every (minutes)" type="number" min={1} max={120} value={every}
            onChange={(e) => setEvery(Number(e.target.value) || 5)} />
          <div className="flex flex-col gap-1.5 sm:col-span-2">
            <Input label="Live from (copies received since then go to the customer)" type="datetime-local" value={liveFrom}
              onChange={(e) => setLiveFrom(e.target.value)} />
            <p className="text-xs text-slate-500">
              While the mailbox is On, every {w.copy} copy received since this time goes to its customer once its quotation name +
              branch is active (within 3 days) - also the ones that came in Watch or Test. Older copies never go by themselves.
              Empty: only copies that arrive while the mailbox is On.
            </p>
          </div>
          <div className="flex flex-col gap-2 rounded-lg border border-slate-200 p-3.5 sm:col-span-2">
            <div className="flex items-center justify-between gap-3">
              <span className="text-sm font-medium text-ink">Mail footer</span>
              <Toggle checked={mailbox.footer_on} disabled={busy} label="Mail footer on or off"
                onChange={() => void run(async () => {
                  const m = await api.updateMailbox(mailbox.id, { footer_on: !mailbox.footer_on });
                  onInfo(`Mail footer ${m.footer_on ? "on" : "off"}.`);
                  await onChanged(m);
                })} />
            </div>
            <Input label="Footer text ({company} = the customer's name)" value={footerText} maxLength={500} disabled={!mailbox.footer_on}
              onChange={(e) => setFooterText(e.target.value)} />
            <p className="text-xs text-slate-500">
              {mailbox.footer_on ? <>At the end of every {w.copy} mail (test mails too): <span className="text-slate-700">{mailbox.footer_preview}</span></> : "Off - the mails end with the forwarded text."}
            </p>
          </div>
          <InfoNote className="sm:col-span-2">
            Only {w.copy} mails that arrive after "Read mails from" are handled (empty = from when it was added). Changing it
            reads again from the new time; a mail already handled is never handled twice.
          </InfoNote>
          <div className="flex flex-wrap items-center gap-3 sm:col-span-2">
            <Button type="submit" disabled={busy}><CheckCircle2 className="h-4 w-4" /> Save changes</Button>
            <span className="text-xs text-slate-500">Last changed by {mailbox.changed_by || "-"} · {when(mailbox.updated_at)}</span>
            <Button type="button" variant="danger" size="sm" className="ml-auto" disabled={busy} onClick={() => void remove()}>
              <Trash2 className="h-4 w-4" /> Remove mailbox
            </Button>
          </div>
        </form>
      </Card>

      <div className="flex flex-col gap-5">
        <Card className="px-5 py-4">
          <SectionHeading icon={<Settings2 className="h-5 w-5" />} title="How it works" />
          <ol className="flex flex-col gap-3">
            {[`Reads the ${w.copy} mails from this mailbox (every ${mailbox.check_every_minutes} minutes).`,
              `Finds the ERP job by the ${w.noLong} number and date in the mail's subject.`,
              ...(mailbox.copy_kind === "leo"
                ? ["Looks up how the job's branch sends. A branch on \"Don't send\" sends nothing.",
                  "Reply-all: finds the job's mail where the checklist was sent (no checklist mail: the pre-alert), in the Mail intake mailboxes.",
                  "It replies to everybody on the last mail with the customer, with the PDF. Internal mails are never used.",
                  "Customer emails: a new mail to the emails set for the job's quotation name + branch."]
                : ["Takes the job's quotation name + branch, read from Live IMPEX.",
                  "Forwards the PDF to the customer emails set for that pair."])].map((t, i) => (
              <li key={t} className="flex items-start gap-3 text-sm text-slate-700">
                <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-brand-50 text-xs font-bold text-brand-700">{i + 1}</span>
                {t}
              </li>
            ))}
          </ol>
        </Card>
        <Card className="px-5 py-4">
          <SectionHeading icon={<CalendarClock className="h-5 w-5" />} title="Schedule & status" />
          <dl className="divide-y divide-slate-100">
            {statusRows.map(([icon, label, value]) => (
              <div key={label} className="flex items-center gap-3 py-2.5 text-sm">
                {icon}
                <dt className="text-slate-600">{label}</dt>
                <dd className="ml-auto text-right font-medium text-ink">{value}</dd>
              </div>
            ))}
          </dl>
          {mailbox.last_error && <Alert>{mailbox.last_error}</Alert>}
        </Card>
      </div>
    </div>
  );
}

/** Sent log: every OOC copy mail Cargora sent or tried from this mailbox - live to the customer or test to the
 *  test email - with To, From, the Message-ID (search for it in the receiving inbox) and the result. */
function SendLogTab({ mailbox, onError }: TabProps) {
  return <OocSendLogList kind={mailbox.copy_kind} mailboxId={mailbox.id} mailboxEmail={mailbox.email} onError={onError} />;
}

/** The Sent log: of one mailbox (Super Admin's tab) or of all one customer's mailboxes (the Tenant Admin's page). */
export function OocSendLogList({ kind: copyKind = "ooc", mailboxId, tenantId, mailboxEmail, onError }: {
  kind?: api.CopyKind; mailboxId?: string; tenantId?: string; mailboxEmail?: string; onError: (s: string) => void;
}) {
  const w = WORDS[copyKind];
  const [data, setData] = useState<api.OocSendLog | null>(null);
  const [kind, setKind] = useState("");
  const [result, setResult] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [typed, setTyped] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [per, setPer] = useState(25);
  const [exporting, setExporting] = useState(false);
  const source = mailboxId ?? { tenantId: tenantId ?? "", kind: copyKind };

  useEffect(() => { const t = window.setTimeout(() => { setQ(typed); setPage(1); }, 400); return () => window.clearTimeout(t); }, [typed]);
  useEffect(() => { setPage(1); }, [kind, result, dateFrom, dateTo, per]);
  useEffect(() => {
    let live = true;
    api.getSendLog(mailboxId ?? { tenantId: tenantId ?? "", kind: copyKind }, { kind, result, q, dateFrom, dateTo, page, pageSize: per })
      .then((d) => { if (live) setData(d); }).catch((e) => onError(errText(e)));
    return () => { live = false; };
  }, [mailboxId, tenantId, copyKind, kind, result, q, dateFrom, dateTo, page, per, onError]);

  const s = data?.summary;
  const pct = (n: number) => (s?.all ? `${Math.round((n * 1000) / s.all) / 10}%` : undefined);
  const columns: Column<api.OocSendLogRow>[] = [
    { header: "#", render: (r) => (
      <span className="flex h-7 w-7 items-center justify-center rounded-full bg-slate-100 text-xs font-semibold text-slate-600">
        {(page - 1) * per + (data?.rows.indexOf(r) ?? 0) + 1}</span>) },
    { header: "When", render: (r) => <span className="whitespace-nowrap text-sm text-slate-700">{when(r.sent_at)}</span> },
    { header: "Type", render: (r) => <Pill tone={r.kind === "live" ? "emerald" : "brand"}>{r.kind === "live" ? "Live" : "Test"}</Pill> },
    { header: "Result", render: (r) => r.ok
      ? <Pill tone="emerald"><CheckCircle2 className="h-3.5 w-3.5" /> Sent</Pill>
      : <span className="flex flex-col items-start gap-1"><Pill tone="rose"><XCircle className="h-3.5 w-3.5" /> Failed</Pill>
          <span className="max-w-56 whitespace-normal text-xs text-rose-700">{r.error}</span></span> },
    { header: `${w.no} / ERP job`, render: (r) => <div><p className="font-semibold text-ink">{r.be_no || "—"}</p><p className="text-xs text-slate-500">{r.erp_job_no}</p></div> },
    { header: "Customer", render: (r) => <span className="block max-w-56 whitespace-normal text-xs font-medium text-ink">{r.quotation || "—"}</span> },
    { header: "Branch", render: (r) => <BranchPill branch={r.quotation_branch} /> },
    { header: "To", render: (r) => (
      <div className="max-w-64 whitespace-normal text-xs">
        <p className="text-ink">{r.to_emails}</p>
        {r.kind === "test" && r.would_go_to && <p className="text-slate-500">Live it would go to: {r.would_go_to}</p>}
      </div>) },
    { header: "From", render: (r) => <span className="text-xs text-slate-600">{r.from_email}</span> },
    { header: "Subject", render: (r) => (
      <div className="max-w-72 whitespace-normal text-xs">
        <p className="text-ink">{r.subject}</p>
        <p className="truncate text-slate-400" title={`Message-ID: ${r.message_id} - search for it in the receiving inbox`}>{r.attachments || r.message_id}</p>
      </div>) },
  ];

  return (
    <div className="flex flex-col gap-4">
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
        <StatCard tinted tone="brand" icon={<Send className="h-5 w-5" />} label="Total sent" value={(s?.all ?? 0).toLocaleString("en-IN")}
          valueCaption={s ? `${s.live} live · ${s.test} test` : undefined} onClick={() => setResult("")} active={result === ""} />
        <StatCard tinted tone="emerald" icon={<CheckCircle2 className="h-5 w-5" />} label="Sent (success)" value={(s?.ok ?? 0).toLocaleString("en-IN")}
          badge={pct(s?.ok ?? 0) && <Pill tone="emerald">{pct(s?.ok ?? 0)}</Pill>} onClick={() => setResult("ok")} active={result === "ok"} />
        <StatCard tinted tone="rose" icon={<XCircle className="h-5 w-5" />} label="Failed" value={(s?.failed ?? 0).toLocaleString("en-IN")}
          badge={pct(s?.failed ?? 0) && <Pill tone="rose">{pct(s?.failed ?? 0)}</Pill>} onClick={() => setResult("failed")} active={result === "failed"} />
        <StatCard tinted tone="cyan" icon={<CalendarDays className="h-5 w-5" />} label="Today" value={s?.today ?? 0} />
        <StatCard tinted tone="violet" icon={<CalendarRange className="h-5 w-5" />} label="Last 7 days" value={s?.week ?? 0} />
      </div>
      <InfoNote>
        Every {w.copy} copy that Cargora sent or tried from {mailboxEmail ?? `the ${w.copy} mailbox`}, live or test, is listed here. To check one,
        search the receiving inbox for its subject or Message-ID (hover the line under the subject). Sending again adds a new line.
      </InfoNote>
      <FilterBar onReset={kind || result || dateFrom || dateTo || typed ? () => { setKind(""); setResult(""); setDateFrom(""); setDateTo(""); setTyped(""); } : undefined}>
        <FilterField label="Type" width="w-32">
          <FilterSelect value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="">All</option><option value="live">Live</option><option value="test">Test</option></FilterSelect>
        </FilterField>
        <FilterField label="Result" width="w-32">
          <FilterSelect value={result} onChange={(e) => setResult(e.target.value)}>
            <option value="">All</option><option value="ok">Sent</option><option value="failed">Failed</option></FilterSelect>
        </FilterField>
        <div className="w-40"><Input label="From date" type="date" value={dateFrom} max={dateTo || undefined} onChange={(e) => setDateFrom(e.target.value)} /></div>
        <div className="w-40"><Input label="To date" type="date" value={dateTo} min={dateFrom || undefined} onChange={(e) => setDateTo(e.target.value)} /></div>
        <div className="min-w-64 flex-1"><Input label="Search" value={typed} onChange={(e) => setTyped(e.target.value)}
          placeholder={`${w.no}, job no, quotation, branch, email or subject`} trailingAdornment={<Search className="h-4 w-4 text-slate-400" />} /></div>
        <Button variant="secondary" disabled={exporting || !data?.total} onClick={() => {
          setExporting(true);
          api.exportSendLog(source, { kind, result, q, dateFrom, dateTo }, `${copyKind}-sent-log.xlsx`).catch((e) => onError(errText(e))).finally(() => setExporting(false));
        }}><Download className="h-4 w-4" /> {exporting ? "Exporting…" : "Export"}</Button>
      </FilterBar>
      <Card className="py-1">
        <DataTable columns={columns} rows={data?.rows ?? []} keyFor={(r) => r.id} emptyMessage="Nothing sent yet." />
        {data && data.total > 0 && (
          <div className="px-5 pb-3">
            <Pagination page={page} pageSize={per} total={data.total} onPageChange={setPage} noun="records" showEnds
              extra={<label className="mr-3 flex items-center gap-2 text-xs text-slate-500">Rows per page
                <FilterSelect value={per} onChange={(e) => setPer(Number(e.target.value))} className="py-1">
                  {[10, 25, 50, 100, 200].map((n) => <option key={n} value={n}>{n}</option>)}</FilterSelect></label>} />
          </div>
        )}
      </Card>
    </div>
  );
}
