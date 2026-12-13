import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent } from "react";
import axios from "axios";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, ArrowRight, CheckCircle2, ChevronDown, ChevronRight, Download, FileSearch, FileText, GitCompare, Lightbulb, Loader2, Plus, RotateCcw, Search, Trash2, Upload } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { Card } from "../../components/ui/Card";
import { Button } from "../../components/ui/Button";
import { Input, Select } from "../../components/ui/Input";
import { Alert } from "../../components/ui/Alert";
import { Pill } from "../../components/ui/StatusBadge";
import { EmptyState } from "../../components/ui/EmptyState";
import { SectionHeading } from "../../components/ui/SectionHeading";
import { DataTable, type Column } from "../../components/ui/DataTable";
import * as api from "../../api/checklistCompare";
import { useAuth } from "../../auth/useAuth";

/** Acquire skills from checklist comparison (manual, Dec 2026). /checklist-skills = the comparisons made;
 *  /checklist-skills/new = pick a shipment type, client, branch and dates, then the jobs; /checklist-skills/:id =
 *  one comparison: upload the latest Live IMPEX checklists (matched to their jobs by the ERP job number on
 *  them), then compare: the checklist saved when the job was created against the latest checklist, PDF against
 *  PDF - one AI read of both into the template's fields (app/core/checklist_read.py). The Excel is never used. */

