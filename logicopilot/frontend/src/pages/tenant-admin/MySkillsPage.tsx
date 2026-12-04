import { useEffect, useMemo, useState } from "react";

import { AppShell } from "../../components/AppShell";
import * as api from "../../api/mySkills";
import type { MySkill, MySkills } from "../../api/mySkills";
import { apiError } from "../../api/onboardingTemplate";
import { TestPanel } from "../skills/SkillStudio";
import { formatDateTime } from "../../utils/dateTime";

/** Tenant Admin > Skills: the customer checks, tests, approves and switches on its own skills.
 *  Shown only once the Cargora team has allowed it (backend app/api/v1/my_skills.py). */

const btn = "rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800";
const btnPrimary = "rounded-lg bg-violet-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-violet-700 disabled:opacity-50";
const box = "rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900";

type Tab = "check" | "working" | "retired";
const TABS: { key: Tab; label: string; help: string }[] = [
  { key: "check", label: "To check", help: "New skills, and skills that paused themselves. Test each one on your jobs, then approve it or say it is not right." },
  { key: "working", label: "Approved", help: "Approved skills. While \"Use approved skills\" is on, they set their value in the ERP Excel of new jobs." },
  { key: "retired", label: "Not used", help: "Skills you said are not right. Restore one to check it again." },
];
const tabOf = (r: MySkill): Tab => (r.status === "approved" ? "working" : r.status === "retired" ? "retired" : "check");

function Switch({ on, busy, onClick, label }: { on: boolean; busy?: boolean; onClick: () => void; label: string }) {
  return (
    <button type="button" disabled={busy} onClick={onClick} className="flex items-center gap-2 text-sm font-semibold disabled:opacity-50">
      <span className={`relative inline-flex h-6 w-11 shrink-0 rounded-full transition ${on ? "bg-emerald-500" : "bg-slate-300 dark:bg-slate-600"}`}>
        <span className={`absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition ${on ? "left-5" : "left-0.5"}`} />
      </span>
      <span className={on ? "text-emerald-700 dark:text-emerald-300" : "text-slate-500"}>{label}</span>
    </button>
  );
}

