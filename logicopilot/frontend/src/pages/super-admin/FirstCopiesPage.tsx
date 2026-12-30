import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import axios from "axios";
import { CheckCircle2, ChevronDown, ChevronRight, Clock, FileSearch, Inbox, Mail, MinusCircle, RefreshCw, Search, TriangleAlert, Warehouse } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Card, StatCard } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Input, Select } from "../../components/ui/Input";
import { Alert, InfoNote } from "../../components/ui/Alert";
import { DataTable, type Column } from "../../components/ui/DataTable";
import { EmptyState } from "../../components/ui/EmptyState";
import { FilterBar, FilterField, FilterSelect } from "../../components/ui/FilterBar";
import { Modal } from "../../components/ui/Modal";
import { Pagination } from "../../components/ui/Pagination";
import { SectionHeading } from "../../components/ui/SectionHeading";
import { Pill, type Tone } from "../../components/ui/StatusBadge";
import * as api from "../../api/firstCopies";

/** Super Admin > Bond first copies. ICEGATE's first copy of a Bill of Entry fills the Bond Documents pack of a
 *  warehoused import (app/core/boe_first_copy.py): which BE, which job and warehouse, what was (watch: would be)
 *  filled, and why not when nothing was. */

const STORE_KEY = "first-copies-mailbox";
const PER_PAGE = 25;

const MODES: { key: api.FirstCopyMode; label: string; tone: Tone; help: string }[] = [
  { key: "off", label: "Off", tone: "slate", help: "First copies are not read. Nothing is recorded and nothing is filled." },
  { key: "watch", label: "Watch only", tone: "amber", help: "New first copies are read and matched. This page shows what would be filled - no pack is changed." },
  { key: "on", label: "On", tone: "emerald", help: "New first copies fill the Bond Documents pack by themselves. A value a person typed is never overwritten." },
];
const modeOf = (key: string) => MODES.find((m) => m.key === key) ?? MODES[0];

/** The API's statuses (app/models/boe_first_copy.py), grouped by what a person does next. */
type Group = "done" | "waiting" | "held" | "left";
const STATUS: Record<string, { label: string; group: Group }> = {
  filled: { label: "Filled", group: "done" },
  would_fill: { label: "Would fill", group: "done" },
  nothing_new: { label: "Already filled", group: "done" },
  no_job: { label: "No ERP job yet", group: "waiting" },
  no_branch: { label: "Branch not known yet", group: "waiting" },
  no_cargora_job: { label: "No Cargora job", group: "waiting" },
  no_values: { label: "ERP values not read yet", group: "waiting" },
  be_differs: { label: "BE number differs", group: "held" },
  duty_differs: { label: "Duty differs", group: "held" },
  two_jobs: { label: "More than one match", group: "held" },
  warehouse_differs: { label: "Warehouse differs", group: "held" },
  importer_differs: { label: "Importer differs", group: "held" },
  unreadable: { label: "No BE number", group: "held" },
  error: { label: "Error", group: "held" },
  not_warehouse: { label: "Not a warehouse BE", group: "left" },
  not_bond: { label: "No bonded warehouse", group: "left" },
  no_pdf: { label: "No PDF (older mail)", group: "left" },
};
const GROUP_TONE: Record<Group, Tone> = { done: "emerald", waiting: "amber", held: "rose", left: "slate" };
const statusOf = (s: string) => STATUS[s] ?? { label: s, group: "held" as Group };

const BOXES: [string, string][] = [
  ["be_no", "WH B/E number"], ["be_date", "WH B/E date"], ["warehouse_code", "Warehouse code"],
  ["gross_weight", "Gross weight"], ["assessable_value", "Assessable value"], ["duty_amount", "Duty amount"],
];
const AMOUNTS = new Set(["assessable_value", "duty_amount"]);

/** Amounts with Indian separators, their decimals exactly as they are filled. */
function show(box: string, value: string): string {
  if (!AMOUNTS.has(box) || !/^\d+(\.\d+)?$/.test(value)) return value;
  const [whole, dec] = value.split(".");
  return Number(whole).toLocaleString("en-IN") + (dec ? `.${dec}` : "");
}

