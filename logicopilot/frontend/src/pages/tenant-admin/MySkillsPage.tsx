import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useLocation, useNavigate } from "react-router-dom";

import { useAuth } from "../../auth/useAuth";
import * as api from "../../api/mySkills";
import type { MySkill, MySkills, SkillCardDraft, SkillForm, SkillRequest } from "../../api/mySkills";
import { apiError } from "../../api/onboardingTemplate";
import { ProposalBox } from "../skills/ProposalBox";
import { MicGlyph, TestPanel } from "../skills/SkillStudio";
import { formatDateTime } from "../../utils/dateTime";
import { indianUtterance } from "../../utils/indianVoice";

/** Skills (My Skills): the company's own skills. Operators / GK2 create and send to the Tenant Admin;
 *  the Tenant Admin sends on to Cargora; the Cargora team gives every final approval. A Manager reads.
 *  Shown only once the Cargora team has switched it on (backend app/api/v1/my_skills.py). */

const btn = "rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800";
const btnPrimary = "rounded-lg bg-violet-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-violet-700 disabled:opacity-50";
const btnDanger = "rounded-lg border border-rose-200 bg-white px-3 py-1.5 text-sm font-semibold text-rose-700 hover:bg-rose-50 disabled:opacity-50 dark:border-rose-500/40 dark:bg-slate-900 dark:text-rose-300";
const box = "rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900";
const input = "w-full rounded-lg border border-slate-200 px-3 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-800";

type Tab = "todo" | "waiting" | "live" | "retired" | "requests";
/** The customer's Skills studio (2026-12-05): its own tab and its own menu, like Skill Studio -
 *  /my-skills/<view>. "overview" = how it works + numbers; "use" = applying skills on new jobs. */
type View = "overview" | Tab | "use";
const VIEW_KEYS = new Set<string>(["overview", "todo", "waiting", "live", "retired", "requests", "use"]);
const tabOf = (r: MySkill): Exclude<Tab, "requests"> =>
  r.status === "approved" ? "live" : r.status === "retired" ? "retired" : r.waiting?.kind === "approve" ? "waiting" : "todo";
const STATUS_TEXT: Record<SkillRequest["status"], [string, string]> = {
  pending: ["Waiting", "bg-amber-100 text-amber-800"], approved: ["Yes", "bg-emerald-100 text-emerald-800"],
  rejected: ["No", "bg-rose-100 text-rose-800"], withdrawn: ["Taken back", "bg-slate-100 text-slate-600"],
};

