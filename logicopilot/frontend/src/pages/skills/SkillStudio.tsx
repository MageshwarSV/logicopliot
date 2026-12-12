/** Skill Studio (2026-12-01) - teach Cargora by voice. A module application of its own (like
 *  Knowledge Hub), Super Admin only, opened from the header's app icons in a new tab.
 *
 *  An experienced documentation specialist speaks (or types) a rule; Cargora turns the note into
 *  rule cards filed under the right Skill Set and Skill, written on standard field names (never
 *  one ERP's codes). Cards are edited and saved as drafts, then approved or retired.
 *  First version: capture and store only - nothing in the job pipeline reads these rules yet. */
import { Fragment, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { LearningChanges, NightRuns, ScreenWork } from "../super-admin/ErpLearningPage";
import { ErpScreenMapView } from "../super-admin/ErpScreenMapPage";
import { ErpRegister } from "./ErpRegister";
import * as api from "../../api/skills";
import * as myApi from "../../api/mySkills";
import { CustomerRequests } from "./CustomerRequests";
import { ProposalBox } from "./ProposalBox";
import type { Condition, JobOption, RuleCard, TestResult, TemplateDetail, TemplateOption, RuleStatus, SkillLevel, SkillMeta, SkillRule, SkillSetItem, Understood } from "../../api/skills";
import { apiError } from "../../api/onboardingTemplate";
import { listTenants } from "../../api/tenants";
import { formatDate, formatDateTime } from "../../utils/dateTime";
import { indianUtterance } from "../../utils/indianVoice";
import { AppShell } from "../../components/AppShell";
import { sideCount, sideHead, sideLink, sideSubLink } from "../../components/sideNav";

const TYPE_LABEL: Record<string, string> = {
  match_preference: "Match preference", default_value: "Default value", field_source: "Field source",
  validation: "Validation", cross_document: "Cross-document", document_requirement: "Document requirement",
  classification_hint: "Classification hint", mapping: "Mapping", exception_routing: "Exception routing",
  knowledge_note: "Knowledge note",
};
const CHECK_TYPES = new Set(["validation", "cross_document", "document_requirement", "exception_routing"]);
const STATUS_TONE: Record<RuleStatus, string> = {
  draft: "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300",
  approved: "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300",
  paused: "bg-orange-50 text-orange-700 dark:bg-orange-500/10 dark:text-orange-300",
  retired: "bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300",
};
const field = "rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-sm focus:border-brand-400 focus:outline-none focus:ring-2 focus:ring-brand-100 dark:border-slate-700 dark:bg-slate-900 dark:focus:ring-brand-500/20";
const input = `w-full ${field}`;
const btn = "rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800";
const btnPrimary = "rounded-lg bg-brand-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-brand-700 disabled:opacity-50";

function whereText(r: SkillRule) {
  return [
    r.applies_in === "erp" ? `In ERP${r.erp_name ? ` (${r.erp_name})` : ""}` : "In Cargora",
    r.scope_kind === "customer" ? r.tenant_name || "One customer" : "All customers",
    r.template_name || r.stream || "All shipment types",
    r.applies_in === "erp" ? r.erp_screen : [r.page_name, r.job_field_display].filter(Boolean).join(" › "),
    r.party_name,
  ].filter(Boolean).join(" · ");
}

function condText(c: Condition) {
  const v = Array.isArray(c.value) ? c.value.join(", ") : c.value ?? "";
  return `${c.field} ${c.op.replace(/_/g, " ")}${c.op === "exists" || c.op === "missing" ? "" : ` "${v}"`}`;
}

/** Skill Studio's own menu (2026-12-04): everything about teaching, learning and applying skills, in
 *  groups. Each view has its own address under /skills, so a link or a refresh lands on the same page. */
type View = "overview" | "teach" | "review" | "requests" | "all" | "library" | "apply" | "changes" | "screen-work" | "screen-map" | "runs" | "register" | "switches" | "skill" | "customers";
/** All skills, one page per level (2026-12-04) - the same five levels as the tiles; inside a page,
 *  the kind (created / Cargora-learned / built-in) and the status are filters. */
type Category = SkillLevel;
const CATEGORIES: { key: Category; label: string; icon: string }[] = [
  { key: "trade", label: "Trade-wide", icon: "🌐" },
  { key: "tenant", label: "Customer-wise", icon: "🏢" },
  { key: "importer", label: "Importer-wise", icon: "👤" },
  { key: "stream", label: "Shipment Type-wise", icon: "✈️" },
  { key: "import_export", label: "Import / Export", icon: "⇄" },
];
const CATEGORY_KEYS = new Set<string>(CATEGORIES.map((c) => c.key));
const NAV: { group: string; items: { view: View; label: string; icon: string; sub?: boolean }[] }[] = [
  { group: "", items: [{ view: "overview", label: "Overview", icon: "🏠" }] },
  { group: "Skills", items: [
    { view: "teach", label: "Teach a skill", icon: "🎙" },
    { view: "review", label: "To review", icon: "📝" },
    { view: "requests", label: "Customer requests", icon: "📨" },
    { view: "all", label: "All skills", icon: "📚", sub: true },
    { view: "library", label: "Skill library", icon: "🗂" },
    { view: "apply", label: "Apply to jobs", icon: "🧩" },
  ] },
  { group: "Learning (from the ERP)", items: [
    { view: "changes", label: "What changed", icon: "🔍" },
    { view: "screen-work", label: "Screen-only work", icon: "🖥" },
    { view: "screen-map", label: "ERP screen map", icon: "🗺" },
    { view: "runs", label: "Night runs", icon: "🌙" },
    { view: "register", label: "ERP job register", icon: "📋" },
  ] },
  { group: "Settings", items: [{ view: "customers", label: "Customer access", icon: "🏢" }, { view: "switches", label: "Switches", icon: "⚙️" }] },
];
const VIEWS = new Set<string>([...NAV.flatMap((g) => g.items.map((i) => i.view)), "skill"]);
/** A skill's own page: /skills/skill/<id> (opened in a new tab from a list). */
export const skillHref = (id: string) => `/skills/skill/${encodeURIComponent(id)}`;

export function SkillStudioPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const seg = location.pathname.replace(/^\/skills\/?/, "").split("/")[0];
  const view: View = !seg ? "overview" : VIEWS.has(seg) ? (seg as View) : "overview";
  const seg2 = location.pathname.replace(/^\/skills\/?/, "").split("/")[1] || "";
  const category: Category | null = view === "all" && CATEGORY_KEYS.has(seg2) ? (seg2 as Category) : null;
  const skillId = view === "all" ? params.get("skill") : null;
  // The customer picked in All skills stays picked while moving between its levels (?customer=).
  const keepCustomer = params.get("customer");
  const go = (v: View, skill?: string | null) => {
    const q = new URLSearchParams();
    if (skill) q.set("skill", skill);
    if (keepCustomer && (v === "all" || v === "review")) q.set("customer", keepCustomer);
    navigate(`/skills${v === "overview" ? "" : `/${v}`}${q.toString() ? `?${q}` : ""}`);
  };
  const goCategory = (c: Category) => navigate(`/skills/all/${c}${keepCustomer ? `?customer=${encodeURIComponent(keepCustomer)}` : ""}`);
  const catTitle = (c: Category) => CATEGORIES.find((x) => x.key === c)?.label || "";
  const [sets, setSets] = useState<SkillSetItem[]>([]);
  const [meta, setMeta] = useState<SkillMeta | null>(null);
  const [reload, setReload] = useState(0);
  const pick = (id: string | null) => go("all", id);
  const [error, setError] = useState("");

  useEffect(() => {
    api.getLibrary().then(setSets).catch((e) => setError(apiError(e, "Could not load the Skill Library.")));
  }, [reload]);
  useEffect(() => { api.getMeta().then(setMeta).catch(() => undefined); }, []);

  const allSkills = useMemo(() => sets.flatMap((s) => s.skills.map((k) => ({ ...k, setName: s.name }))), [sets]);
  const selected = allSkills.find((k) => k.id === skillId) || null;
  const totals = useMemo(() => allSkills.reduce((a, k) => ({
    draft: a.draft + (k.rules.draft || 0), approved: a.approved + (k.rules.approved || 0), paused: a.paused + (k.rules.paused || 0),
  }), { draft: 0, approved: 0, paused: 0 }), [allSkills]);
  const [requestsWaiting, setRequestsWaiting] = useState(0);
  useEffect(() => { myApi.getSkillRequests("pending").then((x) => setRequestsWaiting(x.waiting)).catch(() => undefined); }, [reload]);
  const badge: Partial<Record<View, number>> = { review: totals.draft + totals.paused, requests: requestsWaiting };
  const changed = () => setReload((n) => n + 1);

  return (
    <AppShell title="Skill Studio" portal="product" portalLabel="Skill Studio"
      subtitle="Teach Cargora, let it learn from the ERP, and choose where skills are applied. Skills are stored in Cargora's own words, so they work with any ERP."
      actions={<a href="/" className="hidden text-xs font-semibold text-slate-500 hover:text-brand-600 md:block">Cargora app ↗</a>}
      menu={
        <div className="space-y-1">
          {NAV.map((g) => (
            <div key={g.group || "top"} className="space-y-1">
              {g.group && <p className={sideHead}>{g.group}</p>}
              {g.items.map((it) => it.sub ? (
                <div key={it.view} className="space-y-0.5">
                  <button type="button" onClick={() => go("all")} className={sideLink(view === it.view && !category)}>
                    <span className="w-5 text-center" aria-hidden>{it.icon}</span>
                    <span className="flex-1">{it.label}</span>
                  </button>
                  {CATEGORIES.map((c) => (
                    <button key={c.key} type="button" onClick={() => goCategory(c.key)} className={sideSubLink(category === c.key)}>
                      <span className="w-4 text-center text-[10px]" aria-hidden>{c.icon}</span>{c.label}
                    </button>
                  ))}
                </div>
              ) : (
                <button key={it.view} type="button" onClick={() => go(it.view)} className={sideLink(view === it.view)}>
                  <span className="w-5 text-center" aria-hidden>{it.icon}</span>
                  <span className="flex-1">{it.label}</span>
                  {!!badge[it.view] && <span className={sideCount(it.view === "review" || it.view === "requests")}>{badge[it.view]}</span>}
                </button>
              ))}
            </div>
          ))}
        </div>
      }>
        <div className="mx-auto grid w-full max-w-6xl gap-6">
          {error && <p className="rounded-lg bg-rose-50 px-4 py-2 text-sm text-rose-700">{error}</p>}
          {view === "overview" && <Overview onGo={go} />}
          {view === "skill" && seg2 && <AllSkills key={`one-${seg2}`} only={decodeURIComponent(seg2)} skillId={null} title="Skill" onChanged={changed} onTeach={() => go("teach")} />}
          {view === "teach" && meta && <TeachPanel sets={sets} meta={meta} onSaved={changed} onOpenRules={() => go("review")} />}
          {view === "review" && <AllSkills key="review" review skillId={null} title="To review"
            description="Skills waiting for a person: drafts taught in Skill Studio, skills Cargora suggested from ERP corrections, and skills the watch paused because they were often wrong."
            onChanged={changed} onTeach={() => go("teach")} />}
          {view === "all" && <AllSkills key={`${category || "every"}-${skillId || ""}`} skillId={skillId} category={category}
            title={selected ? `${selected.setName} › ${selected.name}` : category ? catTitle(category) : "All skills"}
            description={selected?.description || (category ? LEVEL_HELP[category] : undefined)} onChanged={changed} onTeach={() => go("teach")} />}
          {view === "library" && <LibraryOverview sets={sets} onPick={pick} />}
          {view === "apply" && <ApplyToJobs />}
          {view === "requests" && <CustomerRequests onChanged={changed} />}
          {view === "changes" && <LearningChanges />}
          {view === "screen-work" && <ScreenWork />}
          {view === "screen-map" && <ErpScreenMapView />}
          {view === "runs" && <NightRuns />}
          {view === "register" && <ErpRegister />}
          {view === "switches" && <ApplyPanel />}
          {view === "customers" && <CustomerAccess />}
        </div>
    </AppShell>
  );
}

// ---------------------------------------------------------------- overview

/** The page Skill Studio opens on: the three switches, what waits for review, last night's run,
 *  how often approved skills were right, and which skills the watch paused. Read only - each tile
 *  links to the page where the change is made. */
function Overview({ onGo }: { onGo: (v: View) => void }) {
  const [apply, setApply] = useState<api.ApplyOverview | null>(null);
  const [rules, setRules] = useState<SkillRule[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api.getApply().then(setApply).catch((e) => setError(apiError(e, "Could not load the switches.")));
    api.listRules({}).then(setRules).catch((e) => setError(apiError(e, "Could not load the skills.")));
  }, []);
  const all = rules || [];
  const drafts = all.filter((r) => r.status === "draft");
  const suggested = drafts.filter((r) => r.origin === "learned").length;
  const paused = all.filter((r) => r.status === "paused");
  const approved = all.filter((r) => r.status === "approved");
  const right = all.reduce((a, r) => a + (r.use?.right || 0), 0);
  const wrong = all.reduce((a, r) => a + (r.use?.wrong || 0), 0);
  const applied = all.reduce((a, r) => a + (r.use?.applied || 0), 0);
  const pct = right + wrong ? Math.round((right / (right + wrong)) * 100) : null;
  const inAction = approved.filter((r) => r.customer_applying).length;
  const countOn = (k: api.SkillOrigin) => apply?.customers.filter((c) => c[k].enabled).length ?? 0;
  const tile = "rounded-xl border border-slate-200 bg-white p-4 text-left dark:border-slate-800 dark:bg-slate-900";
  const small = "text-[11px] font-semibold uppercase tracking-wider text-slate-400";
  const big = "mt-1 text-3xl font-bold tabular-nums text-slate-800 dark:text-slate-100";
  const last = apply?.learning.last_run;
  const onOff = (on: boolean, text: string) => (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-xs font-semibold ${on ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300" : "bg-slate-100 text-slate-500 dark:bg-slate-800"}`}>
      <i className={`h-1.5 w-1.5 rounded-full ${on ? "bg-emerald-500" : "bg-slate-400"}`} />{text}
    </span>
  );
  return (
    <section className="grid gap-5">
      <div>
        <h2 className="text-2xl font-bold text-slate-900 dark:text-slate-50">Overview</h2>
        <p className="mt-1 text-sm text-slate-500">Where self-learning stands today.</p>
      </div>
      {error && <p className="text-sm text-rose-600">{error}</p>}
      <p className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-2 text-xs text-amber-800 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200">
        Approved skills are checked against the ERP's final values on every job (preview). They set values in a customer's ERP Excel only after that customer is switched on in Skills › Apply to jobs.
      </p>

      <div className={tile}>
        <p className={small}>Switches</p>
        {apply === null ? <p className="mt-2 text-sm text-slate-400">Loading…</p> : (
          <div className="mt-2 flex flex-wrap gap-x-6 gap-y-2 text-sm text-slate-700 dark:text-slate-200">
            <button type="button" onClick={() => onGo("switches")} className="hover:text-brand-700">1 · Learn from the ERP {onOff(apply.learning.on, apply.learning.on ? "On" : "Off")}</button>
            <button type="button" onClick={() => onGo("apply")} className="inline-flex items-center gap-1.5 hover:text-brand-700"><i className={`h-2.5 w-2.5 rounded-sm ${ORIGIN_TONE.created.dot}`} />2 · Apply created skills {onOff(countOn("created") > 0, `${countOn("created")} of ${apply.customers.length} customers`)}</button>
            <button type="button" onClick={() => onGo("apply")} className="inline-flex items-center gap-1.5 hover:text-brand-700"><i className={`h-2.5 w-2.5 rounded-sm ${ORIGIN_TONE.learned.dot}`} />3 · Apply Cargora-learned skills {onOff(countOn("learned") > 0, `${countOn("learned")} of ${apply.customers.length} customers`)}</button>
          </div>
        )}
      </div>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <button type="button" onClick={() => onGo("review")} className={`${tile} hover:border-amber-300`}>
          <p className={small}>To review</p>
          <p className={big}>{rules === null ? "…" : drafts.length + paused.length}</p>
          <p className="flex flex-wrap items-center gap-x-2 text-xs text-slate-500">
            <span className="inline-flex items-center gap-1"><i className={`h-2 w-2 rounded-sm ${ORIGIN_TONE.created.dot}`} />{drafts.length - suggested} created</span>
            <span className="inline-flex items-center gap-1"><i className={`h-2 w-2 rounded-sm ${ORIGIN_TONE.learned.dot}`} />{suggested} Cargora learned</span>
            <span>· {paused.length} paused</span>
          </p>
        </button>
        <button type="button" onClick={() => onGo("all")} className={`${tile} hover:border-emerald-300`}>
          <p className={small}>Approved</p>
          <p className={big}>{rules === null ? "…" : approved.length}</p>
          <p className="text-xs text-slate-500">{inAction} in action (customer switched on)</p>
        </button>
        <div className={tile}>
          <p className={small}>Right against the ERP</p>
          <p className={`${big} ${pct === null ? "" : pct >= (apply?.watch.min_accuracy ?? 0.8) * 100 ? "!text-emerald-700 dark:!text-emerald-300" : "!text-rose-700 dark:!text-rose-300"}`}>{pct === null ? "–" : `${pct}%`}</p>
          <p className="text-xs text-slate-500">{right + wrong ? `${right} of ${right + wrong} checks` : "not checked yet"}{applied ? ` · applied ${applied}` : ""}</p>
        </div>
        <button type="button" onClick={() => onGo("runs")} className={`${tile} hover:border-brand-300`}>
          <p className={small}>Last night's run</p>
          {last ? <>
            <p className="mt-1 text-lg font-bold text-slate-800 dark:text-slate-100">{last.status}</p>
            <p className="text-xs text-slate-500">{last.kind}{last.at ? ` · ${formatDateTime(last.at)}` : ""}</p>
            {Object.keys(last.counts).length > 0 && <p className="text-xs text-slate-500">{Object.entries(last.counts).map(([k, v]) => `${k} ${v}`).join(", ")}</p>}
          </> : <p className="mt-1 text-sm text-slate-500">{apply === null ? "…" : "No run yet"}</p>}
        </button>
      </div>

      {paused.length > 0 && (
        <div className="rounded-xl border border-orange-200 bg-orange-50/60 p-4 dark:border-orange-500/30 dark:bg-orange-500/10">
          <p className="text-sm font-semibold text-orange-800 dark:text-orange-200">Paused by the watch - often wrong against the ERP, not applied until approved again</p>
          <ul className="mt-2 space-y-1 text-sm text-orange-900 dark:text-orange-100">
            {paused.slice(0, 8).map((r) => (
              <li key={r.id}>{r.title}{r.tenant_name ? ` · ${r.tenant_name}` : ""}{r.use ? ` · right ${r.use.right} of ${r.use.right + r.use.wrong}` : ""}</li>
            ))}
          </ul>
          <button type="button" onClick={() => onGo("review")} className="mt-2 text-xs font-semibold text-orange-800 hover:underline dark:text-orange-200">Review them →</button>
        </div>
      )}
    </section>
  );
}

// ---------------------------------------------------------------- library overview

/** The whole library at a glance: Skill Set -> Skill area, with how many skills each has as Draft,
 *  Approved and In action (approved, and its customer is switched on for that kind of skill). */
