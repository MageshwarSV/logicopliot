import { useEffect, useMemo, useRef, useState } from "react";
import axios from "axios";
import { CheckCircle2, Download, FileSpreadsheet, Inbox, Lightbulb, Play, Search, Send, TriangleAlert, Upload } from "lucide-react";
import { Card, StatCard } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Input, Select } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { Alert } from "../../components/ui/Alert";
import { Tabs } from "../../components/ui/Tabs";
import { Pill, type Tone } from "../../components/ui/StatusBadge";
import { EmptyState } from "../../components/ui/EmptyState";
import { DataTable, type Column } from "../../components/ui/DataTable";
import * as api from "../../api/mailIntake";
import { uploadRegister } from "../../api/erpRegister";
import type { Tenant } from "../../types/tenant";

/** Super Admin > Mail Intake > Gap check: the customer's ERP jobs of some days against Cargora's jobs (ERP job
 * number, then HAWB), and for every job Cargora does not have, the mail that named it and why it was missed -
 * with Forward now and Suggest rule. Backend: app/core/mail_gap_check.py. */

const REASON_LABEL: Record<api.GapReason, string> = {
  skipped: "Skipped by the rules", watch: "Watch only", waiting: "Rule waiting for approval",
  repeat: "Held as same shipment", error: "Copy failed", forwarded_no_job: "Forwarded, no job",
  forwarded_late: "Forwarded late", not_in_mailbox: "Not in the mailboxes", no_number: "No HAWB / MAWB in ERP",
};
const REASON_TONE: Record<api.GapReason, Tone> = {
  skipped: "rose", watch: "amber", waiting: "amber", repeat: "violet", error: "rose", forwarded_no_job: "violet",
  forwarded_late: "emerald", not_in_mailbox: "slate", no_number: "slate",
};
const REASON_HELP: Record<api.GapReason, string> = {
  skipped: "The mail reached the mailbox but no rule took it - forward it now, and suggest a rule so the next one goes through.",
  watch: "The mailbox is in Watch only, so nothing is forwarded.",
  waiting: "A new or edited rule takes it, but waits for approval (Approval tab of the mailbox).",
  repeat: "Held as a reply to a mail already sent for the same shipment.",
  error: "The copy to Cargora failed.",
  forwarded_no_job: "Cargora got the mail, but the email puller made no job - see its note.",
  forwarded_late: "Forwarded from this Gap check.",
  not_in_mailbox: "No mail in the chosen mailboxes names its HAWB or MAWB in the subject - it went to another mailbox, or named the number only inside a document.",
  no_number: "The ERP job has no HAWB or MAWB, so its mail cannot be traced.",
};
const MATCHED_LABEL: Record<string, string> = { job_no: "ERP job number", hawb: "HAWB", mail: "Its mail made the job" };
const LATE = ["skipped", "watch", "waiting", "repeat", "error"];

function errText(e: unknown): string {
  if (axios.isAxiosError(e)) {
    const d = e.response?.data?.detail;
    return typeof d === "string" ? d : "The request failed.";
  }
  return "The request failed.";
}
const when = (iso: string | null | undefined) => (iso ? new Date(iso).toLocaleString() : "—");
const day = (iso: string | null | undefined) => (iso ? new Date(`${iso}T00:00:00`).toLocaleDateString() : "—");
const isoDay = (d: Date) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);

function toCsv(rows: api.GapRow[]): string {
  const head = ["ERP job no", "Job date", "Importer", "Forwarder", "HAWB", "MAWB", "In Cargora", "Matched by", "Cargora job",
    "Why missing", "Mailbox", "Mail subject", "Sender", "Mail decision", "Rule / reason"];
  const q = (v: unknown) => `"${String(v ?? "").replace(/"/g, '""')}"`;
  const lines = rows.map((r) => [r.erp_job_no, r.job_date, r.party_name, r.customer, r.hawb, r.mawb, r.in_cargora ? "Yes" : "No",
    MATCHED_LABEL[r.matched_by] ?? "", r.job?.reference ?? "", r.reason ? REASON_LABEL[r.reason] : "", r.mail?.source_email,
    r.mail?.subject, r.mail?.sender, r.mail?.decision, r.mail ? `${r.mail.rule_name ? `${r.mail.rule_name}: ` : ""}${r.mail.reason}` : ""].map(q).join(","));
  return [head.map(q).join(","), ...lines].join("\n");
}