/** The customer's Skills studio frame: its own tab, a menu like Skill Studio's, and a way back to Cargora. */
function SkillsShell({ view, onGo, menu, title, subtitle, role, badge, news, onNew, children }: {
  view: View; onGo: (v: View) => void; menu: { group: string; items: [View, string, string][] }[]; title: string; subtitle: string;
  role: string; badge: (v: View) => number; news: number; onNew?: () => void; children: ReactNode;
}) {
  const { user } = useAuth();
  return (
    <div className="flex h-svh overflow-hidden bg-slate-50 dark:bg-slate-950">
      <aside className="flex w-64 shrink-0 flex-col bg-[#1d1433] text-white">
        <button type="button" onClick={() => onGo("overview")} className="flex items-center gap-3 px-5 py-5 text-left">
          <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-violet-500 to-fuchsia-600"><MicGlyph className="h-5 w-5" /></span>
          <span className="leading-tight"><span className="block font-semibold">Cargora</span><span className="text-xs text-violet-200/70">Skills</span></span>
        </button>
        <nav className="flex-1 space-y-4 overflow-y-auto px-3 pb-4">
          {onNew && <button type="button" onClick={onNew} className="flex w-full items-center justify-center gap-2 rounded-lg bg-violet-600 px-3 py-2 text-sm font-semibold hover:bg-violet-500">
            <MicGlyph className="h-4 w-4" />New skill</button>}
          {menu.map((g) => (
            <div key={g.group || "top"} className="space-y-1">
              {g.group && <p className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-wider text-violet-200/50">{g.group}</p>}
              {g.items.map(([v, label, icon]) => {
                const n = badge(v);
                return (
                  <button key={v} type="button" onClick={() => onGo(v)}
                    className={`flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-sm font-medium ${view === v ? "bg-violet-600 text-white" : "text-violet-100 hover:bg-white/5"}`}>
                    <span className="w-5 text-center" aria-hidden>{icon}</span>
                    <span className="flex-1">{label}</span>
                    {v === "requests" && news > 0 && <span className="rounded-full bg-fuchsia-500 px-1.5 text-xs font-semibold" title="New decisions">{news} new</span>}
                    {n > 0 && <span className={`rounded-full px-1.5 text-xs tabular-nums ${v === "todo" ? "bg-amber-400 font-semibold text-amber-950" : "text-violet-200/70"}`}>{n}</span>}
                  </button>
                );
              })}
            </div>
          ))}
        </nav>
        <div className="border-t border-white/10 px-5 py-4 text-xs text-violet-200/70">
          <p className="truncate font-medium text-slate-100">{user?.full_name || user?.email}</p>
          <p>{role.replace("_", " ").replace(/\b\w/g, (c) => c.toUpperCase()) || "—"}</p>
          <a href="/" className="mt-2 inline-block font-semibold text-violet-200 hover:text-white">← Back to Cargora</a>
        </div>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col overflow-y-auto">
        <header className="sticky top-0 z-20 flex items-center gap-4 border-b border-slate-200 bg-white/90 px-8 py-4 backdrop-blur dark:border-slate-800 dark:bg-slate-900/90">
          <MicGlyph className="h-7 w-7 text-violet-600 dark:text-violet-400" />
          <div className="min-w-0">
            <h1 className="text-lg font-bold text-slate-900 dark:text-slate-50">{title}</h1>
            <p className="text-xs text-slate-500">{subtitle}</p>
          </div>
          <a href="/" className="ml-auto hidden text-xs font-semibold text-slate-500 hover:text-violet-600 md:block">Cargora app ↗</a>
        </header>
        <main className="mx-auto w-full max-w-6xl p-8">{children}</main>
      </div>
    </div>
  );
}

function Switch({ on, label }: { on: boolean; label: string }) {
  return (
    <span className="flex items-center gap-2 text-sm font-semibold">
      <span className={`relative inline-flex h-6 w-11 shrink-0 rounded-full ${on ? "bg-emerald-500" : "bg-slate-300 dark:bg-slate-600"}`}>
        <span className={`absolute top-0.5 h-5 w-5 rounded-full bg-white shadow ${on ? "left-5" : "left-0.5"}`} />
      </span>
      <span className={on ? "text-emerald-700 dark:text-emerald-300" : "text-slate-500"}>{label}</span>
    </span>
  );
}

const ask = (q: string) => window.prompt(q, "");   // null = cancelled

/** Read a skill aloud (the browser's own voice, Indian English). */
function useListen() {
  const [speaking, setSpeaking] = useState<string | null>(null);
  useEffect(() => () => { window.speechSynthesis?.cancel(); }, []);
  const listen = (r: MySkill) => {
    const synth = window.speechSynthesis;
    if (!synth) return;
    synth.cancel();
    if (speaking === r.id) { setSpeaking(null); return; }
    const said = r.simple ? [r.simple.title, r.simple.what, r.simple.why, r.simple.evidence] : [r.title, r.plain !== r.title ? r.plain : ""];
    const u = indianUtterance(said.filter(Boolean).join(". "));     // an Indian English woman's voice
    u.onend = u.onerror = () => setSpeaking((x) => (x === r.id ? null : x));
    setSpeaking(r.id);
    synth.speak(u);
  };
  return { speaking, listen, supported: typeof window !== "undefined" && "speechSynthesis" in window };
}

export function MySkillsPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const seg = location.pathname.replace(/^\/my-skills\/?/, "").split("/")[0];
  const view: View = VIEW_KEYS.has(seg) ? (seg as View) : "overview";
  const setTab = (v: View) => navigate(v === "overview" ? "/my-skills" : `/my-skills/${v}`);
  const tab = view;
  const [data, setData] = useState<MySkills | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [shown, setShown] = useState<string | null>(null);
  const [editing, setEditing] = useState<MySkill | "new" | null>(null);
  const { speaking, listen, supported } = useListen();

  const load = () => api.getMySkills().then(setData).catch((e) => setError(apiError(e, "Could not load the skills.")));
  useEffect(() => { void load(); }, []);
  // Opening Requests = the new decisions are seen (the menu count goes down).
  useEffect(() => {
    if (tab !== "requests" || !data?.news) return;
    api.markRequestsSeen().then(() => setData((d) => d && { ...d, news: 0 })).catch(() => undefined);
  }, [tab, data?.news]);

  const role = data?.role || "";
  const head = role === "tenant_admin";
  const maker = head || role === "operator" || role === "gk2";
  const rules = useMemo(() => data?.rules || [], [data]);
  const requests = useMemo(() => data?.requests || [], [data]);
  const teamWaiting = requests.filter((q) => q.status === "pending" && q.stage === "company");
  const list = tab === "requests" || tab === "overview" || tab === "use" ? [] : rules.filter((r) => tabOf(r) === tab);
  const count = (t: Tab) => (t === "requests" ? requests.filter((q) => q.status === "pending").length : rules.filter((r) => tabOf(r) === t).length);

  const run = async (key: string, fn: () => Promise<unknown>, fail: string) => {
    setBusy(key); setError("");
    try { await fn(); await load(); } catch (e) { setError(apiError(e, fail)); } finally { setBusy(null); }
  };
  const test = (r: MySkill) => run(`test:${r.id}`, async () => { await api.testMySkill(r.id); setShown(r.id); }, "Could not test the skill.");
  const submit = (r: MySkill) => {
    const note = ask(head ? "Send this skill to the Cargora team for approval.\n\nWhy is it right? (optional)" : "Send this skill to your Tenant Admin.\n\nWhy is it right? (optional)");
    if (note !== null) void run(`submit:${r.id}`, () => api.submitMySkill(r.id, note), "Could not send the skill.");
  };
  const retire = (r: MySkill) => {
    if (window.confirm(`Set "${r.title}" aside as not right?\n\nIt never ran on a job, so nothing changes on your jobs.`))
      void run(`retire:${r.id}`, () => api.retireMySkill(r.id), "Could not set the skill aside.");
  };
  const stop = (r: MySkill) => {
    const note = ask(`Stop "${r.title}" now?\n\nIt stops filling new jobs at once. The Cargora team reviews the stop.\n\nWhat is wrong? (optional)`);
    if (note !== null) void run(`stop:${r.id}`, () => api.stopMySkill(r.id, note), "Could not stop the skill.");
  };
  const resume = (r: MySkill) => {
    const note = ask(`Ask the Cargora team to switch "${r.title}" on again?\n\nWhy? (optional)`);
    if (note !== null) void run(`resume:${r.id}`, () => api.resumeMySkill(r.id, note), "Could not send the request.");
  };
  const never = (r: MySkill) => {
    const field = r.job_field_display || r.job_field;
    const note = ask(`Ask that "${field}" is never a skill?\n\nFor a value that belongs to one shipment and is filled later (e.g. IGM Date / IGM No from tracking). The Cargora team decides.\n\nWhy? (optional)`);
    if (note !== null) void run(`never:${r.id}`, () => api.neverASkill(r.id, note), "Could not send the request.");
  };
  const apply = (kind: "created" | "learned") => {
    const on = !!data?.apply?.[kind];
    const what = kind === "learned" ? "skills Cargora learned" : "skills your team taught";
    if (on) {
      const note = ask(`Stop using ${what} on new jobs?\n\nThis takes effect now. The Cargora team reviews it.\n\nWhy? (optional)`);
      if (note !== null) void run(`apply:${kind}`, () => api.setMyApply(kind, false, note), "Could not change it.");
    } else {
      const note = ask(`Ask the Cargora team to use approved ${what} on new jobs?\n\nThey set their value in the ERP Excel. The job keeps what was read, and a value your operator corrected always wins.\n\nAnything to add? (optional)`);
      if (note !== null) void run(`apply:${kind}`, () => api.setMyApply(kind, true, note), "Could not send the request.");
    }
  };
  const forward = (q: SkillRequest) => {
    const note = ask(`Send "${q.rule_title}" from ${q.requested_by} on to the Cargora team?\n\nA note for them? (optional)`);
    if (note !== null) void run(`fwd:${q.id}`, () => api.forwardRequest(q.id, note), "Could not send it on.");
  };
  const sendBack = (q: SkillRequest) => {
    const note = ask(`Send "${q.rule_title}" back to ${q.requested_by}?\n\nWhat should change?`);
    if (note !== null) void run(`back:${q.id}`, () => api.sendBackRequest(q.id, note), "Could not send it back.");
  };
  const withdraw = (q: { id: string }) => {
    if (window.confirm("Take this request back?")) void run(`wd:${q.id}`, () => api.withdrawRequest(q.id), "Could not take it back.");
  };

  const steps = head
    ? [["1", "Create or check", "Write a skill in your words, or check one Cargora learned or your team sent."], ["2", "Test", "Run it on your recent jobs. Nothing is changed."],
       ["3", "Send to Cargora", "The Cargora team approves it. Only then does it go live."], ["4", "Watch", "See how often it is right. Stop it at once if it goes wrong."]]
    : [["1", "Create", "Write a skill in your own words (English or Tamil)."], ["2", "Test", "Run it on your recent jobs. Nothing is changed."],
       ["3", "Send", "Your Tenant Admin checks it and sends it to Cargora."], ["4", "Live", "After Cargora's approval it fills new jobs."]];

  const menu: { group: string; items: [View, string, string][] }[] = [
    { group: "", items: [["overview", "Overview", "🏠"]] },
    { group: "Skills", items: [["todo", "To do", "📝"], ["waiting", "Waiting for approval", "⏳"], ["live", "Live", "✅"], ["retired", "Not used", "🗃"], ["requests", "Requests", "📨"]] },
    { group: "Settings", items: [["use", "Use on new jobs", "⚙️"]] },
  ];
  const titles: Record<View, [string, string]> = {
    overview: ["Overview", "How your team works, as skills Cargora uses on your jobs. Every skill is tested and approved by the Cargora team before it is used."],
    todo: ["To do", "Skills to test and send: new ones, ones Cargora learned from your ERP, and ones that stopped themselves."],
    waiting: ["Waiting for approval", "Sent on - with your Tenant Admin or the Cargora team."],
    live: ["Live", "Approved skills. A skill that goes wrong too often stops itself."],
    retired: ["Not used", "Skills set aside. Nothing here runs on your jobs."],
    requests: ["Requests", "What your team asked and what the Cargora team decided."],
    use: ["Use on new jobs", "Whether approved skills fill your new jobs' ERP Excel."],
  };
  return (
    <SkillsShell view={view} onGo={setTab} menu={menu} title={titles[view][0]} subtitle={titles[view][1]} role={role}
      badge={(v) => (v === "overview" || v === "use" ? 0 : data?.allowed ? count(v) : 0)} news={data?.news || 0}
      onNew={maker && data?.allowed ? () => { setEditing("new"); if (view !== "todo") setTab("todo"); } : undefined}>
      <div className="grid gap-4">
        {error && <p className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">{error}</p>}
        {data === null ? <p className="text-sm text-slate-400">Loading…</p> : !data.allowed ? (
          <div className={box}><p className="text-sm text-slate-600 dark:text-slate-300">Skills are not switched on for your company yet. Ask the Cargora team.</p></div>
        ) : (
          <>
            {view === "overview" && <div className={box}>
              <ol className="grid gap-2 text-sm sm:grid-cols-4">
                {(maker ? steps : [["1", "Skills", "What Cargora uses on your jobs."], ["2", "Numbers", "How often each skill was right."], ["3", "Requests", "What your team asked and what Cargora decided."], ["4", "Read-only", "Your Tenant Admin makes changes."]]).map(([n, h, t]) => (
                  <li key={n} className="flex gap-2"><span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-violet-100 text-xs font-bold text-violet-700 dark:bg-violet-500/15 dark:text-violet-300">{n}</span>
                    <span><b className="text-slate-800 dark:text-slate-100">{h}</b><span className="block text-xs text-slate-500">{t}</span></span></li>
                ))}
              </ol>
            </div>}

            {view === "overview" && <Summary rules={rules} />}

            {(view === "use" || view === "overview") && <div className={`${box} grid gap-3 sm:grid-cols-2`}>
              {(["learned", "created"] as const).map((k) => {
                const on = !!data.apply?.[k];
                const asked = !!data.apply_asked?.[k];
                return (
                  <div key={k} className="flex items-start justify-between gap-3">
                    <div>
                      <p className="font-semibold text-slate-900 dark:text-slate-50">Use approved {k === "learned" ? "skills Cargora learned" : "skills your team taught"}</p>
                      <p className="text-xs text-slate-500">{on ? "On: they fill new jobs' ERP Excel." : asked ? "Asked - waiting for the Cargora team." : "Off: they are only checked against your final ERP data."}</p>
                      {head && <button type="button" className="mt-1 text-xs font-semibold text-violet-600 hover:underline disabled:opacity-50" disabled={busy === `apply:${k}` || (!on && asked)}
                        onClick={() => apply(k)}>{on ? "Stop using them" : asked ? "Asked" : "Ask Cargora to switch on"}</button>}
                    </div>
                    <Switch on={on} label={on ? "On" : asked ? "Asked" : "Off"} />
                  </div>
                );
              })}
              <p className="text-xs text-slate-400 sm:col-span-2">A skill right on fewer than {Math.round((data.watch?.min_accuracy || 0.8) * 100)}% of its last {data.watch?.last || 10} jobs stops itself and comes back to "To do".</p>
            </div>}

            {head && teamWaiting.length > 0 && (view === "overview" || view === "todo" || view === "waiting") && (
              <div className={`${box} border-violet-200 dark:border-violet-500/30`}>
                <h3 className="font-semibold text-slate-900 dark:text-slate-50">From your team ({teamWaiting.length})</h3>
                <div className="mt-2 grid gap-2">
                  {teamWaiting.map((q) => (
                    <div key={q.id} className="flex flex-wrap items-center gap-2 text-sm">
                      <span className="font-semibold text-slate-800 dark:text-slate-100">{q.rule_title}</span>
                      <span className="text-xs text-slate-500">by {q.requested_by}{q.at ? ` · ${formatDateTime(q.at)}` : ""}{q.note ? ` · "${q.note}"` : ""}</span>
                      <span className="ml-auto flex gap-2">
                        <button type="button" className={btn} onClick={() => { setTab("waiting"); setShown(q.rule_id); }}>See</button>
                        <button type="button" className={btnPrimary} disabled={busy === `fwd:${q.id}`} onClick={() => forward(q)}>Send to Cargora</button>
                        <button type="button" className={btn} disabled={busy === `back:${q.id}`} onClick={() => sendBack(q)}>Send back</button>
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {editing && <SkillEditor skill={editing === "new" ? null : editing} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); setTab("todo"); void load(); }} />}

            {view === "overview" || view === "use" ? null
              : tab === "requests" ? <RequestList requests={requests} head={head} onWithdraw={withdraw} />
              : list.length === 0 ? <p className="text-sm text-slate-400">{tab === "todo" ? "Nothing to do right now." : "None."}</p>
              : list.map((r, i) => {
                const myTeamReq = teamWaiting.find((q) => q.rule_id === r.id);
                return (
                  <SkillCard key={r.id} n={i + 1} r={r} head={head} busy={busy} shown={shown === r.id} onShow={() => setShown(shown === r.id ? null : r.id)}
                    onListen={supported ? () => listen(r) : undefined} speaking={speaking === r.id}
                    onProposal={(use) => {
                      if (use && !window.confirm(r.proposal?.action === "retire" ? `Retire "${r.title}"?`
                        : `Use Cargora's fix for "${r.title}"?\n\nThe skill changes and goes back to draft: test it again and send it for approval.`)) return;
                      void run(`proposal:${r.id}`, () => api.decideMyProposal(r.id, use), "Could not save the decision.");
                    }}
                    onTest={() => test(r)} onSubmit={() => submit(r)} onChange={() => setEditing(r)} onRetire={() => retire(r)}
                    onStop={() => stop(r)} onResume={() => resume(r)} onNever={() => never(r)}
                    onWithdraw={r.waiting && r.waiting.kind !== "stop" && (head || r.mine) ? () => withdraw(r.waiting as { id: string }) : undefined}
                    onForward={myTeamReq ? () => forward(myTeamReq) : undefined} onSendBack={myTeamReq ? () => sendBack(myTeamReq) : undefined} />
                );
              })}
          </>
        )}
      </div>
    </SkillsShell>
  );
}

/** The numbers at a glance: what is live, how often it was right against the final ERP data,
 *  how many jobs it filled, and what waits. Only the company's own skills are counted. */
function Summary({ rules }: { rules: MySkill[] }) {
  const own = rules.filter((r) => r.own);
  const approved = own.filter((r) => r.status === "approved");
  const live = approved.filter((r) => r.active && r.customer_applying).length;
  const right = own.reduce((n, r) => n + (r.use?.right || 0), 0);
  const wrong = own.reduce((n, r) => n + (r.use?.wrong || 0), 0);
  const filled = own.reduce((n, r) => n + (r.use?.applied || 0), 0);
  const waiting = own.filter((r) => r.waiting?.kind === "approve").length;
  const todo = own.filter((r) => (r.status === "draft" || r.status === "paused") && !r.waiting).length;
  const pct = right + wrong ? Math.round((right / (right + wrong)) * 100) : null;
  const tiles: { k: string; v: string; sub: string; tone?: string }[] = [
    { k: "Live", v: String(live), sub: `filling new jobs · ${approved.length} approved in all` },
    { k: "Right", v: pct === null ? "—" : `${pct}%`, sub: pct === null ? "not checked yet" : `${right} right · ${wrong} wrong against your final ERP data`,
      tone: pct === null ? "" : pct >= 80 ? "text-emerald-700 dark:text-emerald-300" : "text-rose-700 dark:text-rose-300" },
    { k: "Jobs filled", v: String(filled), sub: "values a skill put in the ERP Excel" },
    { k: "Waiting", v: String(waiting), sub: "for approval" },
    { k: "To do", v: String(todo), sub: "to test and send" },
  ];
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
      {tiles.map((t) => (
        <div key={t.k} className={box}>
          <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">{t.k}</p>
          <p className={`mt-1 text-2xl font-bold tabular-nums text-slate-900 dark:text-slate-50 ${t.tone || ""}`}>{t.v}</p>
          <p className="text-xs text-slate-500">{t.sub}</p>
        </div>
      ))}
    </div>
  );
}

function SkillCard({ n, r, head, busy, shown, onShow, onListen, speaking, onProposal, onTest, onSubmit, onChange, onRetire, onStop, onResume, onNever, onWithdraw, onForward, onSendBack }: {
  n: number; r: MySkill; head: boolean; busy: string | null; shown: boolean; onShow: () => void; onTest: () => void; onSubmit: () => void;
  onListen?: () => void; speaking?: boolean; onProposal: (use: boolean) => void;
  onChange: () => void; onRetire: () => void; onStop: () => void; onResume: () => void; onNever: () => void;
  onWithdraw?: () => void; onForward?: () => void; onSendBack?: () => void;
}) {
  const learned = r.origin === "learned";
  const u = r.use;
  const checked = (u?.right || 0) + (u?.wrong || 0);
  const tested = !!r.tested_at;
  const free = !r.waiting;                         // nothing waits for a decision on it
  const draft = r.status === "draft" || r.status === "paused";
  const w = r.waiting;
  return (
    <article className={`${box} border-l-4 ${learned ? "border-l-fuchsia-400" : "border-l-violet-400"}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-semibold text-slate-400">#{n}</span>
        <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${learned ? "bg-fuchsia-100 text-fuchsia-800 dark:bg-fuchsia-500/15 dark:text-fuchsia-200" : "bg-violet-100 text-violet-800 dark:bg-violet-500/15 dark:text-violet-200"}`}>
          {!r.own ? "Cargora - every customer" : learned ? "Cargora learned" : `Taught by ${r.taught_by_name || "your team"}`}</span>
        {r.status === "paused" && <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-800">Paused itself</span>}
        {r.status === "approved" && !r.active && <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[11px] font-semibold text-rose-800">Stopped</span>}
        {r.status === "approved" && r.active && <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold text-emerald-800">{r.customer_applying ? "Live - filling jobs" : "Approved - checked only"}</span>}
        <h3 className="font-semibold text-slate-900 dark:text-slate-50">{r.simple?.title || r.title || r.plain.slice(0, 80)}</h3>
        {onListen && <button type="button" className="ml-auto rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-semibold text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300"
          onClick={onListen}>{speaking ? "■ Stop" : "▶ Listen"}</button>}
      </div>
      {r.simple ? (
        <div className="mt-2 grid gap-2 text-sm md:grid-cols-2">
          <p className="rounded-lg bg-violet-50/70 px-3 py-2 text-slate-700 dark:bg-violet-500/10 dark:text-slate-200"><b className="block text-violet-900 dark:text-violet-200">What Cargora should do</b>{r.simple.what || r.plain}</p>
          {(r.simple.why || r.simple.evidence) && <p className="rounded-lg bg-sky-50/70 px-3 py-2 text-slate-700 dark:bg-sky-500/10 dark:text-slate-200"><b className="block text-slate-900 dark:text-slate-50">Why is this suggested?</b>
            {r.simple.why}{r.simple.evidence && <b className="ml-1 text-emerald-700 dark:text-emerald-300">✓ {r.simple.evidence}</b>}</p>}
        </div>
      ) : r.plain && r.plain !== r.title && <p className="mt-2 text-sm text-slate-700 dark:text-slate-200">{r.plain}</p>}
      <p className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600 dark:text-slate-300">
        {r.template_name && <span>Template: <b>{r.template_name}</b></span>}
        {r.job_field_display && <span>Field: <b>{r.job_field_display}</b></span>}
        {r.then?.value != null && r.then.value !== "" && <span>Value: <b className="font-mono">{String(r.then.value)}</b></span>}
        <span>Importer: <b>{r.party_name || "all"}</b></span>
        {checked > 0 && <span>Your final ERP data: <b className="text-emerald-700 dark:text-emerald-300">right {u?.right}</b> · <b className="text-rose-700 dark:text-rose-300">wrong {u?.wrong}</b>{u?.applied ? ` · filled ${u.applied} job${u.applied === 1 ? "" : "s"}` : ""}</span>}
        {r.approved_by_name && r.status === "approved" && <span className="text-slate-400">Approved by {r.approved_by_name} (Cargora)</span>}
        {r.tested_at && <span className="text-slate-400">Tested {formatDateTime(r.tested_at)}</span>}
      </p>
      {w && (
        <p className="mt-2 rounded-lg bg-amber-50 px-3 py-1.5 text-xs text-amber-800 dark:bg-amber-500/10 dark:text-amber-200">
          {w.kind === "approve" ? (w.stage === "company" ? "Waiting for your Tenant Admin" : "Waiting for the Cargora team's approval")
            : w.kind === "stop" ? "Stopped - the Cargora team is reviewing the stop" : w.kind === "resume" ? "Asked to switch on again - waiting for the Cargora team"
            : "Asked: never a skill - waiting for the Cargora team"}
          {` · asked by ${w.by}${w.at ? `, ${formatDateTime(w.at)}` : ""}`}
        </p>
      )}

      {r.own && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          {(r.note || r.test_result) && <button type="button" className="text-xs font-semibold text-violet-600 hover:underline" onClick={onShow}>
            {shown ? "Hide details" : r.test_result ? "Show the test and where it came from" : "Where it came from"}</button>}
          <span className="ml-auto flex flex-wrap gap-2">
            {onForward && <button type="button" className={btnPrimary} onClick={onForward}>Send to Cargora</button>}
            {onSendBack && <button type="button" className={btn} onClick={onSendBack}>Send back</button>}
            {r.can_work && draft && (free || (head && w?.stage === "company")) && r.testable && (
              <button type="button" className={tested ? btn : btnPrimary} disabled={busy === `test:${r.id}`} onClick={onTest}>
                {busy === `test:${r.id}` ? "Testing…" : tested ? "Test again" : "Test on my jobs"}</button>
            )}
            {r.can_work && draft && free && (
              <button type="button" className={tested || !r.testable ? btnPrimary : btn} disabled={(r.testable && !tested) || busy === `submit:${r.id}`}
                title={r.testable && !tested ? "Test it first" : undefined} onClick={onSubmit}>{head ? "Send to Cargora" : "Send to my admin"}</button>
            )}
            {r.can_work && r.status === "draft" && free && !learned && <button type="button" className={btn} onClick={onChange}>Change</button>}
            {r.can_work && draft && free && <button type="button" className={btn} onClick={onRetire}>Not right</button>}
            {onWithdraw && <button type="button" className={btn} onClick={onWithdraw}>Take back</button>}
            {head && r.status === "approved" && r.active && <button type="button" className={btnDanger} disabled={busy === `stop:${r.id}`} onClick={onStop}>Stop now</button>}
            {head && r.status === "approved" && !r.active && free && <button type="button" className={btn} onClick={onResume}>Ask to switch on</button>}
            {head && learned && r.job_field && r.status !== "retired" && free && (
              <button type="button" className={btn} title="Its value belongs to one shipment (e.g. filled from tracking)" onClick={onNever}>Never a skill</button>
            )}
          </span>
        </div>
      )}
      {r.own && r.proposal && <ProposalBox p={r.proposal} busy={busy === `proposal:${r.id}`} canDecide={r.can_work && free}
        onUse={() => onProposal(true)} onDismiss={() => onProposal(false)} />}
      {!r.own && <p className="mt-2 text-xs text-slate-400">A general skill set by the Cargora team for every customer. Its numbers are from your jobs.</p>}
      {shown && r.test_result && <TestPanel res={r.test_result} />}
      {shown && r.note && (
        <div className="mt-3 rounded-lg bg-slate-50 p-3 text-sm dark:bg-slate-800/60">
          <p className="mb-1 text-xs font-semibold text-slate-500">{r.note.source === "erp" ? "Learned from these changes in your ERP" : "What was written"}</p>
          <p className="whitespace-pre-line text-slate-700 dark:text-slate-200">{r.note.transcript}</p>
        </div>
      )}
    </article>
  );
}

function RequestList({ requests, head, onWithdraw }: { requests: SkillRequest[]; head: boolean; onWithdraw: (q: SkillRequest) => void }) {
  if (requests.length === 0) return <p className="text-sm text-slate-400">No requests yet.</p>;
  return (
    <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
      <table className="w-full text-sm">
        <thead><tr className="border-b border-slate-100 text-left text-xs text-slate-500 dark:border-slate-800">
          <th className="px-3 py-2">#</th><th className="py-2 pr-3">What</th><th className="py-2 pr-3">Skill</th><th className="py-2 pr-3">Asked by</th>
          <th className="py-2 pr-3">Decision</th><th className="py-2 pr-3">Note</th><th /></tr></thead>
        <tbody>
          {requests.map((q, i) => (
            <tr key={q.id} className="border-b border-slate-50 align-top last:border-0 dark:border-slate-800">
              <td className="px-3 py-2 text-slate-400">{i + 1}</td>
              <td className="py-2 pr-3">{q.kind === "apply" ? `${q.detail.enabled ? "Switch on" : "Switch off"}: ${q.detail.kind === "learned" ? "Cargora-learned" : "taught"} skills` : q.kind_text}
                {q.stage === "company" && q.status === "pending" && <span className="block text-xs text-slate-400">with your Tenant Admin</span>}</td>
              <td className="py-2 pr-3">{q.rule_title || "—"}</td>
              <td className="py-2 pr-3 text-xs text-slate-500">{q.requested_by}{q.at ? <span className="block">{formatDateTime(q.at)}</span> : null}
                {q.company_by && q.company_by !== q.requested_by && <span className="block">sent on by {q.company_by}</span>}</td>
              <td className="py-2 pr-3"><span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${STATUS_TEXT[q.status][1]}`}>{STATUS_TEXT[q.status][0]}</span>
                {q.decided_by && <span className="block text-xs text-slate-500">{q.decided_by}{q.decided_at ? `, ${formatDateTime(q.decided_at)}` : ""}</span>}</td>
              <td className="max-w-xs py-2 pr-3 text-xs text-slate-600 dark:text-slate-300">{q.note && <span className="block">“{q.note}”</span>}{q.answer && <span className="block font-semibold">Answer: {q.answer}</span>}</td>
              <td className="py-2 pr-3 text-right">{q.status === "pending" && head && q.kind !== "stop" && !(q.kind === "apply" && !q.detail.enabled) &&
                <button type="button" className={btn} onClick={() => onWithdraw(q)}>Take back</button>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** New skill: write it in your words (the AI reads it), or fill it in; or change a draft. */
function SkillEditor({ skill, onClose, onSaved }: { skill: MySkill | null; onClose: () => void; onSaved: () => void }) {
  const [text, setText] = useState("");
  const [reading, setReading] = useState(false);
  const [cards, setCards] = useState<SkillCardDraft[] | null>(null);
  const [questions, setQuestions] = useState<string[]>([]);
  const [templates, setTemplates] = useState<{ id: string; name: string; stream: string }[]>([]);
  const [fields, setFields] = useState<{ label: string; display: string }[]>([]);
  const [f, setF] = useState<SkillForm>(() => ({
    note_id: skill?.note_id ?? null, skill_id: skill?.skill_id ?? null, title: skill?.title || "", plain: skill?.plain || "",
    template_id: skill?.template_id || "", job_field: skill?.job_field || "", job_field_display: skill?.job_field_display || "",
    value: skill?.then?.value != null ? String(skill.then.value) : "", party_name: skill?.party_name || "" }));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [voiceNote, setVoiceNote] = useState<string | null>(null);     // the recording's note, when spoken
  const [recording, setRecording] = useState(false);
  const [hearing, setHearing] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const rec = useRef<MediaRecorder | null>(null);
  const timer = useRef<number | null>(null);
  useEffect(() => () => { if (timer.current) window.clearInterval(timer.current); }, []);
  const record = async () => {
    setError("");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const type = ["audio/webm", "audio/mp4", "audio/ogg"].find((t) => MediaRecorder.isTypeSupported?.(t)) || "";
      const r = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
      const chunks: Blob[] = [];
      r.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
      r.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(chunks, { type: r.mimeType || "audio/webm" });
        const ext = (r.mimeType || "").includes("mp4") ? "m4a" : (r.mimeType || "").includes("ogg") ? "ogg" : "webm";
        setHearing(true);
        try { const out = await api.sayMySkill(blob, `skill.${ext}`); setVoiceNote(out.note_id); setText((x) => (x.trim() ? `${x.trim()}\n${out.text}` : out.text)); }
        catch (e) { setError(apiError(e, "Could not turn the recording into text. Type the skill instead.")); } finally { setHearing(false); }
      };
      r.start();
      rec.current = r;
      setRecording(true); setSeconds(0);
      timer.current = window.setInterval(() => setSeconds((s) => s + 1), 1000);
    } catch { setError("The microphone could not be opened. Allow microphone access for this site, or type the skill."); }
  };
  const stopRecording = () => { rec.current?.stop(); setRecording(false); if (timer.current) window.clearInterval(timer.current); };

  useEffect(() => { api.getMyTemplates().then(setTemplates).catch(() => {}); }, []);
  useEffect(() => {
    if (!f.template_id) { setFields([]); return; }
    api.getMyJobFields(f.template_id).then(setFields).catch(() => setFields([]));
  }, [f.template_id]);

  const read = async () => {
    setReading(true); setError("");
    try {
      const out = await api.teachMySkill(text.trim(), voiceNote);
      setCards(out.cards); setQuestions(out.questions || []);
      setF((x) => ({ ...x, note_id: out.note_id }));
      if (out.cards.length === 1) pick(out.cards[0]);
    } catch (e) { setError(apiError(e, "Cargora could not read it. Fill the skill in yourself below.")); } finally { setReading(false); }
  };
  const pick = (c: SkillCardDraft) => {
    const wanted = String(c.then?.field || "").toLowerCase();
    const match = fields.find((x) => x.label.toLowerCase() === wanted || x.display.toLowerCase() === wanted);
    const tpl = templates.find((t) => c.stream && t.stream === c.stream);
    setF((x) => ({ ...x, skill_id: c.skill_id, title: c.title || x.title, plain: c.plain || x.plain,
      value: c.then?.value != null ? String(c.then.value) : x.value, party_name: c.party_name || x.party_name,
      template_id: x.template_id || tpl?.id || "", ...(match ? { job_field: match.label, job_field_display: match.display } : {}) }));
  };
  const save = async () => {
    setSaving(true); setError("");
    try { if (skill) await api.changeMySkill(skill.id, f); else await api.saveMySkill(f); onSaved(); }
    catch (e) { setError(apiError(e, "Could not save the skill.")); } finally { setSaving(false); }
  };
  const ready = f.title.trim() && f.template_id && f.job_field && f.value.trim();

  return (
    <div className={`${box} border-violet-300 dark:border-violet-500/40`}>
      <div className="flex items-center justify-between">
        <h3 className="text-lg font-bold text-slate-900 dark:text-slate-50">{skill ? "Change the skill" : "New skill"}</h3>
        <button type="button" className={btn} onClick={onClose}>Close</button>
      </div>
      {!skill && (
        <div className="mt-3">
          <label className="text-sm font-semibold text-slate-700 dark:text-slate-200">Say it or type it in your own words (English or Tamil)</label>
          <textarea value={text} onChange={(e) => setText(e.target.value)} rows={3} maxLength={5000} className={`${input} mt-1`}
            placeholder='e.g. "For Nokia air imports the insurance rate is always 0.018"' />
          <div className="mt-2 flex gap-2">
            {typeof MediaRecorder !== "undefined" && (recording
              ? <button type="button" className={btnDanger} onClick={stopRecording}>■ Stop ({seconds}s)</button>
              : <button type="button" className={btn} disabled={hearing || reading} onClick={record}>{hearing ? "Listening back…" : "🎙 Record"}</button>)}
            <button type="button" className={btnPrimary} disabled={!text.trim() || reading || recording || hearing} onClick={read}>{reading ? "Reading…" : "Let Cargora read it"}</button>
            <span className="self-center text-xs text-slate-500">or fill in the skill below yourself</span>
          </div>
          {cards && cards.length > 1 && (
            <div className="mt-3 grid gap-2">
              <p className="text-xs text-slate-500">Cargora found {cards.length} skills - pick one to fill in (save, then add the next):</p>
              {cards.map((c, i) => (
                <button key={i} type="button" className="rounded-lg border border-slate-200 p-2 text-left text-sm hover:border-violet-400 dark:border-slate-700" onClick={() => pick(c)}>
                  <b>{c.title}</b><span className="block text-xs text-slate-500">{c.plain}</span></button>
              ))}
            </div>
          )}
          {cards && cards.length === 0 && <p className="mt-2 text-xs text-amber-700">Cargora found no skill with a fixed value in it - fill it in below.</p>}
          {questions.length > 0 && <ul className="mt-2 list-disc pl-5 text-xs text-slate-500">{questions.map((q) => <li key={q}>{q}</li>)}</ul>}
        </div>
      )}
      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        <label className="text-sm sm:col-span-2"><span className="font-semibold text-slate-700 dark:text-slate-200">Name</span>
          <input className={`${input} mt-1`} value={f.title} maxLength={255} onChange={(e) => setF({ ...f, title: e.target.value })} placeholder="Nokia insurance rate" /></label>
        <label className="text-sm sm:col-span-2"><span className="font-semibold text-slate-700 dark:text-slate-200">In plain words</span>
          <input className={`${input} mt-1`} value={f.plain} onChange={(e) => setF({ ...f, plain: e.target.value })} placeholder="For Nokia, the insurance rate is 0.018" /></label>
        <label className="text-sm"><span className="font-semibold text-slate-700 dark:text-slate-200">Template</span>
          <select className={`${input} mt-1`} value={f.template_id} onChange={(e) => setF({ ...f, template_id: e.target.value, job_field: "", job_field_display: "" })}>
            <option value="">Pick…</option>{templates.map((t) => <option key={t.id} value={t.id}>{t.name}{t.stream ? ` (${t.stream})` : ""}</option>)}</select></label>
        <label className="text-sm"><span className="font-semibold text-slate-700 dark:text-slate-200">Field on the job screen</span>
          <select className={`${input} mt-1`} value={f.job_field} disabled={!f.template_id}
            onChange={(e) => { const x = fields.find((y) => y.label === e.target.value); setF({ ...f, job_field: e.target.value, job_field_display: x?.display || e.target.value }); }}>
            <option value="">Pick…</option>{fields.map((x) => <option key={x.label} value={x.label}>{x.display}</option>)}</select></label>
        <label className="text-sm"><span className="font-semibold text-slate-700 dark:text-slate-200">Value</span>
          <input className={`${input} mt-1 font-mono`} value={f.value} maxLength={500} onChange={(e) => setF({ ...f, value: e.target.value })} /></label>
        <label className="text-sm"><span className="font-semibold text-slate-700 dark:text-slate-200">Importer (empty = every importer)</span>
          <input className={`${input} mt-1`} value={f.party_name} maxLength={255} onChange={(e) => setF({ ...f, party_name: e.target.value })} /></label>
      </div>
      {error && <p className="mt-2 text-sm text-rose-600">{error}</p>}
      <div className="mt-4 flex justify-end gap-2">
        <button type="button" className={btn} onClick={onClose}>Cancel</button>
        <button type="button" className={btnPrimary} disabled={!ready || saving} onClick={save}>{saving ? "Saving…" : skill ? "Save the change" : "Save as draft"}</button>
      </div>
      <p className="mt-1 text-right text-xs text-slate-400">A saved skill is a draft: test it, then send it for approval.</p>
    </div>
  );
}