function when(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }) : "-";
}

function errText(e: unknown): string {
  if (axios.isAxiosError(e)) {
    const detail = (e.response?.data as { detail?: unknown } | undefined)?.detail;
    return typeof detail === "string" ? detail : e.message;
  }
  return e instanceof Error ? e.message : "Something went wrong";
}

function StatusPill({ status }: { status: string }) {
  const s = statusOf(status);
  return <Pill tone={status === "would_fill" ? "brand" : GROUP_TONE[s.group]}>{s.label}</Pill>;
}

/** What was / would be put on the pack, and what a person had typed. */
function PackValues({ status, filled, kept }: { status: string; filled: Record<string, string>; kept: Record<string, string> }) {
  const rows = BOXES.filter(([k]) => filled[k] || kept[k]);
  if (!rows.length) return <p className="text-sm text-slate-500">{status === "nothing_new" ? "The pack already has these values." : "Nothing is filled."}</p>;
  return (
    <dl className="grid gap-x-8 gap-y-3 sm:grid-cols-2 lg:grid-cols-3">
      {rows.map(([k, label]) => (
        <div key={k}>
          <dt className="text-xs font-medium text-slate-600">{label}</dt>
          <dd className="flex flex-wrap items-center gap-2 text-sm text-slate-700">
            <span className="font-semibold tabular-nums">{show(k, kept[k] || filled[k])}</span>
            {kept[k] && <Pill tone="violet">Typed by a person - kept</Pill>}
          </dd>
        </div>
      ))}
    </dl>
  );
}

