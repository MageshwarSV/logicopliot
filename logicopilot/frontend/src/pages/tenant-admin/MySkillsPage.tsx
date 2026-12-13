import { useEffect, useMemo, useState, type ReactNode } from "react";
import { useLocation, useNavigate } from "react-router-dom";

import * as api from "../../api/mySkills";
import type { MySkill, MySkills, SkillRequest } from "../../api/mySkills";
import { apiError } from "../../api/onboardingTemplate";
import { ProposalBox } from "../skills/ProposalBox";
import { MicGlyph, TestPanel } from "../skills/SkillStudio";
import { Icon, TeachSkillFlow } from "./TeachSkillFlow";
import { formatDateTime } from "../../utils/dateTime";
import { indianUtterance } from "../../utils/indianVoice";
import { AppShell } from "../../components/AppShell";
import { sideCount, sideHead, sideLink, sideSubLink } from "../../components/sideNav";
import { FixedValueSkillsView } from "./FixedValueSkillsPage";
import * as fixedApi from "../../api/fixedValueSkills";
import type { FixedValueSkill } from "../../api/fixedValueSkills";
import { ChecklistSkillsView } from "./ChecklistSkillsPage";

/** Skills (My Skills): the company's own skills. Operators / GK2 create and send to the Tenant Admin;
 *  the Tenant Admin sends on to Cargora; the Cargora team gives every final approval. A Manager reads.
 *  Shown only once the Cargora team has switched it on (backend app/api/v1/my_skills.py). */

const btn = "rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800";
const btnPrimary = "rounded-lg bg-brand-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-brand-700 disabled:opacity-50";
const box = "rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900";

type Tab = "todo" | "waiting" | "live" | "retired" | "requests";
/** The customer's Skills studio (2026-12-05): its own tab and its own menu, like Skill Studio -
 *  /my-skills/<view>. "overview" = how it works + numbers; "teach" = Teach a skill on its own page;
 *  "todo" (menu: To review) = skills to check and send - Cargora-learned ones first; "use" = applying
 *  skills on new jobs. */
type View = "overview" | "teach" | Tab | "use" | "fixed" | "checklists";
const VIEW_KEYS = new Set<string>(["overview", "teach", "todo", "waiting", "live", "retired", "requests", "use", "fixed", "checklists"]);
/** Live skills, by who they cover - the narrowest wins on a job: client > shipment type > your company > all companies (Cargora's own, for every customer). */
type Cat = "trade" | "company" | "stream" | "client";
const CATS: { key: Cat; label: string; icon: string; tile: string; glyph: string; tone: string; sub: string }[] = [
  { key: "trade", label: "All Companies", tile: "All Companies", glyph: "globe", tone: "bg-cyan-50 text-cyan-700 dark:bg-cyan-500/10 dark:text-cyan-300", icon: "🌐", sub: "Every Cargora customer - set by the Cargora team, read-only here." },
  { key: "company", label: "Your Company", tile: "Your Company", glyph: "building", tone: "bg-brand-50 text-brand-700 dark:bg-brand-500/10 dark:text-brand-300", icon: "🏢", sub: "All of your company's jobs." },
  { key: "stream", label: "Shipment Type", tile: "Shipment Type", glyph: "flight", tone: "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300", icon: "✈️", sub: "All jobs of one shipment type, e.g. Air Import." },
  { key: "client", label: "By Client", tile: "One Client", glyph: "users", tone: "bg-orange-50 text-orange-700 dark:bg-orange-500/10 dark:text-orange-300", icon: "👤", sub: "Only one client's jobs (the importer, or an export job's exporter)." },
];
/** Skill Review is split by who made the skill: Cargora (learned from your ERP) or your team. */
type Rev = "learned" | "team";
const REVS: { key: Rev; label: string; icon: string; title: string; glyph: string; sub: string }[] = [
  { key: "learned", label: "Learned by Cargora", icon: "🧠", title: "Learned by Cargora – To Check", glyph: "sparkles", sub: "Skills Cargora learned from your ERP data. Check each one and send it for approval." },
  { key: "team", label: "Created by Your Team", icon: "✍️", title: "Team Skills – Drafts", glyph: "pencil", sub: "Skills your team has created. Test and send for approval." },
];
const revOf = (r: MySkill): Rev => (r.origin === "learned" ? "learned" : "team");
/** Who made a skill, shown in its own colour on Live Skills: built into Cargora, learned by Cargora from
 *  the ERP, created by the customer's team, or set by the Cargora team for every customer. */
type Kind = "builtin" | "learned" | "team" | "cargora" | "fixed";
const KINDS: { key: Kind; label: string; tone: string }[] = [
  { key: "builtin", label: "Built-in", tone: "bg-slate-100 text-slate-700 ring-slate-200 dark:bg-slate-800 dark:text-slate-200 dark:ring-slate-700" },
  { key: "learned", label: "Learned by Cargora", tone: "bg-accent-50 text-accent-700 ring-accent-200 dark:bg-accent-500/10 dark:text-accent-300 dark:ring-accent-500/30" },
  { key: "team", label: "Created by Your Team", tone: "bg-blue-50 text-blue-700 ring-blue-200 dark:bg-blue-500/10 dark:text-blue-300 dark:ring-blue-500/30" },
  { key: "cargora", label: "Cargora team", tone: "bg-teal-50 text-teal-700 ring-teal-200 dark:bg-teal-500/10 dark:text-teal-300 dark:ring-teal-500/30" },
  { key: "fixed", label: "Fixed value", tone: "bg-violet-50 text-violet-700 ring-violet-200" },
];
/** A live or stopped fixed value skill, shown as a row of Live Skills (13 Dec 2026: one list of what is live).
 *  It is changed on its own screen, Teach > Fixed value skills - the row only opens it there. */
const isFixed = (r: MySkill) => (r.origin as string) === "fixed";
const fixedRow = (f: FixedValueSkill): MySkill => {
  const field = f.field_display || f.excel_column || f.field;
  return {
    id: `fixed:${f.id}`, origin: "fixed", own: true, tenant_id: f.tenant_id, status: "approved", active: f.status === "live", waiting: null,
    title: `${field} = ${f.value}`, plain: `Always put ${f.value} in ${field}.`, simple: null, then: { field: f.field, value: f.value },
    stream: f.shipment_type, template_name: f.template, party_name: f.client || "", job_field_display: field,
    use: { jobs: f.jobs, last_at: f.last_used_at }, fixed_id: f.id,
  } as unknown as MySkill;
};
const kindOf = (r: MySkill): Kind => (isFixed(r) ? "fixed" : r.origin === "builtin" ? "builtin" : !r.own ? "cargora" : r.origin === "learned" ? "learned" : "team");
function KindChip({ r }: { r: MySkill }) {
  const k = KINDS.find((x) => x.key === kindOf(r))!;
  return <span className={`inline-block rounded-md px-2 py-0.5 text-xs font-semibold ring-1 ${k.tone}`}>{k.label}</span>;
}
const catOf = (r: MySkill): Cat => (!r.own && (r.origin !== "builtin" || !r.tenant_id) ? "trade" : r.party_name ? "client" : r.stream ? "stream" : "company");
const tabOf = (r: MySkill): Exclude<Tab, "requests"> =>
  r.status === "approved" ? "live" : r.status === "retired" ? "retired" : r.waiting?.kind === "approve" ? "waiting" : "todo";
