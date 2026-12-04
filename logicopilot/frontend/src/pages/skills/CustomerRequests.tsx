import { useEffect, useState } from "react";

import * as api from "../../api/mySkills";
import type { SkillRequest } from "../../api/mySkills";
import { apiError } from "../../api/onboardingTemplate";
import { formatDateTime } from "../../utils/dateTime";

/** Skill Studio > Customer requests: the SaaS Admin's final word on every customer request
 *  (My Skills, app/api/v1/my_skills.py): a skill to approve, applying on / off, a stop to review,
 *  switch a skill on again, a field that is never a skill. */

const btn = "rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800";
const btnPrimary = "rounded-lg bg-violet-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-violet-700 disabled:opacity-50";

/** What yes / no do, per kind - shown on the buttons so the decision is never a guess. */
function choices(q: SkillRequest): { yes: string; no: string; what: string } {
  switch (q.kind) {
    case "approve": return { what: "Approve this skill", yes: "Approve - it goes live", no: "Not yet - back to draft" };
    case "apply": return q.detail.enabled
      ? { what: `Switch ON ${q.detail.kind === "learned" ? "Cargora-learned" : "taught"} skills for ${q.customer}`, yes: "Switch on", no: "Keep off" }
      : { what: `${q.customer} switched OFF ${q.detail.kind === "learned" ? "Cargora-learned" : "taught"} skills (already off)`, yes: "Keep off", no: "Switch on again" };
    case "stop": return { what: "The customer stopped this skill (already stopped)", yes: "Keep stopped", no: "Switch on again" };
    case "resume": return { what: "Switch this stopped skill on again", yes: "Switch on", no: "Keep stopped" };
    case "skip_field": return { what: `Never a skill: "${q.detail.field || ""}" for ${q.customer}`, yes: "Never a skill", no: "No" };
    default: return { what: q.kind_text, yes: "Yes", no: "No" };
  }
}

export function CustomerRequests({ onChanged }: { onChanged: () => void }) {
  const [status, setStatus] = useState<"pending" | "all">("pending");
  const [data, setData] = useState<{ requests: SkillRequest[]; waiting: number } | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const load = () => api.getSkillRequests(status).then(setData).catch((e) => setError(apiError(e, "Could not load the requests.")));
  useEffect(() => { setData(null); void load(); }, [status]);   // eslint-disable-line react-hooks/exhaustive-deps

  const decide = async (q: SkillRequest, approve: boolean) => {
    const c = choices(q);
    const answer = window.prompt(`${c.what}\n\nYour answer: ${approve ? c.yes : c.no}\n\nA note for the customer (optional):`, "");
    if (answer === null) return;
    setBusy(q.id); setError("");
    try { await api.decideSkillRequest(q.id, approve, answer); await load(); onChanged(); }
    catch (e) { setError(apiError(e, "Could not save the decision.")); } finally { setBusy(null); }
  };

  return (
    <section className="grid gap-4">
      <div className="flex flex-wrap items-end gap-3">
        <div>
          <h2 className="text-2xl font-bold text-slate-900 dark:text-slate-50">Customer requests</h2>
          <p className="mt-1 max-w-3xl text-sm text-slate-500">What customers asked from their Skills page. Nothing a customer does goes live without your yes here.
            A stop (a skill, or applying off) has already taken effect - you decide whether it stays.</p>
        </div>
        <div className="ml-auto flex gap-1 rounded-lg bg-slate-100 p-1 text-sm dark:bg-slate-800">
          {(["pending", "all"] as const).map((s) => (
            <button key={s} type="button" onClick={() => setStatus(s)}
              className={`rounded-md px-3 py-1 font-semibold ${status === s ? "bg-white text-violet-700 shadow dark:bg-slate-900" : "text-slate-500"}`}>
              {s === "pending" ? `Waiting${data && status === "pending" ? ` (${data.waiting})` : ""}` : "All"}</button>
          ))}
        </div>
      </div>
      {error && <p className="text-sm text-rose-600">{error}</p>}
      {data === null ? <p className="text-sm text-slate-400">Loading…</p> : data.requests.length === 0 ? (
        <p className="text-sm text-slate-400">{status === "pending" ? "Nothing is waiting." : "No requests yet."}</p>
      ) : data.requests.map((q, i) => {
        const c = choices(q);
        const r = q.rule;
        const tr = r?.test_result;
        const u = r?.use;
        return (
          <article key={q.id} className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-semibold text-slate-400">#{i + 1}</span>
              <span className="rounded-full bg-violet-100 px-2 py-0.5 text-xs font-semibold text-violet-800 dark:bg-violet-500/15 dark:text-violet-200">{q.customer}</span>
              <h3 className="font-semibold text-slate-900 dark:text-slate-50">{c.what}</h3>
              {q.status !== "pending" && <span className="ml-auto text-xs text-slate-500">{q.status} by {q.decided_by}{q.decided_at ? `, ${formatDateTime(q.decided_at)}` : ""}</span>}
            </div>
            <p className="mt-1 text-xs text-slate-500">Asked by {q.requested_by} ({q.requested_role.replace("_", " ")}){q.at ? `, ${formatDateTime(q.at)}` : ""}
              {q.company_by && q.company_by !== q.requested_by ? ` · sent on by ${q.company_by}` : ""}</p>
            {q.note && <p className="mt-1 text-sm text-slate-700 dark:text-slate-200">“{q.note}”</p>}
            {r && (
              <div className="mt-3 rounded-lg bg-slate-50 p-3 text-sm dark:bg-slate-800/60">
                <p className="font-semibold text-slate-800 dark:text-slate-100">{r.title}</p>
                {r.plain && r.plain !== r.title && <p className="text-slate-600 dark:text-slate-300">{r.plain}</p>}
                <p className="mt-1 flex flex-wrap gap-x-4 text-xs text-slate-600 dark:text-slate-300">
                  {r.template_name && <span>Template: <b>{r.template_name}</b></span>}
                  {r.job_field_display && <span>Field: <b>{r.job_field_display}</b></span>}
                  {r.then?.value != null && <span>Value: <b className="font-mono">{String(r.then.value)}</b></span>}
                  <span>Importer: <b>{r.party_name || "all"}</b></span>
                  <span>Status: <b>{r.status}</b>{!r.active && " (off)"}</span>
                  <span>{r.origin === "learned" ? "Cargora learned" : `Taught by ${r.taught_by_name}`}</span>
                </p>
                {tr && tr.testable && <p className="mt-1 text-xs text-slate-600 dark:text-slate-300">Test: {tr.matched} jobs compared ·
                  <span className="text-emerald-700"> {tr.agrees} agree</span> · <span className="text-rose-700">{tr.differs} differ</span> · <span className="text-sky-700">{tr.fills} would fill</span></p>}
                {u && (u.right || u.wrong) ? <p className="text-xs text-slate-600 dark:text-slate-300">ERP final data: right {u.right} · wrong {u.wrong}{u.applied ? ` · applied ${u.applied}` : ""}</p> : null}
              </div>
            )}
            {q.answer && <p className="mt-2 text-xs text-slate-500">Answer: {q.answer}</p>}
            {q.status === "pending" && (
              <div className="mt-3 flex justify-end gap-2">
                <button type="button" className={btn} disabled={busy === q.id} onClick={() => decide(q, false)}>{c.no}</button>
                <button type="button" className={btnPrimary} disabled={busy === q.id} onClick={() => decide(q, true)}>{c.yes}</button>
              </div>
            )}
          </article>
        );
      })}
    </section>
  );
}
