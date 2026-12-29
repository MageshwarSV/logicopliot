/** Super Admin > ERP & Integrations > ERP Job Register: every job in the customer's ERP (Live IMPEX's Pending
 *  Jobs / Completed Jobs reports, read by the robot or uploaded) against the jobs Cargora created.
 *  One customer picker, four tabs (16 Dec 2026):
 *   - Coverage: ERP jobs vs Cargora jobs for a date range - by shipment type, by branch, the jobs made by hand
 *   - All jobs: every register row with every column, paged (RegisterJobsTable)
 *   - Register robot: read from Live IMPEX now / stop, the daily schedule, its runs, upload a report Excel
 *   - Quotation read: the OOC quotation read robot (QuotationReadCard)
 *  The open tab is in the address (?tab=), so a link can open it. */
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { Bot, CalendarClock, CheckCircle2, ClipboardList, Database, FileSearch, Hand, Percent, PieChart, Play, Square, Table2, Upload } from "lucide-react";
import * as api from "../../api/erpRegister";
import { apiError } from "../../api/onboardingTemplate";
import { Card, StatCard } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Input, Select } from "../../components/ui/Input";
import { Tabs } from "../../components/ui/Tabs";
import { Toggle } from "../../components/ui/Toggle";
import { Alert, InfoNote } from "../../components/ui/Alert";
import { FilterBar, DateRangeFilter } from "../../components/ui/FilterBar";
import { EmptyState } from "../../components/ui/EmptyState";
import { SectionHeading } from "../../components/ui/SectionHeading";
import { Pill, type Tone } from "../../components/ui/StatusBadge";
import { DataTable, type Column } from "../../components/ui/DataTable";
import { QuotationReadCard } from "./QuotationReadCard";
import { RegisterJobsTable } from "./RegisterJobsTable";

type TabKey = "coverage" | "jobs" | "robot" | "quotation";
const TABS: { key: TabKey; label: string; icon: ReactNode }[] = [
  { key: "coverage", label: "Coverage", icon: <PieChart className="h-4 w-4" /> },
  { key: "jobs", label: "All jobs", icon: <Table2 className="h-4 w-4" /> },
  { key: "robot", label: "Register robot", icon: <Bot className="h-4 w-4" /> },
  { key: "quotation", label: "Quotation read", icon: <FileSearch className="h-4 w-4" /> },
];

const pct = (c: number, t: number) => (t ? Math.round((c * 100) / t) : 0);
const pctTone = (p: number): Tone => (p >= 70 ? "emerald" : p >= 40 ? "amber" : "rose");
const RUN_TONE: Record<string, Tone> = { done: "emerald", failed: "rose", stopped: "amber", running: "brand", requested: "brand" };

// A run's error keeps the end of the robot's output; its reason is the "...Error: ..." line near the end
// (e.g. "TimeoutError: Page.wait_for_selector: Timeout 30000ms exceeded."), not the first line.
function errorReason(error: string): string {
  const lines = error.split("\n").map((l) => l.trim()).filter(Boolean);
  return [...lines].reverse().find((l) => /^[A-Za-z_.]*(Error|Exception)\b/.test(l)) ?? lines[lines.length - 1] ?? error;
}

const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "-");