export function MySkillsPage() {
  const [data, setData] = useState<MySkills | null>(null);
  const [error, setError] = useState("");
  const [tab, setTab] = useState<Tab>("check");
  const [busy, setBusy] = useState<string | null>(null);
  const [shown, setShown] = useState<string | null>(null);      // the skill showing its test result / evidence

  const load = () => api.getMySkills().then(setData).catch((e) => setError(apiError(e, "Could not load the skills.")));
  useEffect(() => { void load(); }, []);

  const rules = useMemo(() => data?.rules || [], [data]);
  const count = (t: Tab) => rules.filter((r) => tabOf(r) === t).length;
  const list = rules.filter((r) => tabOf(r) === tab);
  const replace = (r: MySkill) => setData((d) => d && { ...d, rules: (d.rules || []).map((x) => (x.id === r.id ? r : x)) });

  const act = async (key: string, fn: () => Promise<void>, fail: string) => {
    setBusy(key); setError("");
    try { await fn(); } catch (e) { setError(apiError(e, fail)); } finally { setBusy(null); }
  };
  const test = (r: MySkill) => act(`test:${r.id}`, async () => { const out = await api.testMySkill(r.id); replace(out.rule); setShown(r.id); }, "Could not test the skill.");
  const status = (r: MySkill, s: "approved" | "draft" | "retired") => act(`status:${r.id}`, async () => replace(await api.setMySkillStatus(r.id, s)), "Could not change the skill.");
  const active = (r: MySkill) => act(`active:${r.id}`, async () => { const out = await api.setMySkillActive(r.id, !r.active); replace({ ...r, active: out.active }); }, "Could not switch the skill.");
  const notForSkills = (r: MySkill) => {
    const field = r.job_field_display || r.job_field;
    if (!window.confirm(`"${field}" is never a skill?\n\nUse this for a value that belongs to one shipment and is filled later (for example IGM Date or IGM No from tracking). Cargora will not suggest a skill for "${field}" again, and its skills waiting to be checked are set aside.`)) return;
    void act(`skip:${r.id}`, async () => { await api.myNotForSkills(r.id, "marked by the customer"); await load(); }, "Could not mark the field.");
  };
  const apply = (kind: "created" | "learned") => {
    const on = !data?.apply?.[kind];
    const what = kind === "learned" ? "skills Cargora learned" : "skills your team taught";
    if (on && !window.confirm(`Use approved ${what} on new jobs?\n\nThey set their value in the ERP Excel when it is made. The job itself keeps what was read, and a value your operator corrected always wins. A skill that keeps disagreeing with your final ERP data stops itself.`)) return;
    void act(`apply:${kind}`, async () => { const out = await api.setMyApply(kind, on); setData((d) => d && { ...d, apply: out }); }, "Could not change the switch.");
  };

  return (
    <AppShell title="Skills" subtitle="What Cargora has learned about how your team works. Check each skill, test it on your own jobs, approve it, and switch it on.">
      <div className="grid max-w-5xl gap-4">
        {error && <p className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">{error}</p>}
        {data === null ? <p className="text-sm text-slate-400">Loading…</p> : !data.allowed ? (
          <div className={box}><p className="text-sm text-slate-600 dark:text-slate-300">Skills are not switched on for your company yet. Ask the Cargora team.</p></div>
        ) : (
          <>
            <div className={box}>
              <ol className="grid gap-2 text-sm sm:grid-cols-4">
                {[["1", "See", "Read the skill in plain words, and the jobs it was learned from."], ["2", "Test", "Run it on your recent jobs. Nothing is changed."],
                  ["3", "Approve", "If it is right, approve it. If not, say so."], ["4", "Switch on", "Approved skills fill new jobs. Cargora keeps checking them."]].map(([n, h, t]) => (
                  <li key={n} className="flex gap-2"><span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-violet-100 text-xs font-bold text-violet-700 dark:bg-violet-500/15 dark:text-violet-300">{n}</span>
                    <span><b className="text-slate-800 dark:text-slate-100">{h}</b><span className="block text-xs text-slate-500">{t}</span></span></li>
                ))}
              </ol>
            </div>

            <div className={`${box} grid gap-3 sm:grid-cols-2`}>
              {(["learned", "created"] as const).map((k) => (
                <div key={k} className="flex items-start justify-between gap-3">
                  <div>
                    <p className="font-semibold text-slate-900 dark:text-slate-50">Use approved {k === "learned" ? "skills Cargora learned" : "skills your team taught"}</p>
                    <p className="text-xs text-slate-500">{data.apply?.[k] ? "On: they fill new jobs' ERP Excel." : "Off: they are only checked against your final ERP data."}</p>
                  </div>
                  <Switch on={!!data.apply?.[k]} busy={busy === `apply:${k}`} onClick={() => apply(k)} label={data.apply?.[k] ? "On" : "Off"} />
                </div>
              ))}
              <p className="text-xs text-slate-400 sm:col-span-2">A skill right on fewer than {Math.round((data.watch?.min_accuracy || 0.8) * 100)}% of its last {data.watch?.last || 10} jobs stops itself and comes back to "To check".</p>
            </div>

            <div className="flex flex-wrap gap-2 border-b border-slate-200 dark:border-slate-800">
              {TABS.map((t) => (
                <button key={t.key} type="button" onClick={() => setTab(t.key)}
                  className={`-mb-px rounded-t-lg border px-4 py-2 text-sm font-semibold ${tab === t.key ? "border-slate-200 border-b-white bg-white text-violet-700 dark:border-slate-800 dark:border-b-slate-900 dark:bg-slate-900 dark:text-violet-300" : "border-transparent text-slate-500 hover:text-slate-700"}`}>
                  {t.label} <span className="ml-1 rounded-full bg-slate-100 px-1.5 text-xs text-slate-600 dark:bg-slate-800 dark:text-slate-300">{count(t.key)}</span>
                </button>
              ))}
            </div>
            <p className="-mt-2 text-xs text-slate-500">{TABS.find((t) => t.key === tab)?.help}</p>

            {list.length === 0 ? <p className="text-sm text-slate-400">{tab === "check" ? "Nothing to check right now." : "None yet."}</p> : list.map((r, i) => (
              <SkillCard key={r.id} n={i + 1} r={r} busy={busy} shown={shown === r.id} onShow={() => setShown(shown === r.id ? null : r.id)}
                onTest={() => test(r)} onStatus={(s) => status(r, s)} onActive={() => active(r)} onNotForSkills={() => notForSkills(r)} />
            ))}
          </>
        )}
      </div>
    </AppShell>
  );
}

function SkillCard({ n, r, busy, shown, onShow, onTest, onStatus, onActive, onNotForSkills }: {
  n: number; r: MySkill; busy: string | null; shown: boolean; onShow: () => void; onTest: () => void;
  onStatus: (s: "approved" | "draft" | "retired") => void; onActive: () => void; onNotForSkills: () => void;
}) {
  const learned = r.origin === "learned";
  const u = r.use;
  const checked = (u?.right || 0) + (u?.wrong || 0);
  const tested = !!r.tested_at;
  return (
    <article className={`${box} border-l-4 ${learned ? "border-l-fuchsia-400" : "border-l-violet-400"}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-semibold text-slate-400">#{n}</span>
        <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${learned ? "bg-fuchsia-100 text-fuchsia-800 dark:bg-fuchsia-500/15 dark:text-fuchsia-200" : "bg-violet-100 text-violet-800 dark:bg-violet-500/15 dark:text-violet-200"}`}>
          {!r.own ? "Cargora - every customer" : learned ? "Cargora learned" : "Taught by your team"}</span>
        {r.status === "paused" && <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-800">Paused itself</span>}
        <h3 className="font-semibold text-slate-900 dark:text-slate-50">{r.title || r.plain.slice(0, 80)}</h3>
        {r.status === "approved" && r.own && (
          <span className="ml-auto"><Switch on={r.active} busy={busy === `active:${r.id}`} onClick={onActive} label={r.active ? "Active" : "Off"} /></span>
        )}
      </div>
      {r.plain && <p className="mt-2 text-sm text-slate-700 dark:text-slate-200">{r.plain}</p>}
      <p className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600 dark:text-slate-300">
        {r.job_field_display && <span>Field: <b>{r.job_field_display}</b></span>}
        {r.then?.value != null && r.then.value !== "" && <span>Value: <b className="font-mono">{String(r.then.value)}</b></span>}
        {r.party_name && <span>Importer: <b>{r.party_name}</b></span>}
        {r.stream && <span>Stream: <b>{r.stream}</b></span>}
        {checked > 0 && <span>Your final ERP data: <b className="text-emerald-700 dark:text-emerald-300">right {u?.right}</b> · <b className="text-rose-700 dark:text-rose-300">wrong {u?.wrong}</b>{u?.applied ? ` · filled ${u.applied} job${u.applied === 1 ? "" : "s"}` : ""}</span>}
        {r.approved_by_name && r.status === "approved" && <span className="text-slate-400">Approved by {r.approved_by_name}</span>}
        {r.tested_at && <span className="text-slate-400">Tested {formatDateTime(r.tested_at)}</span>}
      </p>

      {r.own && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          {(r.note || r.test_result) && <button type="button" className="text-xs font-semibold text-violet-600 hover:underline" onClick={onShow}>
            {shown ? "Hide details" : r.test_result ? "Show the test and where it was learned" : "Where it was learned"}</button>}
          <span className="ml-auto flex flex-wrap gap-2">
            {r.status !== "retired" && r.testable && (
              <button type="button" className={tested ? btn : btnPrimary} disabled={busy === `test:${r.id}`} onClick={onTest}>
                {busy === `test:${r.id}` ? "Testing…" : tested ? "Test again" : "Test on my jobs"}</button>
            )}
            {r.status !== "approved" && r.status !== "retired" && (
              <button type="button" className={tested || !r.testable ? btnPrimary : btn} disabled={(r.testable && !tested) || busy === `status:${r.id}`}
                title={r.testable && !tested ? "Test it first" : undefined} onClick={() => onStatus("approved")}>Approve</button>
            )}
            {r.status === "approved" && <button type="button" className={btn} onClick={() => onStatus("draft")}>Check again</button>}
            {r.status !== "retired" ? <button type="button" className={btn} onClick={() => onStatus("retired")}>Not right</button>
              : <button type="button" className={btn} onClick={() => onStatus("draft")}>Restore</button>}
            {learned && r.job_field && r.status !== "retired" && (
              <button type="button" className={btn} title="This field's value belongs to one shipment (e.g. filled from tracking): never a skill" onClick={onNotForSkills}>Never a skill</button>
            )}
          </span>
        </div>
      )}
      {!r.own && <p className="mt-2 text-xs text-slate-400">A general skill set by the Cargora team for every customer. Its numbers above are from your jobs.</p>}
      {shown && r.test_result && <TestPanel res={r.test_result} />}
      {shown && r.note && (
        <div className="mt-3 rounded-lg bg-slate-50 p-3 text-sm dark:bg-slate-800/60">
          <p className="mb-1 text-xs font-semibold text-slate-500">{r.note.source === "erp" ? "Learned from these changes in your ERP" : "What was said"}</p>
          <p className="whitespace-pre-line text-slate-700 dark:text-slate-200">{r.note.transcript}</p>
        </div>
      )}
    </article>
  );
}