export function FirstCopiesPage() {
  const [mailboxes, setMailboxes] = useState<api.FirstCopyMailbox[] | null>(null);
  const [selected, setSelected] = useState(() => localStorage.getItem(STORE_KEY) ?? "");
  const [rows, setRows] = useState<api.FirstCopy[] | null>(null);
  const [group, setGroup] = useState<Group | "">("");
  const [status, setStatus] = useState("");
  const [text, setText] = useState("");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<string | null>(null);
  const [checking, setChecking] = useState("");
  const [loading, setLoading] = useState(false);
  const [nextMode, setNextMode] = useState<api.FirstCopyMode | null>(null);
  const [trying, setTrying] = useState(false);
  const [error, setError] = useState("");

  const mailbox = mailboxes?.find((m) => m.id === selected) ?? mailboxes?.[0] ?? null;
  const mailboxId = mailbox?.id ?? "";

  const loadMailboxes = useCallback(async () => {
    try {
      setMailboxes(await api.listFirstCopyMailboxes());
    } catch (e) {
      setError(errText(e));
    }
  }, []);
  useEffect(() => { void loadMailboxes(); }, [loadMailboxes]);

  useEffect(() => {
    if (!mailboxId) return;
    let current = true;                       // another mailbox picked meanwhile: this answer is not shown
    setRows(null);
    api.listFirstCopies(mailboxId).then((r) => { if (current) setRows(r); })
      .catch((e) => { if (current) { setRows([]); setError(errText(e)); } });
    return () => { current = false; };
  }, [mailboxId]);

  const refresh = async () => {
    setLoading(true);
    setError("");
    await loadMailboxes();
    try {
      if (mailboxId) setRows(await api.listFirstCopies(mailboxId));
    } catch (e) {
      setError(errText(e));
    } finally {
      setLoading(false);
    }
  };

  const counts = useMemo(() => {
    const c: Record<Group, number> = { done: 0, waiting: 0, held: 0, left: 0 };
    for (const r of rows ?? []) c[statusOf(r.status).group] += 1;
    return c;
  }, [rows]);

  const shown = useMemo(() => {
    const q = text.trim().toLowerCase();
    return (rows ?? []).filter((r) => (!group || statusOf(r.status).group === group) && (!status || r.status === status)
      && (!q || [r.be_no, r.erp_job_no, r.job_reference, r.importer_name, r.warehouse_code].some((v) => (v ?? "").toLowerCase().includes(q))));
  }, [rows, group, status, text]);
  const pageRows = shown.slice((page - 1) * PER_PAGE, page * PER_PAGE);

  const reset = () => { setGroup(""); setStatus(""); setText(""); setPage(1); };
  const pickMailbox = (id: string) => { setSelected(id); localStorage.setItem(STORE_KEY, id); reset(); setOpen(null); setError(""); };
  const pickGroup = (g: Group) => { setGroup(group === g ? "" : g); setStatus(""); setPage(1); };

  const recheck = async (r: api.FirstCopy) => {
    setChecking(r.id);
    setError("");
    try {
      const got = await api.recheckFirstCopy(r.id);
      setRows((all) => (all ?? []).map((x) => (x.id === got.id ? got : x)));
      setOpen(got.id);
    } catch (e) {
      setError(errText(e));
    } finally {
      setChecking("");
    }
  };

  const columns: Column<api.FirstCopy>[] = [
    { header: "BE number", render: (r) => (
      <span className="flex items-center gap-2">
        {open === r.id ? <ChevronDown className="h-4 w-4 text-slate-500" /> : <ChevronRight className="h-4 w-4 text-slate-500" />}
        <span><span className="block font-semibold text-ink">{r.be_no || "-"}</span><span className="text-xs text-slate-500">{r.be_date}</span></span>
      </span>) },
    { header: "Received", render: (r) => when(r.received_at ?? r.created_at) },
    { header: "Job", render: (r) => (
      <span>
        <span className="block">{r.erp_job_no || "-"}</span>
        {r.job_id && <Link to={`/jobs/${r.job_id}`} onClick={(e) => e.stopPropagation()} className="text-xs font-medium text-brand-600 hover:text-brand-700">
          {r.job_reference === r.erp_job_no ? "Open in Cargora" : `Cargora: ${r.job_reference}`}</Link>}
      </span>) },
    { header: "Importer and warehouse", render: (r) => (
      <span className="block w-56">
        <span className="block truncate" title={r.importer_name}>{r.importer_name || "-"}</span>
        {r.warehouse_code && <span className="text-xs text-slate-500">Warehouse {r.warehouse_code}</span>}
      </span>) },
    { header: "Status", render: (r) => (
      <span className="flex w-64 flex-col items-start gap-1">
        <StatusPill status={r.status} />
        <span title={r.reason} className="line-clamp-2 whitespace-normal text-xs text-slate-500">{r.reason}</span>
      </span>) },
  ];

  const drawer = (r: api.FirstCopy) => (open !== r.id ? null : (
    <div className="flex flex-col gap-4 whitespace-normal">
      <p className="text-sm text-slate-700">{r.reason}</p>
      <div>
        <p className="mb-2 text-sm font-semibold text-ink">{r.status === "would_fill" ? "Would be filled" : "Bond Documents values"}</p>
        <PackValues status={r.status} filled={r.filled} kept={r.kept} />
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="secondary" size="sm" isLoading={checking === r.id} disabled={!!checking || !r.be_no} onClick={() => void recheck(r)}>
          <RefreshCw className="h-4 w-4" /> Check again
        </Button>
        {r.job_id && <Link to={`/jobs/${r.job_id}/bond-documents`} className="text-sm font-medium text-brand-600 hover:text-brand-700">Open bond documents</Link>}
        <span className="text-xs text-slate-500">Last checked {when(r.last_checked_at)}</span>
      </div>
    </div>
  ));

  const mode = modeOf(mailbox?.first_copy_mode ?? "off");
  return (
    <AppShell title="Bond First Copies" icon={<Warehouse className="h-6 w-6" />}
      subtitle="ICEGATE's first copy of each Bill of Entry, matched to the ERP job and its bonded warehouse for the Bond Documents."
      actions={<>
        <Button variant="secondary" size="sm" onClick={() => void refresh()} isLoading={loading}><RefreshCw className="h-4 w-4" /> Refresh</Button>
        <Button size="sm" className="whitespace-nowrap" onClick={() => setTrying(true)} disabled={!mailbox}><FileSearch className="h-4 w-4" /> Check a BE</Button>
      </>}>
      <div className="flex flex-col gap-6">
        {error && <Alert>{error}</Alert>}
        {mailboxes && !mailbox ? (
          <Card><EmptyState icon={<Inbox />} title="No ICEGATE mailbox yet" text="First copies are read from the customer's OOC mailbox. Add it under OOC / LEO first." /></Card>
        ) : mailbox && (
          <>
            <Card className="flex flex-wrap items-end gap-4 p-4">
              <span className="flex h-10 w-10 items-center justify-center self-center rounded-lg bg-brand-50 text-brand-600"><Mail className="h-5 w-5" /></span>
              <div className="min-w-72">
                <Select label="Mailbox" value={mailbox.id} onChange={(e) => pickMailbox(e.target.value)}>
                  {(mailboxes ?? []).map((m) => <option key={m.id} value={m.id}>{m.email}{m.tenant ? ` - ${m.tenant}` : ""} ({modeOf(m.first_copy_mode).label})</option>)}
                </Select>
              </div>
              <div className="w-44">
                <Select label="First copies" value={mailbox.first_copy_mode} onChange={(e) => setNextMode(e.target.value as api.FirstCopyMode)}>
                  {MODES.map((m) => <option key={m.key} value={m.key}>{m.label}</option>)}
                </Select>
              </div>
              <InfoNote className="min-w-64 flex-1"><Pill tone={mode.tone} className="mr-2">{mode.label}</Pill>{mode.help}</InfoNote>
            </Card>

            <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
              <StatCard tinted tone="emerald" icon={<CheckCircle2 className="h-5 w-5" />} label="Filled or would fill" value={counts.done} onClick={() => pickGroup("done")} active={group === "done"} />
              <StatCard tinted tone="amber" icon={<Clock className="h-5 w-5" />} label="Waiting" value={counts.waiting} onClick={() => pickGroup("waiting")} active={group === "waiting"} />
              <StatCard tinted tone="rose" icon={<TriangleAlert className="h-5 w-5" />} label="Held - needs a look" value={counts.held} onClick={() => pickGroup("held")} active={group === "held"} />
              <StatCard tinted tone="brand" icon={<MinusCircle className="h-5 w-5" />} label="Not for bond documents" value={counts.left} onClick={() => pickGroup("left")} active={group === "left"} />
            </div>

            <FilterBar onReset={reset}>
              <FilterField label="Search" width="w-72">
                <span className="relative">
                  <input value={text} placeholder="BE, job, importer or warehouse" onChange={(e) => { setText(e.target.value); setPage(1); }}
                    className="w-full rounded-lg border border-slate-200 bg-white py-2 pl-3 pr-9 text-sm text-slate-900 outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-500/30" />
                  <Search className="absolute right-3 top-2.5 h-4 w-4 text-slate-400" />
                </span>
              </FilterField>
              <FilterField label="Status" width="w-56">
                <FilterSelect value={status} onChange={(e) => { setStatus(e.target.value); setGroup(""); setPage(1); }}>
                  <option value="">All statuses</option>
                  {[...new Set((rows ?? []).map((r) => r.status))].map((s) => <option key={s} value={s}>{statusOf(s).label}</option>)}
                </FilterSelect>
              </FilterField>
            </FilterBar>

            <Card className="p-4">
              <SectionHeading icon={<FileSearch />} title="First copies" />
              {rows === null ? <p className="py-14 text-center text-sm text-slate-500">Loading...</p>
                : rows.length === 0 ? (
                  <EmptyState icon={<Inbox />} title="No first copies yet"
                    text={mailbox.first_copy_mode === "off" ? "First copies are off for this mailbox, so none are read." : "New first copies show here after the next mailbox check."} />
                ) : (
                  <>
                    <DataTable columns={columns} rows={pageRows} keyFor={(r) => r.id} headClassName="bg-slate-50" emptyMessage="No first copy fits these filters."
                      onRowClick={(r) => setOpen(open === r.id ? null : r.id)} renderExpanded={drawer} />
                    <Pagination page={page} pageSize={PER_PAGE} total={shown.length} onPageChange={setPage} noun="first copies" />
                  </>
                )}
            </Card>
          </>
        )}
      </div>
      {mailbox && <ModeModal mailbox={mailbox} next={nextMode} onClose={() => setNextMode(null)}
        onSaved={(m) => { setNextMode(null); setMailboxes((all) => (all ?? []).map((x) => (x.id === m.id ? m : x))); }} />}
      {mailbox && trying && <TryModal mailbox={mailbox} onClose={() => setTrying(false)} />}
    </AppShell>
  );
}