export function ErpRegister() {
  const [params, setParams] = useSearchParams();
  const tab = (TABS.some((t) => t.key === params.get("tab")) ? params.get("tab") : "coverage") as TabKey;
  const setTab = (k: string) => setParams((p) => { p.set("tab", k); return p; }, { replace: true });
  const [tenants, setTenants] = useState<{ id: string; name: string; rows: number }[]>([]);
  const [tenant, setTenant] = useState("");
  const [error, setError] = useState("");
  const current = tenants.find((t) => t.id === tenant);

  useEffect(() => {
    api.getRegisterTenants().then((ts) => {
      setTenants(ts);
      const first = ts.find((t) => t.rows > 0) || ts[0];
      if (first) setTenant(first.id);
    }).catch((e) => setError(apiError(e, "Could not load the customers.")));
  }, []);

  return (
    <div className="flex flex-col gap-5">
      <Card className="flex flex-wrap items-center gap-4 px-5 py-4">
        <span className="flex h-10 w-10 items-center justify-center rounded-lg bg-brand-50 text-brand-600"><ClipboardList className="h-5 w-5" /></span>
        <div className="min-w-72">
          <Select label="Customer" value={tenant} onChange={(e) => setTenant(e.target.value)}>
            {tenants.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
          </Select>
        </div>
        {current && (
          <div className="flex items-center gap-1.5 self-end pb-1">
            <Pill tone={current.rows ? "emerald" : "slate"}>{current.rows ? `${current.rows.toLocaleString("en-IN")} jobs in the register` : "No jobs yet"}</Pill>
          </div>
        )}
        <InfoNote className="min-w-64 flex-1">
          A copy of the ERP's job list, kept by the register robot. OOC / LEO Copy Forwarding and the coverage numbers read it;
          the quotation read robot adds each job's quotation name + branch.
        </InfoNote>
      </Card>
      <Tabs items={TABS.map((t) => (t.key === "jobs" && current?.rows ? { ...t, count: current.rows } : t))} value={tab} onChange={setTab} />
      {error && <Alert>{error}</Alert>}
      {tenant && tab === "coverage" && <CoverageTab key={tenant} tenant={tenant} />}
      {tenant && tab === "jobs" && <RegisterJobsTable tenantId={tenant} />}
      {tenant && tab === "robot" && <RobotTab key={tenant} tenant={tenant} />}
      {tenant && tab === "quotation" && <QuotationReadCard tenant={tenant} />}
    </div>
  );
}

/** Coverage: the ERP's jobs against Cargora's for the job dates chosen. */
function CoverageTab({ tenant }: { tenant: string }) {
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [preset, setPreset] = useState("custom");
  const [data, setData] = useState<api.RegisterSummary | null>(null);
  const [error, setError] = useState("");
  const load = (f = from, t = to) => {
    setError("");
    api.getRegisterSummary(tenant, f, t).then((s) => { setData(s); setFrom(s.from); setTo(s.to); })
      .catch((e) => setError(apiError(e, "Could not load the register.")));
  };
  useEffect(() => { load("", ""); }, [tenant]);                        // eslint-disable-line react-hooks/exhaustive-deps

  const maxStream = Math.max(1, ...(data?.by_stream || []).map((s) => s.erp));
  const branchCols: Column<{ key: string; name: string; erp: number; cargora: number; gap: number; total?: boolean }>[] = [
    { header: "Branch / shipment type", render: (r) => <span className={r.total ? "font-semibold text-ink" : ""}>{r.name}</span> },
    { header: "In the ERP", className: "text-right tabular-nums", render: (r) => r.erp },
    { header: "By Cargora", className: "text-right tabular-nums", render: (r) => <span className="font-semibold text-brand-700">{r.cargora}</span> },
    { header: "Gap", className: "text-right tabular-nums", render: (r) => <span className="font-semibold text-accent-600">{r.gap}</span> },
    { header: "Share", className: "text-right", render: (r) => <Pill tone={pctTone(pct(r.cargora, r.erp))}>{pct(r.cargora, r.erp)}%</Pill> },
  ];
  const branchRows = (data?.by_branch ?? []).flatMap((b) => [
    ...data!.by_branch_stream.filter((x) => x.branch === b.name)
      .map((x) => ({ key: `${x.branch}-${x.stream}`, name: `${x.branch} · ${x.stream}`, erp: x.erp, cargora: x.cargora, gap: x.gap })),
    { key: `${b.name}-total`, name: `${b.name} total`, erp: b.erp, cargora: b.cargora, gap: b.gap, total: true },
  ]);

  return (
    <div className="flex flex-col gap-5">
      <FilterBar>
        <DateRangeFilter from={from} to={to} preset={preset}
          onChange={(f, t, p) => { setFrom(f); setTo(t); setPreset(p); if (p !== "custom") load(f, t); }} />
        <Button variant="secondary" onClick={() => load()}>Show</Button>
        {data && <Button variant="ghost" className="ml-auto" onClick={() => { setPreset("custom"); load(data.latest, data.latest); }}>
          <CalendarClock className="h-4 w-4" /> Latest day ({data.latest})</Button>}
      </FilterBar>
      {error && <Alert>{error}</Alert>}
      {data && data.total === 0 && (
        <Card><EmptyState title="No ERP jobs for these dates" text="The register robot reads them every day; or upload the two reports under Register robot." /></Card>
      )}
      {data && data.total > 0 && (
        <>
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <StatCard tinted tone="brand" icon={<Database className="h-5 w-5" />} label="Jobs in the ERP" value={data.total} />
            <StatCard tinted tone="emerald" icon={<CheckCircle2 className="h-5 w-5" />} label="Created by Cargora" value={data.cargora} />
            <StatCard tinted tone="amber" icon={<Hand className="h-5 w-5" />} label="Made by hand (the gap)" value={data.gap} />
            <StatCard tinted tone="violet" icon={<Percent className="h-5 w-5" />} label="Cargora's share" value={`${data.share}%`} />
          </div>

          <Card className="px-5 py-4">
            <SectionHeading title="By shipment type" actions={
              <span className="flex gap-4 text-xs text-slate-500">
                <span className="flex items-center gap-1"><i className="inline-block h-3 w-3 rounded-sm bg-brand-600" />Created by Cargora</span>
                <span className="flex items-center gap-1"><i className="inline-block h-3 w-3 rounded-sm bg-accent-300" />Made by hand</span>
              </span>} />
            <div className="grid gap-3">
              {data.by_stream.map((s) => (
                <div key={s.name} className="grid grid-cols-[8rem_minmax(0,1fr)_6.5rem] items-center gap-3 text-sm">
                  <span className="font-medium text-ink">{s.name}</span>
                  <div className="flex h-7 overflow-hidden rounded-md bg-slate-100" style={{ width: `${(s.erp / maxStream) * 100}%` }}>
                    {s.cargora > 0 && <span className="flex items-center bg-brand-600 pl-2 text-xs font-bold text-white" style={{ flex: s.cargora }}>{s.cargora}</span>}
                    {s.gap > 0 && <span className="flex items-center justify-end bg-accent-300 pr-2 text-xs font-bold text-ink" style={{ flex: s.gap }}>{s.gap}</span>}
                  </div>
                  <span className="text-right text-xs text-slate-500"><b className="block text-base text-ink">{s.erp}</b>{pct(s.cargora, s.erp)}% Cargora</span>
                </div>
              ))}
            </div>
          </Card>

          <div className="grid gap-5 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
            <Card className="py-2">
              <div className="px-5 pt-3"><SectionHeading title="By branch" /></div>
              <DataTable columns={branchCols} rows={branchRows} keyFor={(r) => r.key} />
            </Card>
            <Card className="px-5 py-4">
              <SectionHeading title={`Made by hand (${data.gap})`} className="mb-1" />
              <p className="text-xs text-slate-500">ERP jobs with no Cargora job: why did each not come through Cargora?</p>
              <ul className="mt-2 max-h-96 divide-y divide-slate-100 overflow-y-auto text-sm">
                {data.gap_jobs.map((j) => (
                  <li key={j.erp_job_no} className="flex flex-col gap-0.5 py-2">
                    <span className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs font-medium text-ink">{j.erp_job_no}</span>
                      {j.stream && <Pill>{j.stream}</Pill>}
                    </span>
                    <span className="truncate text-slate-700" title={j.party_name}>{j.party_name}</span>
                    <span className="text-xs text-slate-500">{j.be_sb_no ? `BE/SB ${j.be_sb_no}` : "No BE/SB yet"}{j.quotation ? ` · ${j.quotation} / ${j.quotation_branch || "?"}` : ""}</span>
                  </li>))}
              </ul>
              {data.gap_jobs_more > 0 && <p className="mt-2 text-xs text-slate-500">and {data.gap_jobs_more} more - see All jobs</p>}
            </Card>
          </div>
        </>
      )}
    </div>
  );
}

/** Register robot: read Live IMPEX's two reports now or on the daily schedule; its runs; the Excel upload. */
function RobotTab({ tenant }: { tenant: string }) {
  const today = new Date().toISOString().slice(0, 10);
  const [from, setFrom] = useState(today);
  const [to, setTo] = useState(today);
  const [again, setAgain] = useState(false);
  const [busy, setBusy] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [robot, setRobot] = useState<{ runs: api.RegisterRun[]; scheduled: boolean; hours: number[]; times?: string[] } | null>(null);
  const loadRuns = () => { api.getRegisterRuns(tenant).then(setRobot).catch(() => setRobot(null)); };
  useEffect(() => { loadRuns(); }, [tenant]);                           // eslint-disable-line react-hooks/exhaustive-deps
  const going = robot?.runs.find((r) => r.status === "requested" || r.status === "running");
  useEffect(() => {                                                     // follow a robot run until it ends
    if (!going) return;
    const t = window.setInterval(loadRuns, 10000);
    return () => window.clearInterval(t);
  }, [going?.id, going?.status]);                                       // eslint-disable-line react-hooks/exhaustive-deps

  const readNow = async () => {
    if (!from) return;
    setError(""); setNote("");
    try {
      const r = await api.readFromErp(tenant, from, to || from, again);
      const skip = r.skipped?.length ? ` ${r.skipped.length} day(s) already read are skipped.` : "";
      setNote(`Asked the robot to read ${from}${to && to !== from ? ` to ${to}` : ""} from Live IMPEX - it starts within a minute.${skip}`);
      setAgain(false); loadRuns();
    } catch (e) { setError(apiError(e, "Could not start the robot.")); }
  };
  const stopNow = async () => {
    if (!going || !window.confirm("Stop the robot? The days it has read so far are kept.")) return;
    try { await api.stopRegisterRun(going.id); setNote("Stopping - the robot ends at its next branch (within a minute or two) and logs out. Days read so far are kept."); loadRuns(); }
    catch (e) { setError(apiError(e, "Could not stop the robot.")); }
  };
  const flipSchedule = async () => {
    try { const r = await api.setRegisterSchedule(tenant, !robot?.scheduled); setRobot((x) => x && { ...x, scheduled: r.scheduled, hours: r.hours, times: r.times }); }
    catch (e) { setError(apiError(e, "Could not change the schedule.")); }
  };
  const upload = async (files: FileList | null) => {
    if (!files) return;
    setBusy(true); setNote(""); setError("");
    try {
      const parts: string[] = [];
      for (const f of Array.from(files)) {
        const r = await api.uploadRegister(tenant, f);
        parts.push(`${f.name}: ${r.read} jobs (${r.added} new, ${r.updated} updated), ${r.matched} matched to Cargora${r.from ? `, ${r.from}${r.to !== r.from ? ` to ${r.to}` : ""}` : ""}`);
      }
      setNote(parts.join(" · "));
    } catch (e) { setError(apiError(e, "Could not read that file.")); } finally { setBusy(false); }
  };

  const times = robot?.times?.length ? robot.times.join(", ") : (robot?.hours || [6, 13]).map((h) => `${String(h).padStart(2, "0")}:00`).join(", ");
  const runCols: Column<api.RegisterRun>[] = [
    { header: "Status", render: (r) => <Pill tone={RUN_TONE[r.status] ?? "slate"}>{r.stopping ? "stopping" : r.status}</Pill> },
    { header: "Days", render: (r) => <span className="whitespace-nowrap">{r.from}{r.to && r.to !== r.from ? ` – ${r.to}` : ""}</span> },
    { header: "Started by", render: (r) => <span className="text-xs text-slate-600">{r.trigger === "schedule" ? "Schedule" : r.trigger || "-"}</span> },
    { header: "Jobs read", className: "text-right tabular-nums", render: (r) => (r.status === "done" || r.status === "stopped")
      ? <span>{(r.counts.pending ?? 0) + (r.counts.completed ?? 0)}<span className="block text-xs text-slate-500">{r.counts.pending ?? 0} pending · {r.counts.completed ?? 0} completed</span></span> : "-" },
    { header: "Started / ended", render: (r) => <span className="whitespace-nowrap text-xs text-slate-600">{when(r.created_at)}<span className="block">{when(r.finished_at)}</span></span> },
    { header: "Note", render: (r) => <span className="block max-w-md text-xs text-slate-600" title={r.error}>
      {r.error ? errorReason(r.error).slice(0, 160) : r.skipped ? `${r.skipped} day(s) skipped - read before` : ""}</span> },
  ];

  const last = robot?.runs.find((r) => r.status !== "requested" && r.status !== "running");
  return (
    <div className="flex flex-col gap-5">
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <StatCard tinted tone={robot?.scheduled ? "emerald" : "amber"} icon={<CalendarClock className="h-5 w-5" />}
          label="Daily schedule" value={robot?.scheduled ? "On" : "Off"} valueCaption={robot?.scheduled ? times : "Not reading by itself"} />
        <StatCard tinted tone={going ? "brand" : last?.status === "failed" ? "rose" : "emerald"} icon={<Bot className="h-5 w-5" />}
          label={going ? "Reading now" : "Last run"} value={going ? (going.stopping ? "Stopping" : "Running") : last ? last.status : "-"}
          valueCaption={going ? when(going.created_at) : last ? when(last.finished_at ?? last.created_at) : "No run yet"} />
        <StatCard tinted tone="violet" icon={<Database className="h-5 w-5" />} label="Jobs read in the last run"
          value={last ? (last.counts.pending ?? 0) + (last.counts.completed ?? 0) : "-"}
          valueCaption={last ? `${last.counts.pending ?? 0} pending · ${last.counts.completed ?? 0} completed` : undefined} />
      </div>
      <Card className="px-5 py-4">
        <SectionHeading icon={<Bot className="h-5 w-5" />} title="Read from Live IMPEX" actions={going && <Pill tone="brand">{going.stopping ? "Stopping…" : `Reading… (${going.status})`}</Pill>} />
        <p className="mb-3 text-sm text-slate-500">The robot reads the Pending Jobs and Completed Jobs reports for the days chosen with the spare read-only login (never beside another robot run). Days already read are skipped.</p>
        <div className="flex flex-wrap items-end gap-3">
          <div className="w-40"><Input label="From" type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></div>
          <div className="w-40"><Input label="To" type="date" value={to} min={from} onChange={(e) => setTo(e.target.value)} /></div>
          <label className="mb-2 flex items-center gap-2 text-sm text-slate-600" title="Days already read are skipped. Tick to read them once more.">
            <input type="checkbox" className="h-4 w-4 rounded border-slate-300 text-brand-600" checked={again} onChange={(e) => setAgain(e.target.checked)} />
            Read again
          </label>
          {going && !going.stopping
            ? <Button variant="danger" onClick={() => void stopNow()}><Square className="h-4 w-4" /> Stop</Button>
            : <Button disabled={!!going || !from} onClick={() => void readNow()}><Play className="h-4 w-4" /> Read now</Button>}
        </div>
      </Card>

      <div className="grid gap-5 lg:grid-cols-2">
        <Card className="px-5 py-4">
          <SectionHeading title="Daily schedule" actions={<Toggle checked={!!robot?.scheduled} onChange={() => void flipSchedule()} label="Read every day" />} />
          <p className="text-sm text-slate-600">{robot?.scheduled ? "On" : "Off"} - every day at <b>{times}</b> (India time).</p>
          <p className="mt-1 text-xs text-slate-500">The first read of the day reads the last 7 days of Pending Jobs again (a job that gets its BE later is not missed); the later reads read today.</p>
        </Card>
        <Card className="px-5 py-4">
          <SectionHeading icon={<Upload className="h-5 w-5" />} title="Upload a report Excel" />
          <p className="mb-3 text-sm text-slate-500">If the robot cannot read: Live IMPEX › Reports › Custom Clearing › Pending Jobs or Completed Jobs, Branch: Check All, Show All, Excel.</p>
          <input ref={fileInput} type="file" multiple accept=".xls,.xlsx,.csv,.html,.htm" className="hidden" disabled={busy}
            onChange={(e) => { void upload(e.target.files); e.target.value = ""; }} />
          <Button variant="secondary" disabled={busy} onClick={() => fileInput.current?.click()}>
            <Upload className="h-4 w-4" /> {busy ? "Reading…" : "Choose files"}
          </Button>
        </Card>
      </div>

      {note && <Card className="border-emerald-200 bg-emerald-50 px-4 py-2.5 text-sm text-emerald-800">{note}</Card>}
      {error && <Alert>{error}</Alert>}

      <Card className="py-2">
        <div className="px-5 pt-3"><SectionHeading title="Runs" /></div>
        <DataTable columns={runCols} rows={robot?.runs ?? []} keyFor={(r) => r.id} emptyMessage="The robot has not read for this customer yet." />
      </Card>
    </div>
  );
}

