/** /fix/<job id>: the small window for ONE job that did not go into the ERP (28 Dec 2026).
 *
 *  Opened by Job Buddy, the extension inside Live IMPEX, over whatever the person is doing there -
 *  so no menu and no header: what the ERP refused, a box for each value, Submit. The rest of the job
 *  is one link away. Same data and rules as the job screen: the refusal comes from job.erp_help
 *  (see ErpFixCard), a value is saved like any correction, Submit is the same Retry. */
import { useCallback, useEffect, useMemo, useState } from "react";
import { useParams } from "react-router-dom";
import axios from "axios";
import * as jobsApi from "../../api/jobs";
import { getMasterList } from "../../api/erpRules";
import { Button } from "../../components/ui/Button";
import type { ErpHelpItem, JobDetail, JobFieldValue } from "../../types/jobs";
import { currentValue, isFixed } from "./ErpFixCard";
import {
  COMBOBOX_REFERENCE_FIELD_LABELS, DYNAMIC_REFERENCE_DROPDOWN_FILTER_BY, FIELD_SELECT_OPTIONS,
  narrowDynamicDropdownOptions, parseFixedOption, type FieldSelectOption,
} from "./JobRunPage";

const RUNNING = new Set(["preparing_erp", "entering_erp"]);
const BRANCH_FIELD = "ERP Importer Address / Branch Code";
const PLAIN_SELECT_MAX = 25;

interface Choices { list: FieldSelectOption[]; only: boolean }
/** One box of the window: every value of a refused field that holds the same text now (a unit on 40
 *  product lines is typed once). */
interface Box { key: string; item: ErpHelpItem; fvs: JobFieldValue[]; value: string }

const errorText = (e: unknown, other: string): string => {
  const d = axios.isAxiosError(e) ? e.response?.data?.detail : null;
  return typeof d === "string" ? d : other;
};

const jobValue = (job: JobDetail, label: string) =>
  currentValue(job.field_values.find((f) => f.row_index == null && f.label_name === label));

/** The list a field picks from on the job screen, or null for free text. */
async function choicesFor(job: JobDetail, fv: JobFieldValue): Promise<Choices | null> {
  const same = (v: string) => ({ value: v, label: v });
  if (fv.label_name === BRANCH_FIELD && fv.custom_field_id) {
    const name = jobValue(job, "ERP Consignee Name");
    if (!name) return null;
    const rows = await jobsApi.listCustomFieldReferenceOptions(job.id, fv.custom_field_id, name, jobValue(job, "ERP Consignee Country"));
    return rows.length ? { list: [...new Set(rows.map((r) => r.value))].map(same), only: true } : null;
  }
  if (fv.fixed_options?.length) return { list: fv.fixed_options.map(parseFixedOption), only: fv.dropdown_style !== "search_free" };
  if (fv.custom_field_id && (COMBOBOX_REFERENCE_FIELD_LABELS.has(fv.label_name) || DYNAMIC_REFERENCE_DROPDOWN_FILTER_BY[fv.label_name])) {
    const rows = await jobsApi.listCustomFieldReferenceOptions(job.id, fv.custom_field_id);
    return { list: narrowDynamicDropdownOptions(fv.label_name, rows, job).map(same), only: false };
  }
  if (FIELD_SELECT_OPTIONS[fv.label_name]) return { list: FIELD_SELECT_OPTIONS[fv.label_name], only: true };
  if (fv.erp_master) {
    const rows = await getMasterList(fv.erp_master);
    return { list: rows.map((r) => ({ value: r.code, label: r.name ? `${r.code} - ${r.name}` : r.code })), only: true };
  }
  return null;
}

function boxesOf(job: JobDetail): Box[] {
  const byId = new Map(job.field_values.map((f) => [f.id, f]));
  const out: Box[] = [];
  (job.erp_help?.items ?? []).forEach((item, i) => {
    // "excel" = the box is hidden on the job screen, but its value can be corrected here.
    if (!item.fixable && item.support_action !== "excel") return;
    const groups = new Map<string, JobFieldValue[]>();
    for (const id of item.field_value_ids) {
      const fv = byId.get(id);
      if (fv) groups.set(currentValue(fv), [...(groups.get(currentValue(fv)) ?? []), fv]);
    }
    for (const [value, fvs] of groups) out.push({ key: `${i}:${fvs[0].id}`, item, fvs, value });
  });
  return out;
}