function errText(e: unknown): string {
  if (axios.isAxiosError(e)) {
    const d = e.response?.data?.detail;
    return typeof d === "string" ? d : "The request failed.";
  }
  return "The request failed.";
}
const day = (iso: string | null | undefined) => (iso ? new Date(iso).toLocaleDateString() : "—");
const when = (iso: string | null | undefined) => (iso ? new Date(iso).toLocaleString([], { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "");
const ordinal = (n: number) => `${n}${n % 10 === 1 && n % 100 !== 11 ? "st" : n % 10 === 2 && n % 100 !== 12 ? "nd" : n % 10 === 3 && n % 100 !== 13 ? "rd" : "th"}`;
const STEPS = ["Select jobs", "Get latest checklists", "Compare", "Suggested skills", "Review and approve"];

function Steps({ at }: { at: number }) {
  return (
    <ol className="flex flex-wrap items-center gap-2 text-sm">
      {STEPS.map((s, i) => (
        <li key={s} className="flex items-center gap-2">
          <span className={`flex h-6 w-6 items-center justify-center rounded-full text-xs font-semibold ${i < at ? "bg-emerald-100 text-emerald-700" : i === at ? "bg-brand-600 text-white" : "bg-slate-100 text-slate-500"}`}>
            {i < at ? <CheckCircle2 className="h-4 w-4" /> : i + 1}
          </span>
          <span className={i === at ? "font-semibold text-ink" : "text-slate-500"}>{s}</span>
          {i < STEPS.length - 1 && <span className="mx-1 h-px w-6 bg-slate-200" />}
        </li>
      ))}
    </ol>
  );
}

export function ChecklistSkillsPage() {
  const { batchId } = useParams();
  const isNew = useLocation().pathname.endsWith("/new");
  return (
    <AppShell title="Acquire Skills from Checklist Comparison" icon={<FileSearch className="h-6 w-6" />}
      subtitle="Compare the checklist saved at job entry with the latest Live IMPEX checklist, and turn repeated corrections into skills.">
      {isNew ? <NewComparison /> : batchId ? <BatchView id={batchId} /> : <BatchList />}
    </AppShell>
  );
}

function BatchList() {
  const navigate = useNavigate();
  const [rows, setRows] = useState<api.Batch[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { api.listBatches().then(setRows).catch((e) => setError(errText(e))); }, []);
  const columns: Column<api.Batch>[] = [
    { header: "Comparison", render: (b) => <span className="font-semibold text-ink">{b.name}</span> },
    { header: "Shipment type", render: (b) => <span className="text-slate-600">{b.stream}</span> },
    { header: "Jobs", render: (b) => <span className="text-slate-600">{b.jobs}</span> },
    { header: "Latest checklists", render: (b) => (
      <span className="flex flex-wrap items-center gap-1.5">
        <Pill tone={b.ready === b.jobs ? "emerald" : "amber"}>{b.ready} of {b.jobs}</Pill>
        {b.download_waiting > 0 && <span className="text-xs text-slate-500">{b.download_waiting} downloading</span>}
        {b.download_failed > 0 && <span className="text-xs text-rose-600">{b.download_failed} failed</span>}
      </span>) },
    { header: "Made by", render: (b) => <span className="text-slate-600">{b.created_by} · {day(b.created_at)}</span> },
  ];
  return (
    <div className="flex flex-col gap-5">
      {error && <Alert>{error}</Alert>}
      <Card className="p-5">
        <SectionHeading title="Comparisons" actions={<Button onClick={() => navigate("/checklist-skills/new")}><Plus className="h-4 w-4" /> New comparison</Button>} />
        <p className="mb-4 text-sm text-slate-600">
          Pick jobs that are already in Live IMPEX; the robot downloads the latest checklist of each (or upload it by hand), and
          Cargora sets it beside the checklist saved when the job was created - what the team changed. Corrections that repeat become suggested skills; nothing changes until a person approves.
        </p>
        <DataTable columns={columns} rows={rows ?? []} keyFor={(b) => b.id} onRowClick={(b) => navigate(`/checklist-skills/${b.id}`)}
          emptyMessage={rows ? "No comparison yet - press New comparison." : "Loading…"} />
      </Card>
    </div>
  );
}

function NewComparison() {
  const navigate = useNavigate();
  const [opts, setOpts] = useState<api.CompareOptions | null>(null);
  const [stream, setStream] = useState("");
  const [client, setClient] = useState("");
  const [branch, setBranch] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [jobs, setJobs] = useState<api.CandidateJob[] | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.getOptions().then((o) => { setOpts(o); setStream((s) => s || o.streams[0] || ""); }).catch((e) => setError(errText(e)));
  }, []);
  useEffect(() => {
    if (!stream) return;
    setClient(""); setBranch(""); setJobs(null); setPicked(new Set());
    api.getOptions(stream).then((o) => setOpts((cur) => ({ ...(cur ?? o), clients: o.clients, branches: o.branches })))
      .catch((e) => setError(errText(e)));
  }, [stream]);

  async function find() {
    setBusy("find"); setError(null);
    try {
      const list = await api.getJobs({ stream, client, branch, date_from: from, date_to: to });
      setJobs(list); setPicked(new Set());
    } catch (e) { setError(errText(e)); } finally { setBusy(null); }
  }
  async function create() {
    setBusy("create"); setError(null);
    try {
      const b = await api.createBatch({ stream, client, branch, date_from: from || null, date_to: to || null, job_ids: Array.from(picked) });
      navigate(`/checklist-skills/${b.id}`);
    } catch (e) { setError(errText(e)); setBusy(null); }
  }
  const eligible = (jobs ?? []).filter((j) => j.has_checklist);
  const all = !!eligible.length && eligible.every((j) => picked.has(j.job_id));
  const toggle = (id: string) => {
    if (!eligible.some((j) => j.job_id === id)) return;           // no checklist at entry: cannot be compared
    setPicked((p) => { const n = new Set(p); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  };
  const columns: Column<api.CandidateJob>[] = [
    { header: "", headerNode: <input type="checkbox" aria-label="Select every job" className="h-4 w-4 rounded border-slate-300 text-brand-600"
        checked={all} onChange={() => setPicked(all ? new Set() : new Set(eligible.map((j) => j.job_id)))} />,
      render: (j) => <input type="checkbox" aria-label={`Select ${j.erp_job_no}`} className="h-4 w-4 rounded border-slate-300 text-brand-600 disabled:opacity-40"
        checked={picked.has(j.job_id)} disabled={!j.has_checklist} onChange={() => toggle(j.job_id)} onClick={(e) => e.stopPropagation()} /> },
    { header: "ERP job no", render: (j) => <span className="font-medium text-ink">{j.erp_job_no}</span> },
    { header: "Cargora job", render: (j) => <span className="text-slate-600">{j.reference}</span> },
    { header: "Client", render: (j) => <span className="block whitespace-normal text-slate-600">{j.client || "—"}</span> },
    { header: "Branch", render: (j) => <span className="text-slate-600">{j.branch || "—"}</span> },
    { header: "Created", render: (j) => <span className="whitespace-nowrap text-slate-600">{day(j.created_at)}</span> },
    { header: "Checklist at entry", render: (j) => (j.has_checklist
      ? <Pill tone="emerald">Saved {when(j.checklist_at)}</Pill>
      : <span className="text-xs text-rose-600">None - cannot be compared</span>) },
  ];

  return (
    <div className="flex flex-col gap-5">
      <button type="button" onClick={() => navigate("/checklist-skills")} className="inline-flex items-center gap-1 self-start text-sm font-medium text-brand-600 hover:underline">
        <ArrowLeft className="h-4 w-4" /> All comparisons
      </button>
      <Card className="p-5"><Steps at={0} /></Card>
      {error && <Alert>{error}</Alert>}
      <Card className="p-5">
        <SectionHeading title="Which jobs" />
        <div className="grid gap-3 md:grid-cols-5">
          <Select label="Shipment type" value={stream} onChange={(e) => setStream(e.target.value)}>
            {(opts?.streams ?? []).map((s) => <option key={s} value={s}>{s}</option>)}
          </Select>
          <div>
            <Input label="Client (importer / exporter)" list="checklist-clients" value={client} onChange={(e) => setClient(e.target.value)} placeholder="Every client" />
            <datalist id="checklist-clients">{(opts?.clients ?? []).map((c) => <option key={c} value={c} />)}</datalist>
          </div>
          <Select label="Branch" value={branch} onChange={(e) => setBranch(e.target.value)}>
            <option value="">Every branch</option>
            {(opts?.branches ?? []).map((b) => <option key={b} value={b}>{b}</option>)}
          </Select>
          <Input label="Created from" type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
          <Input label="Created to" type="date" value={to} onChange={(e) => setTo(e.target.value)} />
        </div>
        <div className="mt-4 flex justify-end">
          <Button variant="secondary" disabled={!stream} isLoading={busy === "find"} onClick={find}><Search className="h-4 w-4" /> Show jobs</Button>
        </div>
      </Card>
      {jobs && (
        <Card className="p-5">
          <SectionHeading title={`Jobs in Live IMPEX (${jobs.length})`} actions={
            <Button disabled={!picked.size} isLoading={busy === "create"} onClick={create}>Compare {picked.size} job{picked.size === 1 ? "" : "s"}</Button>} />
          <p className="mb-3 text-sm text-slate-600">
            Select as many as you like. Each job's checklist saved when it was created in the ERP is compared with its latest checklist;
            a job without a checklist at entry cannot be selected.
          </p>
          <DataTable columns={columns} rows={jobs} keyFor={(j) => j.job_id} onRowClick={(j) => toggle(j.job_id)}
            emptyMessage="No job in Live IMPEX matches these filters." />
        </Card>
      )}
    </div>
  );
}

function BatchView({ id }: { id: string }) {
  const navigate = useNavigate();
  const [b, setB] = useState<api.Batch | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [drag, setDrag] = useState(false);
  const [skills, setSkills] = useState({ made: 0, live: 0 });
  const fileRef = useRef<HTMLInputElement>(null);

  const load = useCallback(() => api.getBatch(id).then(setB).catch((e) => setError(errText(e))), [id]);
  useEffect(() => { load(); }, [load]);
  // while the robot is downloading or the checklists are being compared, look again every 10 seconds
  const downloading = (b?.download_waiting ?? 0) > 0;
  const comparing = (b?.comparing ?? 0) > 0;
  useEffect(() => {
    if (!downloading && !comparing) return;
    const t = setInterval(() => { api.getBatch(id).then(setB).catch(() => undefined); }, 10000);
    return () => clearInterval(t);
  }, [downloading, comparing, id]);

  async function run(label: string, fn: () => Promise<void>) {
    setBusy(label); setError(null); setNotice(null);
    try { await fn(); } catch (e) { setError(errText(e)); } finally { setBusy(null); }
  }
  function send(files: File[]) {
    if (!files.length) return;
    run("upload", async () => {
      const r = await api.uploadChecklists(id, files);
      setB(r.batch);
      const ok = r.files.filter((f) => f.matched).length;
      const bad = r.files.filter((f) => f.error);
      const left = r.files.length - ok - bad.length;
      setNotice(`${ok} matched to their job${left ? ` · ${left} could not be matched - pick the job below` : ""}${bad.length ? ` · ${bad.length} not taken (${bad.map((f) => f.file_name).join(", ")})` : ""}.`);
    });
  }
  const onDrop = (e: DragEvent) => { e.preventDefault(); setDrag(false); send(Array.from(e.dataTransfer.files)); };

  const rows = useMemo(() => b?.job_rows ?? [], [b]);
  const free = rows.filter((r) => !r.after);
  const latestCell = (r: api.BatchJobRow) => {
    const l = r.latest;
    if (l.status === "done") return (
      <span className="flex flex-wrap items-center gap-2">
        <button type="button" className="inline-flex items-center gap-1 text-sm font-medium text-brand-600 hover:underline"
          onClick={() => run("pdf", () => api.openPdf(`/batches/${id}/jobs/${r.id}/latest`))}><FileText className="h-4 w-4" /> Downloaded {when(l.at)}</button>
        <Pill tone="emerald">Robot</Pill>
      </span>);
    if (l.status === "running") return <span className="inline-flex items-center gap-1.5 text-sm text-brand-700"><Loader2 className="h-4 w-4 animate-spin" /> Downloading…</span>;
    if (l.status === "waiting") return (
      <span className="block text-sm text-slate-600">Waiting{l.position ? ` (${ordinal(l.position)} in queue)` : ""}
        {l.reason && <span className="block text-xs text-amber-700">Trying again: {l.reason}</span>}</span>);
    if (l.status === "failed") return (
      <span className="block text-sm text-rose-600">Failed: {l.reason || "the ERP run failed"}</span>);
    return <span className="text-sm text-slate-400">Not downloaded</span>;
  };
  const columns: Column<api.BatchJobRow>[] = [
    { header: "ERP job no", render: (r) => <span className="font-medium text-ink">{r.erp_job_no}</span> },
    { header: "Cargora job", render: (r) => <span className="text-slate-600">{r.reference}</span> },
    { header: "Checklist at entry", render: (r) => (r.before_file
      ? <button type="button" className="inline-flex items-center gap-1 text-sm font-medium text-brand-600 hover:underline"
          onClick={() => run("pdf", () => api.openPdf(`/batches/${id}/jobs/${r.id}/before`))}><FileText className="h-4 w-4" /> Checklist at entry{r.before_at ? ` · ${when(r.before_at)}` : ""}</button>
      : <span className="text-sm text-rose-600">None saved - cannot be compared</span>) },
    { header: "Latest (robot)", render: latestCell },
    { header: "By hand", render: (r) => (r.after ? (
      <span className="flex items-center gap-2">
        <button type="button" className="inline-flex items-center gap-1 text-sm font-medium text-brand-600 hover:underline"
          onClick={() => run("pdf", () => api.openPdf(`/batches/${id}/uploads/${r.after!.id}/file`))}><FileText className="h-4 w-4" /> {r.after.file_name}</button>
        <Button size="sm" variant="ghost" aria-label="Remove this checklist" onClick={() => run("del", async () => setB(await api.deleteUpload(id, r.after!.id)))}>
          <Trash2 className="h-4 w-4" /></Button>
      </span>) : <span className="text-sm text-slate-400">—</span>) },
    { header: "", render: (r) => (["failed", "done", ""].includes(r.latest.status) && b?.download?.script_ready ? (
      <Button size="sm" variant="ghost" aria-label="Download again" isLoading={busy === `retry-${r.id}`}
        onClick={() => run(`retry-${r.id}`, async () => setB(await api.downloadLatest(id, [r.id])))}>
        <RotateCcw className="h-4 w-4" /> {r.latest.status === "" ? "Download" : "Retry"}</Button>) : null) },
  ];

  if (!b) return error ? <Alert>{error}</Alert> : <p className="text-sm text-slate-500">Loading…</p>;
  const toDownload = rows.filter((r) => r.latest.status !== "done" && r.latest.status !== "waiting" && r.latest.status !== "running").length;
  const failed = rows.filter((r) => r.latest.status === "failed").map((r) => r.id);
  return (
    <div className="flex flex-col gap-5">
      <button type="button" onClick={() => navigate("/checklist-skills")} className="inline-flex items-center gap-1 self-start text-sm font-medium text-brand-600 hover:underline">
        <ArrowLeft className="h-4 w-4" /> All comparisons
      </button>
      <Card className="flex flex-col gap-3 p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-xl font-bold text-ink">{b.name}</h2>
            <p className="text-sm text-slate-500">{b.stream}{b.client ? ` · ${b.client}` : ""}{b.branch ? ` · ${b.branch}` : ""}
              {(b.date_from || b.date_to) && ` · ${b.date_from ?? "…"} to ${b.date_to ?? "…"}`} · made by {b.created_by} on {day(b.created_at)}</p>
          </div>
          <Button size="sm" variant="ghost" aria-label="Delete this comparison" onClick={() => run("delbatch", async () => {
            if (!window.confirm("Delete this comparison and its uploaded checklists? The jobs are not touched.")) return;
            await api.deleteBatch(id); navigate("/checklist-skills"); })}><Trash2 className="h-4 w-4" /></Button>
        </div>
        <Steps at={skills.made > 0 && skills.live === skills.made ? STEPS.length : skills.made > 0 ? 4
          : b.compared > 0 && b.compared + b.compare_failed === b.jobs ? 3 : b.ready > 0 ? 2 : 1} />
      </Card>
      {error && <Alert>{error}</Alert>}
      {notice && <p className="rounded-lg bg-emerald-50 px-3.5 py-2.5 text-sm text-emerald-700">{notice}</p>}

      <Card className="p-5">
        <SectionHeading title={`Get latest checklists (${b.ready} of ${b.jobs})`} icon={<Download />} actions={
          <div className="flex flex-wrap gap-2">
            {failed.length > 0 && <Button variant="secondary" size="sm" disabled={!b.download?.script_ready} isLoading={busy === "retryall"}
              onClick={() => run("retryall", async () => setB(await api.downloadLatest(id, failed)))}><RotateCcw className="h-4 w-4" /> Retry failed ({failed.length})</Button>}
            <Button size="sm" disabled={!b.download?.script_ready || toDownload === 0} isLoading={busy === "download"}
              onClick={() => run("download", async () => { setB(await api.downloadLatest(id)); setNotice("Queued. The robot downloads them on your branch ERP logins whenever no job is waiting to enter the ERP."); })}>
              <Download className="h-4 w-4" /> Download latest checklists ({toDownload})</Button>
          </div>} />
        {b.download?.script_ready
          ? <p className="mb-3 text-sm text-slate-600">The robot opens each job in Live IMPEX on your branch's ERP login and downloads its latest checklist.
              ERP job entry always goes first - it runs only while no job is waiting to enter the ERP.
              {b.download.queue > 0 && ` Your company's checklist queue: ${b.download.queue} waiting.`}
              {downloading && " This page refreshes by itself."}</p>
          : <Alert>The robot download is not set up for your company yet - ask the Cargora team. You can upload the checklists by hand below.</Alert>}
        <div className="mt-3 text-xs text-slate-500">{b.downloaded} downloaded · {b.download_waiting} waiting · {b.download_failed} failed{b.uploaded ? ` · ${b.uploaded} by hand` : ""}</div>
        <div className="mt-3">
          <DataTable columns={columns} rows={rows} keyFor={(r) => r.id} emptyMessage="No job in this comparison." />
        </div>
      </Card>

      <Card className="p-5">
        <SectionHeading title="Upload by hand (if the robot cannot get one)" icon={<Upload />} />
        <div onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)} onDrop={onDrop}
          className={`flex flex-col items-center gap-2 rounded-xl border-2 border-dashed p-6 text-center ${drag ? "border-brand-500 bg-brand-50" : "border-slate-200"}`}>
          <Upload className="h-6 w-6 text-slate-400" />
          <p className="text-sm text-slate-600">Drop every checklist PDF here at once, or</p>
          <Button variant="secondary" isLoading={busy === "upload"} onClick={() => fileRef.current?.click()}>Choose PDFs</Button>
          <input ref={fileRef} type="file" accept="application/pdf,.pdf" multiple className="hidden"
            onChange={(e) => { send(Array.from(e.target.files ?? [])); e.target.value = ""; }} />
          <p className="text-xs text-slate-500">Download each job's final checklist from Live IMPEX (after the client approved). Cargora finds its job by the ERP job number printed on it.</p>
        </div>

        {!!b.waiting?.length && (
          <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-4">
            <p className="mb-2 text-sm font-semibold text-ink">Could not find the job for these - pick it</p>
            {b.waiting.map((u) => (
              <div key={u.id} className="flex flex-wrap items-end gap-3 border-t border-amber-100 py-2 first:border-t-0">
                <button type="button" className="inline-flex items-center gap-1 pb-2.5 text-sm font-medium text-brand-600 hover:underline"
                  onClick={() => run("pdf", () => api.openPdf(`/batches/${id}/uploads/${u.id}/file`))}><FileText className="h-4 w-4" /> {u.file_name}</button>
                <div className="w-64">
                  <Select label="Job" value="" onChange={(e) => e.target.value && run("match", async () => setB(await api.matchUpload(id, u.id, e.target.value)))}>
                    <option value="">Choose the job…</option>
                    {[...free, ...rows.filter((r) => r.after)].map((r) => <option key={r.id} value={r.id}>{r.erp_job_no}{r.after ? " (replaces its checklist)" : ""}</option>)}
                  </Select>
                </div>
                <Button size="sm" variant="ghost" aria-label="Remove this file" onClick={() => run("del", async () => setB(await api.deleteUpload(id, u.id)))}><Trash2 className="h-4 w-4" /></Button>
              </div>
            ))}
          </div>
        )}

      </Card>

      <CompareCard b={b} busy={busy} onCompare={(ids) => run(ids ? `cmp-${ids[0]}` : "compare", async () => {
        setB(await api.compareBatch(id, ids));
        setNotice("Comparing. The AI reads each checklist - about half a minute a job. This page refreshes by itself.");
      })} />
      {b.compared > 0 && <SuggestionsCard id={id} compared={b.compared} comparing={comparing} onProgress={setSkills} />}
    </div>
  );
}