function ModeModal({ mailbox, next, onClose, onSaved }: {
  mailbox: api.FirstCopyMailbox; next: api.FirstCopyMode | null; onClose: () => void; onSaved: (m: api.FirstCopyMailbox) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const close = () => { setErr(""); onClose(); };
  if (!next) return null;
  const m = modeOf(next);
  const save = async () => {
    setBusy(true);
    setErr("");
    try {
      onSaved(await api.setFirstCopyMode(mailbox.id, next));
    } catch (e) {
      setErr(errText(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal open onClose={close} title={`Set first copies to "${m.label}"?`}>
      <div className="flex flex-col gap-4 text-sm text-slate-700">
        <p><span className="font-semibold">{mailbox.email}</span>{mailbox.tenant ? ` (${mailbox.tenant})` : ""}</p>
        <p>{m.help}</p>
        {next === "on" && <InfoNote>These values print on customs forms. Compare the Watch only results with the real customs copies before you switch it on.</InfoNote>}
        <p className="text-xs text-slate-500">OOC copy forwarding of this mailbox does not change.</p>
        {err && <Alert>{err}</Alert>}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" size="sm" onClick={close} disabled={busy}>Cancel</Button>
          <Button size="sm" onClick={() => void save()} isLoading={busy}>Set to {m.label}</Button>
        </div>
      </div>
    </Modal>
  );
}

function TryModal({ mailbox, onClose }: { mailbox: api.FirstCopyMailbox; onClose: () => void }) {
  const [subject, setSubject] = useState("");
  const [jobRef, setJobRef] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [got, setGot] = useState<api.FirstCopyTry | null>(null);
  const check = async (ev: FormEvent) => {
    ev.preventDefault();
    setBusy(true);
    setErr("");
    setGot(null);
    try {
      setGot(await api.tryFirstCopy(mailbox.tenant_id, subject.trim(), jobRef.trim()));
    } catch (e) {
      setErr(errText(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal open onClose={onClose} title="Check a BE" maxWidth="max-w-2xl">
      <form onSubmit={(e) => void check(e)} className="flex flex-col gap-4">
        <InfoNote>Shows what a first copy would fill{mailbox.tenant ? ` for ${mailbox.tenant}` : ""}. Nothing is saved.</InfoNote>
        <Input label="Subject of the first copy mail" required value={subject} onChange={(e) => setSubject(e.target.value)}
          placeholder="Electronic first copy of BoE for Bill of Entry No5473495Dt03122026" />
        <Input label="Job number (optional)" value={jobRef} onChange={(e) => setJobRef(e.target.value)} placeholder="Only when one job is to be checked" />
        {err && <Alert>{err}</Alert>}
        {got && (
          <Card className="flex flex-col gap-4 p-4">
            <div className="flex flex-wrap items-center gap-2">
              <StatusPill status={got.status} />
              <span className="text-sm font-semibold text-ink">{got.read.be_no ? `BE ${got.read.be_no}` : "No BE number"}</span>
              {got.erp_job_no && <span className="text-sm text-slate-500">{got.erp_job_no}</span>}
              {got.warehouse_code && <span className="text-sm text-slate-500">{got.warehouse_code}</span>}
            </div>
            <p className="text-sm text-slate-700">{got.reason}</p>
            <PackValues status={got.status} filled={got.filled} kept={got.kept} />
          </Card>
        )}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" size="sm" onClick={onClose}>Close</Button>
          <Button type="submit" size="sm" isLoading={busy} disabled={!subject.trim()}>Check</Button>
        </div>
      </form>
    </Modal>
  );
}