export function JobFixPage() {
  const { jobId = "" } = useParams();
  const [job, setJob] = useState<JobDetail | null>(null);
  const [typed, setTyped] = useState<Record<string, string>>({});
  const [choices, setChoices] = useState<Record<string, Choices | null>>({});
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [askInErp, setAskInErp] = useState(false);

  const load = useCallback(async () => {
    try { setJob(await jobsApi.getJob(jobId)); } catch (e) { setError(errorText(e, "Could not open this job. Check the connection and try again.")); }
  }, [jobId]);
  useEffect(() => { void load(); }, [load]);

  const state = job?.gk2_status ?? "";
  const running = RUNNING.has(state);
  useEffect(() => {
    if (!running) return;
    const t = window.setInterval(() => { jobsApi.getJob(jobId).then(setJob).catch(() => undefined); }, 4000);
    return () => window.clearInterval(t);
  }, [running, jobId]);

  const name = job?.reference ?? "";
  useEffect(() => {
    const before = document.title;
    if (name) document.title = `${name} - Cargora AI`;
    return () => { document.title = before; };
  }, [name]);

  const boxes = useMemo(() => (job && state === "failed" ? boxesOf(job) : []), [job, state]);
  const byId = useMemo(() => new Map((job?.field_values ?? []).map((f) => [f.id, f])), [job]);
  useEffect(() => {
    if (!job) return;
    let gone = false;
    for (const b of boxes) {
      choicesFor(job, b.fvs[0]).then((c) => { if (!gone) setChoices((x) => ({ ...x, [b.key]: c })); }).catch(() => undefined);
    }
    return () => { gone = true; };
  }, [job, boxes]);

  if (!job) {
    return (
      <Shell>
        <p className={error ? "text-sm text-rose-700" : "text-sm text-slate-500"} role={error ? "alert" : undefined}>{error || "Loading…"}</p>
        {error && <Button className="mt-3" variant="secondary" onClick={() => { setError(""); void load(); }}>Try again</Button>}
      </Shell>
    );
  }

  const items = job.erp_help?.items ?? [];
  const noBox = items.filter((i) => !boxes.some((b) => b.item === i));
  const valueOf = (b: Box) => typed[b.key] ?? b.value;
  const changed = boxes.filter((b) => valueOf(b).trim() !== b.value.trim());
  const erpNo = (() => { const c = job.erp_captured?.ERP_Job_No; return (typeof c === "string" ? c : c?.value ?? "") || ""; })();

  const submit = async () => {
    setError("");
    const ready: { b: Box; value: string }[] = [];
    for (const b of changed) {
      let value = valueOf(b).trim();
      const c = choices[b.key];
      if (!value) { setError(`${b.item.display}: type a value.`); return; }
      if (c?.only) {
        const hit = c.list.find((o) => o.value.toLowerCase() === value.toLowerCase() || o.label.toLowerCase() === value.toLowerCase());
        if (!hit) { setError(`${b.item.display}: "${value}" is not in the list. Pick one from the list.`); return; }
        value = hit.value;
      }
      ready.push({ b, value });
    }
    setBusy("submit");
    try {
      for (const { b, value } of ready) for (const fv of b.fvs) await jobsApi.correctFieldValue(fv.id, value);
      setTyped({});
      setJob(await jobsApi.gk2Approve(jobId));
    } catch (e) {
      setError(errorText(e, "Could not send the job. Nothing went to the ERP; try again."));
      await jobsApi.getJob(jobId).then(setJob).catch(() => undefined);      // what was saved stays saved
    } finally { setBusy(""); }
  };

  const run = async (what: string, act: () => Promise<unknown>, other: string) => {
    setBusy(what);
    setError("");
    try { await act(); await load(); } catch (e) { setError(errorText(e, other)); } finally { setBusy(""); }
  };

  const openDocument = async (id: string, fileName: string) => {
    const tab = window.open("", "_blank");            // opened on the click itself, or the browser blocks it
    try {
      const blob = await jobsApi.documentFileBlob(jobId, id);
      const url = URL.createObjectURL(blob);
      if (tab && /^(application\/pdf|image\/(png|jpeg))$/.test(blob.type)) tab.location.href = url;
      else {
        tab?.close();
        const a = document.createElement("a");
        a.href = url; a.download = fileName; a.click();
      }
      window.setTimeout(() => URL.revokeObjectURL(url), 600000);
    } catch (e) { tab?.close(); setError(errorText(e, `Could not open ${fileName}.`)); }
  };

  const fullJob = <a href={`/jobs/${job.id}`} target="_blank" rel="noopener" className="font-medium text-brand-700 underline">Open the full job</a>;

  if (state !== "failed") {
    const [tone, title, text] = running
      ? ["text-slate-900", "Going into the ERP…", "This takes a few minutes. You can close this window, it carries on."]
      : state === "submitted"
        ? ["text-emerald-700", "It is in the ERP", erpNo ? `ERP job number ${erpNo}` : "The entry went through."]
        : state === "already_submitted"
          ? ["text-emerald-700", "Already in the ERP", job.erp_reason || "The ERP already has this job, so nothing was entered twice."]
          : ["text-slate-900", job.outer_status || "Nothing to correct here", "This job is not waiting for a correction."];
    return (
      <Shell job={job}>
        <div role="status" className="rounded-xl border border-slate-200 bg-white p-6 text-center">
          <p className={`text-lg font-semibold ${tone}`}>{title}</p>
          <p className="mt-1 break-words text-sm text-slate-600">{text}</p>
          <div className="mt-4 flex flex-col items-center gap-3 text-sm">
            <Button variant={running ? "secondary" : "primary"} onClick={() => window.close()}>Close window</Button>
            {fullJob}
          </div>
        </div>
      </Shell>
    );
  }

  const files = job.documents.filter((d) => d.is_uploaded);
  return (
    <Shell job={job} footer={
      <>
        {error && <p role="alert" className="mb-2 rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700">{error}</p>}
        {askInErp ? (
          <div className="text-sm">
            <p className="font-medium text-slate-900">Is this job already in the ERP? Cargora will not send it again.</p>
            <div className="mt-2 flex gap-2">
              <Button size="sm" isLoading={busy === "in-erp"} disabled={!!busy}
                onClick={() => void run("in-erp", () => jobsApi.markAlreadyInErp(jobId), "Could not save this. Try again.")}>Yes, it is in the ERP</Button>
              <Button size="sm" variant="secondary" disabled={!!busy} onClick={() => setAskInErp(false)}>No, go back</Button>
            </div>
          </div>
        ) : (
          <div className="flex flex-wrap items-center justify-between gap-2">
            <button type="button" onClick={() => setAskInErp(true)} disabled={!!busy} className="text-sm font-medium text-slate-600 underline">
              I already entered it in the ERP
            </button>
            <Button onClick={() => void submit()} isLoading={busy === "submit"} disabled={!!busy}>
              {changed.length ? "Save and submit to ERP" : "Submit to ERP again"}
            </Button>
          </div>
        )}
      </>
    }>
      {job.erp_help?.excel_edited && (
        <div className="mb-3 rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          Someone edited this job's ERP Excel by hand, so values changed here do not reach the ERP.
          <button type="button" disabled={!!busy} className="ml-1 font-semibold underline"
            onClick={() => { if (window.confirm("Throw away the edited Excel and build it again from the job's values?")) void run("excel", () => jobsApi.resetJobExcel(jobId), "Could not reset the Excel."); }}>
            Use the job's values instead
          </button>
        </div>
      )}

      {items.length === 0 && (
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <p className="text-sm font-semibold text-slate-900">The ERP entry stopped</p>
          <p className="mt-1 break-words text-sm text-slate-700">{job.erp_reason || "No reason was recorded."}</p>
          <p className="mt-2 text-sm text-slate-500">There is no value to correct here. If the cause is gone, submit it again.</p>
        </div>
      )}

      <div className="space-y-3">
        {boxes.map((b) => {
          const c = choices[b.key];
          const v = valueOf(b);
          const saved = isFixed(b.item, byId);
          const id = `fix-${b.key}`;
          const cls = "mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-brand-600 focus:outline-none focus:ring-2 focus:ring-brand-100";
          const set = (x: string) => setTyped((t) => ({ ...t, [b.key]: x }));
          return (
            <section key={b.key} className="rounded-xl border border-slate-200 bg-white p-4">
              <label htmlFor={id} className="block text-sm font-semibold text-slate-900">{b.item.display}</label>
              <p className="text-xs text-slate-500">
                {[b.item.where, b.fvs.length > 1 ? `one value for all ${b.fvs.length} places` : ""].filter(Boolean).join(" · ")}
              </p>
              <p className="mt-1 text-sm text-slate-700">
                {b.item.needs || b.item.rules.join(". ")}
                {b.item.example && <span className="text-slate-500"> For example {b.item.example}</span>}
              </p>
              {c?.only && c.list.length <= PLAIN_SELECT_MAX ? (
                <select id={id} value={v} disabled={!!busy} onChange={(e) => set(e.target.value)} className={cls}>
                  {!c.list.some((o) => o.value === v) && <option value={v}>{v ? `${v} (not accepted)` : "Choose"}</option>}
                  {c.list.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </select>
              ) : (
                <>
                  <input id={id} value={v} disabled={!!busy} onChange={(e) => set(e.target.value)} autoComplete="off"
                    list={c ? `${id}-list` : undefined} placeholder={c ? "Type to search the list" : "Type the correct value"} className={cls} />
                  {c && <datalist id={`${id}-list`}>{c.list.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</datalist>}
                </>
              )}
              <div className="mt-1.5 flex flex-wrap items-center gap-3 text-xs">
                {b.item.suggest && v !== b.item.suggest && (
                  <button type="button" disabled={!!busy} onClick={() => set(b.item.suggest)} className="font-semibold text-brand-700 underline">
                    Use {b.item.suggest}
                  </button>
                )}
                {v.trim() !== b.value.trim() ? <span className="font-medium text-emerald-700">Changed</span>
                  : saved ? <span className="font-medium text-emerald-700">Corrected already</span>
                    : <span className="text-slate-500">{!b.value ? "Empty now" : b.item.sent.some((s) => s) ? `The ERP refused "${b.item.sent.filter(Boolean).join('", "')}"` : "It was sent empty"}</span>}
              </div>
            </section>
          );
        })}
        {noBox.map((i, k) => (
          <section key={k} className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
            <p className="font-semibold">{i.display}{i.where ? ` (${i.where})` : ""}</p>
            <p className="mt-0.5">{i.needs || i.rules.join(". ")}</p>
            <p className="mt-1">{i.fixable || i.support_action === "excel" ? <>Correct it on the full job: {fullJob}.</> : `${i.support_reason ?? ""} Please contact Cargora support.`}</p>
          </section>
        ))}
      </div>

      <section className="mt-4 rounded-xl border border-slate-200 bg-white p-4 text-sm">
        <h2 className="font-semibold text-slate-900">Documents</h2>
        {files.length === 0 && <p className="mt-1 text-slate-500">No files on this job.</p>}
        <ul className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
          {files.map((d) => (
            <li key={d.id}>
              <button type="button" onClick={() => void openDocument(d.id, d.original_name || d.name)} title={d.original_name ?? undefined}
                className="font-medium text-brand-700 underline">{d.name}{files.filter((x) => x.name === d.name).length > 1 ? ` ${d.file_index + 1}` : ""}</button>
            </li>
          ))}
        </ul>
        <p className="mt-3 border-t border-slate-100 pt-3">{fullJob}</p>
      </section>
    </Shell>
  );
}

function Shell({ job, footer, children }: { job?: JobDetail; footer?: React.ReactNode; children: React.ReactNode }) {
  const customer = job ? [jobValue(job, "ERP Consignee Name") || jobValue(job, "Consignee") || jobValue(job, "Exporter"), job.group_name].filter(Boolean).join(" · ") : "";
  return (
    <div className="flex min-h-svh flex-col bg-slate-50">
      <main className="mx-auto w-full max-w-xl flex-1 p-4">
        {job && (
          <div className="mb-3">
            <h1 className="text-lg font-bold text-slate-900">{job.reference}</h1>
            {customer && <p className="break-words text-sm text-slate-600">{customer}</p>}
          </div>
        )}
        {children}
      </main>
      {footer && <div className="sticky bottom-0 border-t border-slate-200 bg-white"><div className="mx-auto w-full max-w-xl p-4">{footer}</div></div>}
    </div>
  );
}