const NATURE: Record<api.CompareItem["nature"], { label: string; tone: "rose" | "slate" | "amber" | "violet" }> = {
  changed: { label: "Changed", tone: "rose" },
  format: { label: "Written another way", tone: "slate" },
  added: { label: "Added later", tone: "amber" },
  missing: { label: "Removed later", tone: "violet" },
};

/** Step 3: each job's checklist at entry against its latest checklist (PDF against PDF) - the fields the team
 *  changed across the jobs (what suggested skills will start from), then each job's own differences. */
function CompareCard({ b, busy, onCompare }: { b: api.Batch; busy: string | null; onCompare: (ids?: string[]) => void }) {
  const [open, setOpen] = useState<string | null>(null);
  const rows = b.job_rows ?? [];
  const ready = rows.filter((r) => (r.after || r.latest.status === "done") && r.compare.state !== "running");
  const fresh = ready.filter((r) => r.compare.state === "" || r.compare.state === "failed").length;
  const changes = (b.by_field ?? []).filter((f) => f.kind === "change");
  const formats = (b.by_field ?? []).filter((f) => f.kind === "format");
  const fieldCols: Column<api.FieldChange>[] = [
    { header: "Field", render: (f) => <span className="font-semibold text-ink">{f.label}{f.sheet ? <span className="ml-1 text-xs font-normal text-slate-500">({f.sheet})</span> : null}</span> },
    { header: "Jobs", render: (f) => <Pill tone={f.jobs > 1 ? "rose" : "slate"}>{f.jobs} of {b.compared}</Pill> },
    { header: "At entry → latest checklist", render: (f) => (
      <span className="flex flex-col gap-1">
        {f.examples.map((x) => (
          <span key={`${x.job}-${x.sent}-${x.checklist}`} className="flex flex-wrap items-center gap-1.5 text-sm">
            <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-700">{x.sent || "(empty)"}</span>
            <ArrowRight className="h-3.5 w-3.5 text-slate-400" />
            <span className="rounded bg-emerald-50 px-1.5 py-0.5 font-medium text-emerald-800">{x.checklist || "(empty)"}</span>
            <span className="text-xs text-slate-400">{x.job}</span>
          </span>))}
      </span>) },
  ];
  const state = (r: api.BatchJobRow) => {
    const c = r.compare;
    if (c.state === "running") return <span className="inline-flex items-center gap-1.5 text-sm text-brand-700"><Loader2 className="h-4 w-4 animate-spin" /> Reading both checklists…</span>;
    if (c.state === "failed") return <span className="text-sm text-rose-600">Could not compare: {c.error}</span>;
    if (c.state === "done") {
      const n = (c.counts.changed ?? 0) + (c.counts.added ?? 0) + (c.counts.missing ?? 0);
      return (
        <span className="flex flex-wrap items-center gap-1.5">
          <Pill tone={n ? "rose" : "emerald"}>{n ? `${n} changed` : c.same ? "Same on both checklists" : "No change"}</Pill>
          {!!c.counts.format && <Pill tone="slate">{c.counts.format} written another way</Pill>}
          <span className="text-xs text-slate-400">{c.same ? "" : `${c.fields_read} fields read · `}{when(c.at)}</span>
          {c.entry_at && <span className="w-full text-xs text-slate-500">Checklist at entry saved {when(c.entry_at)}</span>}
        </span>);
    }
    if (!r.before_file) return <span className="text-sm text-rose-600">No checklist at entry - cannot be compared</span>;
    return r.after || r.latest.status === "done" ? <span className="text-sm text-slate-500">Not compared yet</span>
      : <span className="text-sm text-slate-400">Needs its latest checklist</span>;
  };
  return (
    <Card className="p-5">
      <SectionHeading title={`Compare (${b.compared} of ${b.jobs})`} icon={<GitCompare />} actions={
        <Button size="sm" disabled={!fresh} isLoading={busy === "compare"} onClick={() => onCompare()}>
          <GitCompare className="h-4 w-4" /> Compare {fresh} job{fresh === 1 ? "" : "s"}</Button>} />
      <p className="mb-4 text-sm text-slate-600">
        Each job's checklist saved when it was created in the ERP is set beside its latest checklist - PDF against PDF. The AI reads both
        in one go into your template's fields; two checklists that print the same need no reading. The same value written another way
        (8.37 = 8.370) is not a change.
        {b.ready < b.jobs && ` ${b.jobs - b.ready} job${b.jobs - b.ready === 1 ? "" : "s"} still need${b.jobs - b.ready === 1 ? "s" : ""} the latest checklist.`}
      </p>

      {b.compared > 0 && (
        <div className="mb-5 flex flex-col gap-3">
          <h3 className="text-sm font-semibold text-ink">What the team changed ({changes.length} field{changes.length === 1 ? "" : "s"})</h3>
          {changes.length
            ? <DataTable columns={fieldCols} rows={changes} keyFor={(f) => `${f.sheet}|${f.field}`} emptyMessage="" />
            : <EmptyState icon={<CheckCircle2 className="h-6 w-6" />} title="Nothing changed" text="Every latest checklist shows what its checklist at entry showed." />}
          {formats.length > 0 && (
            <details className="rounded-xl border border-slate-200 p-3">
              <summary className="cursor-pointer text-sm font-semibold text-slate-600">Same value, written another way ({formats.length})</summary>
              <div className="mt-3"><DataTable columns={fieldCols} rows={formats} keyFor={(f) => `${f.sheet}|${f.field}`} emptyMessage="" /></div>
            </details>)}
          <p className="text-xs text-slate-500">A change that repeats across jobs is where a skill can come from - suggested skills are the next step.</p>
        </div>
      )}

      <div className="divide-y divide-slate-100 rounded-xl border border-slate-200">
        {rows.map((r) => {
          const isOpen = open === r.id && r.compare.state === "done";
          return (
            <div key={r.id}>
              <div className="flex flex-wrap items-center gap-3 px-4 py-2.5">
                <button type="button" disabled={r.compare.state !== "done"} onClick={() => setOpen(isOpen ? null : r.id)}
                  className="inline-flex min-w-[11rem] items-center gap-1.5 text-left text-sm font-medium text-ink disabled:cursor-default">
                  {r.compare.state === "done" ? (isOpen ? <ChevronDown className="h-4 w-4 text-slate-400" /> : <ChevronRight className="h-4 w-4 text-slate-400" />) : <span className="w-4" />}
                  {r.erp_job_no}
                </button>
                <span className="flex-1">{state(r)}</span>
                {(r.compare.state === "done" || r.compare.state === "failed") && (
                  <Button size="sm" variant="ghost" isLoading={busy === `cmp-${r.id}`} onClick={() => onCompare([r.id])}>
                    <RotateCcw className="h-4 w-4" /> Compare again</Button>)}
              </div>
              {isOpen && (
                <div className="px-4 pb-3">
                  {r.compare.items.length ? (
                    <table className="w-full text-sm">
                      <thead><tr className="text-left text-xs uppercase tracking-wide text-slate-500">
                        <th className="py-1.5 pr-3 font-semibold">Field</th><th className="py-1.5 pr-3 font-semibold">Checklist at entry</th>
                        <th className="py-1.5 pr-3 font-semibold">Latest checklist</th><th className="py-1.5 font-semibold" /></tr></thead>
                      <tbody>
                        {r.compare.items.map((it) => (
                          <tr key={`${it.sheet}|${it.line}|${it.field}`} className="border-t border-slate-100 align-top">
                            <td className="py-1.5 pr-3 font-medium text-ink">{it.label}{it.line ? <span className="ml-1 text-xs text-slate-500">line {it.line}</span> : null}</td>
                            <td className="py-1.5 pr-3 text-slate-600">{it.sent || "—"}</td>
                            <td className="py-1.5 pr-3 font-medium text-ink">{it.checklist || "—"}</td>
                            <td className="py-1.5"><Pill tone={NATURE[it.nature].tone}>{NATURE[it.nature].label}</Pill></td>
                          </tr>))}
                      </tbody>
                    </table>
                  ) : <p className="text-sm text-slate-500">The latest checklist shows what the checklist at entry showed.</p>}
                </div>)}
            </div>);
        })}
      </div>
    </Card>
  );
}