const STATUS_TEXT: Record<SkillRequest["status"], [string, string]> = {
  pending: ["Waiting", "bg-amber-100 text-amber-800"], approved: ["Yes", "bg-emerald-100 text-emerald-800"],
  rejected: ["No", "bg-rose-100 text-rose-800"], withdrawn: ["Taken back", "bg-slate-100 text-slate-600"],
};

/** The customer's Skills studio frame: its own tab, a menu like Skill Studio's, and a way back to Cargora. */
/** [view, label, icon, sub] - sub = a Live skills category (Cat) or a Skill Review pile (Rev). */
type MenuItem = [View, string, string, string?];
function SkillsShell({ view, cat, onGo, menu, title, subtitle, icon, action, role, badge, news, children }: {
  view: View; cat: string | null; onGo: (v: View, sub?: string) => void; menu: { group: string; items: MenuItem[] }[]; title: string; subtitle: string;
  icon?: string; iconTone?: string; action?: ReactNode;
  role: string; badge: (v: View, sub?: string) => number; news: number; children: ReactNode;
}) {
  void role;
  return (
    <AppShell title={title} subtitle={subtitle} portalLabel="Skills"
      icon={icon ? <Icon name={icon} className="h-6 w-6" /> : <MicGlyph className="h-6 w-6" />}
      actions={<span className="flex items-center gap-4">{action}<a href="/" className="hidden text-xs font-semibold text-slate-500 hover:text-brand-600 md:block">Cargora app ↗</a></span>}
      menu={
        <div className="space-y-1">
          {menu.map((g) => (
            <div key={g.group || "top"} className="space-y-1">
              {g.group && <p className={sideHead}>{g.group}</p>}
              {g.items.map(([v, label, ic, c]) => {
                const n = badge(v, c);
                const on = view === v && (c ? cat === c : !cat);
                const sub = !!c && v === "live";          // Live skills categories sit indented under All Live Skills
                return (
                  <button key={`${v}-${c || ""}`} type="button" onClick={() => onGo(v, c)} className={sub ? sideSubLink(on) : sideLink(on)}>
                    <span className={`${sub ? "w-4 text-[11px]" : "w-5"} text-center`} aria-hidden>{ic}</span>
                    <span className="flex-1">{label}</span>
                    {v === "requests" && news > 0 && <span className={sideCount(true)} title="New decisions">{news} new</span>}
                    {n > 0 && <span className={sideCount(v === "todo")}>{n}</span>}
                  </button>
                );
              })}
            </div>
          ))}
          <a href="/" className={`${sideLink(false)} mt-4`}>← Back to Cargora</a>
        </div>
      }>
      <div className="mx-auto w-full max-w-7xl">{children}</div>
    </AppShell>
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
  const seg2 = location.pathname.replace(/^\/my-skills\/?/, "").split("/")[1] || "";
  const cat: Cat | null = view === "live" && CATS.some((c) => c.key === seg2) ? (seg2 as Cat) : null;
  const rev: Rev | null = view === "todo" && REVS.some((r) => r.key === seg2) ? (seg2 as Rev) : null;
  // Fixed values (moved here from Master Data, 13 Dec 2026): /my-skills/fixed, /my-skills/fixed/ideas = Suggestions
  const fixedSub: "ideas" | null = view === "fixed" && seg2 === "ideas" ? "ideas" : null;
  // Skills from Checklists (moved here from its own page, 13 Dec 2026): /my-skills/checklists[/new | /<comparison id>]
  const checklistSub = view === "checklists" ? seg2 : "";
  const [checklistOn, setChecklistOn] = useState(false);
  useEffect(() => { api.getMySkillsAllowed().then((a) => setChecklistOn(!!a.checklist)).catch(() => undefined); }, []);
  const setTab = (v: View, c?: string) => navigate(`/my-skills/${v}${c ? `/${c}` : ""}${v === "live" ? location.search : ""}`);
  // Built-in skills (what Cargora already does) - hidden until "Show built-in skills" is ticked (?builtin=1).
  // Built-in skills are shown to the SaaS Admin only (Skill Studio) - they confused the team here (13 Dec 2026).
  const showBuiltin = false;
  const [builtin, setBuiltin] = useState<MySkill[] | null>(null);
  useEffect(() => {
    if (!showBuiltin || builtin !== null) return;
    api.getMyBuiltin().then(setBuiltin).catch(() => setBuiltin([]));
  }, [showBuiltin, builtin]);
  const tab = view;
  const [data, setData] = useState<MySkills | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [shown, setShown] = useState<string | null>(null);
  const [editing, setEditing] = useState<MySkill | "new" | null>(null);
  const { speaking, listen, supported } = useListen();

  const load = () => api.getMySkills().then(setData).catch((e) => setError(apiError(e, "Could not load the skills.")));
  // Live and stopped fixed value skills join Live Skills (drafts stay on the Fixed value skills screen).
  const [fixedRows, setFixedRows] = useState<MySkill[]>([]);
  useEffect(() => {
    if (view !== "live" && view !== "overview") return;
    fixedApi.listSkills().then((d) => setFixedRows(d.skills.filter((f) => f.level === "customer" && f.status !== "draft").map(fixedRow)))
      .catch(() => setFixedRows([]));
  }, [view]);
  useEffect(() => { void load(); }, []);
  // Opening Requests = the new decisions are seen (the menu count goes down).
  useEffect(() => {
    if (tab !== "requests" || !data?.news) return;
    api.markRequestsSeen().then(() => setData((d) => d && { ...d, news: 0 })).catch(() => undefined);
  }, [tab, data?.news]);

  const role = data?.role || "";
  const head = role === "tenant_admin";
  const maker = head || role === "operator" || role === "gk2" || role === "manager";
  // Opening Skills (/my-skills, from the Cargora app) lands on Teach a skill for those who teach; Overview is /my-skills/overview.
  useEffect(() => {
    if (!seg && data?.allowed) navigate(maker ? "/my-skills/teach" : "/my-skills/overview", { replace: true });
  }, [seg, data?.allowed, maker, navigate]);
  const rules = useMemo(() => data?.rules || [], [data]);
  // The apply switch is the Cargora team's (SaaS Admin) only: an old /my-skills/use link opens Teach Cargora.
  useEffect(() => { if (view === "use") navigate("/my-skills/teach", { replace: true }); }, [view, navigate]);
  // The Skill Review piles (Learned by Cargora / Created by Your Team) left the menu on 13 Dec 2026 - user
  // decision: Skill Review is the fixed value Suggestions now. Old /my-skills/todo links open those.
  useEffect(() => { if (view === "todo") navigate("/my-skills/fixed/ideas", { replace: true }); }, [view, navigate]);
  // Waiting for Approval left the menu (13 Dec 2026): what waits is shown at the top of Live Skills.
  useEffect(() => { if (view === "waiting") navigate("/my-skills/live", { replace: true }); }, [view, navigate]);
  const requests = useMemo(() => data?.requests || [], [data]);
  const teamWaiting = requests.filter((q) => q.status === "pending" && q.stage === "company");
  const liveAll = rules.filter((r) => tabOf(r) === "live");
  const waitingRules = rules.filter((r) => tabOf(r) === "waiting");
  const liveShown = [...liveAll, ...fixedRows, ...(showBuiltin ? builtin || [] : [])];
  // The menu count and the tiles follow the Status filter (the menu: active only), so they match the list.
  const isActive = (r: MySkill) => r.origin === "builtin" || r.active;
  const statusOk = (r: MySkill) => fStatus === "all" || (fStatus === "active") === isActive(r);
  const liveActive = liveShown.filter(isActive);
  const listView = !(tab === "requests" || tab === "overview" || tab === "use" || tab === "teach");
  const baseList = !listView ? []
    : tab === "live" ? liveShown.filter((r) => !cat || catOf(r) === cat)
    : rules.filter((r) => tabOf(r) === tab && (!rev || revOf(r) === rev));
  // Search by name, Shipment Type and Client filters over the list on screen (cleared on another page).
  const [fq, setFq] = useState("");
  const [fType, setFType] = useState("");
  const [fClient, setFClient] = useState("");
  const [fStatus, setFStatus] = useState<"active" | "stopped" | "all">("active");      // Live Skills only
  const [fKind, setFKind] = useState<"" | Kind>("");                                     // Live Skills only
  useEffect(() => { setFq(""); setFType(""); setFClient(""); setFKind(""); }, [location.pathname]);
  const typeOptions = [...new Set(baseList.map((r) => r.stream).filter(Boolean))].sort();
  const clientOptions = [...new Set(baseList.map((r) => r.party_name).filter(Boolean))].sort();
  const list = baseList.filter((r) => {
    const words = fq.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const hay = `${r.simple?.title || ""} ${r.title} ${r.plain} ${r.job_field_display || ""} ${r.party_name || ""}`.toLowerCase();
    if (tab === "live" && !statusOk(r)) return false;
    if (tab === "live" && fKind && kindOf(r) !== fKind) return false;
    return words.every((w) => hay.includes(w)) && (!fType || (fType === "-" ? !r.stream : r.stream === fType))
      && (!fClient || (fClient === "-" ? !r.party_name : r.party_name === fClient));
  });
  const count = (t: Tab): number => (t === "requests" ? requests.filter((q) => q.status === "pending").length
    : t === "live" ? liveActive.length : rules.filter((r) => tabOf(r) === t).length);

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
  const remove = (r: MySkill) => {
    const learnedNote = r.origin === "learned" ? "\n\nCargora may suggest it again if your ERP keeps showing the same change - use \"Not right\" to keep it out." : "";
    if (window.confirm(`Delete "${r.title}"?\n\nIt is not live, so no job changes.${learnedNote}`))
      void run(`delete:${r.id}`, () => api.deleteMySkill(r.id), "Could not delete the skill.");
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

  const menu: { group: string; items: MenuItem[] }[] = [
    // 13 Dec 2026 (user decisions): a simple menu. Teach = Teach Cargora, Skills from Checklists (its own SaaS
    // Admin switch), Fixed value skills; Skill Review = the fixed value Suggestions; Live Skills = one item (no
    // All Companies; what waits for approval is shown at the top of it - no Waiting for Approval menu).
    { group: maker ? "Teach" : "", items: [
      ...(maker ? [["teach", "Teach Cargora", "🎙"] as MenuItem] : [["overview", "Overview", "🏠"] as MenuItem]),
      ...(checklistOn ? [["checklists", "Skills from Checklists", "📋"] as MenuItem] : []),
      ["fixed", "Fixed value skills", "📌"] as MenuItem] },
    { group: "Skill Review", items: [["fixed", "Suggestions", "💡", "ideas"]] },
    { group: "Live Skills", items: [["live", "Live Skills", "✅"]] },
    // Unused Skills / Requests are off the menu, and "Apply skills to new jobs" is the Cargora team's switch
    // only (Skill Studio > Apply to jobs) - user decision 2026-12-05.
  ];
  const titles: Record<View, [string, string]> = {
    overview: ["Overview", "How your team works, as skills Cargora uses on your jobs. Every skill is tested and approved by the Cargora team before it is used."],
    teach: ["Teach Cargora", "Tell Cargora how your team works - one question at a time. It is tested on your jobs before anyone approves it."],
    todo: ["Skill Review", "Check these and send them for approval: skills Cargora learned from your ERP, your team's drafts, and skills that stopped themselves."],
    waiting: ["Waiting for Approval", "Sent on - with your Tenant Admin or the Cargora team."],
    live: ["All Live Skills", "Approved skills Cargora uses on your jobs. A skill that goes wrong too often stops itself."],
    retired: ["Unused Skills", "Skills set aside. Nothing here runs on your jobs."],
    requests: ["Requests", "What your team asked and what the Cargora team decided."],
    use: ["Apply Skills to New Jobs", "Whether approved skills fill your new jobs' ERP Excel."],
    fixed: ["Fixed value skills", "One value, set once - by Shipment Type, branch and client."],
    checklists: ["Skills from Checklists", "Compare checklists and turn repeated corrections into skills."],
  };
  /** One skill as a full card (Skill Review, Waiting, Unused; Live Skills' "View details"). */
  const cardFor = (r: MySkill, i: number) => {
    const myTeamReq = teamWaiting.find((q) => q.rule_id === r.id);
    return (
      <SkillCard key={r.id} n={i + 1} r={r} head={head} busy={busy} shown={shown === r.id} onShow={() => setShown(shown === r.id ? null : r.id)}
                    onListen={supported ? () => listen(r) : undefined} speaking={speaking === r.id}
                    onProposal={(use) => {
                      if (use && !window.confirm(r.proposal?.action === "retire" ? `Retire "${r.title}"?`
                        : `Use Cargora's fix for "${r.title}"?\n\nThe skill changes and goes back to draft: test it again and send it for approval.`)) return;
                      void run(`proposal:${r.id}`, () => api.decideMyProposal(r.id, use), "Could not save the decision.");
                    }}
                    onTest={() => test(r)} onSubmit={() => submit(r)} onChange={() => { setEditing(r); setTab("teach"); }} onRetire={() => retire(r)} onDelete={() => remove(r)}
                    onStop={() => stop(r)} onResume={() => resume(r)} onNever={() => never(r)}
                    onWithdraw={r.waiting && r.waiting.kind !== "stop" && (head || r.mine) ? () => withdraw(r.waiting as { id: string }) : undefined}
                    onForward={myTeamReq ? () => forward(myTeamReq) : undefined} onSendBack={myTeamReq ? () => sendBack(myTeamReq) : undefined} />

    );
  };
  // Fixed value skills and Skills from Checklists: their own screens inside this shell - shown whether or not
  // the rest of Skills is switched on.
  const ownScreen = (p: { title: string; subtitle: string; actions?: ReactNode; children: ReactNode }, sub: string | null, icon: string) => (
        <SkillsShell view={view} cat={sub} onGo={(v, c) => { if (v === "teach") setEditing(null); setTab(v, c); }} menu={menu}
          title={p.title} subtitle={p.subtitle} icon={icon} action={p.actions} role={role}
          badge={(v, c) => (v === "fixed" || v === "checklists" || v === "overview" || v === "use" || v === "teach" || !data?.allowed ? 0
            : c && v === "todo" ? rules.filter((r) => tabOf(r) === "todo" && revOf(r) === c).length
            : c ? liveActive.filter((r) => catOf(r) === c).length : count(v))} news={data?.news || 0}>
          {p.children}
        </SkillsShell>
  );
  if (view === "fixed") return <FixedValueSkillsView start={fixedSub ?? undefined} frame={(p) => ownScreen(p, fixedSub, "layers")} />;
  if (view === "checklists") return <ChecklistSkillsView sub={checklistSub} frame={(p) => ownScreen(p, null, "search")} />;
  return (
    <SkillsShell view={view} cat={view === "live" ? null : (cat || rev)} onGo={(v, c) => { if (v === "teach") setEditing(null); setTab(v, c); }} menu={menu}
      title={view === "live" ? "Live Skills" : rev ? REVS.find((r) => r.key === rev)!.title : titles[view][0]}
      icon={rev ? REVS.find((r) => r.key === rev)!.glyph : ({ waiting: "send", live: "check", retired: "layers", requests: "chat", use: "refresh" } as Partial<Record<View, string>>)[view]}
      iconTone={view === "live" ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300" : undefined}
      action={maker && listView ? <button type="button" className="inline-flex items-center gap-2 rounded-xl bg-brand-600 px-5 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-brand-700"
        onClick={() => { setEditing(null); setTab("teach"); }}><Icon name="plus" className="h-5 w-5" />{view === "live" ? "Teach a New Skill" : "Create a New Skill"}</button> : undefined}
      subtitle={view === "live" ? (cat ? `${CATS.find((c) => c.key === cat)!.label}: ${CATS.find((c) => c.key === cat)!.sub}` : "Approved skills that Cargora is using on your jobs.") : rev ? REVS.find((r) => r.key === rev)!.sub : titles[view][1]} role={role}
      badge={(v, c) => (v === "fixed" || v === "checklists" || v === "overview" || v === "use" || v === "teach" || !data?.allowed ? 0
        : c && v === "todo" ? rules.filter((r) => tabOf(r) === "todo" && revOf(r) === c).length
        : c ? liveActive.filter((r) => catOf(r) === c).length : count(v))} news={data?.news || 0}>
      <div className="grid gap-4">
        {error && <p className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">{error}</p>}
        {data === null ? <p className="text-sm text-slate-400">Loading…</p> : !data.allowed ? (
          <div className={box}><p className="text-sm text-slate-600 dark:text-slate-300">Skills are not switched on for your company yet. Ask the Cargora team.</p></div>
        ) : (
          <>
            {view === "overview" && <div className={box}>
              <ol className="grid gap-2 text-sm sm:grid-cols-4">
                {(maker ? steps : [["1", "Skills", "What Cargora uses on your jobs."], ["2", "Numbers", "How often each skill was right."], ["3", "Requests", "What your team asked and what Cargora decided."], ["4", "Read-only", "Your Tenant Admin makes changes."]]).map(([n, h, t]) => (
                  <li key={n} className="flex gap-2"><span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-brand-100 text-xs font-bold text-brand-700 dark:bg-brand-500/15 dark:text-brand-300">{n}</span>
                    <span><b className="text-slate-800 dark:text-slate-100">{h}</b><span className="block text-xs text-slate-500">{t}</span></span></li>
                ))}
              </ol>
            </div>}

            {view === "overview" && <Summary rules={rules} />}


            {head && teamWaiting.length > 0 && (view === "overview" || view === "live") && (
              <div className={`${box} border-brand-200 dark:border-brand-500/30`}>
                <h3 className="font-semibold text-slate-900 dark:text-slate-50">From your team ({teamWaiting.length})</h3>
                <div className="mt-2 grid gap-2">
                  {teamWaiting.map((q) => (
                    <div key={q.id} className="flex flex-wrap items-center gap-2 text-sm">
                      <span className="font-semibold text-slate-800 dark:text-slate-100">{q.rule_title}</span>
                      <span className="text-xs text-slate-500">by {q.requested_by}{q.at ? ` · ${formatDateTime(q.at)}` : ""}{q.note ? ` · "${q.note}"` : ""}</span>
                      <span className="ml-auto flex gap-2">
                        <button type="button" className={btn} onClick={() => { setTab("live"); setShown(q.rule_id); }}>See</button>
                        <button type="button" className={btnPrimary} disabled={busy === `fwd:${q.id}`} onClick={() => forward(q)}>Send to Cargora</button>
                        <button type="button" className={btn} disabled={busy === `back:${q.id}`} onClick={() => sendBack(q)}>Send back</button>
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {view === "teach" && (maker ? <TeachSkillFlow key={editing && editing !== "new" ? editing.id : "new"} skill={editing && editing !== "new" ? editing : null} head={head}
              onClose={() => { setEditing(null); setTab("teach"); void load(); }}
              onDone={(sent) => { setEditing(null); setTab(sent ? "live" : "teach"); void load(); }} />
              : <p className="text-sm text-slate-400">Your Tenant Admin and operators teach skills.</p>)}

            {view === "live" && (
              <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                {[{ key: "", tile: "All Skills", glyph: "stack", tone: "bg-brand-50 text-brand-700" }, ...CATS.filter((c) => c.key !== "trade")].map((c) => {
                  const n = liveShown.filter((r) => statusOk(r) && (!c.key || catOf(r) === c.key)).length;
                  const on = (cat || "") === c.key;
                  return (
                    <button key={c.key || "all"} type="button" onClick={() => setTab("live", c.key || undefined)}
                      className={`flex items-center gap-3 rounded-2xl px-4 py-4 text-left transition ${c.tone} ${on ? "ring-2 ring-current" : "opacity-90 hover:opacity-100 hover:shadow-sm"}`}>
                      <span className={`flex h-12 w-12 shrink-0 items-center justify-center rounded-xl ${c.key ? "" : "bg-white/80 dark:bg-slate-900/40"}`}><Icon name={c.glyph} className="h-8 w-8" /></span>
                      <span className="min-w-0"><span className="block whitespace-nowrap font-semibold text-slate-900 dark:text-slate-50">{c.tile}</span><span className="block text-3xl font-bold leading-tight">{n.toLocaleString()}</span></span>
                    </button>
                  );
                })}
              </div>
            )}

            {view === "overview" || view === "use" || view === "teach" ? null
              : tab === "requests" ? <RequestList requests={requests} head={head} onWithdraw={withdraw} />
              : <>
              {(baseList.length > 0 || tab === "live") && <FilterBar q={fq} setQ={setFq} type={fType} setType={setFType} client={fClient} setClient={setFClient} types={typeOptions} clients={clientOptions}
                anyNoType={baseList.some((r) => !r.stream)} anyNoClient={baseList.some((r) => !r.party_name)} wide={tab === "live"}
                extra={tab === "live" ? <>
                  <label className="relative">
                    <select className="h-12 appearance-none rounded-xl border border-slate-200 bg-white px-4 pr-10 text-sm font-semibold text-slate-800 shadow-sm dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
                      value={fKind} onChange={(e) => setFKind(e.target.value as "" | Kind)}>
                      <option value="">Type: All</option>{KINDS.filter((k) => k.key !== "builtin").map((k) => <option key={k.key} value={k.key}>Type: {k.label}</option>)}</select>
                    <Icon name="down" className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
                  </label>
                  <label className="relative">
                    <select className="h-12 appearance-none rounded-xl border border-slate-200 bg-white px-4 pr-10 text-sm font-semibold text-slate-800 shadow-sm dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
                      value={fStatus} onChange={(e) => setFStatus(e.target.value as "active" | "stopped" | "all")}>
                      <option value="active">Status: Active</option><option value="stopped">Status: Stopped</option><option value="all">Status: All</option></select>
                    <Icon name="down" className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
                  </label>
                </> : undefined} />}
              {tab === "live" ? <>
                {waitingRules.length > 0 && (
                  <div className="grid gap-3">
                    <h3 className="text-sm font-semibold text-slate-700">Waiting for approval <span className="font-normal text-slate-400">({waitingRules.length}) - sent on, with your Tenant Admin or the Cargora team</span></h3>
                    {waitingRules.map((r, i) => cardFor(r, i))}
                  </div>
                )}
                <LiveTable rows={list} card={(r, i) => cardFor(r, i)} onOpenFixed={(r) => navigate(`/my-skills/fixed?open=${r.id.slice(6)}`)} speaking={speaking} onListen={supported ? listen : undefined} head={head} busy={busy} onStop={stop} onResume={resume} />
                <p className="text-xs text-slate-500">When two skills disagree on a job, the narrowest wins: <b>one client</b> › <b>shipment type</b> › <b>your company</b>.</p>
              </>
              : list.length === 0 ? <p className="text-sm text-slate-400">{baseList.length ? "No skill matches the search." : tab === "todo" ? "Nothing to review right now." : "None."}</p>
              : (tab === "todo" ? reviewGroups(list) : [{ key: "all", head: "", rows: list }]).map((grp) => (
                <div key={grp.key} className="grid gap-3">
                  {grp.head && <h3 className="mt-2 text-sm font-semibold text-slate-700 dark:text-slate-200">{grp.head} <span className="font-normal text-slate-400">({grp.rows.length})</span></h3>}
                  {grp.rows.map((r, i) => cardFor(r, i))}
                </div>
              ))}
              </>}
          </>
        )}
      </div>
    </SkillsShell>
  );
}

/** To review, in three piles: what Cargora learned from the ERP (check it, then send it), the team's
 *  own drafts, and skills that stopped themselves because they were often wrong. */
function reviewGroups(list: MySkill[]): { key: string; head: string; rows: MySkill[] }[] {
  const paused = list.filter((r) => r.status === "paused");
  const learned = list.filter((r) => r.status !== "paused" && r.origin === "learned");
  const taught = list.filter((r) => r.status !== "paused" && r.origin !== "learned");
  return [
    { key: "learned", head: "", rows: learned },              // the page title already says whose they are
    { key: "taught", head: "", rows: taught },
    { key: "paused", head: "Stopped themselves - often wrong; check the fix or set aside", rows: paused },
  ].filter((g) => g.rows.length);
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

/** Search by skill name + All Shipment Types + All Clients, over the list on screen. */
function FilterBar({ q, setQ, type, setType, client, setClient, types, clients, anyNoType, anyNoClient, wide, extra }: {
  q: string; setQ: (v: string) => void; type: string; setType: (v: string) => void; client: string; setClient: (v: string) => void;
  types: string[]; clients: string[]; anyNoType: boolean; anyNoClient: boolean; wide?: boolean; extra?: ReactNode;
}) {
  const sel = "h-12 appearance-none rounded-xl border border-slate-200 bg-white pl-11 pr-10 text-sm font-semibold text-slate-800 shadow-sm outline-none focus:border-brand-400 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100";
  return (
    <div className="flex flex-wrap gap-3">
      <label className="relative min-w-[16rem] flex-1 sm:max-w-md">
        <Icon name="search" className="pointer-events-none absolute left-4 top-1/2 h-5 w-5 -translate-y-1/2 text-slate-400" />
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={wide ? "Search by skill name, field or client…" : "Search by skill name…"}
          className="h-12 w-full rounded-xl border border-slate-200 bg-white pl-11 pr-4 text-sm shadow-sm outline-none focus:border-brand-400 dark:border-slate-700 dark:bg-slate-900" />
      </label>
      <label className="relative">
        <Icon name="flight" className="pointer-events-none absolute left-4 top-1/2 h-5 w-5 -translate-y-1/2 text-slate-600 dark:text-slate-300" />
        <select className={sel} value={type} onChange={(e) => setType(e.target.value)}>
          <option value="">All Shipment Types</option>
          {types.map((t) => <option key={t} value={t}>{t}</option>)}
          {anyNoType && <option value="-">Every shipment type</option>}
        </select>
        <Icon name="down" className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
      </label>
      <label className="relative">
        <Icon name="users" className="pointer-events-none absolute left-4 top-1/2 h-5 w-5 -translate-y-1/2 text-slate-600 dark:text-slate-300" />
        <select className={`${sel} max-w-[18rem]`} value={client} onChange={(e) => setClient(e.target.value)}>
          <option value="">All Clients</option>
          {clients.map((c) => <option key={c} value={c}>{c}</option>)}
          {anyNoClient && <option value="-">Every client (not one client)</option>}
        </select>
        <Icon name="down" className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
      </label>
      {extra}
    </div>
  );
}

/** The picture for a skill, from its field: insurance = shield, an amount / rate / currency = coins. */
function fieldGlyph(r: MySkill): string {
  const f = (r.job_field_display || r.job_field || "").toLowerCase();
  if (/insur/.test(f)) return "shield";
  if (/amount|value|freight|rate|charge|currency|price|duty/.test(f)) return "coins";
  if (/branch|address|port/.test(f)) return "building";
  if (/name|importer|exporter|consignee|quotation|party/.test(f)) return "users";
  return "grid";
}

function statusBadge(r: MySkill): [string, string] {
  if (r.origin === "builtin") return ["Built-in", "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300"];
  if (r.status === "paused") return ["Paused itself", "bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-200"];
  if (r.status === "retired") return ["Unused", "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300"];
  if (r.status === "approved") return !r.active ? ["Stopped", "bg-rose-100 text-rose-800 dark:bg-rose-500/15 dark:text-rose-200"]
    : r.customer_applying ? ["Live", "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-200"]
    : ["Approved – checked only", "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-200"];
  if (r.waiting?.kind === "approve") return ["Waiting", "bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-200"];
  return ["Draft", "bg-brand-100 text-brand-700 dark:bg-brand-500/15 dark:text-brand-300"];
}

const cardBtn = "inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm font-semibold text-slate-800 hover:border-brand-300 hover:bg-brand-50/60 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100";
const cardBtnPrimary = "inline-flex items-center gap-2 rounded-xl bg-brand-600 px-5 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-brand-700 disabled:opacity-50";

function Meta({ icon, label, value }: { icon: string; label: string; value: ReactNode }) {
  return (
    <div className="flex min-w-0 items-center gap-3">
      <Icon name={icon} className="h-6 w-6 shrink-0 text-slate-500 dark:text-slate-400" />
      <div className="min-w-0"><p className="text-xs text-slate-500">{label}</p><p className="max-w-[14rem] text-sm font-semibold text-slate-900 dark:text-slate-50">{value}</p></div>
    </div>
  );
}

function SkillCard({ r, head, busy, shown, onShow, onListen, speaking, onProposal, onTest, onSubmit, onChange, onRetire, onDelete, onStop, onResume, onNever, onWithdraw, onForward, onSendBack }: {
  n: number; r: MySkill; head: boolean; busy: string | null; shown: boolean; onShow: () => void; onTest: () => void; onSubmit: () => void;
  onListen?: () => void; speaking?: boolean; onProposal: (use: boolean) => void;
  onChange: () => void; onRetire: () => void; onDelete: () => void; onStop: () => void; onResume: () => void; onNever: () => void;
  onWithdraw?: () => void; onForward?: () => void; onSendBack?: () => void;
}) {
  const [menu, setMenu] = useState(false);
  const learned = r.origin === "learned";
  const u = r.use;
  const checked = (u?.right || 0) + (u?.wrong || 0);
  const tested = !!r.tested_at;
  const free = !r.waiting;                         // nothing waits for a decision on it
  const draft = r.status === "draft" || r.status === "paused";
  const w = r.waiting;
  const [badge, badgeTone] = statusBadge(r);
  const canTest = r.own && r.can_work && draft && (free || (head && w?.stage === "company")) && r.testable;
  const canSend = r.own && r.can_work && draft && free;
  // The less-used actions live in the ⋮ menu.
  const more: { label: string; on: () => void; danger?: boolean; busy?: boolean; title?: string }[] = r.own ? [
    ...((r.note || r.test_result) ? [{ label: shown ? "Hide details" : r.test_result ? "Show the test and where it came from" : "Where it came from", on: onShow }] : []),
    ...(r.can_work && r.status === "draft" && free && !learned ? [{ label: "Change", on: onChange }] : []),
    ...(r.can_work && draft && free ? [{ label: "Not right (set aside)", on: onRetire }] : []),
    ...(onWithdraw ? [{ label: "Take back", on: onWithdraw }] : []),
    ...(head && r.status === "approved" && !r.active && free ? [{ label: "Ask to switch on", on: onResume }] : []),
    ...(head && learned && r.job_field && r.status !== "retired" && free ? [{ label: "Never a skill", on: onNever, title: "Its value belongs to one shipment (e.g. filled from tracking)" }] : []),
    ...(r.can_work && r.status !== "approved" && free ? [{ label: busy === `delete:${r.id}` ? "Deleting…" : "Delete", on: onDelete, danger: true }] : []),
  ] : [];
  const what = r.simple?.what || (r.plain && r.plain !== r.title ? r.plain : "");
  return (
    <article className="rounded-2xl border border-slate-200 bg-white shadow-sm transition-shadow hover:shadow-md dark:border-slate-800 dark:bg-slate-900">
      <div className="flex items-start gap-4 px-6 pb-4 pt-5">
        <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-2xl bg-brand-50 text-brand-700 dark:bg-brand-500/15 dark:text-brand-300"><Icon name={fieldGlyph(r)} className="h-7 w-7" /></span>
        <div className="min-w-0 flex-1">
          <h3 className="text-xl font-bold text-slate-900 dark:text-slate-50">{r.simple?.title || r.title || r.plain.slice(0, 80)}</h3>
          {what && <p className="mt-1 text-slate-700 dark:text-slate-200">{what}</p>}
          {r.simple?.why && <p className="mt-1 text-sm text-slate-500">Why: {r.simple.why}{r.simple.evidence && <b className="ml-1 text-emerald-700 dark:text-emerald-300">✓ {r.simple.evidence}</b>}</p>}
        </div>
        <div className="flex shrink-0 items-center gap-3">
          <span className={`rounded-lg px-3 py-1 text-sm font-semibold ${badgeTone}`}>{badge}</span>
          {onListen && <button type="button" className={cardBtn} onClick={onListen}>{speaking ? <><Icon name="x" className="h-4 w-4" />Stop</> : <><Icon name="play" className="h-4 w-4" />Listen</>}</button>}
          {more.length > 0 && (
            <span className="relative">
              <button type="button" aria-label="More actions" className="rounded-lg p-2 text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800" onClick={() => setMenu(!menu)}><Icon name="dots" className="h-6 w-6" /></button>
              {menu && <>
                <button type="button" aria-label="Close menu" className="fixed inset-0 z-30 cursor-default" onClick={() => setMenu(false)} />
                <span className="absolute right-0 z-40 mt-1 grid w-60 rounded-xl border border-slate-200 bg-white p-1 shadow-lg dark:border-slate-700 dark:bg-slate-900">
                  {more.map((m) => <button key={m.label} type="button" title={m.title} onClick={() => { setMenu(false); m.on(); }}
                    className={`rounded-lg px-3 py-2 text-left text-sm font-medium hover:bg-slate-50 dark:hover:bg-slate-800 ${m.danger ? "text-rose-700 dark:text-rose-300" : "text-slate-700 dark:text-slate-200"}`}>{m.label}</button>)}
                </span>
              </>}
            </span>
          )}
        </div>
      </div>

      <div className="mx-6 flex flex-wrap items-center gap-x-6 gap-y-3 border-t border-slate-100 py-4 dark:border-slate-800">
        <Meta icon="flight" label="Shipment Type" value={r.stream || (r.template_name ? r.template_name : "Every shipment type")} />
        <span className="hidden h-10 w-px bg-slate-200 md:block dark:bg-slate-700" />
        <Meta icon="users" label="Client" value={r.party_name || "Every client"} />
        <span className="hidden h-10 w-px bg-slate-200 md:block dark:bg-slate-700" />
        <Meta icon="calendar" label="Last Updated" value={r.updated_at ? formatDateTime(r.updated_at) : "—"} />
        <span className="ml-auto flex flex-wrap gap-3">
          {onForward && <button type="button" className={cardBtnPrimary} onClick={onForward}><Icon name="send" className="h-5 w-5" />Send to Cargora</button>}
          {onSendBack && <button type="button" className={cardBtn} onClick={onSendBack}>Send back</button>}
          {canTest && <button type="button" className={cardBtn} disabled={busy === `test:${r.id}`} onClick={onTest}>
            <Icon name="beaker" className="h-5 w-5" />{busy === `test:${r.id}` ? "Testing…" : tested ? "Test Again" : "Test on Jobs"}</button>}
          {canSend && <button type="button" className={cardBtnPrimary} disabled={(r.testable && !tested) || busy === `submit:${r.id}`}
            title={r.testable && !tested ? "Test it on your jobs first" : undefined} onClick={onSubmit}><Icon name="send" className="h-5 w-5" />{head ? "Send for Approval" : "Send to My Admin"}</button>}
          {r.own && head && r.status === "approved" && r.active && <button type="button" className={`${cardBtn} border-rose-200 text-rose-700 hover:bg-rose-50`} disabled={busy === `stop:${r.id}`} onClick={onStop}>Stop now</button>}
        </span>
      </div>

      {(w || checked > 0 || r.proposal || r.origin === "builtin" || !r.own || shown || (r.job_field_display && r.then?.value != null)) && (
        <div className="grid gap-2 px-6 pb-5 text-sm">
          {r.job_field_display && r.then?.value != null && r.then.value !== "" && (
            <p className="text-xs text-slate-500">Field: <b className="text-slate-700 dark:text-slate-200">{r.job_field_display}</b> · Value: <b className="font-mono text-slate-700 dark:text-slate-200">{String(r.then.value)}</b>
              {r.origin !== "builtin" && <> · {r.then.only_if_empty ? "only when the documents leave it empty" : "always"}</>}
              {r.origin !== "builtin" && <> · {!r.own ? "Cargora - every customer" : learned ? "Learned by Cargora" : `Taught by ${r.taught_by_name || "your team"}`}</>}
              {r.approved_by_name && r.status === "approved" && <> · Approved by {r.approved_by_name} (Cargora)</>}</p>
          )}
          {checked > 0 && <p className="text-xs text-slate-600 dark:text-slate-300">Your final ERP data: <b className="text-emerald-700 dark:text-emerald-300">right {u?.right}</b> · <b className="text-rose-700 dark:text-rose-300">wrong {u?.wrong}</b>{u?.applied ? ` · filled ${u.applied} job${u.applied === 1 ? "" : "s"}` : ""}</p>}
          {w && (
            <p className="rounded-lg bg-amber-50 px-3 py-1.5 text-xs text-amber-800 dark:bg-amber-500/10 dark:text-amber-200">
              {w.kind === "approve" ? (w.stage === "company" ? "Waiting for your Tenant Admin" : "Waiting for the Cargora team's approval")
                : w.kind === "stop" ? "Stopped - the Cargora team is reviewing the stop" : w.kind === "resume" ? "Asked to switch on again - waiting for the Cargora team"
                : "Asked: never a skill - waiting for the Cargora team"}
              {` · asked by ${w.by}${w.at ? `, ${formatDateTime(w.at)}` : ""}`}
            </p>
          )}
          {r.own && r.proposal && <ProposalBox p={r.proposal} busy={busy === `proposal:${r.id}`} canDecide={r.can_work && free}
            onUse={() => onProposal(true)} onDismiss={() => onProposal(false)} />}
          {r.origin === "builtin" ? <p className="text-xs text-slate-400">Built in: Cargora already does this{r.builtin?.source === "template" ? ", from a setting on your template" : ""}. Read-only.</p>
            : !r.own && <p className="text-xs text-slate-400">A general skill set by the Cargora team for every customer. Its numbers are from your jobs.</p>}
          {shown && r.test_result && <TestPanel res={r.test_result} />}
          {shown && r.note && (
            <div className="rounded-lg bg-slate-50 p-3 dark:bg-slate-800/60">
              <p className="mb-1 text-xs font-semibold text-slate-500">{r.note.source === "erp" ? "Learned from these changes in your ERP" : "What was written"}</p>
              <p className="whitespace-pre-line text-slate-700 dark:text-slate-200">{r.note.transcript}</p>
            </div>
          )}
        </div>
      )}
    </article>
  );
}

/** Live Skills as a table: what it is, who it applies to, field and value, last used, jobs, status;
 *  ⋮ = Listen, View details (the full card with every action), Stop now / Ask to switch on. 10/25/50 per page. */
function LiveTable({ rows, card, onOpenFixed, speaking, onListen, head, busy, onStop, onResume }: {
  rows: MySkill[]; card: (r: MySkill, i: number) => ReactNode; onOpenFixed: (r: MySkill) => void; speaking: string | null; onListen?: (r: MySkill) => void;
  head: boolean; busy: string | null; onStop: (r: MySkill) => void; onResume: (r: MySkill) => void;
}) {
  const [per, setPer] = useState(10);
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<string | null>(null);      // the row whose details are shown
  const [menu, setMenu] = useState<string | null>(null);
  const pages = Math.max(1, Math.ceil(rows.length / per));
  useEffect(() => { setPage(1); }, [rows.length, per]);
  const shown = rows.slice((page - 1) * per, page * per);
  const nums = pages <= 7 ? Array.from({ length: pages }, (_, i) => i + 1)
    : [1, ...(page > 3 ? [0] : []), ...[page - 1, page, page + 1].filter((n) => n > 1 && n < pages), ...(page < pages - 2 ? [0] : []), pages];
  const pill = "inline-block rounded-lg px-3 py-1 text-sm font-semibold";
  if (!rows.length) return <p className="rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-400 dark:border-slate-800 dark:bg-slate-900">No live skill here.</p>;
  return (
    <div className="grid gap-4">
      <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <table className="w-full text-sm">
          <thead><tr className="border-b border-slate-100 bg-slate-50/70 text-left font-semibold text-slate-700 dark:border-slate-800 dark:bg-slate-800/40 dark:text-slate-200">
            <th className="px-5 py-4">#</th><th className="py-4 pr-4">Skill Name</th><th className="py-4 pr-4">Applies To</th><th className="py-4 pr-4">Field &amp; Value</th>
            <th className="py-4 pr-4">Last Used</th><th className="whitespace-nowrap py-4 pr-4 text-right">Usage (Jobs)</th><th className="py-4 pr-4">Status</th><th /></tr></thead>
          <tbody>
            {shown.map((r, i) => {
              const n = (page - 1) * per + i + 1;
              const active = r.origin === "builtin" || r.active;
              const what = r.simple?.what || (r.plain && r.plain !== r.title ? r.plain : "");
              const value = r.then?.value != null && r.then.value !== "" ? String(r.then.value) : "";
              const fixed = isFixed(r);
              const toggle = () => (fixed ? onOpenFixed(r) : setOpen(open === r.id ? null : r.id));
              const acts = fixed ? [{ label: "Open in Fixed value skills", on: () => onOpenFixed(r) }] : [
                ...(onListen ? [{ label: speaking === r.id ? "Stop listening" : "Listen", on: () => onListen(r) }] : []),
                { label: open === r.id ? "Hide details" : "View details", on: () => setOpen(open === r.id ? null : r.id) },
                ...(r.own && head && r.status === "approved" && r.active ? [{ label: busy === `stop:${r.id}` ? "Stopping…" : "Stop now", on: () => onStop(r), danger: true }] : []),
                ...(r.own && head && r.status === "approved" && !r.active && !r.waiting ? [{ label: "Ask to switch on", on: () => onResume(r) }] : []),
              ];
              return [
                <tr key={r.id} className="border-b border-slate-100 align-middle last:border-0 hover:bg-brand-50/40 dark:border-slate-800 dark:hover:bg-brand-500/5">
                  <td className="px-5 py-4 font-semibold text-slate-700 dark:text-slate-200">{n}</td>
                  <td className="max-w-sm py-4 pr-4">
                    <KindChip r={r} />
                    <button type="button" className="mt-1 block text-left text-base font-bold text-slate-900 hover:text-brand-700 dark:text-slate-50" onClick={toggle}>{r.simple?.title || r.title || r.plain.slice(0, 80)}</button>
                    {what && <p className="text-slate-600 dark:text-slate-300">{what}</p>}
                  </td>
                  <td className="py-4 pr-4">
                    <p className="flex items-center gap-2 font-semibold text-slate-800 dark:text-slate-100"><Icon name={r.stream ? "flight" : "stack"} className="h-5 w-5 text-slate-500" />{r.stream || r.template_name || "All Shipment Types"}</p>
                    <span className={`${pill} mt-1 max-w-[14rem] truncate bg-brand-50 text-brand-800 dark:bg-brand-500/15 dark:text-brand-200`} title={r.party_name || ""}>{r.party_name ? r.party_name : catOf(r) === "trade" ? "All Companies" : "All Clients"}</span>
                  </td>
                  <td className="py-4 pr-4">
                    {r.job_field_display ? <>
                      <p className="flex items-center gap-2 font-semibold text-slate-800 dark:text-slate-100"><Icon name="tag" className="h-5 w-5 text-slate-500" />{r.job_field_display}</p>
                      {value && <span className={`${pill} mt-1 bg-brand-100 font-mono text-brand-800 dark:bg-brand-500/20 dark:text-brand-200`}>{value}</span>}
                    </> : <span className="text-slate-400">—</span>}
                  </td>
                  <td className="whitespace-nowrap py-4 pr-4 text-slate-700 dark:text-slate-200">
                    {r.use?.last_at ? <span className="flex items-center gap-2"><Icon name="calendar" className="h-5 w-5 text-slate-500" />{formatDateTime(r.use.last_at)}</span> : <span className="text-slate-400">Not used yet</span>}</td>
                  <td className="py-4 pr-4 text-right text-base font-semibold tabular-nums text-slate-800 dark:text-slate-100">{(r.use?.jobs || 0).toLocaleString()}</td>
                  <td className="py-4 pr-4">
                    <span className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-semibold ${active ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300" : "bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300"}`}>
                      {active ? <><Icon name="check" className="h-4 w-4" />Active</> : <><Icon name="x" className="h-4 w-4" />Stopped</>}</span>
                  </td>
                  <td className="relative py-4 pr-4 text-right">
                    <button type="button" aria-label="More actions" className="rounded-lg p-2 text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800" onClick={() => setMenu(menu === r.id ? null : r.id)}><Icon name="dots" className="h-6 w-6" /></button>
                    {menu === r.id && <>
                      <button type="button" aria-label="Close menu" className="fixed inset-0 z-30 cursor-default" onClick={() => setMenu(null)} />
                      <span className="absolute right-4 z-40 mt-1 grid w-52 rounded-xl border border-slate-200 bg-white p-1 text-left shadow-lg dark:border-slate-700 dark:bg-slate-900">
                        {acts.map((a) => <button key={a.label} type="button" onClick={() => { setMenu(null); a.on(); }}
                          className={`rounded-lg px-3 py-2 text-left text-sm font-medium hover:bg-slate-50 dark:hover:bg-slate-800 ${"danger" in a && a.danger ? "text-rose-700 dark:text-rose-300" : "text-slate-700 dark:text-slate-200"}`}>{a.label}</button>)}
                      </span>
                    </>}
                  </td>
                </tr>,
                open === r.id && <tr key={`${r.id}-d`} className="border-b border-slate-100 bg-slate-50/60 dark:border-slate-800 dark:bg-slate-800/30"><td colSpan={8} className="p-4">{card(r, n - 1)}</td></tr>,
              ];
            })}
          </tbody>
        </table>
      </div>
      <div className="flex flex-wrap items-center gap-4 rounded-2xl border border-slate-200 bg-white px-5 py-3 text-sm shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <span className="text-slate-600 dark:text-slate-300">Showing <b>{(page - 1) * per + 1}–{Math.min(page * per, rows.length)}</b> of <b>{rows.length}</b> skill{rows.length === 1 ? "" : "s"}</span>
        <label className="ml-auto flex items-center gap-2 text-slate-600 dark:text-slate-300">Rows per page:
          <select value={per} onChange={(e) => setPer(Number(e.target.value))} className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 font-semibold dark:border-slate-700 dark:bg-slate-900">
            {[10, 25, 50].map((x) => <option key={x} value={x}>{x}</option>)}</select></label>
        <span className="flex items-center gap-1.5">
          <button type="button" aria-label="Previous page" disabled={page === 1} onClick={() => setPage(page - 1)} className="rounded-lg border border-slate-200 p-2 disabled:opacity-40 dark:border-slate-700"><Icon name="chevL" className="h-4 w-4" /></button>
          {nums.map((x, k) => x === 0 ? <span key={`gap${k}`} className="px-1 text-slate-400">…</span>
            : <button key={x} type="button" onClick={() => setPage(x)} className={`min-w-9 rounded-lg px-3 py-1.5 font-semibold ${x === page ? "bg-brand-600 text-white" : "border border-slate-200 text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200"}`}>{x}</button>)}
          <button type="button" aria-label="Next page" disabled={page === pages} onClick={() => setPage(page + 1)} className="rounded-lg border border-slate-200 p-2 disabled:opacity-40 dark:border-slate-700"><Icon name="chevR" className="h-4 w-4" /></button>
        </span>
      </div>
    </div>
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