function LibraryOverview({ sets, onPick }: { sets: SkillSetItem[]; onPick: (skillId: string) => void }) {
  const skills = sets.flatMap((s) => s.skills);
  const sum = (k: RuleStatus) => skills.reduce((a, x) => a + (x.rules[k] || 0), 0);
  const draft = sum("draft"), approved = sum("approved"), retired = sum("retired");
  const builtin = skills.reduce((a, x) => a + (x.rules.builtin || 0), 0);
  const [acting, setActing] = useState<Record<string, number>>({});
  useEffect(() => {
    api.listRules({ status: "approved" }).then((rs) => {
      const c: Record<string, number> = {};
      for (const r of rs) if (r.status === "approved" && r.customer_applying) c[r.skill_id] = (c[r.skill_id] || 0) + 1;
      setActing(c);
    }).catch(() => undefined);
  }, [sets]);
  const inAction = Object.values(acting).reduce((a, n) => a + n, 0);
  const withRules = skills.filter((x) => (x.rules.draft || 0) + (x.rules.approved || 0) > 0).length;
  const proposed = skills.filter((x) => x.status === "proposed").length;
  const stage = "flex-1 rounded-xl border p-4";
  const num = (n: number, tone: string) => (
    <span className={`inline-flex min-w-7 justify-center rounded-md px-1.5 py-0.5 text-xs font-semibold tabular-nums ${n ? tone : "text-slate-300 dark:text-slate-600"}`}>{n || "–"}</span>
  );
  return (
    <section className="grid gap-5">
      <div className="flex flex-col gap-3 md:flex-row md:items-stretch">
        <div className={`${stage} border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900`}>
          <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">Draft</p>
          <p className="mt-1 text-3xl font-bold tabular-nums text-slate-800 dark:text-slate-100">{draft}</p>
          <p className="text-xs text-slate-500">taught, waiting to be checked</p>
        </div>
        <span className="hidden self-center text-2xl text-slate-300 md:block">→</span>
        <div className={`${stage} border-emerald-200 bg-emerald-50/60 dark:border-emerald-500/30 dark:bg-emerald-500/10`}>
          <p className="text-[11px] font-semibold uppercase tracking-wider text-emerald-700 dark:text-emerald-300">Approved</p>
          <p className="mt-1 text-3xl font-bold tabular-nums text-emerald-800 dark:text-emerald-200">{approved}</p>
          <p className="text-xs text-emerald-700/80 dark:text-emerald-300/80">checked, ready to be used</p>
        </div>
        <span className="hidden self-center text-2xl text-slate-300 md:block">→</span>
        <div className={`${stage} border-dashed border-brand-300 bg-brand-50/50 dark:border-brand-500/40 dark:bg-brand-500/10`}>
          <p className="text-[11px] font-semibold uppercase tracking-wider text-brand-700 dark:text-brand-300">In action</p>
          <p className="mt-1 text-3xl font-bold tabular-nums text-brand-800 dark:text-brand-200">{inAction}</p>
          <p className="text-xs text-brand-700/80 dark:text-brand-300/80">approved, and the customer is switched on</p>
        </div>
      </div>
      <p className="text-xs text-slate-500">
        {sets.length} skill sets · {skills.length} skill areas · {withRules} with skills
        {proposed ? ` · ${proposed} proposed by teaching notes` : ""}{retired ? ` · ${retired} retired` : ""}
        {builtin ? <> · <span className="inline-flex items-center gap-1"><i className={`h-2 w-2 rounded-sm ${ORIGIN_TONE.builtin.dot}`} />{builtin} built-in (rules Cargora already follows - read-only)</span></> : ""}
      </p>

      <div className="grid gap-4 lg:grid-cols-2">
        {sets.map((s, i) => {
          const d = s.skills.reduce((a, x) => a + (x.rules.draft || 0), 0);
          const ap = s.skills.reduce((a, x) => a + (x.rules.approved || 0), 0);
          const total = d + ap;
          return (
            <article key={s.id} className="flex flex-col rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
              <header className="flex items-start gap-3 border-b border-slate-100 px-4 py-3 dark:border-slate-800">
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-brand-100 text-sm font-bold text-brand-700 dark:bg-brand-500/15 dark:text-brand-300">{i + 1}</span>
                <div className="min-w-0 flex-1">
                  <h3 className="font-semibold text-slate-900 dark:text-slate-50">{s.name}</h3>
                  <p className="text-xs text-slate-500">{s.description}</p>
                </div>
                <div className="w-24 shrink-0 text-right">
                  <p className="text-xs tabular-nums text-slate-500">{total} skill{total === 1 ? "" : "s"}</p>
                  <div className="mt-1 flex h-1.5 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                    {total > 0 && <>
                      <i className="block bg-emerald-500" style={{ width: `${(ap / total) * 100}%` }} />
                      <i className="block bg-slate-400" style={{ width: `${(d / total) * 100}%` }} />
                    </>}
                  </div>
                </div>
              </header>
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-[10px] uppercase tracking-wider text-slate-400">
                    <th className="px-4 py-1.5 text-left font-semibold">Skill area</th>
                    <th className="w-16 py-1.5 text-center font-semibold">Draft</th>
                    <th className="w-20 py-1.5 text-center font-semibold">Approved</th>
                    <th className="w-20 py-1.5 text-center font-semibold">In action</th>
                    <th className="w-16 py-1.5 pr-3 text-center font-semibold" title="Rules Cargora already follows (template settings and code) - read-only">Built-in</th>
                  </tr>
                </thead>
                <tbody>
                  {s.skills.map((k) => (
                    <tr key={k.id} onClick={() => onPick(k.id)} title={k.description}
                      className="cursor-pointer border-t border-slate-50 hover:bg-brand-50/60 dark:border-slate-800/60 dark:hover:bg-brand-500/10">
                      <td className="px-4 py-1.5">
                        <span className={(k.rules.draft || k.rules.approved) ? "text-slate-800 dark:text-slate-100" : "text-slate-500"}>{k.name}</span>
                        {k.status === "proposed" && <span className="ml-2 rounded-full bg-amber-50 px-1.5 text-[10px] font-semibold text-amber-700 dark:bg-amber-500/10 dark:text-amber-300">proposed</span>}
                      </td>
                      <td className="text-center">{num(k.rules.draft || 0, "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-200")}</td>
                      <td className="text-center">{num(k.rules.approved || 0, "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300")}</td>
                      <td className="text-center">{num(acting[k.id] || 0, "bg-brand-50 text-brand-700 dark:bg-brand-500/10 dark:text-brand-300")}</td>
                      <td className="pr-3 text-center">{num(k.rules.builtin || 0, "bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-200")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </article>
          );
        })}
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- teach

function TeachPanel({ sets, meta, onSaved, onOpenRules }: { sets: SkillSetItem[]; meta: SkillMeta; onSaved: () => void; onOpenRules: () => void }) {
  const [customerId, setCustomerId] = useState("");
  const [text, setText] = useState("");            // what was said, any language
  const [english, setEnglish] = useState("");      // the English window - rules are built from this
  const [language, setLanguage] = useState("");
  const [translating, setTranslating] = useState(false);
  const translatedFor = useRef("");                // the `text` the English window was made from
  const [noteId, setNoteId] = useState<string | null>(null);
  const [recording, setRecording] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [busy, setBusy] = useState<"" | "transcribe" | "understand" | "save">("");
  const [error, setError] = useState("");
  const [result, setResult] = useState<Understood | null>(null);
  const [cards, setCards] = useState<(RuleCard & { keep: boolean })[]>([]);
  const [answer, setAnswer] = useState("");
  const [step, setStep] = useState(1);
  const [savedSkills, setSavedSkills] = useState<SkillRule[]>([]);
  const [testing, setTesting] = useState<string | null>(null);
  const rec = useRef<MediaRecorder | null>(null);
  const chunks = useRef<Blob[]>([]);
  const timer = useRef<number | null>(null);

  useEffect(() => () => { if (timer.current) window.clearInterval(timer.current); }, []);

  const doTranslate = async (source: string) => {
    translatedFor.current = source;
    setTranslating(true);
    try {
      const out = await api.translate(source);
      if (translatedFor.current === source) { setEnglish(out.english); setLanguage(out.language); }
    } catch (e) {
      setError(apiError(e, "Could not show the note in English. Type the English yourself."));
    } finally { setTranslating(false); }
  };
  // Whatever language was typed, the English window follows a moment after typing stops.
  useEffect(() => {
    const src = text.trim();
    if (!src || recording || busy === "transcribe" || src === translatedFor.current) return;
    const t = window.setTimeout(() => { void doTranslate(src); }, 1200);
    return () => window.clearTimeout(t);
  }, [text, recording, busy]);

  const start = async () => {
    setError("");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const type = ["audio/webm", "audio/mp4", "audio/ogg"].find((t) => MediaRecorder.isTypeSupported?.(t)) || "";
      const r = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
      chunks.current = [];
      r.ondataavailable = (e) => { if (e.data.size) chunks.current.push(e.data); };
      r.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(chunks.current, { type: r.mimeType || "audio/webm" });
        const ext = (r.mimeType || "").includes("mp4") ? "m4a" : (r.mimeType || "").includes("ogg") ? "ogg" : "webm";
        setBusy("transcribe");
        try {
          const out = await api.sendVoice(blob, `note.${ext}`);
          setNoteId(out.note_id);
          const said = text.trim() ? `${text.trim()}\n${out.transcript}` : out.transcript;
          setText(said);
          if (out.english) {
            translatedFor.current = said.trim();
            setEnglish((e) => (e.trim() ? `${e.trim()}\n${out.english}` : out.english));
            setLanguage(out.language);
          }
        } catch (e) {
          setError(apiError(e, "Could not turn the recording into text."));
        } finally { setBusy(""); }
      };
      r.start();
      rec.current = r;
      setRecording(true); setSeconds(0);
      timer.current = window.setInterval(() => setSeconds((s) => s + 1), 1000);
    } catch {
      setError("The microphone could not be opened. Allow microphone access for this site, or type the note.");
    }
  };
  const stop = () => {
    rec.current?.stop();
    setRecording(false);
    if (timer.current) window.clearInterval(timer.current);
  };

  const runUnderstand = async (extra = "") => {
    const said = extra ? `${text.trim()}\n${extra}` : text;
    const eng = extra ? `${(english || text).trim()}\n${extra}` : english || text;
    if (extra) { translatedFor.current = said.trim(); setText(said); setEnglish(eng); }
    setBusy("understand"); setError("");
    try {
      const out = await api.understand(eng, said, noteId, customerId || null);
      setNoteId(out.note_id);
      setResult(out);
      setCards(out.rules.map((c) => ({ ...c, keep: true, tenant_id: c.tenant_id ?? (c.scope_kind === "customer" ? customerId || null : null) })));
      setAnswer("");
      setStep(2);
    } catch (e) {
      setError(apiError(e, "Could not understand the note."));
    } finally { setBusy(""); }
  };

  const save = async () => {
    const keep = cards.filter((c) => c.keep);
    if (!keep.length) return;
    setBusy("save"); setError("");
    try {
      // eslint-disable-next-line @typescript-eslint/no-unused-vars
      const clean = keep.map(({ keep: _k, skill_key: _s, skill_name: _n, confidence: _c, unknown_fields: _u, where_done: _w, template_name: _t, ...c }) => c);
      let added: SkillRule[];
      if (savedSkills.length === clean.length) {
        // Came back after adding: update the same drafts (their test is cleared and run again).
        // eslint-disable-next-line @typescript-eslint/no-unused-vars
        added = await Promise.all(clean.map(({ proposed_skill: _p, skill_id, ...c }, i) =>
          api.patchRule(savedSkills[i].id, { ...(c as Partial<SkillRule>), ...(skill_id ? { skill_id } : {}) })));
      } else {
        added = await api.saveRules(noteId, clean);
      }
      setSavedSkills(added);
      setStep(4);
      onSaved();
    } catch (e) {
      setError(apiError(e, "Could not add the skill."));
    } finally { setBusy(""); }
  };

  const runTest = async (r: SkillRule) => {
    setTesting(r.id); setError("");
    try {
      const out = await api.testRule(r.id);
      setSavedSkills((xs) => xs.map((x) => (x.id === r.id ? { ...x, ...out.rule } : x)));
    } catch (e) { setError(apiError(e, "Could not test the skill.")); } finally { setTesting(null); }
  };
  const approve = async (r: SkillRule) => {
    setError("");
    try {
      const out = await api.patchRule(r.id, { status: "approved" });
      setSavedSkills((xs) => xs.map((x) => (x.id === r.id ? { ...x, ...out } : x)));
      onSaved();
    } catch (e) { setError(apiError(e, "Could not approve the skill.")); }
  };
  const reset = () => {
    setStep(1); setText(""); setEnglish(""); setLanguage(""); translatedFor.current = ""; setResult(null);
    setCards([]); setNoteId(null); setSavedSkills([]); setError(""); setAnswer("");
  };

  const kept = cards.filter((c) => c.keep);
  const mm = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  const STEPS = ["Say it", "Check the skill", "Where it applies", "Add & test", "Finish"];
  const footer = (back: (() => void) | null, next: ReactNode) => (
    <div className="mt-6 flex items-center justify-between gap-3 border-t border-slate-100 pt-4 dark:border-slate-800">
      {back ? <button type="button" className={btn} disabled={busy !== ""} onClick={back}>← Back</button> : <span />}
      <div className="flex items-center gap-3">{error && <span className="text-sm text-rose-600">{error}</span>}{next}</div>
    </div>
  );

  return (
    <section className="rounded-2xl border border-slate-200 bg-white shadow-sm dark:border-slate-800 dark:bg-slate-900">
      <ol className="flex flex-wrap gap-y-2 border-b border-slate-100 px-6 py-4 dark:border-slate-800">
        {STEPS.map((label, i) => {
          const n = i + 1;
          const state = n < step ? "done" : n === step ? "now" : "todo";
          return (
            <li key={label} className="flex items-center">
              <span className={`flex h-7 w-7 items-center justify-center rounded-full text-xs font-bold ${state === "done" ? "bg-emerald-500 text-white" : state === "now" ? "bg-brand-600 text-white ring-4 ring-brand-100 dark:ring-brand-500/20" : "bg-slate-100 text-slate-400 dark:bg-slate-800"}`}>
                {state === "done" ? "✓" : n}
              </span>
              <span className={`ml-2 text-sm ${state === "now" ? "font-semibold text-slate-900 dark:text-slate-50" : state === "done" ? "text-slate-600 dark:text-slate-300" : "text-slate-400"}`}>{label}</span>
              {n < STEPS.length && <span className="mx-3 h-px w-6 bg-slate-200 dark:bg-slate-700" />}
            </li>
          );
        })}
      </ol>

      <div className="p-6">
        {step === 1 && <>
          <h2 className="text-lg font-bold text-slate-900 dark:text-slate-50">Step 1 · Say the skill</h2>
          <p className="text-sm text-slate-500">Speak the way you would explain it to a new joiner - in Tamil, Hindi or English - or type it.</p>
          <label className="mt-4 flex items-center gap-2 text-sm text-slate-600 dark:text-slate-300">
            Teaching for
            <select value={customerId} onChange={(e) => setCustomerId(e.target.value)} className={`${field} w-60`}>
              <option value="">All customers (general)</option>
              {meta.customers.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </label>
          <div className="mt-5 flex flex-wrap items-center gap-4">
            <button type="button" onClick={recording ? stop : start} disabled={busy !== ""} aria-label={recording ? "Stop recording" : "Start recording"}
              className={`flex h-16 w-16 items-center justify-center rounded-full text-white shadow-lg transition disabled:opacity-50 ${recording ? "bg-rose-600 ring-8 ring-rose-100 dark:ring-rose-500/20" : "bg-brand-600 ring-8 ring-brand-100 hover:bg-brand-700 dark:ring-brand-500/20"}`}>
              {recording ? <span className="h-5 w-5 rounded-sm bg-white" /> : <MicGlyph className="h-7 w-7" />}
            </button>
            <div className="text-sm">
              {recording ? <p className="font-mono text-rose-600"><span className="animate-pulse">●</span> Recording {mm} · tap to stop</p>
                : busy === "transcribe" ? <p className="text-brand-600">Turning your voice into text…</p>
                  : <p className="text-slate-500">Tap the mic and speak, or type below.</p>}
            </div>
          </div>
          <div className="mt-4 grid gap-3 md:grid-cols-2">
            <label className="grid gap-1">
              <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">What you said · any language</span>
              <textarea value={text} onChange={(e) => setText(e.target.value)} rows={6}
                placeholder={'e.g. "Nokia-ku insurance percentage eppavume 0.018"'} className={`${input} text-[15px]`} />
            </label>
            <label className="grid gap-1">
              <span className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-wider text-brand-600 dark:text-brand-300">
                In English · the skill is built from this
                {translating ? <span className="font-normal normal-case tracking-normal text-slate-400">translating…</span>
                  : language && <span className="rounded-full bg-brand-50 px-2 font-normal normal-case tracking-normal text-brand-700 dark:bg-brand-500/10 dark:text-brand-300">from {language}</span>}
                {text.trim() && !translating && <button type="button" className="ml-auto font-semibold normal-case tracking-normal text-brand-600 hover:underline" onClick={() => void doTranslate(text.trim())}>Translate again</button>}
              </span>
              <textarea value={english} onChange={(e) => setEnglish(e.target.value)} rows={6} placeholder="The English appears here. Correct it if anything is wrong."
                className={`${input} border-brand-200 bg-brand-50/40 text-[15px] dark:border-brand-500/30 dark:bg-brand-500/5`} />
            </label>
          </div>
          {footer(null, <button type="button" className={btnPrimary} disabled={!(english || text).trim() || recording || translating || busy !== ""}
            onClick={() => runUnderstand()}>{busy === "understand" ? "Understanding…" : "Next →"}</button>)}
        </>}

        {step === 2 && result && <>
          <h2 className="text-lg font-bold text-slate-900 dark:text-slate-50">Step 2 · Check the skill</h2>
          <p className="text-sm text-slate-500">{cards.length === 1 ? "This is the skill Cargora understood. Check it reads right and correct anything." : `Cargora understood ${cards.length} skills. Check each one; untick any you do not want.`}</p>
          {result.questions.length > 0 && (
            <div className="mt-4 rounded-lg border border-cyan-200 bg-cyan-50 px-4 py-3 text-sm dark:border-cyan-500/30 dark:bg-cyan-500/10">
              <p className="text-[11px] font-semibold uppercase tracking-wider text-cyan-700 dark:text-cyan-300">Cargora asks</p>
              <ul className="mt-1 list-disc pl-5 text-cyan-900 dark:text-cyan-100">{result.questions.map((q) => <li key={q}>{q}</li>)}</ul>
              <div className="mt-2 flex gap-2">
                <input value={answer} onChange={(e) => setAnswer(e.target.value)} placeholder="Answer here" className={input} />
                <button type="button" className={btn} disabled={!answer.trim() || busy !== ""} onClick={() => runUnderstand(`Answer: ${answer.trim()}`)}>Answer</button>
              </div>
            </div>
          )}
          <div className="mt-4 grid gap-4">
            {cards.map((c, i) => (
              <CardEditor key={i} card={c} sets={sets} meta={meta} single={cards.length === 1}
                onChange={(next) => setCards((cs) => cs.map((x, j) => (j === i ? { ...x, ...next } : x)))} />
            ))}
          </div>
          {footer(savedSkills.length ? null : () => setStep(1), <button type="button" className={btnPrimary} disabled={!kept.length} onClick={() => setStep(3)}>Next →</button>)}
        </>}

        {step === 3 && <>
          <h2 className="text-lg font-bold text-slate-900 dark:text-slate-50">Step 3 · Where it applies</h2>
          <p className="text-sm text-slate-500">Answer the questions for {kept.length === 1 ? "the skill" : "each skill"}, one at a time.</p>
          <div className="mt-4 grid gap-4">
            {cards.map((c, i) => c.keep && (
              <div key={i}>
                {kept.length > 1 && <p className="text-sm font-semibold text-slate-800 dark:text-slate-100">Skill {kept.indexOf(c) + 1} of {kept.length} · {c.title}</p>}
                <WhereEditor card={c} meta={meta} onChange={(next) => setCards((cs) => cs.map((x, j) => (j === i ? { ...x, ...next } : x)))} />
              </div>
            ))}
          </div>
          {footer(() => setStep(2), <button type="button" className={btnPrimary} disabled={busy !== "" || kept.some((c) => !c.where_done)} onClick={save}>
            {busy === "save" ? "Saving…" : savedSkills.length ? (kept.length === 1 ? "Save Changes to This Skill" : "Save Changes to These Skills") : kept.length === 1 ? "Add This Skill as Draft" : `Add These ${kept.length} Skills as Draft`}</button>)}
        </>}

        {step === 4 && <>
          <h2 className="text-lg font-bold text-slate-900 dark:text-slate-50">Step 4 · Test on real jobs</h2>
          <p className="text-sm text-slate-500">Added as draft. Test the skill on this template's jobs for its importer - nothing on any job is changed.</p>
          <div className="mt-4 grid gap-4">
            {savedSkills.map((r) => (
              <div key={r.id} className="rounded-xl border border-slate-200 p-4 dark:border-slate-700">
                <div className="flex flex-wrap items-center gap-3">
                  <h3 className="font-semibold text-slate-900 dark:text-slate-50">{r.title || r.plain}</h3>
                  <span className="text-xs text-slate-400">{whereText(r)}</span>
                  {r.testable ? (
                    <button type="button" className={`ml-auto ${r.tested_at ? btn : btnPrimary}`} disabled={testing === r.id} onClick={() => runTest(r)}>
                      {testing === r.id ? "Testing…" : r.tested_at ? "Test again" : "Test on jobs"}
                    </button>
                  ) : <span className="ml-auto text-xs text-slate-500">{r.untestable_reason}</span>}
                </div>
                {r.test_result && <TestPanel res={r.test_result} />}
              </div>
            ))}
          </div>
          {footer(() => setStep(3), <button type="button" className={btnPrimary} disabled={savedSkills.some((r) => r.testable && !r.tested_at)} onClick={() => setStep(5)}>Next →</button>)}
        </>}

        {step === 5 && <>
          <h2 className="text-lg font-bold text-slate-900 dark:text-slate-50">Step 5 · Finish</h2>
          <p className="text-sm text-slate-500">Approve the skill now, or leave it as a draft and approve it later from Skills.</p>
          <div className="mt-4 grid gap-3">
            {savedSkills.map((r) => (
              <div key={r.id} className="rounded-xl border border-slate-200 p-4 dark:border-slate-700">
                <div className="flex flex-wrap items-center gap-3">
                  <h3 className="font-semibold text-slate-900 dark:text-slate-50">{r.title || r.plain}</h3>
                  <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold uppercase ${STATUS_TONE[r.status]}`}>{r.status}</span>
                  {r.status !== "approved" && <button type="button" className={`ml-auto ${btnPrimary}`} onClick={() => approve(r)}>Approve</button>}
                </div>
                <Lifecycle r={r} />
              </div>
            ))}
          </div>
          {footer(() => setStep(4), <>
            <button type="button" className={btn} onClick={onOpenRules}>See all skills</button>
            <button type="button" className={btnPrimary} onClick={reset}>Teach another skill</button>
          </>)}
        </>}
      </div>
    </section>
  );
}

const OP_LABEL: Record<string, string> = {
  equals: "is", not_equals: "is not", contains: "contains", any_of: "is any of", starts_with: "starts with",
  exists: "has a value", missing: "is empty", greater_than: "is more than", less_than: "is less than", within_percent: "is within %",
};

/** One skill Cargora understood, in plain words: the sentence, its name, its type (with what that
 *  type means), where it sits in the library, and When / Then without any code names. */
function CardEditor({ card, sets, meta, single, onChange }: {
  card: RuleCard & { keep: boolean }; sets: SkillSetItem[]; meta: SkillMeta; single: boolean;
  onChange: (c: Partial<RuleCard & { keep: boolean }>) => void;
}) {
  const fields = Object.keys(meta.fields);
  const fieldName = (k: string) => meta.fields[k] || k;
  const isNote = card.rule_type === "knowledge_note";
  const isCheck = CHECK_TYPES.has(card.rule_type);
  const setWhen = (i: number, part: Partial<Condition>) => onChange({ when: card.when.map((w, j) => (j === i ? { ...w, ...part } : w)) });
  const label = "text-[11px] font-semibold uppercase tracking-wider text-slate-400";
  const makeValueSkill = () => {
    const num = (card.plain.match(/\d+(?:\.\d+)?/) || [""])[0];
    onChange({ rule_type: "default_value", then: { ...card.then, value: card.then.value || num } });
  };
  return (
    <div className={`rounded-xl border p-5 ${card.keep ? "border-brand-300 bg-white dark:border-brand-500/40 dark:bg-slate-900" : "border-slate-200 bg-slate-50 opacity-60 dark:border-slate-800 dark:bg-slate-900/40"}`}>
      <div className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <p className={label}>What Cargora understood</p>
          <textarea value={card.plain} onChange={(e) => onChange({ plain: e.target.value })} rows={2}
            className={`${input} mt-1 text-[15px] font-medium`} />
        </div>
        <div className="flex flex-col items-end gap-2 pt-5">
          {typeof card.confidence === "number" && card.confidence > 0 && (
            <span className="text-xs text-slate-400">Cargora is {Math.round(card.confidence * 100)}% sure</span>
          )}
          {!single && (
            <label className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-300">
              <input type="checkbox" checked={card.keep} onChange={(e) => onChange({ keep: e.target.checked })} /> Include this skill
            </label>
          )}
        </div>
      </div>

      <div className="mt-4 grid gap-4 md:grid-cols-3">
        <label className="grid content-start gap-1">
          <span className={label}>Skill name</span>
          <input value={card.title} onChange={(e) => onChange({ title: e.target.value })} className={input} />
        </label>
        <label className="grid content-start gap-1">
          <span className={label}>Type of skill</span>
          <select value={card.rule_type} onChange={(e) => onChange({ rule_type: e.target.value })} className={input}>
            {Object.keys(meta.rule_types).map((t) => <option key={t} value={t}>{TYPE_LABEL[t] || t}</option>)}
          </select>
          <span className="text-xs text-slate-500">{meta.rule_types[card.rule_type]}</span>
        </label>
        <label className="grid content-start gap-1">
          <span className={label}>Where it sits in the library</span>
          <select value={card.skill_id || ""} onChange={(e) => onChange({ skill_id: e.target.value || null })} className={input}>
            {!card.skill_id && <option value="">{card.proposed_skill ? `New area: ${card.proposed_skill.name}` : "Pick an area"}</option>}
            {sets.map((st) => (
              <optgroup key={st.id} label={st.name}>
                {st.skills.filter((k) => k.status === "active").map((k) => <option key={k.id} value={k.id}>{k.name}</option>)}
              </optgroup>
            ))}
          </select>
          <span className="text-xs text-slate-500">
            {!card.skill_id && card.proposed_skill ? "Fits no area yet - a new area is proposed for review." : "Only for finding it later; it does not change what the skill does."}
          </span>
        </label>
      </div>

      {isNote ? (
        <div className="mt-4 flex flex-wrap items-center gap-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-100">
          <span className="min-w-0 flex-1">This is kept as a <b>knowledge note</b> - guidance only, it does not set any value. If the skill should put a value in a field (like an insurance rate), make it a value skill.</span>
          <button type="button" className={btnPrimary} onClick={makeValueSkill}>Make it a value skill</button>
        </div>
      ) : (
        <div className="mt-4 grid gap-3 md:grid-cols-2">
          <div className="rounded-lg bg-slate-50 p-4 dark:bg-slate-800/60">
            <p className={label}>When</p>
            {card.when.length === 0 && <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">Always (for the customer and importer chosen in the next step)</p>}
            {card.when.map((w, i) => (
              <div key={i} className="mt-2 flex flex-wrap gap-1.5">
                <select value={w.field} onChange={(e) => setWhen(i, { field: e.target.value })} className={`${field} min-w-0 flex-1`}>
                  {!fields.includes(w.field) && <option value={w.field}>{w.field || "pick"}</option>}
                  {fields.map((f) => <option key={f} value={f}>{fieldName(f)}</option>)}
                </select>
                <select value={w.op} onChange={(e) => setWhen(i, { op: e.target.value })} className={`${field} w-32`}>
                  {meta.ops.map((o) => <option key={o} value={o}>{OP_LABEL[o] || o}</option>)}
                </select>
                {w.op !== "exists" && w.op !== "missing" && (
                  <input value={Array.isArray(w.value) ? w.value.join(", ") : String(w.value ?? "")} onChange={(e) => setWhen(i, { value: e.target.value })} className={`${field} min-w-0 flex-1`} />
                )}
                <button type="button" aria-label="Remove condition" className="px-1 text-slate-400 hover:text-rose-600" onClick={() => onChange({ when: card.when.filter((_, j) => j !== i) })}>×</button>
              </div>
            ))}
            <button type="button" className="mt-2 text-xs font-semibold text-brand-600" onClick={() => onChange({ when: [...card.when, { field: "importer.name", op: "contains", value: "" }] })}>+ Add a condition</button>
          </div>
          <div className="rounded-lg bg-brand-50 p-4 dark:bg-brand-500/10">
            <p className={`${label} text-brand-600 dark:text-brand-300`}>Then</p>
            {isCheck && (
              <label className="mt-2 grid gap-1">
                <span className="text-xs text-slate-600 dark:text-slate-300">What must be true (or what happens)</span>
                <textarea value={card.then.check || ""} onChange={(e) => onChange({ then: { ...card.then, check: e.target.value } })} rows={2} className={input} />
              </label>
            )}
            {!isCheck && (
              <label className="mt-2 grid gap-1">
                <span className="text-xs text-slate-600 dark:text-slate-300">Value to use</span>
                <input value={card.then.value || ""} onChange={(e) => onChange({ then: { ...card.then, value: e.target.value } })} className={`${input} text-[15px] font-semibold`} />
              </label>
            )}
            <label className="mt-2 grid gap-1">
              <span className="text-xs text-slate-600 dark:text-slate-300">For which value (the exact job-screen field is picked in the next step)</span>
              <select value={card.then.field || ""} onChange={(e) => onChange({ then: { ...card.then, field: e.target.value } })} className={input}>
                <option value="">Pick</option>
                {card.then.field && !fields.includes(card.then.field) && <option value={card.then.field}>{card.then.field}</option>}
                {fields.map((f) => <option key={f} value={f}>{fieldName(f)}</option>)}
              </select>
            </label>
          </div>
        </div>
      )}
    </div>
  );
}

function Choice({ on, label, onClick }: { on: boolean; label: string; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick}
      className={`rounded-full border px-3 py-1 text-sm ${on ? "border-brand-500 bg-brand-600 font-semibold text-white" : "border-slate-200 bg-white text-slate-600 hover:border-brand-300 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300"}`}>
      {label}
    </button>
  );
}

type WhereStep = "applies" | "customer" | "template" | "page" | "field" | "screen" | "stream" | "extras";

/** Where the rule applies, one question at a time (asked 2026-12-02):
 *  Cargora: in Cargora -> customer -> template -> (its set-up) -> page -> field -> optional extras;
 *  ERP: in the ERP -> customer -> template -> ERP screen -> optional extras.
 *  "All customers" skips the template and asks for the stream instead. */
function WhereEditor({ card, meta, onChange }: { card: RuleCard; meta: SkillMeta; onChange: (c: Partial<RuleCard>) => void }) {
  // What is already known counts as answered: where (from what was said) and the customer (from
  // "Teaching for"). Every answer can still be changed from its row.
  const [done, setDone] = useState<Partial<Record<WhereStep, boolean>>>(() => (card.where_done
    // Back from a later step: every answer is already given - keep them ticked.
    ? { applies: true, customer: true, stream: true, template: true, page: true, field: true, screen: true, extras: true }
    : { applies: true, customer: Boolean(card.scope_kind === "customer" && card.tenant_id) }));
  const [editing, setEditing] = useState<WhereStep | null>(null);
  const [templates, setTemplates] = useState<TemplateOption[] | null>(null);
  const [detail, setDetail] = useState<TemplateDetail | null>(null);
  const [otherScreen, setOtherScreen] = useState("");
  const [fieldFilter, setFieldFilter] = useState("");
  const [partyOn, setPartyOn] = useState(Boolean(card.party_name));
  const customer = card.scope_kind === "customer" && card.tenant_id ? card.tenant_id : null;

  useEffect(() => { setTemplates(null); if (customer) api.getTemplates(customer).then(setTemplates).catch(() => setTemplates([])); }, [customer]);
  useEffect(() => { setDetail(null); if (card.template_id) api.getTemplate(card.template_id).then(setDetail).catch(() => setDetail(null)); }, [card.template_id]);

  const steps: WhereStep[] = ["applies", "customer"];
  if (done.customer && !customer) steps.push("stream");
  else steps.push("template", ...(card.applies_in === "erp" ? ["screen"] as WhereStep[] : ["page", "field"] as WhereStep[]));
  steps.push("extras");
  const current: WhereStep | null = editing ?? steps.find((st) => !done[st]) ?? null;
  const finish = (st: WhereStep, change: Partial<RuleCard>, clear: WhereStep[] = []) => {
    const next = { ...done, [st]: true };
    clear.forEach((c) => { next[c] = false; });
    setDone(next); setEditing(null);
    const allDone = steps.every((x) => (x === st ? true : clear.includes(x) ? false : next[x]));
    onChange({ ...change, where_done: allDone && st === "extras" ? true : allDone });
  };
  useEffect(() => { if (current && card.where_done) onChange({ where_done: false }); }, [current]);  // eslint-disable-line react-hooks/exhaustive-deps

  const customerName = meta.customers.find((c) => c.id === card.tenant_id)?.name;
  const page = detail?.pages.find((p) => p.key === card.page_key);
  const answer: Partial<Record<WhereStep, string>> = {
    applies: card.applies_in === "erp" ? "In the ERP" : "In Cargora",
    customer: customer ? customerName || "One customer" : "All customers",
    stream: card.stream || "All shipment types",
    template: card.template_name || detail?.name || (card.template_id ? "Template" : ""),
    page: card.page_name,
    field: card.job_field_display,
    screen: card.erp_screen,
    extras: [card.party_name && `Importer: ${card.party_name}`, card.example_job_id && "Example job linked"].filter(Boolean).join(" · ") || "No extras",
  };
  const opt = (on: boolean, label: string, sub: string | null, onClick: () => void, key?: string) => (
    <button key={key || label} type="button" onClick={onClick}
      className={`rounded-xl border px-4 py-2.5 text-left transition ${on ? "border-brand-500 bg-brand-50 ring-2 ring-brand-200 dark:bg-brand-500/10 dark:ring-brand-500/30" : "border-slate-200 bg-white hover:border-brand-300 dark:border-slate-700 dark:bg-slate-900"}`}>
      <span className="block text-sm font-semibold text-slate-800 dark:text-slate-100">{label}</span>
      {sub && <span className="block text-xs text-slate-500">{sub}</span>}
    </button>
  );
  const question: Record<WhereStep, string> = {
    applies: "Where should this skill be applied?", customer: "Which customer is it for?",
    template: "Which template?", page: "Which page of the job screen?", field: "Which field on that page?",
    screen: "Which ERP screen?", stream: "Which shipment type?", extras: "Anything else? (optional)",
  };

  return (
    <div className="mt-3 rounded-xl border border-slate-200 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-800/30">
      <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">
        Where it applies {!current && <span className="ml-2 normal-case tracking-normal text-emerald-600">✓ done</span>}
      </p>
      <ol className="mt-3 grid gap-1">
        {steps.map((st, i) => {
          const isCur = st === current;
          const isDone = Boolean(done[st]) && !isCur;
          return (
            <li key={st} className={`rounded-lg ${isCur ? "border border-brand-200 bg-white p-3 dark:border-brand-500/30 dark:bg-slate-900" : "px-3 py-1.5"}`}>
              <div className="flex flex-wrap items-center gap-3">
                <span className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-bold ${isDone ? "bg-emerald-500 text-white" : isCur ? "bg-brand-600 text-white" : "bg-slate-200 text-slate-500 dark:bg-slate-700 dark:text-slate-300"}`}>
                  {isDone ? "✓" : i + 1}
                </span>
                <span className={`text-sm ${isCur ? "font-semibold text-slate-900 dark:text-slate-50" : isDone ? "text-slate-500" : "text-slate-400"}`}>{question[st]}</span>
                {isDone && <>
                  <span className="text-sm font-semibold text-slate-800 dark:text-slate-100">{answer[st]}</span>
                  <button type="button" className="text-xs font-semibold text-brand-600 hover:underline" onClick={() => setEditing(st)}>Change</button>
                </>}
              </div>
              {isCur && <div className="mt-3 grid gap-3 pl-9">
                {body(st)}
                {i > 0 && <div><button type="button" className="text-xs font-semibold text-slate-500 hover:text-brand-600" onClick={() => setEditing(steps[i - 1])}>← Back to “{question[steps[i - 1]]}”</button></div>}
              </div>}
            </li>
          );
        })}
      </ol>
    </div>
  );

  function body(current: WhereStep) {
    return (<>
          {current === "applies" && <div className="grid gap-2 md:grid-cols-2">
            {opt(card.applies_in === "cargora", "In Cargora", "While the job is being prepared - reading, checking, deciding values on the job screen",
              () => finish("applies", { applies_in: "cargora", erp_name: null, erp_screen: "" }, ["page", "field", "screen"]))}
            {opt(card.applies_in === "erp", "In the ERP", "Work done in the ERP screens after the job is created",
              () => finish("applies", { applies_in: "erp", page_key: "", page_name: "", job_field: "", job_field_display: "" }, ["page", "field", "screen"]))}
          </div>}

          {current === "customer" && <div className="grid gap-2 md:grid-cols-3">
            {opt(!customer && !!done.customer, "All customers", "General skill, true for every customer",
              () => finish("customer", { scope_kind: "universal", tenant_id: null, template_id: null, template_name: "", page_key: "", page_name: "", job_field: "", job_field_display: "", erp_screen: "", example_job_id: null }, ["template", "page", "field", "screen"]))}
            {meta.customers.map((c) => opt(card.tenant_id === c.id && card.scope_kind === "customer", c.name, null,
              () => finish("customer", { scope_kind: "customer", tenant_id: c.id, ...(c.id !== card.tenant_id ? { template_id: null, template_name: "", page_key: "", page_name: "", job_field: "", job_field_display: "", erp_screen: "", example_job_id: null } : {}) }, c.id !== card.tenant_id ? ["template", "page", "field", "screen"] : []), c.id))}
          </div>}

          {current === "stream" && <div className="flex flex-wrap gap-2">
            {["", ...meta.streams].map((m) => opt(card.stream === m, m || "All shipment types", null, () => finish("stream", { stream: m }), m || "all"))}
          </div>}

          {current === "template" && (templates === null ? <p className="text-sm text-slate-400">Loading templates…</p>
            : templates.length === 0 ? <p className="text-sm text-slate-500">This customer has no templates.</p>
            : <div className="grid gap-2 md:grid-cols-2">
              {templates.map((t) => opt(card.template_id === t.id, t.name,
                `${t.stream || "No shipment type"} · ${t.documents} document${t.documents === 1 ? "" : "s"} · ${t.custom_fields} job field${t.custom_fields === 1 ? "" : "s"}${t.erp_scripts.length ? ` · ERP: ${t.erp_scripts.join(", ")}` : ""}`,
                () => finish("template", { template_id: t.id, template_name: t.name, stream: t.stream, ...(t.id !== card.template_id ? { page_key: "", page_name: "", job_field: "", job_field_display: "", erp_screen: "" } : {}) }, t.id !== card.template_id ? ["page", "field", "screen"] : []), t.id))}
            </div>)}

          {(current === "page" || current === "screen") && detail && (
            <div className="rounded-lg border border-slate-200 bg-white px-4 py-3 text-xs text-slate-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300">
              <b className="text-slate-800 dark:text-slate-100">{detail.name}</b> · {detail.stream || "no shipment type"} · status {detail.status} · entry {detail.entry_mode === "excel" ? "Excel import" : "screen fields"}
              {" · "}{detail.pages.length} page{detail.pages.length === 1 ? "" : "s"} · {detail.pages.reduce((a, p) => a + p.fields.length, 0)} fields
              {detail.erp_scripts.length > 0 && ` · ERP script: ${detail.erp_scripts.join(", ")}`}
            </div>
          )}

          {current === "page" && (!detail ? <p className="text-sm text-slate-400">Loading the template…</p>
            : <div className="grid gap-2 md:grid-cols-3">
              {detail.pages.map((p) => opt(card.page_key === p.key, p.name, `${p.kind} · ${p.fields.length} field${p.fields.length === 1 ? "" : "s"}`,
                () => { setFieldFilter(""); finish("page", { page_key: p.key, page_name: p.name, ...(p.key !== card.page_key ? { job_field: "", job_field_display: "" } : {}) }, p.key !== card.page_key ? ["field"] : []); }, p.key))}
            </div>)}

          {current === "field" && (!page ? <p className="text-sm text-slate-400">Loading…</p> : <>
            {page.fields.length > 12 && <input value={fieldFilter} onChange={(e) => setFieldFilter(e.target.value)} placeholder="Filter fields" className={`${field} w-64`} />}
            <div className="flex flex-wrap gap-2">
              {page.fields.filter((f) => !fieldFilter || f.display.toLowerCase().includes(fieldFilter.toLowerCase())).map((f) =>
                opt(card.job_field === f.label, f.display, f.code ? `code name: ${f.code}` : null,
                  () => finish("field", { job_field: f.label, job_field_display: f.display }), f.label))}
              {page.fields.length === 0 && <p className="text-sm text-slate-500">This page has no fields.</p>}
            </div>
          </>)}

          {current === "screen" && (!detail ? <p className="text-sm text-slate-400">Loading the template…</p> : <>
            <div className="grid gap-2 md:grid-cols-3">
              {detail.erp_screens.map((sc) => opt(card.erp_screen === sc.name, sc.name, `ERP script: ${sc.script}`,
                () => finish("screen", { erp_screen: sc.name, erp_name: sc.script }), sc.name))}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <input value={otherScreen} onChange={(e) => setOtherScreen(e.target.value)} placeholder="Another screen, e.g. IGM details" className={`${field} w-72`} />
              <button type="button" className={btn} disabled={!otherScreen.trim()}
                onClick={() => finish("screen", { erp_screen: otherScreen.trim(), erp_name: detail.erp_scripts[0] || null })}>Use this screen</button>
            </div>
          </>)}

          {current === "extras" && <div className="grid gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="w-40 text-xs font-semibold uppercase tracking-wider text-slate-400">Importer / party</span>
              <Choice on={!partyOn} label="All importers" onClick={() => { setPartyOn(false); onChange({ party_name: "" }); }} />
              <Choice on={partyOn} label="One importer / party" onClick={() => setPartyOn(true)} />
              {partyOn && <PartySearch value={card.party_name} customerId={customer} templateId={card.template_id}
                isImport={(card.stream || "").toLowerCase().includes("import")} onPick={(name) => onChange({ party_name: name })} />}
            </div>
            {customer && <div className="flex flex-wrap items-center gap-2">
              <span className="w-40 text-xs font-semibold uppercase tracking-wider text-slate-400">Example job</span>
              <ExampleJobPicker card={card} onChange={onChange} />
            </div>}
            <div><button type="button" className={btnPrimary} onClick={() => finish("extras", {})}>Done</button></div>
          </div>}
    </>);
  }
}

/** Search the customer's importer list (Importer master); typing a name not in the list is allowed. */
function PartySearch({ value, customerId, templateId, isImport, onPick }: {
  value: string; customerId: string | null; templateId?: string | null; isImport?: boolean; onPick: (name: string) => void;
}) {
  const [names, setNames] = useState<string[]>([]);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const term = value.trim();
    if (term.length < 2 || !open) { setNames([]); return; }
    const t = window.setTimeout(() => { api.searchParties(customerId, term, templateId).then(setNames).catch(() => setNames([])); }, 300);
    return () => window.clearTimeout(t);
  }, [value, customerId, templateId, open]);
  return (
    <div className="relative">
      <input value={value} onChange={(e) => { onPick(e.target.value); setOpen(true); }} onFocus={() => setOpen(true)}
        onBlur={() => window.setTimeout(() => setOpen(false), 150)}
        placeholder={isImport ? "Search Indian importers (importer dump), e.g. nokia" : customerId ? "Search the importer list, e.g. nokia" : "e.g. Nokia Solutions and Networks India"} className={`${field} w-96`} />
      {open && names.length > 0 && (
        <div className="absolute z-30 mt-1 max-h-64 w-[28rem] overflow-y-auto rounded-lg border border-slate-200 bg-white py-1 shadow-lg dark:border-slate-700 dark:bg-slate-900">
          {names.map((n) => (
            <button key={n} type="button" onMouseDown={(e) => { e.preventDefault(); onPick(n); setOpen(false); }}
              className="block w-full px-3 py-1.5 text-left text-sm hover:bg-brand-50 dark:hover:bg-brand-500/10">{n}</button>
          ))}
        </div>
      )}
    </div>
  );
}

/** A real job of this customer as the rule's example. */
function ExampleJobPicker({ card, onChange }: { card: RuleCard; onChange: (c: Partial<RuleCard>) => void }) {
  const [q, setQ] = useState("");
  const [jobs, setJobs] = useState<JobOption[]>([]);
  const [picked, setPicked] = useState<JobOption | null>(null);
  useEffect(() => {
    if (!card.tenant_id || card.example_job_id) return;
    const t = window.setTimeout(() => { api.searchJobs(card.tenant_id!, q, card.stream).then(setJobs).catch(() => setJobs([])); }, 300);
    return () => window.clearTimeout(t);
  }, [q, card.tenant_id, card.stream, card.example_job_id]);
  if (card.example_job_id) {
    return (
      <span className="flex items-center gap-2 text-sm">
        <span className="rounded-full bg-brand-600 px-3 py-1 font-semibold text-white">{picked?.reference || "Linked job"}</span>
        <a href={`/jobs/${card.example_job_id}`} target="_blank" rel="noopener" className="font-semibold text-brand-600 hover:underline">Open job ↗</a>
        <button type="button" className="text-slate-400 hover:text-rose-600" onClick={() => { setPicked(null); onChange({ example_job_id: null }); }}>Remove</button>
      </span>
    );
  }
  return (
    <div className="flex flex-wrap items-center gap-2">
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Job number, e.g. JOB-D5EE5A (optional)" className={`${field} w-72`} />
      {jobs.slice(0, 6).map((j) => (
        <button key={j.id} type="button" onClick={() => { setPicked(j); onChange({ example_job_id: j.id }); }}
          className="rounded-full border border-slate-200 bg-white px-3 py-1 text-xs hover:border-brand-400 dark:border-slate-700 dark:bg-slate-900" title={j.template}>
          {j.reference}
        </button>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------- all skills (overview)

/** The five levels a skill can be kept at (backend: skill_scope.level). The most specific skill
 *  that applies to a job wins: importer > tenant > stream > import/export > trade-wide. */
const LEVELS: { key: SkillLevel; label: string; sub: string; tile: string; chip: string; path: string }[] = [
  { key: "trade", label: "Trade-wide", sub: "Every customer", tile: "bg-brand-50 text-brand-700 dark:bg-brand-500/10 dark:text-brand-300",
    chip: "bg-brand-50 text-brand-700 dark:bg-brand-500/10 dark:text-brand-300",
    path: "M12 3a9 9 0 100 18 9 9 0 000-18zm0 0c2.5 2.4 3.8 5.4 3.8 9s-1.3 6.6-3.8 9m0-18C9.5 5.4 8.2 8.4 8.2 12s1.3 6.6 3.8 9M3.5 9h17M3.5 15h17" },
  { key: "tenant", label: "Customer-wise", sub: "One customer", tile: "bg-cyan-50 text-cyan-700 dark:bg-cyan-500/10 dark:text-cyan-300",
    chip: "bg-cyan-50 text-cyan-700 dark:bg-cyan-500/10 dark:text-cyan-300",
    path: "M4 21V5a1 1 0 011-1h9a1 1 0 011 1v16m0-11h4a1 1 0 011 1v10M3 21h18M8 8h3m-3 4h3m-3 4h3" },
  { key: "importer", label: "Importer-wise", sub: "One importer", tile: "bg-accent-50 text-accent-700 dark:bg-accent-500/10 dark:text-accent-300",
    chip: "bg-accent-50 text-accent-700 dark:bg-accent-500/10 dark:text-accent-300",
    path: "M12 12a4 4 0 100-8 4 4 0 000 8zm-7 9a7 7 0 0114 0" },
  { key: "stream", label: "Shipment Type-wise", sub: "e.g. Air Import", tile: "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300",
    chip: "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300",
    path: "M3 15l7-2 4-8 2 1-2 7 5-1 2 2-6 2-4 4-2-1 1-3-6 1z" },
  { key: "import_export", label: "Import / Export", sub: "Air or Sea", tile: "bg-orange-50 text-orange-700 dark:bg-orange-500/10 dark:text-orange-300",
    chip: "bg-orange-50 text-orange-700 dark:bg-orange-500/10 dark:text-orange-300",
    path: "M4 8h14m0 0l-4-4m4 4l-4 4M20 16H6m0 0l4-4m-4 4l4 4" },
];
const LEVEL = Object.fromEntries(LEVELS.map((l) => [l.key, l])) as Record<SkillLevel, (typeof LEVELS)[number]>;
const LEVEL_HELP: Record<SkillLevel, string> = {
  trade: "Skills for every customer. A more specific skill (shipment type, customer, importer) wins over these.",
  tenant: "Skills for one customer - they win over shipment type and trade-wide skills.",
  importer: "Skills for one importer of a customer - the most specific, they win over everything else.",
  stream: "Skills for one shipment type (e.g. Air Import), every customer.",
  import_export: "Skills for every import or every export, Air or Sea.",
};

type ShownStatus = "draft" | "tested" | "approved" | "paused" | "retired" | "builtin";
const SHOWN_STATUS: Record<ShownStatus, [string, string]> = {
  draft: ["Draft", "bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300"],
  tested: ["Tested", "bg-cyan-50 text-cyan-700 dark:bg-cyan-500/10 dark:text-cyan-300"],
  approved: ["Approved", "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300"],
  paused: ["Paused", "bg-orange-50 text-orange-700 dark:bg-orange-500/10 dark:text-orange-300"],
  retired: ["Retired", "bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300"],
  builtin: ["Built-in", "bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-200"],
};
type Kind = "created" | "learned" | "builtin";
const ORIGIN_LABEL: Record<Kind, string> = { created: "Created skills", learned: "Cargora-learned skills", builtin: "Built-in skills" };
/** One colour per kind of skill, used everywhere a skill shows: blue = created (taught by a person),
 *  pink = Cargora-learned (suggested from ERP corrections), grey = built-in (a rule Cargora already
 *  follows in a template setting or the code - read-only). */
const ORIGIN_TONE: Record<Kind, { text: string; chip: string; bar: string; dot: string; tint: string }> = {
  created: { text: "Created", chip: "bg-cyan-100 text-cyan-800 ring-1 ring-inset ring-cyan-300 dark:bg-cyan-500/15 dark:text-cyan-200 dark:ring-cyan-500/40",
             bar: "border-l-cyan-500", dot: "bg-cyan-500", tint: "bg-cyan-50/60 dark:bg-cyan-500/5" },
  learned: { text: "Cargora learned", chip: "bg-accent-100 text-accent-800 ring-1 ring-inset ring-accent-300 dark:bg-accent-500/15 dark:text-accent-200 dark:ring-accent-500/40",
             bar: "border-l-accent-500", dot: "bg-accent-500", tint: "bg-accent-50/60 dark:bg-accent-500/5" },
  builtin: { text: "Built-in", chip: "bg-slate-200 text-slate-700 ring-1 ring-inset ring-slate-300 dark:bg-slate-700/60 dark:text-slate-200 dark:ring-slate-500/40",
             bar: "border-l-slate-400", dot: "bg-slate-400", tint: "bg-slate-50/60 dark:bg-slate-500/5" },
};
const isBuiltin = (r: SkillRule) => r.origin === "builtin";
const toneOf = (r: SkillRule) => ORIGIN_TONE[r.origin === "learned" ? "learned" : r.origin === "builtin" ? "builtin" : "created"];
function OriginChip({ r }: { r: SkillRule }) {
  const t = toneOf(r);
  return <span className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] font-semibold ${t.chip}`}><i className={`h-1.5 w-1.5 rounded-full ${t.dot}`} />{t.text}</span>;
}
function OriginLegend({ builtin = false }: { builtin?: boolean }) {
  return (
    <span className="flex items-center gap-3 text-xs text-slate-500">
      {(builtin ? ["created", "learned", "builtin"] as const : ["created", "learned"] as const).map((k) => (
        <span key={k} className="inline-flex items-center gap-1.5"><i className={`h-2.5 w-2.5 rounded-sm ${ORIGIN_TONE[k].dot}`} />{ORIGIN_LABEL[k]}</span>
      ))}
    </span>
  );
}
const NOTE_SOURCE = { voice: "taught by voice", text: "typed", erp: "suggested from ERP corrections" } as const;
const shownStatus = (r: SkillRule): ShownStatus => (isBuiltin(r) ? "builtin" : r.status === "draft" && r.tested_at ? "tested" : r.status);

/** Where the skill works: its stream, else its direction / mode, else every operation. */
function operationText(r: SkillRule) {
  if (r.stream) return r.stream;
  if (r.direction || r.mode) return [r.mode, r.direction].filter(Boolean).join(" ") + (r.mode && r.direction ? "" : " · any");
  return "All shipment types";
}

function levelText(r: SkillRule) {
  if (r.level === "importer") return r.party_name;
  if (r.level === "tenant") return r.tenant_name || "One customer";
  return LEVEL[r.level]?.label || r.level;
}

function LevelGlyph({ level, className }: { level: SkillLevel; className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.7} strokeLinecap="round" strokeLinejoin="round" className={className}>
      <path d={LEVEL[level]?.path || ""} />
    </svg>
  );
}

/** Read the skill aloud (the browser's own voice) - check it by ear before approving. */
function useListen() {
  const [speaking, setSpeaking] = useState<string | null>(null);
  useEffect(() => () => { window.speechSynthesis?.cancel(); }, []);
  const listen = (r: SkillRule) => {
    const synth = window.speechSynthesis;
    if (!synth) return;
    synth.cancel();
    if (speaking === r.id) { setSpeaking(null); return; }
    const said = r.simple ? [r.simple.title, r.simple.what, r.simple.why, r.simple.evidence] : [r.title, r.plain];
    const u = indianUtterance(said.filter(Boolean).join(". "));     // an Indian English woman's voice
    u.onend = u.onerror = () => setSpeaking((s) => (s === r.id ? null : s));
    setSpeaking(r.id);
    synth.speak(u);
  };
  return { speaking, listen, supported: typeof window !== "undefined" && "speechSynthesis" in window };
}

const PAGE = 10;

/** All skills > Customer: a search box over every active customer, with its skill count. */
function CustomerPicker({ value, customers, tradeCount, onChange }: {
  value: string; customers: { id: string; name: string; n: number }[]; tradeCount: number; onChange: (v: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const ref = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false); };
    window.addEventListener("mousedown", close);
    return () => window.removeEventListener("mousedown", close);
  }, [open]);
  const picked = value === "-" ? "Trade-wide only" : customers.find((c) => c.id === value)?.name || (value ? "One customer" : "");
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const list = customers.filter((c) => words.every((w) => c.name.toLowerCase().includes(w)));
  const choose = (v: string) => { onChange(v); setOpen(false); setQ(""); };
  const row = "flex w-full items-center gap-2 rounded-md px-3 py-1.5 text-left text-sm hover:bg-brand-50 dark:hover:bg-brand-500/10";
  return (
    <div ref={ref} className="relative">
      <button type="button" onClick={() => setOpen(!open)} aria-label="Customer"
        className={`flex min-w-[13rem] items-center gap-2 rounded-lg border px-3 py-2 text-left text-sm ${value ? "border-brand-400 bg-brand-50 font-semibold text-brand-800 dark:bg-brand-500/10 dark:text-brand-200" : "border-slate-200 bg-white text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"}`}>
        <span aria-hidden>🏢</span><span className="flex-1 truncate">{picked || "Every customer"}</span>
        {value ? <span role="button" tabIndex={0} title="Every customer" className="text-slate-400 hover:text-rose-600"
          onClick={(e) => { e.stopPropagation(); choose(""); }} onKeyDown={(e) => { if (e.key === "Enter") { e.stopPropagation(); choose(""); } }}>✕</span>
          : <span className="text-slate-400">▾</span>}
      </button>
      {open && (
        <div className="absolute left-0 top-full z-30 mt-1 w-80 rounded-xl border border-slate-200 bg-white p-2 shadow-lg dark:border-slate-700 dark:bg-slate-900">
          <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search a customer…"
            onKeyDown={(e) => { if (e.key === "Enter" && list.length) choose(list[0].id); if (e.key === "Escape") setOpen(false); }}
            className="mb-1 w-full rounded-lg border border-slate-200 px-3 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-800" />
          <div className="max-h-72 overflow-y-auto">
            {!q && <>
              <button type="button" className={row} onClick={() => choose("")}><span className="flex-1">Every customer</span></button>
              <button type="button" className={row} onClick={() => choose("-")}><span className="flex-1">Trade-wide only</span><span className="text-xs text-slate-400">{tradeCount}</span></button>
              <div className="my-1 border-t border-slate-100 dark:border-slate-800" />
            </>}
            {list.map((c) => (
              <button key={c.id} type="button" className={`${row} ${c.id === value ? "font-semibold text-brand-700 dark:text-brand-300" : ""}`} onClick={() => choose(c.id)}>
                <span className="flex-1 truncate">{c.name}</span>
                <span className={`text-xs tabular-nums ${c.n ? "text-slate-500" : "text-slate-300"}`}>{c.n ? `${c.n} skill${c.n === 1 ? "" : "s"}` : "none yet"}</span>
              </button>
            ))}
            {list.length === 0 && <p className="px-3 py-2 text-xs text-slate-500">No customer matches "{q}".</p>}
          </div>
        </div>
      )}
    </div>
  );
}

function AllSkills({ skillId, title, description, onChanged, onTeach, review = false, category = null, only }: {
  skillId: string | null; title: string; description?: string; onChanged: () => void; onTeach: () => void;
  only?: string;      // one skill's own page (/skills/skill/<id>): its card alone
  review?: boolean;   // "To review": drafts (taught or suggested by Cargora) and paused skills only
  category?: SkillLevel | null;   // a level's own page (All skills submenu): the level is fixed, kinds are tabs
}) {
  const [rules, setRules] = useState<SkillRule[] | null>(null);
  const [error, setError] = useState("");
  const [q, setQ] = useState("");
  const [levelPick, setLevel] = useState<"" | SkillLevel>("");
  const level: "" | SkillLevel = category || levelPick;
  // Customer: in the address (?customer=<id>, "-" = trade-wide only), so it stays while moving around.
  const [params, setParams] = useSearchParams();
  const customer = params.get("customer") || "";
  const withTrade = params.get("trade") === "1";        // a customer's own skills + the trade-wide ones that apply to it
  const setParam = (k: string, v: string) => {
    const p = new URLSearchParams(params);
    if (v) p.set(k, v); else p.delete(k);
    if (k === "customer" && (!v || v === "-")) p.delete("trade");
    setParams(p, { replace: true });
  };
  const setCustomer = (v: string) => setParam("customer", v);
  const [tenants, setTenants] = useState<{ id: string; name: string }[]>([]);
  useEffect(() => { listTenants().then((ts) => setTenants(ts.filter((t) => t.is_active).map((t) => ({ id: t.id, name: t.name })))).catch(() => setTenants([])); }, []);
  const [operation, setOperation] = useState("");
  const [status, setStatus] = useState<"" | ShownStatus>("");
  const [kind, setKind] = useState<"" | Kind>("");
  const [builtins, setBuiltins] = useState<SkillRule[]>([]);   // read-only, never stored (GET /skills/builtin)
  const [layout, setLayout] = useState<"list" | "cards">("list");
  const [page, setPage] = useState(1);
  const [opened, setOpened] = useState<string | null>(null);   // the row showing its full card
  const [menu, setMenu] = useState<string | null>(null);
  const [testing, setTesting] = useState<string | null>(null);
  const [shown, setShown] = useState<string | null>(null);     // the card showing its test result
  const [said, setSaid] = useState<string | null>(null);       // the card showing what was said
  const { speaking, listen, supported } = useListen();

  const onlyBuiltin = !!only && only.startsWith("builtin:");
  useEffect(() => {
    setRules(null);
    if (only) {
      if (onlyBuiltin) { setRules([]); return; }
      api.getRule(only).then((x) => setRules([x])).catch((e) => setError(apiError(e, "Could not load the skill.")));
      return;
    }
    api.listRules({ skill_id: skillId || undefined })
      .then(setRules).catch((e) => setError(apiError(e, "Could not load the skills.")));
  }, [skillId, only, onlyBuiltin]);
  useEffect(() => {
    setBuiltins([]);
    if (review || (only && !onlyBuiltin)) return;     // built-ins are never to review
    api.listBuiltin().then((bs) => setBuiltins(only ? bs.filter((b) => b.id === only) : skillId ? bs.filter((b) => b.skill_id === skillId) : bs))
      .catch(() => setBuiltins([]));    // a failure here only leaves them out
  }, [skillId, review, only, onlyBuiltin]);
  useEffect(() => { setPage(1); }, [q, level, customer, withTrade, operation, status, kind]);
  useEffect(() => {
    if (!menu) return;
    const close = () => setMenu(null);
    window.addEventListener("click", close);
    return () => window.removeEventListener("click", close);
  }, [menu]);

  const all = useMemo(() => [...(rules || []), ...(rules ? builtins : [])], [rules, builtins]);
  // Every active customer (from the tenants list) with how many skills it has, most first.
  const customers = useMemo(() => {
    const m = new Map<string, { id: string; name: string; n: number }>();
    for (const t of tenants) m.set(t.id, { id: t.id, name: t.name, n: 0 });
    for (const r of all) {
      if (!r.tenant_id) continue;
      const x = m.get(r.tenant_id) || { id: r.tenant_id, name: r.tenant_name || "One customer", n: 0 };
      x.n += r.status === "retired" ? 0 : 1;
      m.set(r.tenant_id, x);
    }
    return [...m.values()].sort((a, b) => b.n - a.n || a.name.localeCompare(b.name));
  }, [all, tenants]);
  const tradeCount = useMemo(() => all.filter((r) => !r.tenant_id && r.status !== "retired").length, [all]);
  const forCustomer = (r: SkillRule) => !customer || (customer === "-" ? !r.tenant_id : r.tenant_id === customer || (withTrade && !r.tenant_id));
  const operations = useMemo(() => [...new Set(all.map(operationText))].sort(), [all]);
  const matches = (r: SkillRule, skip?: "level") => {
    const text = `${r.title} ${r.plain} ${r.tenant_name} ${r.party_name} ${r.skill_name} ${r.stream} ${r.job_field_display}`.toLowerCase();
    return (!q.trim() || q.toLowerCase().split(/\s+/).every((w) => text.includes(w)))
      && (skip === "level" || !level || r.level === level)
      && forCustomer(r)
      && (!operation || operationText(r) === operation)
      && (!kind || r.origin === kind)
      && (status ? shownStatus(r) === status : review ? (r.status === "draft" || r.status === "paused") : r.status !== "retired");
  };
  const matchesExceptKind = (r: SkillRule) => {
    const text = `${r.title} ${r.plain} ${r.tenant_name} ${r.party_name} ${r.skill_name} ${r.stream} ${r.job_field_display}`.toLowerCase();
    return (!q.trim() || q.toLowerCase().split(/\s+/).every((w) => text.includes(w)))
      && (!level || r.level === level)
      && forCustomer(r)
      && (!operation || operationText(r) === operation)
      && (status ? shownStatus(r) === status : review ? (r.status === "draft" || r.status === "paused") : r.status !== "retired");
  };
  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const r of all) if (matches(r, "level")) c[r.level] = (c[r.level] || 0) + 1;
    return c;
  }, [all, q, customer, withTrade, operation, status, kind]);
  const kindCounts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const r of all) if (matchesExceptKind(r)) c[r.origin] = (c[r.origin] || 0) + 1;
    return c;
  }, [all, q, level, customer, operation, status]);
  const total = useMemo(() => all.filter((r) => (!level || r.level === level)
    && (review ? (r.status === "draft" || r.status === "paused") : r.status !== "retired")).length, [all, level, review]);
  const list = useMemo(() => all.filter((r) => matches(r))
    .sort((a, b) => Number(isBuiltin(a)) - Number(isBuiltin(b))
      || (b.updated_at || b.created_at || "").localeCompare(a.updated_at || a.created_at || "")),
  [all, q, level, customer, operation, status, kind]);
  const pages = Math.max(1, Math.ceil(list.length / PAGE));
  const rows = list.slice((page - 1) * PAGE, page * PAGE);

  const replace = (out: Partial<SkillRule> & { id: string }) =>
    setRules((rs) => (rs || []).map((x) => (x.id === out.id ? { ...x, ...out } : x)));
  const runTest = async (r: SkillRule) => {
    setTesting(r.id); setError("");
    try {
      const out = await api.testRule(r.id);
      replace(out.rule);
      setShown(r.id);
      setOpened(r.id);
    } catch (e) { setError(apiError(e, "Could not test the skill.")); } finally { setTesting(null); }
  };
  const change = async (r: SkillRule, next: RuleStatus) => {
    setError("");
    try {
      replace(await api.patchRule(r.id, { status: next }));
      onChanged();
    } catch (e) { setError(apiError(e, "Could not change the skill.")); }
  };
  const wording = async (r: SkillRule, w: api.WordingIn | null) => {
    setError("");
    try {
      if (isBuiltin(r)) {
        const st = w ? await api.editBuiltinWording(r.id, w) : await api.rewriteBuiltinWording(r.id);
        setBuiltins((bs) => bs.map((b) => (b.id === r.id ? { ...b, simple: st } : b)));
      } else replace(w ? await api.editWording(r.id, w) : await api.rewriteWording(r.id));
    } catch (e) { setError(apiError(e, "Could not save the wording.")); throw e; }
  };
  const [proposing, setProposing] = useState<string | null>(null);
  const proposal = async (r: SkillRule, use: boolean) => {
    if (use && !window.confirm(r.proposal?.action === "retire" ? `Retire "${r.title}"?`
      : `Use Cargora's fix for "${r.title}"?\n\nThe skill changes and goes back to draft: test it on jobs and approve it again.`)) return;
    setProposing(r.id); setError("");
    try { replace({ ...(await api.decideProposal(r.id, use)) }); onChanged(); }
    catch (e) { setError(apiError(e, "Could not save the decision.")); } finally { setProposing(null); }
  };
  const propose = async (r: SkillRule) => {
    setProposing(r.id); setError("");
    try {
      const out = await api.proposeFix(r.id);
      replace(out);
      if (!out.proposal) setError(`No fix found for "${r.title}": the checked jobs show no clear value.`);
    } catch (e) { setError(apiError(e, "Could not work out a fix.")); } finally { setProposing(null); }
  };
  const toggle = async (r: SkillRule) => {
    if (r.active && r.status === "approved" && r.customer_applying
        && !window.confirm(`Switch off "${r.title}"?\n\nIt stops setting values on new jobs and is no longer checked against the ERP. Its status and history stay; switch it on again any time.`)) return;
    setError("");
    try { const out = await api.setRuleActive(r.id, !r.active); replace({ id: r.id, active: out.active }); onChanged(); }
    catch (e) { setError(apiError(e, "Could not change the skill's switch.")); }
  };
  const remove = async (r: SkillRule) => {
    const applied = r.use?.applied || 0;
    const msg = [`Delete "${r.title}"?`, "",
      applied ? `It was applied on ${applied} job${applied === 1 ? "" : "s"}. Values already sent to the ERP stay as they are; its checks and history are deleted.` : "Its checks and history are deleted.",
      r.origin === "learned" ? "\nCargora may suggest it again if the ERP corrections keep repeating - Retire it instead to keep it out for good." : "",
      "\nThis cannot be undone."].join("\n");
    if (!window.confirm(msg)) return;
    setError("");
    try { await api.deleteRule(r.id); setRules((rs) => (rs || []).filter((x) => x.id !== r.id)); setMenu(null); onChanged(); }
    catch (e) { setError(apiError(e, "Could not delete the skill.")); }
  };
  const [skipFor, setSkipFor] = useState<SkillRule | null>(null);   // the skill whose field is being marked "Not for skills"
  const notForSkills = (r: SkillRule) => { setMenu(null); setSkipFor(r); };
  const skipDone = (r: SkillRule, scope: "all" | "customer") => {
    // the server retired the learned drafts / paused skills of that field: show the same here
    setRules((rs) => (rs || []).map((x) => x.origin === "learned" && (x.status === "draft" || x.status === "paused")
      && x.job_field === r.job_field && (scope === "all" || x.tenant_id === r.tenant_id) ? { ...x, status: "retired" } : x));
    setSkipFor(null);
    onChanged();
  };
  const actions = { runTest, change, testing, shown, setShown, said, setSaid, speaking, listen, supported, toggle, remove, notForSkills, proposal, propose, proposing, wording, single: !!only };

  const primary = (r: SkillRule) => {
    const st = shownStatus(r);
    if (st === "builtin")
      return <button type="button" className={btn} onClick={() => setOpened(opened === r.id ? null : r.id)}>{opened === r.id ? "Hide" : "View"}</button>;
    if (st === "draft" && r.testable)
      return <button type="button" className={btnPrimary} disabled={testing === r.id} onClick={() => runTest(r)}>{testing === r.id ? "Testing…" : "Test"}</button>;
    if (st === "draft" || st === "tested" || st === "paused")
      return <button type="button" className={btnPrimary} onClick={() => change(r, "approved")}>Approve</button>;
    return <button type="button" className={btn} onClick={() => setOpened(opened === r.id ? null : r.id)}>{opened === r.id ? "Hide" : "View"}</button>;
  };
  const select = `${field} pr-7`;

  if (only) {
    const one = all[0];
    return (
      <section className="grid gap-4">
        {skipFor && <NotForSkillsDialog r={skipFor} onClose={() => setSkipFor(null)} onDone={skipDone} />}
        {error && <p className="text-sm text-rose-600">{error}</p>}
        {one ? <SkillCard r={one} a={actions} /> : !error && <p className="text-sm text-slate-400">{rules === null ? "Loading…" : "No such skill."}</p>}
      </section>
    );
  }

  return (
    <section className="grid gap-4">
      {skipFor && <NotForSkillsDialog r={skipFor} onClose={() => setSkipFor(null)} onDone={skipDone} />}
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="text-2xl font-bold text-slate-900 dark:text-slate-50">{title}</h2>
        <span className="rounded-full bg-brand-100 px-2.5 py-0.5 text-sm font-semibold text-brand-700 dark:bg-brand-500/15 dark:text-brand-300">
          {list.length === total ? `${total} skill${total === 1 ? "" : "s"}` : `${list.length} of ${total} skills`}
        </span>
        {!category && <span className="ml-auto"><OriginLegend builtin={!review} /></span>}
        {description && <p className="w-full text-xs text-slate-500">{description}</p>}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search skills, customers, importers…" className={`${field} min-w-[16rem] flex-1`} />
        <CustomerPicker value={customer} customers={customers} tradeCount={tradeCount} onChange={setCustomer} />
        {customer && customer !== "-" && (
          <label className="flex items-center gap-1.5 text-xs text-slate-600 dark:text-slate-300" title="Trade-wide skills apply to every customer, this one too">
            <input type="checkbox" checked={withTrade} onChange={(e) => setParam("trade", e.target.checked ? "1" : "")} />+ trade-wide</label>
        )}
        <select value={operation} onChange={(e) => setOperation(e.target.value)} className={select} aria-label="Shipment Type">
          <option value="">Every shipment type</option>
          {operations.map((o) => <option key={o} value={o}>{o}</option>)}
        </select>
        {!category && <select value={kind} onChange={(e) => setKind(e.target.value as "" | Kind)} className={select} aria-label="Kind">
          <option value="">{review ? "Both kinds" : "Every kind"}</option>
          <option value="created">Created skills</option>
          <option value="learned">Cargora-learned skills</option>
          {!review && <option value="builtin">Built-in skills</option>}
        </select>}
        <select value={status} onChange={(e) => setStatus(e.target.value as ShownStatus | "")} className={select} aria-label="Status">
          <option value="">Not retired</option>
          {(Object.keys(SHOWN_STATUS) as ShownStatus[]).map((s) => <option key={s} value={s}>{SHOWN_STATUS[s][0]}</option>)}
        </select>
        <button type="button" className={`${btnPrimary} flex items-center gap-1.5 px-4 py-2`} onClick={onTeach}><MicGlyph className="h-4 w-4" />Teach a skill</button>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs text-slate-500">ⓘ The most specific skill that applies to a job wins: importer › customer › shipment type › import / export › trade-wide.</p>
        <div className="flex rounded-lg border border-slate-200 p-0.5 text-sm dark:border-slate-700">
          {(["list", "cards"] as const).map((v) => (
            <button key={v} type="button" onClick={() => setLayout(v)}
              className={`rounded-md px-3 py-1 ${layout === v ? "bg-brand-50 font-semibold text-brand-700 dark:bg-brand-500/15 dark:text-brand-300" : "text-slate-500"}`}>
              {v === "list" ? "List" : "Cards"}
            </button>
          ))}
        </div>
      </div>

      {category ? (
        <div className="flex flex-wrap gap-2">
          {([["", "All kinds"], ["created", ORIGIN_LABEL.created], ["learned", ORIGIN_LABEL.learned], ...(review ? [] : [["builtin", ORIGIN_LABEL.builtin]])] as [("" | Kind), string][]).map(([k, label]) => {
            const n = k ? kindCounts[k] || 0 : Object.values(kindCounts).reduce((a, b) => a + b, 0);
            return (
              <button key={k || "all"} type="button" onClick={() => setKind(k)}
                className={`inline-flex items-center gap-2 rounded-full border px-3.5 py-1.5 text-sm font-semibold ${kind === k
                  ? "border-brand-600 bg-brand-600 text-white" : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"}`}>
                {k && <i className={`h-2.5 w-2.5 rounded-sm ${ORIGIN_TONE[k].dot}`} />}{label}
                <span className={`tabular-nums ${kind === k ? "text-brand-100" : "text-slate-400"}`}>{n}</span>
              </button>
            );
          })}
        </div>
      ) : (
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        {LEVELS.map((l) => (
          <button key={l.key} type="button" onClick={() => setLevel(level === l.key ? "" : l.key)}
            className={`flex items-center gap-3 rounded-xl px-4 py-3 text-left ring-2 transition ${l.tile} ${level === l.key ? "ring-current" : "ring-transparent hover:ring-current/30"}`}>
            <LevelGlyph level={l.key} className="h-7 w-7 shrink-0" />
            <span className="min-w-0 flex-1 leading-tight">
              <span className="block font-semibold text-slate-900 dark:text-slate-50">{l.label}</span>
              <span className="block truncate text-xs text-slate-500">{l.sub}</span>
            </span>
            <span className="text-2xl font-bold">{counts[l.key] || 0}</span>
          </button>
        ))}
      </div>
      )}

      {error && <p className="text-sm text-rose-600">{error}</p>}
      {rules === null ? <p className="text-sm text-slate-400">Loading…</p>
        : list.length === 0 ? (
          <p className="rounded-xl border border-dashed border-slate-300 px-4 py-8 text-center text-sm text-slate-500 dark:border-slate-700">
            {all.length ? "No skill matches these filters." : "No skills here yet. Teach one from Teach a skill."}
          </p>
        ) : layout === "cards" ? (
          <div className="grid gap-3">{rows.map((r) => <SkillCard key={r.id} r={r} a={actions} />)}</div>
        ) : (
          <div className="overflow-visible rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-slate-100 text-left text-xs font-semibold text-slate-500 dark:border-slate-800">
                  <th className="w-12 py-3 pl-4 text-right">#</th><th className="px-4 py-3">Skill</th>{!category && <th className="py-3">Level</th>}<th className="py-3">Shipment Type</th>
                  <th className="py-3">Status</th><th className="py-3">Last updated</th><th className="py-3 pr-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r, i) => {
                  const st = SHOWN_STATUS[shownStatus(r)];
                  return (
                    <Fragment key={r.id}>
                      <tr className={`border-b border-slate-50 align-top last:border-0 dark:border-slate-800 ${r.active === false ? "bg-slate-50/70 dark:bg-slate-900/60" : ""}`}>
                        <td className={`w-12 border-l-4 py-3 pl-4 text-right text-xs tabular-nums text-slate-400 ${toneOf(r).bar}`}>{(page - 1) * PAGE + i + 1}</td>
                        <td className="max-w-md px-4 py-3">
                          <a href={skillHref(r.id)} target="_blank" rel="noopener" className="group block text-left" title="Open this skill in a new tab">
                            <span className="block font-semibold text-slate-900 group-hover:text-brand-700 dark:text-slate-50">{headingOf(r)} <span className="text-xs text-slate-300 group-hover:text-brand-500">↗</span></span>
                            {(r.simple?.what || r.plain) && <span className="line-clamp-2 text-xs text-slate-500">{r.simple?.what || r.plain}</span>}
                          </a>
                          <span className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-400">
                            <OriginChip r={r} />
                            {r.skill_name}{r.note ? ` · ${NOTE_SOURCE[r.note.source]}` : ""}
                          </span>
                        </td>
                        {!category ? (
                        <td className="py-3 pr-3">
                          <span className={`inline-flex max-w-[14rem] items-center gap-1.5 rounded-md px-2 py-1 text-xs font-medium ${LEVEL[r.level]?.chip || ""}`} title={levelText(r)}>
                            <LevelGlyph level={r.level} className="h-3.5 w-3.5 shrink-0" /><span className="truncate">{levelText(r)}</span>
                          </span>
                        </td>) : null}
                        <td className="py-3 pr-3"><span className="rounded-md bg-slate-100 px-2 py-1 text-xs text-slate-700 dark:bg-slate-800 dark:text-slate-300">{operationText(r)}</span></td>
                        <td className="py-3 pr-3">
                          <span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${st[1]}`}>{st[0]}</span>
                          {isBuiltin(r) ? <span className="mt-1.5 block text-[11px] text-slate-500">{r.builtin?.source === "template" ? "Template setting" : "In the code"}</span>
                            : <>{r.status !== "retired" && <ActiveSwitch r={r} onClick={() => toggle(r)} />}<UseLine r={r} /></>}
                        </td>
                        <td className="whitespace-nowrap py-3 pr-3 text-xs text-slate-500">{isBuiltin(r) ? "always on" : formatDate(r.updated_at || r.created_at)}</td>
                        <td className="py-3 pr-4">
                          <div className="relative flex items-center justify-end gap-1">
                            {primary(r)}
                            {!isBuiltin(r) && <button type="button" aria-label="More" className="rounded-md px-2 py-1 text-lg leading-none text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
                              onClick={(e) => { e.stopPropagation(); setMenu(menu === r.id ? null : r.id); }}>⋮</button>}
                            {menu === r.id && (
                              <div className="absolute right-0 top-9 z-30 w-44 rounded-lg border border-slate-200 bg-white py-1 text-sm shadow-lg dark:border-slate-700 dark:bg-slate-900">
                                {supported && <MenuItem onClick={() => listen(r)}>{speaking === r.id ? "Stop listening" : "Listen"}</MenuItem>}
                                <MenuItem onClick={() => setOpened(r.id)}>View details</MenuItem>
                                {!isBuiltin(r) && <>
                                {r.status !== "retired" && r.testable && <MenuItem onClick={() => runTest(r)}>{r.tested_at ? "Test again" : "Test on jobs"}</MenuItem>}
                                {r.status === "approved" && <MenuItem onClick={() => change(r, "draft")}>Back to draft</MenuItem>}
                                {r.status !== "retired" && <MenuItem onClick={() => toggle(r)}>{r.active ? "Switch off" : "Switch on"}</MenuItem>}
                                {r.status !== "retired" ? <MenuItem onClick={() => change(r, "retired")}>Retire</MenuItem>
                                  : <MenuItem onClick={() => change(r, "draft")}>Restore</MenuItem>}
                                {canSkip(r) && <MenuItem onClick={() => notForSkills(r)}>Not for skills…</MenuItem>}
                                <MenuItem onClick={() => remove(r)}><span className="text-rose-600">Delete…</span></MenuItem>
                                </>}
                              </div>
                            )}
                          </div>
                        </td>
                      </tr>
                      {opened === r.id && (
                        <tr><td colSpan={category ? 6 : 7} className="bg-slate-50/60 px-4 py-3 dark:bg-slate-800/30"><SkillCard r={r} a={actions} /></td></tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

      {list.length > PAGE && (
        <div className="flex items-center justify-between text-sm text-slate-500">
          <span>Showing {(page - 1) * PAGE + 1}–{Math.min(page * PAGE, list.length)} of {list.length} skills</span>
          <span className="flex gap-1">
            <button type="button" className={btn} disabled={page === 1} onClick={() => setPage(page - 1)}>‹</button>
            {Array.from({ length: pages }, (_, i) => i + 1).map((n) => (
              <button key={n} type="button" onClick={() => setPage(n)} className={n === page ? btnPrimary : btn}>{n}</button>
            ))}
            <button type="button" className={btn} disabled={page === pages} onClick={() => setPage(page + 1)}>›</button>
          </span>
        </div>
      )}
    </section>
  );
}

function MenuItem({ onClick, children }: { onClick: () => void; children: ReactNode }) {
  return <button type="button" onClick={onClick} className="block w-full px-3 py-1.5 text-left text-slate-700 hover:bg-slate-50 dark:text-slate-200 dark:hover:bg-slate-800">{children}</button>;
}

type CardActions = {
  runTest: (r: SkillRule) => void; change: (r: SkillRule, next: RuleStatus) => void; testing: string | null;
  shown: string | null; setShown: (id: string | null) => void; said: string | null; setSaid: (id: string | null) => void;
  speaking: string | null; listen: (r: SkillRule) => void; supported: boolean;
  toggle: (r: SkillRule) => void; remove: (r: SkillRule) => void; notForSkills: (r: SkillRule) => void;
  proposal: (r: SkillRule, use: boolean) => void; propose: (r: SkillRule) => void; proposing: string | null;
  wording: (r: SkillRule, w: api.WordingIn | null) => Promise<void>; single: boolean;
};

/** A learned skill's field can be marked "Not for skills" (its values are facts of one shipment). */
const canSkip = (r: SkillRule) => r.origin === "learned" && !!r.job_field;

/** Mark a learned skill's field "Not for skills": every customer, or only this skill's customer. */
function NotForSkillsDialog({ r, onClose, onDone }: { r: SkillRule; onClose: () => void; onDone: (r: SkillRule, scope: "all" | "customer") => void }) {
  const [scope, setScope] = useState<"all" | "customer">("all");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState<{ retired: number; approved_left: number } | null>(null);
  const field = r.job_field_display || r.job_field;
  const save = async () => {
    setBusy(true); setError("");
    try {
      const out = await api.markNotForSkills({ rule_id: r.id, scope, reason: reason.trim() });
      setDone({ retired: out.retired, approved_left: out.approved_left });
    } catch (e) { setError(apiError(e, "Could not mark the field.")); } finally { setBusy(false); }
  };
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4" onClick={onClose}>
      <div className="w-full max-w-md rounded-xl bg-white p-5 shadow-xl dark:bg-slate-900" onClick={(e) => e.stopPropagation()}>
        <h3 className="text-lg font-bold text-slate-900 dark:text-slate-50">"{field}" - not for skills</h3>
        {done ? (
          <>
            <p className="mt-2 text-sm text-slate-600 dark:text-slate-300">
              Done. Cargora will not suggest a skill for <b>{field}</b> again.
              {done.retired > 0 && <> {done.retired} learned skill{done.retired === 1 ? "" : "s"} waiting for review {done.retired === 1 ? "was" : "were"} retired.</>}
              {done.approved_left > 0 && <> {done.approved_left} approved skill{done.approved_left === 1 ? "" : "s"} for this field {done.approved_left === 1 ? "stays" : "stay"} as {done.approved_left === 1 ? "it is" : "they are"} - retire {done.approved_left === 1 ? "it" : "them"} yourself if needed.</>}
            </p>
            <p className="mt-1 text-xs text-slate-400">The list is in Settings → Switches → Learn from the ERP; remove a field there to allow it again.</p>
            <div className="mt-4 flex justify-end"><button type="button" className={btnPrimary} onClick={() => onDone(r, scope)}>Close</button></div>
          </>
        ) : (
          <>
            <p className="mt-2 text-sm text-slate-600 dark:text-slate-300">
              Use this for a field whose value belongs to one shipment and is filled later (for example IGM Date or IGM No from tracking).
              Cargora will never suggest a skill for it again, whatever the value, and its learned skills waiting for review are retired now.
            </p>
            <div className="mt-3 grid gap-2 text-sm">
              <label className="flex items-start gap-2"><input type="radio" className="mt-1" checked={scope === "all"} onChange={() => setScope("all")} />
                <span><b>Every customer</b><span className="block text-xs text-slate-500">The field is never a skill, for anyone.</span></span></label>
              <label className="flex items-start gap-2"><input type="radio" className="mt-1" checked={scope === "customer"} disabled={!r.tenant_id} onChange={() => setScope("customer")} />
                <span><b>Only {r.tenant_name || "this customer"}</b><span className="block text-xs text-slate-500">Other customers may still get skills for it.</span></span></label>
            </div>
            <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} placeholder="Why (optional), e.g. filled from tracking"
              className="mt-3 w-full rounded-lg border border-slate-200 px-3 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-800" />
            {error && <p className="mt-2 text-sm text-rose-600">{error}</p>}
            <div className="mt-4 flex justify-end gap-2">
              <button type="button" className={btn} onClick={onClose}>Cancel</button>
              <button type="button" className={btnPrimary} disabled={busy} onClick={save}>{busy ? "Saving…" : "Not for skills"}</button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

/** The skill's own switch: Active, or Off (neither applied nor checked on jobs). */
function ActiveSwitch({ r, onClick }: { r: SkillRule; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} title={r.active ? "Active - click to switch this skill off" : "Off - not applied, not checked. Click to switch on"}
      className="mt-1.5 flex items-center gap-1.5 text-[11px] font-semibold">
      <span className={`relative inline-flex h-4 w-7 shrink-0 rounded-full transition ${r.active ? "bg-emerald-500" : "bg-slate-300 dark:bg-slate-600"}`}>
        <span className={`absolute top-0.5 h-3 w-3 rounded-full bg-white shadow transition ${r.active ? "left-3.5" : "left-0.5"}`} />
      </span>
      <span className={r.active ? "text-emerald-700 dark:text-emerald-300" : "text-slate-500"}>{r.active ? "Active" : "Off"}</span>
    </button>
  );
}

/** One skill in full: plain words, WHEN / THEN, where it applies, test, approve, what was said. */
/** The heading a person reads: the AI's (or an admin's) plain wording, else the skill's own title. */
const headingOf = (r: SkillRule) => r.simple?.title || r.title || r.plain.slice(0, 80);

function SkillCard({ r, a }: { r: SkillRule; a: CardActions }) {
  const s = r.simple;
  const built = isBuiltin(r);
  const learned = r.origin === "learned";
  const what = s?.what || r.plain;
  const why = s?.why || "";
  const [tech, setTech] = useState(false);
  const [edit, setEdit] = useState<api.WordingIn | null>(null);
  const [busy, setBusy] = useState<"save" | "ai" | null>(null);
  const save = async (w: api.WordingIn | null) => {
    setBusy(w ? "save" : "ai");
    try { await a.wording(r, w); setEdit(null); } catch { /* shown above */ } finally { setBusy(null); }
  };
  const draftish = r.status === "draft" || r.status === "paused";
  const box = "rounded-xl p-4";
  return (
    <article className={`rounded-2xl border border-l-4 border-brand-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900 ${toneOf(r).bar}`}>
      <div className="flex flex-wrap items-center gap-2">
        <OriginChip r={r} />
        {built ? <span className="rounded-full bg-brand-50 px-2.5 py-0.5 text-xs font-semibold text-brand-700 dark:bg-brand-500/15 dark:text-brand-200">System skill</span>
          : <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${SHOWN_STATUS[shownStatus(r)][1]}`}>{SHOWN_STATUS[shownStatus(r)][0]}</span>}
        {r.status !== "retired" && !built && <span className="-mt-1.5"><ActiveSwitch r={r} onClick={() => a.toggle(r)} /></span>}
        <span className="ml-auto flex flex-wrap items-center gap-2">
          <span className="rounded-lg bg-brand-50 px-3 py-1 text-xs text-brand-800 dark:bg-brand-500/10 dark:text-brand-200">ⓘ Applied to: {whereText(r)}</span>
          {!a.single && <a href={skillHref(r.id)} target="_blank" rel="noopener" className="text-xs font-semibold text-brand-600 hover:underline">Open in new tab ↗</a>}
        </span>
      </div>

      <div className="mt-3 flex items-start gap-3">
        <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-brand-100 text-xl dark:bg-brand-500/15" aria-hidden>{built ? "🔒" : "📄"}</span>
        <div className="min-w-0 flex-1">
          <h3 className="text-xl font-bold text-slate-900 dark:text-slate-50">{headingOf(r)}</h3>
          <p className="mt-0.5 flex flex-wrap gap-x-3 text-sm text-slate-500">
            <span>Customer: <b className="font-medium text-slate-700 dark:text-slate-200">{r.tenant_name || "All customers"}</b></span><span className="text-slate-300">|</span>
            <span>Shipment Type: <b className="font-medium text-slate-700 dark:text-slate-200">{r.template_name || operationText(r)}</b></span>
            {!built && <><span className="text-slate-300">|</span><span>Importer: <b className="font-medium text-slate-700 dark:text-slate-200">{r.party_name || "All importers"}</b></span></>}
          </p>
          <p className="mt-0.5 text-[11px] text-slate-400">
            Technical name: {r.title || "—"}{s ? ` · wording ${s.by === "admin" ? `by ${s.edited_by || "an admin"}` : "by AI"}` : " · plain wording not written yet"}
          </p>
        </div>
      </div>

      {edit ? (
        <div className="mt-4 grid gap-2 rounded-xl border border-brand-200 bg-brand-50/50 p-4 text-sm dark:border-brand-500/30 dark:bg-brand-500/10">
          <p className="text-xs text-slate-500">Only the words people read change - the skill itself (field, value, conditions) stays exactly as it is.</p>
          <label className="font-semibold text-slate-700 dark:text-slate-200">Heading
            <input className={`${field} mt-1 w-full`} value={edit.title} onChange={(e) => setEdit({ ...edit, title: e.target.value })} /></label>
          <label className="font-semibold text-slate-700 dark:text-slate-200">{built ? "What it does" : "What Cargora should do"}
            <textarea className={`${field} mt-1 w-full`} rows={2} value={edit.what} onChange={(e) => setEdit({ ...edit, what: e.target.value })} /></label>
          {!built && <label className="font-semibold text-slate-700 dark:text-slate-200">Why is this suggested?
            <textarea className={`${field} mt-1 w-full`} rows={2} value={edit.why} onChange={(e) => setEdit({ ...edit, why: e.target.value })} /></label>}
          <div className="flex justify-end gap-2">
            <button type="button" className={btn} onClick={() => setEdit(null)}>Cancel</button>
            <button type="button" className={btn} disabled={busy !== null} onClick={() => save(null)}>{busy === "ai" ? "Writing…" : "✨ Rewrite with AI"}</button>
            <button type="button" className={btnPrimary} disabled={busy !== null || !edit.title.trim()} onClick={() => save(edit)}>{busy === "save" ? "Saving…" : "Save wording"}</button>
          </div>
        </div>
      ) : (
      <div className={`mt-4 grid gap-3 ${!built && (why || s?.evidence) ? "md:grid-cols-2" : ""}`}>
        <div className={`${box} flex gap-3 bg-brand-50/70 dark:bg-brand-500/10`}>
          <span className="text-2xl" aria-hidden>{built ? "📄" : "🎯"}</span>
          <div>
            <p className="font-bold text-brand-900 dark:text-brand-200">{built ? "What it does" : learned ? "What Cargora learned" : "What Cargora should do"}</p>
            <p className="mt-1 text-sm text-slate-700 dark:text-slate-200">{what || "—"}</p>
          </div>
        </div>
        {!built && (why || s?.evidence) && (
          <div className={`${box} flex gap-3 bg-cyan-50/70 dark:bg-cyan-500/10`}>
            <span className="text-xl text-cyan-600" aria-hidden>ⓘ</span>
            <div className="min-w-0 flex-1">
              <p className="font-bold text-slate-900 dark:text-slate-50">Why is this suggested?</p>
              {why && <p className="mt-1 text-sm text-slate-700 dark:text-slate-200">{why}</p>}
              {s?.evidence && <p className="mt-2 flex items-center gap-2 text-base font-bold text-emerald-700 dark:text-emerald-300">
                <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-emerald-500 text-xs text-white">✓</span>{s.evidence}</p>}
            </div>
          </div>
        )}
      </div>
      )}

      {!built && (r.then.field || r.then.check) && (
        <div className={`${box} mt-3 flex flex-wrap items-center gap-3 bg-emerald-50/70 py-3 dark:bg-emerald-500/10`}>
          <span className="text-xl" aria-hidden>⚙️</span>
          <p className="font-bold text-emerald-800 dark:text-emerald-200">What Cargora will do</p>
          {r.then.field && <><span className="text-slate-700 dark:text-slate-200">{r.job_field_display || r.then.field}</span>
            <span className="rounded-full bg-emerald-100 px-3 py-1 text-sm font-semibold text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-200">Set to {String(r.then.value ?? "")}</span></>}
          {r.then.check && <span className="rounded-full bg-emerald-100 px-3 py-1 text-sm font-semibold text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-200">Check: {r.then.check}</span>}
          {r.when.length > 0 && <span className="text-xs text-slate-500">when {r.when.map(condText).join(" and ")}</span>}
        </div>
      )}

      {!built && (
        <p className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-500">
          {r.example && <span>📄 Example job: <a href={`/jobs/${r.example.job_id}`} target="_blank" rel="noopener" className="font-semibold text-brand-600 hover:underline">{r.example.reference} ↗</a>
            {r.job_field && <> · Current value: <b className="text-slate-700 dark:text-slate-200">{r.example.value ?? "empty"}</b></>}</span>}
          <span>📅 {learned ? "Suggested by Cargora from changes made in ERP" : `Taught by ${r.taught_by_name || "—"}`}{r.created_at ? ` · ${formatDateTime(r.created_at)}` : ""}</span>
          {r.approved_by_name && r.status === "approved" && <span>Approved by {r.approved_by_name}</span>}
          {r.note && <button type="button" className="font-semibold text-brand-600" onClick={() => a.setSaid(a.said === r.id ? null : r.id)}>
            {a.said === r.id ? (r.note.source === "erp" ? "Hide the evidence" : "Hide what was said")
              : r.note.source === "erp" ? "Evidence: ERP corrections" : r.note.source === "voice" ? "What was said (voice)" : "What was typed"}
          </button>}
        </p>
      )}

      {built ? (
        <div className="mt-4 flex flex-wrap items-center gap-3 border-t border-slate-100 pt-4 text-sm dark:border-slate-800">
          <span className="text-lg" aria-hidden>⚙️</span><b className="text-slate-800 dark:text-slate-100">Technical details</b>
          <code className="rounded-lg bg-slate-100 px-3 py-1 text-xs text-slate-700 dark:bg-slate-800 dark:text-slate-200">{r.builtin?.where}</code>
          <span className="text-xs text-slate-500">{r.builtin?.source === "template" ? "A template setting - change it there" : "Location in code (for reference)"} · read-only, it already runs there</span>
          <span className="ml-auto flex gap-2">
            {!edit && <button type="button" className={btn} onClick={() => setEdit({ title: headingOf(r), what: what || "", why })}>✎ Edit wording</button>}
            {a.supported && <button type="button" className={btn} onClick={() => a.listen(r)}>{a.speaking === r.id ? "■ Stop" : "▶ Listen"}</button>}
          </span>
        </div>
      ) : (<>
      <div className="mt-4 flex flex-wrap items-center gap-2">
        {a.supported && <button type="button" className={btn} onClick={() => a.listen(r)}>{a.speaking === r.id ? "■ Stop" : "▶ Listen"}</button>}
        {r.status !== "retired" && r.testable && (
          <button type="button" className={r.tested_at ? btn : btnPrimary} disabled={a.testing === r.id} onClick={() => a.runTest(r)}>
            {a.testing === r.id ? "Testing…" : r.tested_at ? "🧪 Test again" : "🧪 Test on jobs"}</button>
        )}
        {r.status !== "approved" && r.status !== "retired" && (
          <button type="button" className={r.tested_at || !r.testable ? btnPrimary : btn} disabled={r.testable && !r.tested_at}
            title={r.testable && !r.tested_at ? "Test the skill first" : undefined} onClick={() => a.change(r, "approved")}>✓ Approve skill</button>
        )}
        {r.status === "approved" && <button type="button" className={btn} onClick={() => a.change(r, "draft")}>Back to draft</button>}
        {r.status !== "retired" ? <button type="button" className={btn} title="Keep it out for good (it can be restored)" onClick={() => a.change(r, "retired")}>
          {draftish ? "⊘ Ignore suggestion" : "Retire"}</button>
          : <button type="button" className={btn} onClick={() => a.change(r, "draft")}>Restore</button>}
        {r.status === "paused" && !r.proposal && <button type="button" className={btn} disabled={a.proposing === r.id}
          title="Cargora looks at what the ERP finally held on this skill's jobs and proposes a corrected skill" onClick={() => a.propose(r)}>
          {a.proposing === r.id ? "Working it out…" : "Work out a fix"}</button>}
        {canSkip(r) && <button type="button" className={btn} title="This field's values are facts of each shipment (e.g. filled from tracking): never suggest a skill for it"
          onClick={() => a.notForSkills(r)}>Not for skills</button>}
        {!edit && <button type="button" className={btn} onClick={() => setEdit({ title: headingOf(r), what: what || "", why })}>✎ Edit wording</button>}
        <button type="button" className={`${btn} !border-rose-200 !text-rose-600`} onClick={() => a.remove(r)}>🗑 Delete</button>
        <button type="button" className="ml-auto text-xs font-semibold text-slate-500 hover:text-brand-600" onClick={() => setTech(!tech)}>{tech ? "Hide technical details" : "Technical details"}</button>
      </div>
      {tech && (
        <div className="mt-2 grid gap-1 text-xs md:grid-cols-2">
          <p className="rounded-md bg-slate-50 px-2 py-1.5 font-mono text-slate-600 dark:bg-slate-800/60 dark:text-slate-300">
            <b className="font-sans text-slate-400">WHEN </b>{r.when.map(condText).join(" AND ") || "always"}</p>
          <p className="rounded-md bg-brand-50 px-2 py-1.5 font-mono text-brand-800 dark:bg-brand-500/10 dark:text-brand-200">
            <b className="font-sans text-brand-400">THEN </b>{r.then.field ? `${r.then.field} = "${r.then.value ?? ""}"` : ""}{r.then.check ? ` ${r.then.check}` : ""}</p>
          <p className="text-slate-500 md:col-span-2">{r.skill_name} · {TYPE_LABEL[r.rule_type] || r.rule_type} · job-screen field {r.job_field || "—"}{r.plain ? ` · ${r.plain}` : ""}</p>
        </div>
      )}
      {r.proposal && <ProposalBox p={r.proposal} busy={a.proposing === r.id} canDecide onUse={() => a.proposal(r, true)} onDismiss={() => a.proposal(r, false)} />}
      {r.status !== "retired" && <Lifecycle r={r} />}
      </>)}
      {r.test_result && a.shown === r.id && <TestPanel res={r.test_result} />}
      {r.test_result && a.shown !== r.id && (
        <button type="button" className="mt-2 text-xs font-semibold text-brand-600 hover:underline" onClick={() => a.setShown(r.id)}>
          Show test result ({r.test_result.matched} job{r.test_result.matched === 1 ? "" : "s"}: {r.test_result.agrees} agree · {r.test_result.differs} differ · {r.test_result.fills} would fill)
        </button>
      )}
      {a.said === r.id && r.note && (
        <div className="mt-3 grid gap-2 rounded-lg bg-slate-50 p-3 text-sm dark:bg-slate-800/60">
          {r.note.has_audio && r.note_id && <audio controls preload="none" src={api.audioUrl(r.note_id)} className="w-full max-w-md" />}
          <p className="whitespace-pre-line text-slate-700 dark:text-slate-200">{r.note.transcript}</p>
          {r.note.english && r.note.english !== r.note.transcript && r.note.source !== "erp" && <p className="text-xs text-slate-500">{r.note.english}</p>}
        </div>
      )}
    </article>
  );
}

/** Fields marked "Not for skills": learning never suggests them. Remove one to allow it again. */
function SkipFieldsList() {
  const [marks, setMarks] = useState<api.SkipField[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { api.getSkipFields().then(setMarks).catch((e) => setError(apiError(e, "Could not load the fields."))); }, []);
  const remove = async (m: api.SkipField) => {
    if (!window.confirm(`Allow skills for "${m.job_field}" again?\n\nCargora may suggest skills for it from the next learning run. Skills already retired stay retired.`)) return;
    setError("");
    try { await api.unmarkNotForSkills(m.id); setMarks((ms) => (ms || []).filter((x) => x.id !== m.id)); }
    catch (e) { setError(apiError(e, "Could not remove the field.")); }
  };
  return (
    <div className="mt-5 border-t border-slate-200 pt-4 dark:border-slate-800">
      <h4 className="text-sm font-bold text-slate-900 dark:text-slate-50">Not for skills</h4>
      <p className="text-xs text-slate-500">Fields whose values belong to one shipment (e.g. IGM Date, IGM No from tracking). Cargora never suggests a skill for them. Mark one from a Cargora-learned skill (button "Not for skills"). Fixed dates and jobs of a single shipment are never suggested anyway.</p>
      {error && <p className="mt-2 text-sm text-rose-600">{error}</p>}
      {marks === null ? <p className="mt-2 text-sm text-slate-400">Loading…</p> : marks.length === 0 ? <p className="mt-2 text-sm text-slate-400">No field marked yet.</p> : (
        <table className="mt-2 w-full text-sm">
          <thead><tr className="text-left text-xs text-slate-400"><th className="py-1 pr-3">#</th><th className="pr-3">Field</th><th className="pr-3">For</th><th className="pr-3">Why</th><th className="pr-3">Marked by</th><th /></tr></thead>
          <tbody>
            {marks.map((m, i) => (
              <tr key={m.id} className="border-t border-slate-100 dark:border-slate-800">
                <td className="py-1.5 pr-3 text-slate-400">{i + 1}</td>
                <td className="pr-3 font-semibold text-slate-800 dark:text-slate-100">{m.job_field || m.standard_field}</td>
                <td className="pr-3 text-slate-600 dark:text-slate-300">{m.scope === "all" ? "Every customer" : m.scope === "customer" ? m.customer : `${m.customer} · ${m.template}`}</td>
                <td className="pr-3 text-slate-500">{m.reason || "—"}</td>
                <td className="pr-3 text-xs text-slate-500">{m.set_by}{m.at ? ` · ${formatDateTime(m.at)}` : ""}</td>
                <td className="text-right"><button type="button" className={btn} onClick={() => remove(m)}>Remove</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

/** Right / wrong against the ERP's final values, and times applied (phase 7). */
function UseLine({ r }: { r: SkillRule }) {
  const u = r.use;
  if (!u || u.right + u.wrong + u.applied === 0) return null;
  return (
    <span className="mt-1 block text-[11px] text-slate-500" title="Checked against what the ERP finally held">
      <span className="text-emerald-700 dark:text-emerald-300">✓ {u.right}</span> · <span className="text-rose-700 dark:text-rose-300">✗ {u.wrong}</span>
      {u.applied > 0 && <> · applied {u.applied}</>}
    </span>
  );
}

function inActionNote(r: SkillRule) {
  const u = r.use || { right: 0, wrong: 0, waiting: 0, applied: 0 };
  const score = u.right + u.wrong ? `right on ${u.right} of ${u.right + u.wrong} jobs` : "no job checked yet";
  if (r.active === false) return "switched off - not applied, not checked (switch it on to use it)";
  if (r.status === "paused") return `paused - ${score}; approve again to use it`;
  if (r.status !== "approved") return "after approval";
  return r.customer_applying ? `applied on ${u.applied} jobs · ${score}` : `preview · ${score} · customer not switched on (Settings › Switches)`;
}

// ---------------------------------------------------------------- learn & apply (the module's switches)

/** One switch per customer: off = approved skills are only checked against the ERP's final values;
 *  on = they set values in that customer's ERP Excel (the job keeps what was read; a value the
 *  operator corrected by hand wins). Skills that are often wrong pause themselves. */
type SwitchTab = "learn" | "run" | "history" | "mail";
const SWITCH_TABS: { key: SwitchTab; label: string; icon: string }[] = [
  { key: "learn", label: "1. Learn from ERP", icon: "🗄" },
  { key: "run", label: "2. Eligibility & Run now", icon: "▶" },
  { key: "history", label: "3. History & Logs", icon: "🕘" },
  { key: "mail", label: "4. Mail", icon: "✉" },
];

/** Switches > Mail: the mailbox skill-request emails go out from (app/core/skill_notify.py). The
 *  password is stored encrypted and never shown; leave it blank to keep the saved one. */
function SkillsMailPanel() {
  const [m, setM] = useState<api.SkillsMail | null>(null);
  const [f, setF] = useState({ on: false, host: "", port: 465, user: "", from_addr: "", password: "" });
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState<"save" | "test" | null>(null);
  const take = (x: api.SkillsMail) => { setM(x); setF({ on: x.on, host: x.host, port: x.port || 465, user: x.user, from_addr: x.from_addr, password: "" }); };
  useEffect(() => { api.getSkillsMail().then(take).catch((e) => setMsg({ ok: false, text: apiError(e, "Could not load the mailbox.") })); }, []);
  const save = async () => {
    setBusy("save"); setMsg(null);
    try {
      take(await api.setSkillsMail({ on: f.on, host: f.host.trim(), port: Number(f.port) || 465, user: f.user.trim(), from_addr: f.from_addr.trim(),
        ...(f.password ? { password: f.password } : {}) }));
      setMsg({ ok: true, text: "Saved." });
    } catch (e) { setMsg({ ok: false, text: apiError(e, "Could not save the mailbox.") }); } finally { setBusy(null); }
  };
  const test = async () => {
    setBusy("test"); setMsg(null);
    try { const out = await api.testSkillsMail(); setMsg({ ok: true, text: `A test mail went to ${out.sent_to} (${out.via}).` }); }
    catch (e) { setMsg({ ok: false, text: apiError(e, "The test mail did not go out.") }); } finally { setBusy(null); }
  };
  const input = "mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950";
  if (!m) return msg ? <p className="text-sm text-rose-600">{msg.text}</p> : <p className="text-sm text-slate-400">Loading…</p>;
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
      <div className="flex flex-wrap items-start gap-4">
        <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-brand-100 text-xl dark:bg-brand-500/15">✉</span>
        <div className="min-w-0 flex-1">
          <h3 className="text-lg font-bold text-slate-900 dark:text-slate-50">Skills mailbox</h3>
          <p className="text-sm text-slate-500">Emails about skill requests go out from this mailbox: a request waiting for the Cargora team, a skill waiting for a
            customer's Tenant Admin, and every yes / no. The counts in the menu work without it.</p>
          <p className="mt-1 text-xs text-slate-400">
            {m.changed_by ? <>Saved by {m.changed_by}{m.changed_at ? ` · ${formatDateTime(m.changed_at)}` : ""}. </> : "Not set yet. "}
            {m.server_fallback ? "When this is off, the server's own mail settings are used." : "When this is off, no email goes out (the server has no mail settings)."}
          </p>
        </div>
        <Switch on={f.on} busy={false} onClick={() => setF({ ...f, on: !f.on })} label={f.on ? "On" : "Off"} />
      </div>
      <div className="mt-4 grid gap-3 md:grid-cols-2">
        <label className="text-sm font-semibold text-slate-700 dark:text-slate-200">Mail server (SMTP host)
          <input className={input} value={f.host} placeholder="smtp.example.com" onChange={(e) => setF({ ...f, host: e.target.value })} /></label>
        <label className="text-sm font-semibold text-slate-700 dark:text-slate-200">Port
          <input className={input} type="number" value={f.port} onChange={(e) => setF({ ...f, port: Number(e.target.value) })} />
          <span className="text-xs font-normal text-slate-400">465 = SSL, 587 = STARTTLS</span></label>
        <label className="text-sm font-semibold text-slate-700 dark:text-slate-200">Login (mailbox address)
          <input className={input} value={f.user} autoComplete="off" onChange={(e) => setF({ ...f, user: e.target.value })} /></label>
        <label className="text-sm font-semibold text-slate-700 dark:text-slate-200">Password
          <input className={input} type="password" value={f.password} autoComplete="new-password"
            placeholder={m.password_saved ? "Saved - leave blank to keep it" : "Not saved yet"} onChange={(e) => setF({ ...f, password: e.target.value })} /></label>
        <label className="text-sm font-semibold text-slate-700 dark:text-slate-200">From (shown to people)
          <input className={input} value={f.from_addr} placeholder="Same as the login" onChange={(e) => setF({ ...f, from_addr: e.target.value })} /></label>
      </div>
      {msg && <p className={`mt-3 text-sm ${msg.ok ? "text-emerald-700" : "text-rose-600"}`}>{msg.text}</p>}
      <div className="mt-4 flex justify-end gap-2">
        <button type="button" className={btn} disabled={busy !== null || !m.password_saved} title={!m.password_saved ? "Save the mailbox first" : undefined} onClick={test}>
          {busy === "test" ? "Sending…" : "Send a test mail to me"}</button>
        <button type="button" className={btnPrimary} disabled={busy !== null} onClick={save}>{busy === "save" ? "Saving…" : "Save"}</button>
      </div>
    </div>
  );
}

/** Settings > Switches: every switch of self-learning, in four tabs - learning from the ERP (switch +
 *  schedule), applying skills per customer, the jobs eligible now with Run now, and the run history. */
function ApplyPanel() {
  const [tab, setTab] = useState<SwitchTab>("learn");
  const [data, setData] = useState<api.ApplyOverview | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const reload = () => api.getApply().then(setData).catch((e) => setError(apiError(e, "Could not load the switches.")));
  useEffect(() => { void reload(); }, []);
  const going = data?.learning.current;
  useEffect(() => {                                   // follow a run until it finishes
    if (!going) return;
    const t = window.setInterval(() => { api.getApply().then(setData).catch(() => undefined); }, 5000);
    return () => window.clearInterval(t);
  }, [going?.id, going?.status]);
  const flipLearning = async () => {
    if (!data) return;
    const on = !data.learning.on;
    if (on && !window.confirm(`Switch learning on?\n\nEvery ${data.learning.every_minutes} minutes between ${data.learning.hours} (India time) the ERP server logs in to the ERP with the spare read-only login, downloads the final data of up to ${data.learning.batch} due jobs, compares it with what Cargora sent and suggests skills. Nothing in the jobs or the ERP is changed.`)) return;
    setBusy("learning"); setError("");
    try {
      const out = await api.setLearning(on);
      setData((d) => d && { ...d, learning: { ...d.learning, on: out.on, changed_by: out.changed_by, changed_at: out.changed_at } });
    } catch (e) { setError(apiError(e, "Could not change the learning switch.")); } finally { setBusy(null); }
  };
  const box = "rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900";
  return (
    <section className="grid gap-4">
      <div>
        <h2 className="text-2xl font-bold text-slate-900 dark:text-slate-50">Switches</h2>
        <p className="mt-1 text-sm text-slate-500">Control how Cargora learns from the ERP. Applying skills to a customer's jobs is under Skills › Apply to jobs.</p>
      </div>
      <div className="flex flex-wrap gap-1 border-b border-slate-200 dark:border-slate-800">
        {SWITCH_TABS.map((t) => (
          <button key={t.key} type="button" onClick={() => setTab(t.key)}
            className={`-mb-px flex items-center gap-2 rounded-t-lg border px-4 py-2.5 text-sm font-semibold ${tab === t.key
              ? "border-brand-600 bg-brand-600 text-white" : "border-transparent text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"}`}>
            <span aria-hidden>{t.icon}</span>{t.label}
          </button>
        ))}
      </div>
      {error && <p className="text-sm text-rose-600">{error}</p>}
      {going && tab !== "run" && (
        <button type="button" onClick={() => setTab("run")} className="rounded-xl border border-amber-200 bg-amber-50/70 p-3 text-left dark:border-amber-500/30 dark:bg-amber-500/10">
          <RunLine r={going} live />
        </button>
      )}
      {data === null ? <p className="text-sm text-slate-400">Loading…</p> : (
        <>
          {tab === "learn" && (
            <div className={box}>
              <div className="flex flex-wrap items-start gap-4">
                <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-brand-100 text-xl dark:bg-brand-500/15">🗄</span>
                <div className="min-w-0 flex-1">
                  <h3 className="text-lg font-bold text-slate-900 dark:text-slate-50">Learn from the ERP</h3>
                  <p className="text-sm text-slate-500">Cargora logs in to the ERP on the schedule below with the spare read-only login, downloads the final data of jobs it sent, and suggests skills from corrections that repeat. Nothing in the jobs or the ERP is changed.</p>
                  <p className="mt-1 text-xs text-slate-400">
                    {data.learning.changed_by ? <>Switched {data.learning.on ? "on" : "off"} by {data.learning.changed_by}{data.learning.changed_at ? ` · ${formatDateTime(data.learning.changed_at)}` : ""}</> : "Never switched on."}
                    {" "}The switch turns the night schedule on / off; a manual run (tab 2) works either way.
                  </p>
                </div>
                <Switch on={data.learning.on} busy={busy === "learning"} onClick={flipLearning} label={data.learning.on ? "On" : "Off"} />
              </div>
              <ScheduleEditor sch={data.learning.schedule}
                onSaved={(sch) => setData((d) => d && { ...d, learning: { ...d.learning, schedule: sch, every_minutes: sch.every_minutes, batch: sch.batch, hours: `${sch.from_hour}-${sch.to_hour}` } })} />
              <SkipFieldsList />
            </div>
          )}

          {tab === "run" && <EligibleRunNow data={data} onStarted={() => void reload()} onEditSchedule={() => setTab("learn")} />}
          {tab === "history" && <NightRuns />}
          {tab === "mail" && <SkillsMailPanel />}
        </>
      )}
    </section>
  );
}


/** Skills > Apply to jobs (moved out of Settings, 2026-12-04): the last step of a skill's life -
 *  per customer, do approved skills set their values in the ERP Excel, with how often they were right. */
/** Settings > Customer access (2026-12-05): per customer, the SaaS Admin's switches - its own
 *  Skills page (customer manages its skills), its Skills from Checklists menu (2026-12-12), and applying
 *  created / Cargora-learned skills on its jobs.
 *  The same switches as Apply to jobs, one card per customer. */
function CustomerAccess() {
  const [data, setData] = useState<api.ApplyOverview | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [q, setQ] = useState("");
  useEffect(() => { api.getApply().then(setData).catch((e) => setError(apiError(e, "Could not load the customers."))); }, []);
  type Kind = "customer" | "checklist" | api.SkillOrigin;
  const isOn = (c: api.ApplyCustomer, kind: Kind) =>
    kind === "customer" ? c.customer_access : kind === "checklist" ? c.checklist_skills : c[kind].enabled;
  const set = async (c: api.ApplyCustomer, kind: Kind) => {
    const now = isOn(c, kind);
    if (!now) {
      const msg = kind === "checklist"
        ? `Switch on Skills from Checklists for ${c.name}?\n\nIts Tenant Admin, Managers and Operators get the "Skills from Checklists" menu: pick jobs already in the ERP, upload the final checklists, and see what the team changed. Suggested skills still need approval; nothing changes on its jobs.`
        : kind === "customer"
        ? `Let ${c.name} manage its own skills?\n\nIts users get a "Skills" page in Cargora: operators and GK2 create and test skills and send them to their Tenant Admin; the Tenant Admin sends them on to you. Every approval comes to Customer requests for your yes. A stop by the customer works at once and comes to you for review.`
        : `Switch on ${ORIGIN_LABEL[kind].toLowerCase()} for ${c.name}?\n\nTheir approved ${ORIGIN_LABEL[kind].toLowerCase()} will set values in the ERP Excel of every new job. The job screen keeps what was read, and a value corrected by hand is never changed.`;
      if (!window.confirm(msg)) return;
    }
    setBusy(`${c.id}-${kind}`); setError("");
    try {
      const out = await api.setApply(c.id, kind, !now);
      setData((d) => d && { ...d, customers: d.customers.map((x) => (x.id !== c.id ? x : kind === "customer"
        ? { ...x, customer_access: out.enabled } : kind === "checklist" ? { ...x, checklist_skills: out.enabled }
        : { ...x, [kind]: { ...x[kind], enabled: out.enabled } })) });
    } catch (e) { setError(apiError(e, "Could not change the switch.")); } finally { setBusy(null); }
  };
  const setScript = async (c: api.ApplyCustomer, scriptId: string | null) => {
    setBusy(`${c.id}-script`); setError("");
    try {
      const out = await api.setChecklistScript(c.id, scriptId);
      setData((d) => d && { ...d, customers: d.customers.map((x) => (x.id === c.id ? { ...x, checklist_script_id: out.checklist_script_id } : x)) });
    } catch (e) { setError(apiError(e, "Could not save the script.")); } finally { setBusy(null); }
  };
  const list = (data?.customers || []).filter((c) => !q.trim() || c.name.toLowerCase().includes(q.toLowerCase()));
  const row = (c: api.ApplyCustomer, kind: Kind, title: string, on: string, off: string) => {
    const enabled = isOn(c, kind);
    return (
      <div className="flex items-start gap-3 rounded-lg bg-slate-50 px-3 py-2.5 dark:bg-slate-800/50">
        <Switch on={enabled} busy={busy === `${c.id}-${kind}`} onClick={() => set(c, kind)} />
        <div className="min-w-0">
          <p className="text-sm font-semibold text-slate-800 dark:text-slate-100">{title}</p>
          <p className="text-xs text-slate-500">{enabled ? on : off}</p>
        </div>
      </div>
    );
  };
  return (
    <section className="grid gap-4">
      <div>
        <h2 className="text-2xl font-bold text-slate-900 dark:text-slate-50">Customer access</h2>
        <p className="mt-1 max-w-3xl text-sm text-slate-500">What each customer may do with skills. Only you (SaaS Admin) change these.
          Whatever a customer does on its Skills page, nothing goes live without your yes in Customer requests.</p>
      </div>
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a customer…" className={`${field} max-w-sm`} />
      {error && <p className="text-sm text-rose-600">{error}</p>}
      {data === null ? <p className="text-sm text-slate-400">Loading…</p> : list.length === 0 ? <p className="text-sm text-slate-400">No customer found.</p> : (
        <div className="grid gap-3 lg:grid-cols-2">
          {list.map((c) => (
            <article key={c.id} className={`rounded-xl border bg-white p-4 dark:bg-slate-900 ${c.customer_access ? "border-brand-300 dark:border-brand-500/40" : "border-slate-200 dark:border-slate-800"}`}>
              <div className="flex items-center gap-2">
                <span className="text-lg" aria-hidden>🏢</span>
                <h3 className="font-bold text-slate-900 dark:text-slate-50">{c.name}</h3>
                <span className={`ml-auto rounded-full px-2 py-0.5 text-[11px] font-semibold ${c.customer_access ? "bg-brand-100 text-brand-800 dark:bg-brand-500/15 dark:text-brand-200" : "bg-slate-100 text-slate-500 dark:bg-slate-800"}`}>
                  {c.customer_access ? "Manages its skills" : "Cargora team only"}</span>
              </div>
              <div className="mt-3 grid gap-2">
                {row(c, "customer", "Skills page for the customer",
                  "On - Tenant Admin reviews and sends to you, operators and GK2 teach and test, Manager reads. Menu: Skills.",
                  "Off - the customer does not see skills; only the Cargora team works on them.")}
                {row(c, "checklist", "Skills from Checklists",
                  "On - Tenant Admin, Managers and Operators compare jobs with the final ERP checklists. Menu: Skills from Checklists.",
                  "Off - the customer does not see the Skills from Checklists menu.")}
                {c.checklist_skills && (
                  <div className="ml-12 grid gap-1">
                    <label className="text-xs font-semibold text-slate-600" htmlFor={`cl-script-${c.id}`}>Latest checklist script</label>
                    <select id={`cl-script-${c.id}`} className={field} value={c.checklist_script_id ?? ""} disabled={busy === `${c.id}-script`}
                      onChange={(e) => setScript(c, e.target.value || null)}>
                      <option value="">Not set - the robot cannot download checklists</option>
                      {c.checklist_scripts.map((s) => (
                        <option key={s.id} value={s.id} disabled={!s.branch_field}>
                          {s.name}{!s.branch_field ? " (no branch field)" : ""}{s.action ? ` · job button "${s.action}"` : ""}</option>))}
                    </select>
                    <p className="text-xs text-slate-500">Recorded without login steps - it runs on the branch's existing ERP login, only while no job is waiting to enter the ERP.</p>
                  </div>
                )}
                {row(c, "created", "Apply created skills on its jobs",
                  `On - ${c.created.approved} approved skills taught by a person set values in its ERP Excel.`,
                  `Off - ${c.created.approved} approved skills are only checked against the ERP (preview).`)}
                {row(c, "learned", "Apply Cargora-learned skills on its jobs",
                  `On - ${c.learned.approved} approved skills learned from ERP corrections set values in its ERP Excel.`,
                  `Off - ${c.learned.approved} approved skills are only checked against the ERP (preview).`)}
              </div>
            </article>
          ))}
        </div>
      )}
    </section>
  );
}

function ApplyToJobs() {
  const [data, setData] = useState<api.ApplyOverview | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  useEffect(() => { api.getApply().then(setData).catch((e) => setError(apiError(e, "Could not load the customers."))); }, []);
  const allOff = async () => {
    if (!window.confirm("Stop applying skills for EVERY customer? The skills stay approved and keep being checked (preview).")) return;
    setBusy("all"); setError("");
    try {
      await api.applyAllOff();
      setData((d) => d && { ...d, customers: d.customers.map((x) => ({ ...x, created: { ...x.created, enabled: false }, learned: { ...x.learned, enabled: false } })) });
    } catch (e) { setError(apiError(e, "Could not switch them off.")); } finally { setBusy(null); }
  };
  const flip = async (c: api.ApplyCustomer, kind: api.SkillOrigin) => {
    const now = c[kind].enabled;
    if (!now && !window.confirm(`Switch on ${ORIGIN_LABEL[kind].toLowerCase()} for ${c.name}?\n\nTheir approved ${ORIGIN_LABEL[kind].toLowerCase()} will set values in the ERP Excel of every new job sent to the ERP. The job screen keeps what was read, and values the operator corrected by hand are never changed.`)) return;
    setBusy(`${c.id}-${kind}`); setError("");
    try {
      const out = await api.setApply(c.id, kind, !now);
      setData((d) => d && { ...d, customers: d.customers.map((x) => (x.id === c.id ? { ...x, [kind]: { ...x[kind], enabled: out.enabled } } : x)) });
    } catch (e) { setError(apiError(e, "Could not change the switch.")); } finally { setBusy(null); }
  };
  const flipCustomer = async (c: api.ApplyCustomer) => {
    const now = c.customer_access;
    if (!now && !window.confirm(`Let ${c.name} manage its own skills?\n\nIts users get a "Skills" page: operators and GK2 create and test skills and send them to their Tenant Admin; the Tenant Admin sends them on to you. Every approval, applying on and switching on again comes to Customer requests for your yes. A stop by the customer takes effect at once and comes to you for review.`)) return;
    setBusy(`${c.id}-customer`); setError("");
    try {
      const out = await api.setApply(c.id, "customer", !now);
      setData((d) => d && { ...d, customers: d.customers.map((x) => (x.id === c.id ? { ...x, customer_access: out.enabled } : x)) });
    } catch (e) { setError(apiError(e, "Could not change the switch.")); } finally { setBusy(null); }
  };
  return (
    <section className="grid gap-4">
      <div>
        <h2 className="text-2xl font-bold text-slate-900 dark:text-slate-50">Apply to jobs</h2>
        <p className="mt-1 text-sm text-slate-500">The last step: teach or learn → review → approve → apply. Choose, per customer, whether approved skills set values on its jobs.</p>
      </div>
      {error && <p className="text-sm text-rose-600">{error}</p>}
      {data === null ? <p className="text-sm text-slate-400">Loading…</p> : (
            <div className="grid gap-3">
              <div className="flex flex-wrap items-end justify-between gap-3">
                <p className="max-w-3xl text-sm text-slate-500">
                  Two kinds of skill, switched separately per customer: <b>created skills</b> (taught by a person) and <b>Cargora-learned skills</b>
                  (suggested from ERP corrections, then approved). Off: approved skills are only checked against what the ERP finally held
                  (preview). On: they set their values in that customer's ERP Excel. The job screen keeps what was read, and a value the
                  operator corrected by hand always wins. Each skill also has its own Active / Off switch in All skills.
                </p>
                <button type="button" className={btn} disabled={busy === "all" || !data.customers.some((c) => c.created.enabled || c.learned.enabled)} onClick={allOff}>Switch all off</button>
              </div>
              <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
                <table className="w-full min-w-[56rem] text-sm">
                  <thead><tr className="border-b border-slate-100 text-left text-xs font-semibold text-slate-500 dark:border-slate-800">
                    <th className="px-4 py-3">Customer</th>
                    {(["created", "learned"] as const).map((k) => (
                      <th key={k} className={`border-t-4 px-3 py-3 ${k === "created" ? "border-t-cyan-500" : "border-t-accent-500"} ${ORIGIN_TONE[k].tint}`}>
                        <span className="inline-flex items-center gap-1.5"><i className={`h-2.5 w-2.5 rounded-sm ${ORIGIN_TONE[k].dot}`} />{ORIGIN_LABEL[k]}</span>
                        <span className="font-normal"> ({k === "created" ? "taught by a person" : "from ERP corrections"})</span>
                      </th>
                    ))}
                    <th className="px-3 py-3">Customer manages<span className="block font-normal">its own Skills page (Tenant Admin)</span></th>
                  </tr></thead>
                  <tbody>
                    {data.customers.map((c) => (
                      <tr key={c.id} className="border-b border-slate-50 align-top last:border-0 dark:border-slate-800">
                        <td className="px-4 py-3 font-semibold text-slate-900 dark:text-slate-50">{c.name}</td>
                        {(["created", "learned"] as const).map((kind) => {
                          const k = c[kind];
                          const checked = k.right + k.wrong;
                          const pct = checked ? Math.round((k.right / checked) * 100) : null;
                          return (
                            <td key={kind} className={`px-3 py-3 ${ORIGIN_TONE[kind].tint}`}>
                              <div className="flex items-start gap-3">
                                <Switch on={k.enabled} busy={busy === `${c.id}-${kind}`} onClick={() => flip(c, kind)} />
                                <div className="text-xs text-slate-500">
                                  <div>{k.approved} approved{k.paused > 0 && <span className="text-orange-700 dark:text-orange-300"> · {k.paused} paused</span>}</div>
                                  <div>{pct === null ? "not checked yet" : <span className={pct >= data.watch.min_accuracy * 100 ? "text-emerald-700 dark:text-emerald-300" : "text-rose-700 dark:text-rose-300"}>right {pct}% ({k.right} of {checked})</span>}
                                    {k.applied > 0 && <> · applied {k.applied}</>}</div>
                                </div>
                              </div>
                            </td>
                          );
                        })}
                        <td className="px-3 py-3">
                          <div className="flex items-start gap-3">
                            <Switch on={c.customer_access} busy={busy === `${c.id}-customer`} onClick={() => flipCustomer(c)} />
                            <span className="text-xs text-slate-500">{c.customer_access ? "creates, tests, asks - you approve" : "Cargora team only"}</span>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="text-xs text-slate-500">
                Watch: a skill right on fewer than {Math.round(data.watch.min_accuracy * 100)}% of its last {data.watch.last} checked jobs
                (at least {data.watch.min_checks}) is paused by itself and stops applying until it is approved again.
                {data.trade_wide_approved.created + data.trade_wide_approved.learned > 0 && <> Trade-wide skills ({data.trade_wide_approved.created} created, {data.trade_wide_approved.learned} Cargora-learned) apply to every customer switched on for that kind.</>}
              </p>
            </div>
                )}
    </section>
  );
}

/** Tab 3: the jobs ready to learn from now (with the saved schedule's streams, branches and dates),
 *  and a manual run of all of them, a number of them, or one stream. */
function EligibleRunNow({ data, onStarted, onEditSchedule }: { data: api.ApplyOverview; onStarted: () => void; onEditSchedule: () => void }) {
  const [el, setEl] = useState<api.LearningEligible | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [mode, setMode] = useState<"all" | "some" | "stream">("some");
  const [some, setSome] = useState(10);
  const [stream, setStream] = useState("Air Import");
  const [streamN, setStreamN] = useState(20);
  const load = () => api.getLearningEligible().then((x) => {
    setEl(x);
    const first = x.streams.find((s) => s.supported && s.on) || x.streams.find((s) => s.supported);
    if (first && !x.streams.some((s) => s.stream === stream && s.supported)) setStream(first.stream);
  }).catch((e) => setError(apiError(e, "Could not count the eligible jobs.")));
  useEffect(() => { void load(); }, []);                    // eslint-disable-line react-hooks/exhaustive-deps
  const going = data.learning.current;
  const sch = data.learning.schedule;
  const total = el?.total ?? 0;
  const pick = mode === "all" ? { limit: total, stream: "" } : mode === "some" ? { limit: some, stream: "" } : { limit: streamN, stream };
  const run = async () => {
    if (!pick.limit) { setError("No job to run."); return; }
    const what = pick.stream ? `${pick.limit} ${pick.stream} job${pick.limit === 1 ? "" : "s"}` : `${pick.limit} job${pick.limit === 1 ? "" : "s"}`;
    const mins = Math.max(2, Math.round(pick.limit * 1.1));
    if (!window.confirm(`Manual run: learn now from ${what}?\n\nThe ERP server logs in to the ERP with the spare read-only login (10 jobs per login), downloads each job's final data, closes each job with its own Close, compares and suggests skills. About ${mins} minutes. Nothing in the jobs or the ERP is changed.\n\nThe spare login is used by Cargora alone: if it is still open from an earlier run, that old session is ended at login.`)) return;
    setBusy(true); setError("");
    try { await api.runLearningNow(pick.limit, pick.stream); onStarted(); }
    catch (e) { setError(apiError(e, "Could not start the run.")); } finally { setBusy(false); }
  };
  const tiles = (el?.streams || []);
  const icon = (s: string) => (s.toLowerCase().startsWith("sea") ? "🚢" : "✈️");
  const radio = "flex items-center gap-2 text-sm text-slate-700 dark:text-slate-200";
  const num = `${field} w-20`;
  return (
    <div className="grid gap-4">
      <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h3 className="text-lg font-bold text-slate-900 dark:text-slate-50">Eligible jobs to run now</h3>
            <p className="text-sm text-slate-500">
              Jobs ready for learning with the saved settings:{" "}
              {Object.keys(sch.streams).map((st) => {
                const b = sch.stream_branches?.[st] ?? sch.branches;
                return `${st} (${b.length ? b.join(", ") : "every branch"})`;
              }).join(", ") || "no shipment type"}
              {" · "}{sch.sent_from || sch.sent_to ? `sent ${sch.sent_from || "…"} to ${sch.sent_to || "today"}` : "sent in the last 14 days"}
              {" · "}<button type="button" className="font-semibold text-brand-600 hover:underline" onClick={onEditSchedule}>change</button>
            </p>
          </div>
          <div className="flex items-center gap-3">
            <button type="button" className={btn} onClick={() => { setEl(null); void load(); }}>↻ Refresh</button>
            {el && <span className="text-xs text-slate-400">Last checked: {formatDateTime(el.checked_at)}</span>}
          </div>
        </div>
        {error && <p className="mt-2 text-sm text-rose-600">{error}</p>}
        <div className="mt-4 grid gap-0 overflow-hidden rounded-xl border border-slate-200 sm:grid-cols-[minmax(12rem,1.3fr)_repeat(auto-fit,minmax(9rem,1fr))] dark:border-slate-800">
          <div className="flex items-center gap-3 bg-brand-50 p-4 dark:bg-brand-500/10">
            <span className="text-2xl" aria-hidden>🗂</span>
            <div><p className="text-3xl font-bold tabular-nums text-slate-900 dark:text-slate-50">{el ? total : "…"}</p><p className="text-sm text-slate-600 dark:text-slate-300">Eligible jobs</p></div>
          </div>
          {tiles.map((s) => (
            <div key={s.stream} title={!s.supported ? "Not possible yet - the learning run reads the ERP's import job list" : !s.on ? "Not ticked in the schedule" : ""}
              className={`flex items-center gap-3 border-l border-slate-100 p-4 dark:border-slate-800 ${!s.supported || !s.on ? "opacity-50" : ""}`}>
              <span className="text-xl" aria-hidden>{icon(s.stream)}</span>
              <div><p className="text-xl font-bold tabular-nums text-slate-900 dark:text-slate-50">{s.jobs}</p>
                <p className="text-xs text-slate-500">{s.stream}{!s.supported ? " · not yet" : !s.on ? " · not ticked" : ""}</p></div>
            </div>
          ))}
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-x-6 gap-y-3 rounded-xl bg-slate-50 p-4 dark:bg-slate-800/40">
          <span className="text-sm font-bold text-slate-900 dark:text-slate-50">Run now</span>
          <label className={radio}><input type="radio" checked={mode === "all"} onChange={() => setMode("all")} />All eligible jobs ({total})</label>
          <label className={radio}><input type="radio" checked={mode === "some"} onChange={() => setMode("some")} />Run only
            <input type="number" min={1} max={500} className={num} value={some} onFocus={() => setMode("some")} onChange={(e) => setSome(Math.min(500, Math.max(1, Number(e.target.value) || 1)))} />jobs</label>
          <label className={radio}><input type="radio" checked={mode === "stream"} onChange={() => setMode("stream")} />Run only
            <select className={`${field} pr-7`} value={stream} onFocus={() => setMode("stream")} onChange={(e) => setStream(e.target.value)}>
              {tiles.filter((s) => s.supported).map((s) => <option key={s.stream} value={s.stream}>{s.stream}</option>)}
            </select>
            for <input type="number" min={1} max={500} className={num} value={streamN} onFocus={() => setMode("stream")} onChange={(e) => setStreamN(Math.min(500, Math.max(1, Number(e.target.value) || 1)))} />jobs</label>
          <button type="button" className={`${btnPrimary} ml-auto !px-5 !py-2`} disabled={!!going || busy || !el} onClick={run}>
            {busy ? "Asking…" : going ? "A run is going…" : "▶ Run now"}
          </button>
        </div>
        <p className="mt-2 text-xs text-slate-500">ⓘ A manual run works even with learning off; outside the learning hours only while "Allow Run now outside the learning hours" is ticked in tab 1. The night schedule (tab 1) carries on as saved.</p>
      </div>
      <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
        {going ? <RunLine r={going} live /> : data.learning.last_learning_run ? <RunLine r={data.learning.last_learning_run} /> : <p className="text-sm text-slate-500">No learning run yet.</p>}
      </div>
    </div>
  );
}

const hh = (h: number) => `${String(h).padStart(2, "0")}:00`;

/** The night schedule (India time), how often, jobs per run, the streams learned with their days after
 *  sending, the branches (ERP job-number code) and the jobs' sending dates. */
function ScheduleEditor({ sch, onSaved }: { sch: api.LearningSchedule; onSaved: (s: api.LearningSchedule) => void }) {
  const init = () => ({ from_hour: sch.from_hour, to_hour: sch.to_hour, every_minutes: sch.every_minutes, batch: sch.batch,
    streams: { ...sch.streams }, branches: [] as string[],
    // each shipment type's own branches: its saved list; else, for a type already ticked, the one
    // shared list saved before 5 Dec; a type not ticked yet starts with every branch
    stream_branches: Object.fromEntries(sch.available_streams.map((st) => [st.stream, [...(sch.stream_branches?.[st.stream] ?? (st.stream in sch.streams ? sch.branches : []))]])) as Record<string, string[]>,
    sent_from: sch.sent_from || "", sent_to: sch.sent_to || "",
    windows: sch.windows ?? 3, daytime_run_now: sch.daytime_run_now ?? true, borrowed_lanes: sch.borrowed_lanes ?? false, continuous: sch.continuous ?? true, branch_lanes: sch.branch_lanes ?? false,
    customers: Object.fromEntries((sch.available_customers || []).map((c) => [c.id, { cadence: c.cadence, weekday: c.weekday }])) as Record<string, api.LearningCustomerPlan> });
  const [v, setV] = useState(init);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  useEffect(() => { setV(init()); }, [sch]);                       // eslint-disable-line react-hooks/exhaustive-deps
  const dirty = JSON.stringify(v) !== JSON.stringify(init());
  const hours = v.from_hour > v.to_hour ? 24 - v.from_hour + v.to_hour : v.to_hour - v.from_hour;
  const runs = Math.max(0, Math.floor((hours * 60) / v.every_minutes));
  const save = async () => {
    if (v.from_hour === v.to_hour) { setMsg("The start and end hour must differ."); return; }
    if (!Object.keys(v.streams).length && !window.confirm("No shipment type is ticked: the night schedule will learn nothing. Save anyway?")) return;
    setBusy(true); setMsg("");
    try { onSaved(await api.setLearningSchedule(v)); setMsg("Saved - used from the next check (within a minute)."); }
    catch (e) { setMsg(apiError(e, "Could not save the schedule.")); } finally { setBusy(false); }
  };
  const sel = `${field} pr-7`;
  const row = "flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg bg-slate-50 px-4 py-3 text-sm text-slate-700 dark:bg-slate-800/40 dark:text-slate-200";
  const head = "flex w-40 shrink-0 items-center gap-2 font-semibold";
  const setBranches = (stream: string, list: string[]) => setV({ ...v, stream_branches: { ...v.stream_branches, [stream]: list } });
  /** One shipment type's branch chips + "+ add" (the branch codes its sent jobs carry first). */
  const branchPicker = (stream: string) => {
    const mine = v.stream_branches[stream] || [];
    const sentFor = (b: api.LearningSchedule["available_branches"][number]) => b.by_stream?.[stream] ?? 0;
    const others = sch.available_branches.filter((b) => !mine.includes(b.branch)).sort((a, b) => sentFor(b) - sentFor(a) || a.branch.localeCompare(b.branch));
    return (
      <span className="flex flex-wrap items-center gap-1 rounded-lg border border-slate-200 bg-white px-1.5 py-1 dark:border-slate-700 dark:bg-slate-900">
        <span className="px-1 text-xs text-slate-400">🏢</span>
        {mine.length === 0 && <span className="px-1 text-xs text-slate-400">every branch</span>}
        {mine.map((b) => {
          const info = sch.available_branches.find((x) => x.branch === b);
          return (
            <span key={b} className="inline-flex items-center gap-1 rounded-md bg-brand-50 px-1.5 py-0.5 text-xs font-medium text-brand-800 dark:bg-brand-500/15 dark:text-brand-200">
              {b}{info && <span className="text-[10px] font-normal text-brand-500">({sentFor(info)} sent)</span>}
              <button type="button" aria-label={`Remove ${b} from ${stream}`} className="text-brand-400 hover:text-brand-700" onClick={() => setBranches(stream, mine.filter((x) => x !== b))}>×</button>
            </span>
          );
        })}
        {others.length > 0 && (
          <select aria-label={`Add a branch to ${stream}`} className="border-0 bg-transparent py-0 pl-1 pr-6 text-xs text-slate-500 focus:ring-0" value=""
            onChange={(e) => e.target.value && setBranches(stream, [...mine, e.target.value].sort())}>
            <option value="">+ add branch</option>
            {others.map((b) => <option key={b.branch} value={b.branch}>{b.branch} ({sentFor(b)} sent)</option>)}
          </select>
        )}
      </span>
    );
  };
  return (
    <div className="mt-4 grid gap-2">
      <div className={row}>
        <span className={head}>📅 Schedule</span>
        <label className="flex items-center gap-1.5">From
          <select className={sel} value={v.from_hour} onChange={(e) => setV({ ...v, from_hour: Number(e.target.value) })}>
            {Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{hh(h)}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-1.5">to
          <select className={sel} value={v.to_hour} onChange={(e) => setV({ ...v, to_hour: Number(e.target.value) })}>
            {Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{hh(h)}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-1.5">every
          <select className={sel} value={v.every_minutes} onChange={(e) => setV({ ...v, every_minutes: Number(e.target.value) })}>
            {[...new Set([15, 30, 45, 60, 90, 120, 180, 240, v.every_minutes])].sort((a, b) => a - b).map((m) => <option key={m} value={m}>{m < 60 ? `${m} min` : `${m / 60} hour${m === 60 ? "" : "s"}`}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-1.5" title="Each night run works through every due job: one login per shipment type (50 jobs at most per login), stopping when the hours end">
          <input type="checkbox" className="h-4 w-4 rounded border-slate-300 text-brand-600" checked={v.continuous}
            onChange={(e) => setV({ ...v, continuous: e.target.checked })} />
          All due jobs in one run
        </label>
        {!v.continuous && (
          <label className="flex items-center gap-1.5">Jobs per run
            <select className={sel} value={v.batch} onChange={(e) => setV({ ...v, batch: Number(e.target.value) })}>
              {[...new Set([1, 2, 3, 5, 8, 10, 15, 20, v.batch])].sort((a, b) => a - b).map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </label>
        )}
        <span className="ml-auto flex flex-wrap items-center justify-end gap-x-3 gap-y-1 text-xs text-slate-500">
          <span>ⓘ India time (IST) · {v.continuous ? "every due job, one login per shipment type, until the hours end" : `up to ${runs * v.batch} jobs a night`}</span>
          {sch.tonight && sch.tonight.downloaded !== null && (
            <span className="font-medium" title={`Since ${formatDateTime(sch.tonight.since)}`}>
              Last night run: <b className="text-emerald-700 dark:text-emerald-300">{sch.tonight.downloaded} downloaded</b>
              {" · "}<b className={sch.tonight.failed ? "text-rose-700 dark:text-rose-300" : ""}>{sch.tonight.failed ?? 0} failed</b>
              {sch.waiting?.jobs != null && <> · {sch.waiting.jobs} still waiting</>}
            </span>
          )}
        </span>
      </div>
      <div className={`${row} !items-start`}>
        <span className={`${head} pt-1`}>✈️ Shipment types to learn</span>
        <div className="grid flex-1 gap-2">
        {sch.available_streams.map((st) => {
          const on = st.stream in v.streams;
          return (
            <span key={st.stream} title={st.note} className={`flex flex-wrap items-center gap-x-3 gap-y-1.5 ${!st.supported ? "text-slate-400" : ""}`}>
              <label className="flex items-center gap-1.5">
                <input type="checkbox" disabled={!st.supported} checked={on}
                  onChange={(e) => {
                    const streams = { ...v.streams };
                    if (e.target.checked) streams[st.stream] = st.wait_days; else delete streams[st.stream];
                    setV({ ...v, streams });
                  }} />
                <span className="w-24 font-medium">{st.stream}</span>
              </label>
              {on && (
                <label className="flex items-center gap-1 text-xs text-slate-500">after
                  <input type="number" min={0} max={30} value={v.streams[st.stream]} className={`${field} w-14 py-0.5`}
                    onChange={(e) => setV({ ...v, streams: { ...v.streams, [st.stream]: Math.min(30, Math.max(0, Number(e.target.value) || 0)) } })} />
                  days
                </label>
              )}
              {on && branchPicker(st.stream)}
              {on && st.note && <span className="text-xs text-amber-600 dark:text-amber-400">{st.note}</span>}
            </span>
          );
        })}
        </div>
      </div>
      <div className={row}>
        <span className={head}>📆 Jobs date range</span>
        <label className="flex items-center gap-1.5">From
          <input type="date" className={field} value={v.sent_from} max={v.sent_to || undefined} onChange={(e) => setV({ ...v, sent_from: e.target.value })} />
        </label>
        <label className="flex items-center gap-1.5">to
          <input type="date" className={field} value={v.sent_to} min={v.sent_from || undefined} onChange={(e) => setV({ ...v, sent_to: e.target.value })} />
        </label>
        {(v.sent_from || v.sent_to) && <button type="button" className="text-xs font-semibold text-brand-600 hover:underline" onClick={() => setV({ ...v, sent_from: "", sent_to: "" })}>Clear (last 14 days)</button>}
      </div>
      {(sch.available_customers || []).length > 0 && (
        <div className={row}>
          <span className={`${head} self-start pt-1.5`}>👥 Customers</span>
          <div className="grid flex-1 gap-1.5">
            {(sch.available_customers || []).map((c) => {
              const p = v.customers[c.id] || { cadence: "off" as api.LearningCadence, weekday: 6 };
              const set = (np: Partial<api.LearningCustomerPlan>) => setV({ ...v, customers: { ...v.customers, [c.id]: { ...p, ...np } } });
              return (
                <div key={c.id} className="flex flex-wrap items-center gap-2">
                  <span className="w-48 truncate font-medium" title={c.name}>{c.name}</span>
                  <select className={sel} value={p.cadence} onChange={(e) => set({ cadence: e.target.value as api.LearningCadence })}>
                    <option value="daily">Every night</option>
                    <option value="weekly">Once a week</option>
                    <option value="off">Off</option>
                  </select>
                  {p.cadence === "weekly" && (
                    <select className={sel} value={p.weekday} onChange={(e) => set({ weekday: Number(e.target.value) })}>
                      {WEEKDAYS.map((d, i) => <option key={d} value={i}>{d} night</option>)}
                    </select>
                  )}
                  {p.cadence !== "off" && <span className="text-xs text-slate-500">looks back {c.since_days} days (since its last run)</span>}
                  {c.tonight && p.cadence !== "off" && <span className="rounded bg-brand-100 px-1.5 py-0.5 text-[11px] font-semibold text-brand-800 dark:bg-brand-500/15 dark:text-brand-200">tonight</span>}
                </div>
              );
            })}
            <span className="text-xs text-slate-500">A night counts by its evening: "Sunday night" runs Sunday {v.from_hour}:00 to Monday {v.to_hour}:00. Run now learns every customer that is not off.</span>
          </div>
        </div>
      )}
      {(sch.lanes || []).length > 0 && (
        <div className={row}>
          <span className={`${head} self-start pt-0.5`}>🛣️ ERP logins</span>
          <div className="grid flex-1 gap-1.5">
            {(sch.lanes || []).map((l) => (
              <span key={l.id} className="inline-flex flex-wrap items-center gap-2">
                <span className="font-medium">{l.label}</span>
                <span className={`rounded px-1.5 py-0.5 text-[11px] font-semibold ${l.kind === "own" ? "bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-200" : l.kind === "branch" ? "bg-cyan-100 text-cyan-800 dark:bg-cyan-500/15 dark:text-cyan-200" : "bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-200"}`}>{l.kind}</span>
                {l.branch && <span className="text-xs text-slate-500">branch {l.branch}</span>}
                {l.kind === "borrowed" && <span className="text-xs text-slate-500">{l.hours}{l.weekdays.length ? `, ${l.weekdays.map((d) => WEEKDAYS[d].slice(0, 3)).join("/")} nights` : ", every night"}</span>}
                {l.login_set === false ? <span className="text-xs font-semibold text-rose-600">login not set on the server</span>
                  : l.used_now ? <span className="text-xs font-semibold text-emerald-600">used now</span>
                  : <span className="text-xs text-slate-500">not used: {l.why_not}</span>}
              </span>
            ))}
            {(sch.lanes || []).some((l) => l.kind === "borrowed") ? (
              <label className="flex items-center gap-2">
                <input type="checkbox" className="h-4 w-4 rounded border-slate-300 text-brand-600" checked={v.borrowed_lanes}
                  onChange={(e) => setV({ ...v, borrowed_lanes: e.target.checked })} />
                Borrow the other logins in their hours (a borrowed login never ends anyone's session, and is never a branch login)
              </label>
            ) : <span className="text-xs text-slate-500">Only our own lane. Other logins to borrow at night are added on the server, never here.</span>}
            <label className="flex items-center gap-2">
              <input type="checkbox" className="h-4 w-4 rounded border-slate-300 text-brand-600" checked={v.branch_lanes}
                onChange={(e) => setV({ ...v, branch_lanes: e.target.checked })} />
              Use the branch logins too (from their saved session: no login, no logout; only while no ERP submission uses that login, and it stops the moment one waits)
            </label>
          </div>
        </div>
      )}
      <div className={row}>
        <span className={head}>🪟 Parallel windows</span>
        <label className="flex items-center gap-1.5">
          <select className={sel} value={v.windows} onChange={(e) => setV({ ...v, windows: Number(e.target.value) })}>
            {[1, 2, 3, 4].map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
          windows on the one ERP login
        </label>
        <span className="text-xs text-slate-500">In the daytime at most 2; only 1 while ERP submissions are waiting.</span>
        <label className="flex items-center gap-2">
          <input type="checkbox" className="h-4 w-4 rounded border-slate-300 text-brand-600" checked={v.daytime_run_now}
            onChange={(e) => setV({ ...v, daytime_run_now: e.target.checked })} />
          Allow Run now outside the learning hours (testing)
        </label>
        {!v.daytime_run_now && <span className="text-xs text-slate-500">Off: learning runs only in the hours above.</span>}
      </div>
      <div className="mt-1 flex flex-wrap items-center gap-2">
        <button type="button" className={`${btnPrimary} !px-5 !py-2`} disabled={!dirty || busy} onClick={save}>{busy ? "Saving…" : "Save schedule"}</button>
        {dirty && <button type="button" className={`${btn} !py-2`} onClick={() => { setV(init()); setMsg(""); }}>Undo</button>}
        <span className="text-xs text-slate-500">
          {msg || (sch.saved ? "" : "Using the server's default schedule until one is saved here.")}
          {sch.waiting && sch.waiting.jobs !== null && !dirty && <> · <b>{sch.waiting.jobs}</b> jobs waiting with the saved settings</>}
          {dirty && <span className="text-amber-700"> · not saved yet</span>}
        </span>
      </div>
    </div>
  );
}

const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];   // 0 = Monday, as the server counts

const RUN_LABEL = (r: api.LearningRun) => (r.trigger === "manual" ? "Manual run" : "Night run");

/** One learning run in a line: what started it, where it is, what it did. While it goes: the step,
 *  the job, and a bar of jobs done. */
function RunLine({ r, live }: { r: api.LearningRun; live?: boolean }) {
  const tone = r.status === "done" ? "text-emerald-700 dark:text-emerald-300" : r.status === "failed" ? "text-rose-700 dark:text-rose-300"
    : r.status === "skipped" ? "text-slate-500" : "text-amber-700 dark:text-amber-300";
  const when = r.finished_at || r.started_at || r.requested_at;
  const c = r.counts;
  const who = <><span className={`rounded px-1.5 py-0.5 text-[11px] font-semibold ${r.trigger === "manual" ? "bg-brand-100 text-brand-800 dark:bg-brand-500/15 dark:text-brand-200" : "bg-brand-100 text-brand-800 dark:bg-brand-500/15 dark:text-brand-200"}`}>{RUN_LABEL(r)}</span>
    {r.trigger === "manual" && r.by && <span> by {r.by}</span>}
    {r.engine === "queue" && <span className="ml-1 rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-600 dark:bg-slate-800 dark:text-slate-300" title="Its jobs went through the learning queue: a restart does not lose the run">queue</span>}
    {(r.resumed || 0) > 0 && <span className="ml-1 text-[11px] text-amber-700 dark:text-amber-300">· resumed after a restart</span>}</>;
  if (live) return <RunProgress r={r} who={who} />;
  return (
    <span className="text-xs text-slate-500">
      Last run: {who}{" · "}<b className={tone}>{r.status}</b>{when ? ` · ${formatDateTime(when)}` : ""}
      {r.status === "done" && ` · ${c.due ?? 0} due, ${c.pulled ?? 0} downloaded, ${c.compared ?? 0} compared${c.suggested ? `, ${c.suggested} skills suggested` : ""}`}
      {r.error && <span className="text-rose-600"> · {r.error.slice(0, 160)}</span>}
    </span>
  );
}

const STEP_TEXT: Record<string, string> = {
  sent: "saving what Cargora sent", login: "logging in to the ERP", download: "downloading from the ERP",
  compare: "comparing SENT with FINAL", suggest: "suggesting skills", resuming: "resuming after a restart",
};

/** The live view of a run that is waiting or going. */
function RunProgress({ r, who }: { r: api.LearningRun; who: ReactNode }) {
  const p = r.progress;
  const total = p?.total || r.limit || 0;
  const done = p?.step === "download" ? p.done || 0 : p?.step === "compare" || p?.step === "suggest" ? total : 0;
  const pct = total ? Math.round((done / total) * 100) : 0;
  const text = r.status === "requested" ? "waiting for the ERP server (up to a minute)…"
    : !p ? "starting…" : p.step === "download" && p.job && (p.done || 0) < (p.total || 0)
      ? `downloading ${(p.done || 0) + 1} of ${p.total}: ${p.job}` : STEP_TEXT[p.step] || p.step;
  return (
    <div className="min-w-[18rem] flex-1 text-xs text-slate-600 dark:text-slate-300">
      <div className="flex flex-wrap items-center gap-1.5">{who}<span className="font-semibold text-amber-700 dark:text-amber-300">{text}</span>
        {total > 0 && <span className="text-slate-400">· {done} of {total} jobs</span>}</div>
      <div className="mt-1.5 h-2 w-full max-w-md overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
        <div className={`h-full rounded-full bg-brand-500 transition-all ${r.status === "requested" ? "w-1/12 animate-pulse" : ""}`} style={r.status === "requested" ? undefined : { width: `${Math.max(pct, 4)}%` }} />
      </div>
      {(p?.results || []).length > 0 && (
        <div className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5">
          {(p?.results || []).slice(-10).map((x, i) => (       // a job tried again shows twice
            <span key={`${x.job}-${i}`} title={x.error} className={x.ok ? "text-emerald-700 dark:text-emerald-300" : "text-rose-600"}>
              {x.ok ? "✓" : "✗"} {x.job}{x.seconds ? <span className="text-slate-400"> {Math.round(x.seconds)}s</span> : null}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

function Switch({ on, busy, onClick, label }: { on: boolean; busy?: boolean; onClick: () => void; label?: string }) {
  return (
    <span className="inline-flex items-center gap-2">
      {label && <span className={`text-sm font-semibold ${on ? "text-brand-700 dark:text-brand-300" : "text-slate-500"}`}>{label}</span>}
      <button type="button" role="switch" aria-checked={on} disabled={busy} onClick={onClick}
        className={`relative inline-flex h-6 w-11 items-center rounded-full transition disabled:opacity-50 ${on ? "bg-brand-600" : "bg-slate-300 dark:bg-slate-700"}`}>
        <span className={`inline-block h-5 w-5 rounded-full bg-white shadow transition ${on ? "translate-x-5" : "translate-x-0.5"}`} />
      </button>
    </span>
  );
}

/** Draft -> Tested -> Approved -> In action, for one rule. */
function Lifecycle({ r }: { r: SkillRule }) {
  const learned = r.origin === "learned";
  const steps: { label: string; icon: string; state: "done" | "now" | "todo" | "skip"; note: string; tone: string }[] = [
    { label: learned ? "Suggested" : "Draft", icon: "✨", state: "done", note: "added", tone: "bg-brand-100 text-brand-800 dark:bg-brand-500/15 dark:text-brand-200" },
    { label: "Tested", icon: "🧪", state: !r.testable ? "skip" : r.tested_at ? "done" : "now",
      note: !r.testable ? r.untestable_reason : r.tested_at ? `on ${r.test_result?.matched ?? 0} jobs` : "run Test on jobs", tone: "bg-cyan-100 text-cyan-800 dark:bg-cyan-500/15 dark:text-cyan-200" },
    { label: "Approved", icon: "☑", state: r.status === "approved" ? "done" : (r.tested_at || !r.testable) ? "now" : "todo",
      note: r.status === "approved" ? `by ${r.approved_by_name || "admin"}` : "after the test", tone: "bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-200" },
    { label: "Active", icon: "▷", state: r.status === "approved" && r.customer_applying ? "done" : "todo",
      note: inActionNote(r), tone: "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-200" },
  ];
  const now = r.status === "paused" ? "Paused itself - it was often wrong; fix it, then test and approve it again."
    : r.status === "approved" ? (r.customer_applying ? "Active - it sets this value on new jobs." : `Approved. ${inActionNote(r)}`)
    : r.tested_at || !r.testable ? `${learned ? "Suggested" : "Draft"}, tested. Approve to start using this skill on new jobs.`
    : `${learned ? "Suggested" : "Draft"}. Test on past jobs and approve to start using this skill on new jobs.`;
  return (
    <div className="mt-4 border-t border-slate-100 pt-4 dark:border-slate-800">
      <ol className="flex flex-wrap items-center gap-2 text-sm">
        {steps.map((st, i) => (
          <li key={st.label} className="flex items-center gap-2" title={st.note}>
            <span className={`flex items-center gap-2 rounded-full px-4 py-1.5 font-semibold ${st.state === "done" || st.state === "now" ? st.tone : "bg-slate-100 text-slate-400 dark:bg-slate-800"} ${st.state === "now" ? "ring-2 ring-current/40" : ""}`}>
              <span aria-hidden>{st.state === "done" ? "✓" : st.icon}</span>{i + 1}. {st.label}
            </span>
            {i < steps.length - 1 && <span className="text-slate-300">→</span>}
          </li>
        ))}
      </ol>
      <p className="mt-2 text-xs text-slate-500">ⓘ Currently: {now}</p>
    </div>
  );
}

/** What the test found, one line per job of the rule's importer. */
export function TestPanel({ res }: { res: TestResult }) {
  const verdict = { agrees: ["Agrees", "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300"],
    differs: ["Differs", "bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300"],
    fills: ["Would fill", "bg-cyan-50 text-cyan-700 dark:bg-cyan-500/10 dark:text-cyan-300"],
    keeps: ["Keeps the document's", "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300"] } as const;
  const where = res.whole_stream ? "of this shipment type" : "of this template";
  return (
    <div className="mt-3 rounded-lg border border-slate-200 dark:border-slate-700">
      <p className="border-b border-slate-100 px-3 py-2 text-xs text-slate-600 dark:border-slate-800 dark:text-slate-300">
        Looked through <b>{res.checked}</b> jobs {where} · compared the <b>{res.matched}</b> newest for this client ·
        <span className="text-emerald-700 dark:text-emerald-300"> {res.agrees} agree</span> ·
        <span className="text-rose-700 dark:text-rose-300"> {res.differs} would change</span> ·
        <span className="text-cyan-700 dark:text-cyan-300"> {res.fills} would fill an empty field</span>
        {res.only_if_empty && <span> · {res.keeps || 0} keep the document's value</span>}. Nothing was changed.
      </p>
      {(res.lines || []).length === 0 ? <p className="px-3 py-3 text-xs text-slate-500">No job {where} is for this client yet, so there is nothing to compare.</p> : (
        <div className="max-h-72 overflow-auto">
          <table className="w-full text-xs">
            <thead><tr className="text-left text-[10px] uppercase tracking-wider text-slate-400">
              <th className="px-3 py-1.5">Job</th><th className="py-1.5">Importer</th><th className="py-1.5">Now on the job</th><th className="py-1.5">Skill says</th><th className="py-1.5 pr-3">Result</th>
            </tr></thead>
            <tbody>
              {(res.lines || []).map((l) => (
                <tr key={l.job_id} className="border-t border-slate-50 dark:border-slate-800">
                  <td className="px-3 py-1.5"><a href={`/jobs/${l.job_id}`} target="_blank" rel="noopener" className="font-semibold text-brand-600 hover:underline">{l.reference}</a>{l.example && <span className="ml-1 text-[10px] text-slate-400">example</span>}</td>
                  <td className="max-w-[16rem] truncate py-1.5" title={l.importer}>{l.importer}</td>
                  <td className="py-1.5 font-mono">{l.now || <span className="text-slate-400">empty</span>}</td>
                  <td className="py-1.5 font-mono">{l.rule}</td>
                  <td className="py-1.5 pr-3"><span className={`rounded-full px-2 py-0.5 font-semibold ${verdict[l.verdict][1]}`}>{verdict[l.verdict][0]}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

export function MicGlyph({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="currentColor" className={className} aria-hidden="true">
      <path d="M12 14a3 3 0 0 0 3-3V5a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.93V21h2v-3.07A7 7 0 0 0 19 11h-2z" />
    </svg>
  );
}