/** Where a drafted skill stands in the Skills approval (step 5). */
const SKILL_STAGE: Record<string, { label: string; tone: "slate" | "amber" | "emerald" | "rose" | "violet" | "brand" }> = {
  draft: { label: "Draft - test and send it in Skills", tone: "amber" },
  company: { label: "Waiting for your Tenant Admin", tone: "brand" },
  cargora: { label: "Waiting for Cargora's approval", tone: "brand" },
  sent_back: { label: "Sent back - see the note in Skills", tone: "rose" },
  approved: { label: "Live skill", tone: "emerald" },
  paused: { label: "Paused skill", tone: "violet" },
  retired: { label: "Retired", tone: "slate" },
};

/** Step 4: what the compared jobs suggest. Make draft skill adds a draft to the company's Skills - testing it, the
 *  Tenant Admin's review and the Cargora team's approval follow there (step 5). Nothing changes on any job. */
function SuggestionsCard({ id, compared, comparing, onProgress }: { id: string; compared: number; comparing: boolean;
  onProgress: (p: { made: number; live: number }) => void }) {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [s, setS] = useState<api.Suggestions | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [made, setMade] = useState<string | null>(null);
  useEffect(() => { if (!comparing) api.getSuggestions(id).then(setS).catch((e) => setError(errText(e))); }, [id, compared, comparing]);
  const canOpenSkills = user?.role === "tenant_admin" || user?.role === "manager";
  // the step tracker: drafts made (step 5 under way) and how many of them are live
  useEffect(() => {
    if (!s) return;
    const made = [...s.suggested, ...s.held].filter((x) => x.skill && x.skill.stage !== "retired");
    onProgress({ made: made.length, live: made.filter((x) => x.skill?.stage === "approved").length });
  }, [s, onProgress]);

  async function draft(sid: string) {
    setBusy(sid); setError(null);
    try {
      const r = await api.makeDraft(id, sid);
      setS(r.suggestions);
      setMade(r.existing ? "That skill was already made - see it in Skills." : canOpenSkills
        ? "Draft skill made. Test it and send it for approval in Skills."
        : "Draft skill made. Your Tenant Admin tests it and sends it to the Cargora team for approval.");
    } catch (e) { setError(errText(e)); } finally { setBusy(null); }
  }

  const card = (x: api.SkillSuggestion, held = false) => (
    <div key={x.id} className="flex flex-col gap-3 rounded-xl border border-slate-200 p-4 md:flex-row md:items-start md:justify-between">
      <div className="min-w-0 flex-1">
        <p className="text-sm font-semibold text-ink">{x.label} should be <span className="rounded bg-emerald-50 px-1.5 py-0.5 text-emerald-800">{x.value}</span></p>
        <p className="mt-1 text-sm text-slate-600">
          For {x.party || `every client of ${x.stream}`}. On {x.jobs_agree} of {x.jobs_shown} latest checklists it was {x.value}; the team changed
          it after entry on {x.jobs_changed} (the checklist at entry had: {x.sent_before.join(", ")}).
        </p>
        {held && x.why && <p className="mt-1 text-xs text-amber-700">{x.why}</p>}
        <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1">
          {x.examples.map((e) => (
            <span key={e.job} className="flex items-center gap-1.5 text-xs text-slate-500">{e.job}:
              <span className="text-slate-700">{e.sent || "(empty)"}</span><ArrowRight className="h-3 w-3" /><span className="font-medium text-emerald-800">{e.checklist}</span></span>))}
        </div>
      </div>
      <div className="flex shrink-0 items-center gap-2">
        {x.skill
          ? <>
              <Pill tone={(SKILL_STAGE[x.skill.stage] ?? SKILL_STAGE.draft).tone}>{(SKILL_STAGE[x.skill.stage] ?? { label: x.skill.stage }).label}</Pill>
              {canOpenSkills && <Button size="sm" variant="ghost" onClick={() => navigate("/my-skills")}>Open Skills</Button>}
            </>
          : <Button size="sm" variant={held ? "secondary" : "primary"} isLoading={busy === x.id} onClick={() => draft(x.id)}>
              <Plus className="h-4 w-4" /> {held ? "Make draft anyway" : "Make draft skill"}</Button>}
      </div>
    </div>);

  return (
    <Card className="p-5">
      <SectionHeading title={`Suggested skills${s ? ` (${s.suggested.length})` : ""}`} icon={<Lightbulb />} />
      <p className="mb-4 text-sm text-slate-600">
        A field becomes a suggestion when most compared jobs end with the same value on the latest checklist and the team changed it after entry.
        Make draft skill adds it to your Skills as a draft - it is tested, reviewed by your Tenant Admin and approved by the Cargora team
        before it fills any job.
      </p>
      {error && <Alert>{error}</Alert>}
      {made && <p className="mb-3 rounded-lg bg-emerald-50 px-3.5 py-2.5 text-sm text-emerald-700">{made}</p>}
      {s && !s.skills_on && <Alert>Skills are not switched on for your company yet - drafts are kept, and can be tested once the Cargora team switches Skills on.</Alert>}
      {!s ? <p className="text-sm text-slate-500">{comparing ? "Waiting for the comparison to finish…" : "Loading…"}</p> : (
        <div className="flex flex-col gap-4">
          {s.suggested.length ? <div className="flex flex-col gap-3">{s.suggested.map((x) => card(x))}</div>
            : <EmptyState icon={<Lightbulb className="h-6 w-6" />} title="No suggestion yet"
                text={`No field ends with one value on most of the ${s.jobs} compared jobs. Compare more jobs of the same client and shipment type.`} />}
          {s.held.length > 0 && (
            <div className="flex flex-col gap-3">
              <h3 className="text-sm font-semibold text-ink">Held - most likely one shipment ({s.held.length})</h3>
              {s.held.map((x) => card(x, true))}
            </div>)}
          {s.by_hand.length > 0 && (
            <details className="rounded-xl border border-slate-200 p-3">
              <summary className="cursor-pointer text-sm font-semibold text-slate-600">Changed, but no one value to teach ({s.by_hand.length})</summary>
              <div className="mt-3 flex flex-col gap-2">
                {s.by_hand.map((h) => (
                  <div key={`${h.sheet}|${h.field}`} className="border-t border-slate-100 pt-2 text-sm first:border-t-0 first:pt-0">
                    <p className="font-medium text-ink">{h.label}{h.sheet ? <span className="ml-1 text-xs text-slate-500">({h.sheet})</span> : null}
                      <span className="ml-2 text-xs font-normal text-slate-500">{h.jobs} job{h.jobs === 1 ? "" : "s"} · {h.why}</span></p>
                    <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
                      {h.examples.map((e, i) => (
                        <span key={`${e.job}-${i}`} className="flex items-center gap-1.5 text-xs text-slate-500">{e.job}{e.line ? ` line ${e.line}` : ""}:
                          <span className="text-slate-700">{e.sent || "(empty)"}</span><ArrowRight className="h-3 w-3" /><span className="font-medium text-ink">{e.checklist || "(empty)"}</span></span>))}
                    </div>
                  </div>))}
                <p className="text-xs text-slate-500">These need a person: teach the rule behind them in Skills &gt; Teach.</p>
              </div>
            </details>)}
          {s.never.length > 0 && (
            <p className="text-xs text-slate-500">Never a skill: {s.never.map((x) => `${x.label} (${x.why})`).join(" · ")}</p>)}
        </div>)}
    </Card>
  );
}