export function MailGapCheck({ tenants, initialTenantId, destinations }: {
  tenants: Tenant[]; initialTenantId: string; destinations: api.IntakeDestination[];
}) {
  const [tenantId, setTenantId] = useState(initialTenantId);
  const [opts, setOpts] = useState<api.GapOptions | null>(null);
  const [stype, setStype] = useState("");
  const [branch, setBranch] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [boxes, setBoxes] = useState<string[]>([]);       // [] = every mailbox of the customer
  const [runs, setRuns] = useState<api.GapRun[]>([]);
  const [run, setRun] = useState<api.GapRun | null>(null);
  const [view, setView] = useState("missing");
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [fwd, setFwd] = useState<api.GapRow | null>(null);
  const [fwdBox, setFwdBox] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => { if (!tenantId && initialTenantId) setTenantId(initialTenantId); }, [initialTenantId]); // eslint-disable-line react-hooks/exhaustive-deps

  async function loadOptions(id: string) {
    const o = await api.gapOptions(id);
    setOpts(o);
    setStype((s) => (s && o.shipment_types.includes(s) ? s : o.shipment_types.includes("Air Import") ? "Air Import" : o.shipment_types[0] ?? ""));
    const d = o.latest_job_date ?? isoDay(new Date(Date.now() - 86400000));
    setFrom((f) => f || d);
    setTo((t) => t || d);
    setRuns(await api.gapRuns(id));
  }

  useEffect(() => {
    if (!tenantId) return;
    setRun(null); setBoxes([]); setBranch(""); setFrom(""); setTo("");
    loadOptions(tenantId).catch((e) => setError(errText(e)));
  }, [tenantId]); // eslint-disable-line react-hooks/exhaustive-deps

  async function act(label: string, fn: () => Promise<void>) {
    setBusy(label); setError(null); setNotice(null);
    try { await fn(); } catch (e) { setError(errText(e)); } finally { setBusy(null); }
  }

  // the mailboxes offered: the customer's, of this shipment type or carrying several
  const offered = (opts?.mailboxes ?? []).filter((m) => !stype || !m.shipment_type || m.shipment_type === stype || m.shipment_type === api.SEVERAL);
  const coverage = opts?.hawb_last_7_days.find((c) => c.shipment_type === stype);
  const lowHawb = !!coverage && coverage.jobs > 0 && coverage.with_hawb / coverage.jobs < 0.8;

  const rows = useMemo(() => {
    const all = run?.rows ?? [];
    const q = query.trim().toLowerCase();
    return all.filter((r) => (view === "all" || (view === "found" ? r.in_cargora : view === "missing" ? !r.in_cargora : r.reason === view))
      && (!q || `${r.erp_job_no} ${r.party_name} ${r.customer} ${r.hawb} ${r.mawb} ${r.mail?.subject ?? ""} ${r.mail?.sender ?? ""}`.toLowerCase().includes(q)));
  }, [run, view, query]);

  const t = run?.totals;
  const reasonTabs = t ? (Object.keys(REASON_LABEL) as api.GapReason[]).filter((k) => t.reasons[k])
    .map((k) => ({ key: k, label: REASON_LABEL[k], count: t.reasons[k] })) : [];

  function boxesFor(r: api.GapRow) {
    const src = opts?.mailboxes.find((m) => m.id === r.mail?.source_id);
    return destinations.filter((d) => d.tenant_id === tenantId
      && (!src?.shipment_type || src.shipment_type === api.SEVERAL ? !!d.shipment_type : d.shipment_type === src.shipment_type));
  }

  function openForward(r: api.GapRow) {
    const choices = boxesFor(r);
    setFwdBox((choices.find((d) => d.shipment_type === run?.shipment_type) ?? choices[0])?.id ?? "");
    setFwd(r);
  }

  const columns: Column<api.GapRow>[] = [
    { header: "ERP job", render: (r) => (
      <span className="block">
        <span className="block font-medium text-ink">{r.erp_job_no}</span>
        <span className="block text-xs text-slate-500">{day(r.job_date)} · {r.party_name || "—"}</span>
        {r.customer && <span className="block text-xs text-slate-400">{r.customer}</span>}
      </span>) },
    { header: "HAWB / MAWB", render: (r) => (
      <span className="block text-sm">
        <span className="block text-ink">{r.hawb || "—"}</span>
        <span className="block text-xs text-slate-500">{r.mawb || "—"}</span>
      </span>) },
    { header: "Result", render: (r) => r.in_cargora ? (
      <span className="flex flex-col items-start gap-1">
        <Pill tone="emerald"><CheckCircle2 className="h-3.5 w-3.5" /> In Cargora</Pill>
        <span className="text-xs text-slate-500">{r.job?.reference ?? ""} · by {MATCHED_LABEL[r.matched_by] ?? r.matched_by}</span>
      </span>) : r.reason ? (
      <span className="flex max-w-[16rem] flex-col items-start gap-1 whitespace-normal">
        <Pill tone={REASON_TONE[r.reason]}>{REASON_LABEL[r.reason]}</Pill>
        {r.found_by === "mawb" && <span className="text-xs text-slate-500">found by its MAWB</span>}
      </span>) : null },
    { header: "The mail", render: (r) => r.mail ? (
      <span className="block min-w-[18rem] max-w-[28rem] whitespace-normal text-sm">
        <span className="block text-ink">{r.mail.subject}</span>
        <span className="block text-xs text-slate-500">{r.mail.sender} · {r.mail.source_email} · {when(r.mail.at)}</span>
        <span className="block text-xs text-slate-600">{r.mail.rule_name ? `${r.mail.rule_name}: ` : ""}{r.mail.reason}</span>
        {r.puller && <span className="block text-xs text-violet-700">Email puller: {r.puller.verdict.replace(/_/g, " ")}{r.puller.note ? ` - ${r.puller.note}` : ""}</span>}
      </span>) : <span className="block max-w-[18rem] whitespace-normal text-xs text-slate-500">{r.reason ? REASON_HELP[r.reason] : ""}</span> },
    { header: "", render: (r) => r.mail && !r.in_cargora ? (
      <div className="flex justify-end gap-1">
        {LATE.includes(r.mail.decision) && r.reason !== "forwarded_late" && (
          <Button size="sm" variant="secondary" onClick={() => openForward(r)}><Send className="h-4 w-4" /> Forward now</Button>)}
        {["skipped", "watch", "repeat"].includes(r.mail.decision) && (
          <Button size="sm" variant="ghost" title="Open the mailbox's rule form, filled in from this mail"
            onClick={() => window.open(`/super-admin/mail-intake/${r.mail!.source_id}?suggest=${r.mail!.log_id}`, "_blank", "noopener")}>
            <Lightbulb className="h-4 w-4" /> Suggest rule
          </Button>)}
      </div>) : null },
  ];

  return (
    <div className="flex flex-col gap-5">
      <Card className="p-5">
        <div className="flex flex-wrap items-end gap-3">
          <div className="w-56">
            <Select label="Customer" value={tenantId} onChange={(e) => setTenantId(e.target.value)}>
              <option value="">Choose…</option>
              {tenants.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
            </Select>
          </div>
          <div className="w-44">
            <Select label="Shipment type" value={stype} onChange={(e) => { setStype(e.target.value); setBoxes([]); }}>
              {(opts?.shipment_types ?? []).map((s) => <option key={s} value={s}>{s}</option>)}
            </Select>
          </div>
          <div className="w-32">
            <Select label="Branch" value={branch} onChange={(e) => setBranch(e.target.value)}>
              <option value="">All</option>
              {(opts?.branches ?? []).map((b) => <option key={b} value={b}>{b}</option>)}
            </Select>
          </div>
          <div className="w-44"><Input label="From" type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></div>
          <div className="w-44"><Input label="To" type="date" value={to} onChange={(e) => setTo(e.target.value)} /></div>
          <Button isLoading={busy === "run"} disabled={!tenantId || !stype || !from || !to} onClick={() => act("run", async () => {
            const r = await api.runGapCheck({ tenant_id: tenantId, shipment_type: stype, date_from: from, date_to: to,
              branch: branch || undefined, source_ids: boxes.length ? boxes : undefined });
            setRun(r); setView("missing"); setRuns(await api.gapRuns(tenantId));
          })}><Play className="h-4 w-4" /> Check</Button>
        </div>

        {opts && (
          <div className="mt-4 flex flex-col gap-3">
            <div>
              <p className="mb-1.5 text-sm font-medium text-slate-700">Look in these mailboxes {boxes.length ? "" : "(all)"}</p>
              <div className="flex flex-wrap gap-2">
                {offered.map((m) => {
                  const on = boxes.includes(m.id);
                  return (
                    <button key={m.id} type="button" onClick={() => setBoxes((b) => (on ? b.filter((x) => x !== m.id) : [...b, m.id]))}
                      className={`rounded-full border px-3 py-1 text-sm transition-colors ${on ? "border-brand-500 bg-brand-50 text-brand-700" : "border-slate-200 bg-white text-slate-600 hover:border-brand-300"}`}>
                      {m.email}{m.mode !== "on" ? ` (${m.mode === "watch" ? "Watch" : "Disabled"})` : ""}
                    </button>);
                })}
                {!offered.length && <span className="text-sm text-slate-500">No mailbox of this customer is connected in Mail Intake.</span>}
              </div>
            </div>
            <div className={`flex flex-wrap items-center justify-between gap-3 rounded-lg px-3.5 py-2.5 text-sm ${lowHawb ? "bg-amber-50 text-amber-800" : "bg-slate-50 text-slate-600"}`}>
              <span className="flex items-start gap-2">
                {lowHawb ? <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" /> : <FileSpreadsheet className="mt-0.5 h-4 w-4 shrink-0 text-slate-400" />}
                <span>
                  ERP job register: jobs up to {day(opts.latest_job_date)}, last read {when(opts.register_read_at)}.
                  {coverage && ` ${coverage.with_hawb} of ${coverage.jobs} ${stype} jobs of the last 7 days have a HAWB.`}
                  {lowHawb && " Upload the ERP's Pending Jobs export (with the HBL / HAWB column) so jobs can be matched by HAWB and their mails found."}
                </span>
              </span>
              <input ref={fileRef} type="file" accept=".csv,.xls,.xlsx" className="hidden" onChange={(e) => {
                const f = e.target.files?.[0];
                e.target.value = "";
                if (f) act("upload", async () => {
                  const r = await uploadRegister(tenantId, f);
                  await loadOptions(tenantId);
                  setNotice(`ERP export read: ${r.read ?? 0} job(s), ${r.added ?? 0} new, ${r.updated ?? 0} updated. Press Check again.`);
                });
              }} />
              <Button size="sm" variant="secondary" isLoading={busy === "upload"} onClick={() => fileRef.current?.click()}>
                <Upload className="h-4 w-4" /> Upload ERP export
              </Button>
            </div>
          </div>
        )}

        {!!runs.length && (
          <div className="mt-4 w-full max-w-xl">
            <Select label="Earlier checks" value={run?.id ?? ""} onChange={(e) => e.target.value && act("open", async () => {
              setRun(await api.gapRun(e.target.value)); setView("missing"); })}>
              <option value="">Choose an earlier check…</option>
              {runs.map((r) => <option key={r.id} value={r.id}>
                {when(r.created_at)} · {r.shipment_type}{r.branch ? ` ${r.branch}` : ""} · {day(r.date_from)}–{day(r.date_to)} · {r.totals.missing} missing of {r.totals.erp}
              </option>)}
            </Select>
          </div>
        )}
      </Card>

      {error && <Alert>{error}</Alert>}
      {notice && <p className="rounded-lg bg-emerald-50 px-3.5 py-2.5 text-sm text-emerald-700">{notice}</p>}

      {run && t ? (
        <>
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <StatCard tinted icon={<FileSpreadsheet className="h-5 w-5" />} label="ERP jobs" value={t.erp}
              valueCaption={`${day(run.date_from)} – ${day(run.date_to)}`} onClick={() => setView("all")} active={view === "all"} />
            <StatCard tinted tone="emerald" icon={<CheckCircle2 className="h-5 w-5" />} label="In Cargora" value={t.in_cargora}
              badge={t.erp ? <Pill tone="emerald">{Math.round((t.in_cargora * 100) / t.erp)}%</Pill> : undefined}
              valueCaption={Object.entries(t.matched_by).map(([k, v]) => `${v} by ${MATCHED_LABEL[k] ?? k}`).join(" · ")}
              onClick={() => setView("found")} active={view === "found"} />
            <StatCard tinted tone="rose" icon={<TriangleAlert className="h-5 w-5" />} label="Missing" value={t.missing}
              onClick={() => setView("missing")} active={view === "missing"} />
            <StatCard tinted tone="amber" icon={<Inbox className="h-5 w-5" />} label="ERP jobs with a HAWB" value={t.erp_with_hawb}
              valueCaption={`${t.mails_read ?? 0} mails read in ${t.mailboxes?.length ?? 0} mailbox(es)`} />
          </div>

          <Card className="p-5">
            <p className="mb-2 font-semibold text-ink">Why they are missing</p>
            <Tabs value={view} onChange={setView}
              items={[{ key: "missing", label: "All missing", count: t.missing }, ...reasonTabs, { key: "found", label: "In Cargora", count: t.in_cargora }]} />
            {REASON_HELP[view as api.GapReason] && <p className="mt-2 text-sm text-slate-600">{REASON_HELP[view as api.GapReason]}</p>}
            <div className="mt-4 flex flex-wrap items-end justify-between gap-3">
              <div className="relative w-80">
                <Search className="pointer-events-none absolute left-3 top-[2.45rem] z-10 h-4 w-4 text-slate-400" />
                <Input label="Search" value={query} onChange={(e) => setQuery(e.target.value)} className="pl-9" placeholder="job no, importer, HAWB, subject" />
              </div>
              <Button size="sm" variant="secondary" onClick={() => {
                const blob = new Blob([toCsv(rows)], { type: "text/csv" });
                const a = document.createElement("a");
                a.href = URL.createObjectURL(blob);
                a.download = `gap-check-${run.shipment_type}-${run.date_from}-${run.date_to}.csv`.replace(/\s+/g, "-");
                a.click();
                URL.revokeObjectURL(a.href);
              }}><Download className="h-4 w-4" /> Download ({rows.length})</Button>
            </div>
            <div className="mt-3">
              <DataTable columns={columns} rows={rows} keyFor={(r) => r.erp_job_no} emptyMessage="Nothing here." />
            </div>
            <p className="mt-3 text-xs text-slate-500">
              Checked {when(run.created_at)} by {run.run_by || "someone"}. Mails are found by the HAWB (else the MAWB) in their subject;
              a pre-alert that names the number only inside a document shows as "Not in the mailboxes".
            </p>
          </Card>

          <Card className="p-5">
            <p className="mb-2 font-semibold text-ink">By importer</p>
            <DataTable columns={[
              { header: "Importer", render: (x) => <span className="text-ink">{x.name}</span> },
              { header: "ERP", render: (x) => x.erp },
              { header: "In Cargora", render: (x) => x.cargora },
              { header: "Missing", render: (x) => x.missing ? <Pill tone="rose">{x.missing}</Pill> : <span className="text-slate-400">0</span> },
            ] as Column<api.GapTotals["by_importer"][number]>[]} rows={t.by_importer.slice(0, 25)} keyFor={(x) => x.name} emptyMessage="—" />
          </Card>
        </>
      ) : tenantId && (
        <Card className="p-10"><EmptyState icon={<Search className="h-6 w-6" />} title="No check yet"
          text="Choose the shipment type and the days, then press Check. The ERP side is the ERP job register." /></Card>
      )}

      <Modal open={!!fwd} onClose={() => setFwd(null)} title="Forward now" maxWidth="max-w-lg">
        {fwd?.mail && (
          <div className="flex flex-col gap-4">
            <div className="rounded-lg bg-slate-50 p-3 text-sm">
              <p className="text-ink">{fwd.mail.subject}</p>
              <p className="text-xs text-slate-500">{fwd.mail.sender} · {fwd.mail.source_email} · {when(fwd.mail.at)}</p>
            </div>
            <Select label="Forward to (Cargora mailbox)" value={fwdBox} onChange={(e) => setFwdBox(e.target.value)}>
              {boxesFor(fwd).map((d) => <option key={d.id} value={d.id}>{d.email}{d.shipment_type ? ` (${d.shipment_type})` : ""}</option>)}
            </Select>
            <p className="text-sm text-slate-600">The mail is copied unchanged, once, and the email puller makes the job as for any forwarded
              mail. Cargora's duplicate check still holds it if a job already has its HAWB.</p>
            <div className="flex justify-end gap-2">
              <Button variant="secondary" onClick={() => setFwd(null)}>Cancel</Button>
              <Button isLoading={busy === "fwd"} disabled={!fwdBox} onClick={() => act("fwd", async () => {
                const res = await api.forwardNow(fwd.mail!.log_id, fwdBox);
                setFwd(null);
                if (run) setRun(await api.gapRun(run.id));
                setNotice(`Forwarded to ${res.destination_email} - the job is made at the email puller's next read.`);
              })}><Send className="h-4 w-4" /> Forward now</Button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
