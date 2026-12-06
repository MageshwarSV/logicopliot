import type { SkillProposal } from "../../api/skills";
import { formatDateTime } from "../../utils/dateTime";

/** A paused skill's proposed fix (app/core/skill_fix.py), shown on its card in Skill Studio and on the
 *  customer's Skills page. "Use it" changes the skill and sends it back to draft (tested and approved
 *  again); "Dismiss" keeps it paused and stops proposals for it. */

const btn = "rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800";
const btnPrimary = "rounded-lg bg-brand-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-brand-700 disabled:opacity-50";

function what(p: SkillProposal): string {
  if (p.action === "retire") return "Retire this skill - the jobs show no steady pattern.";
  if (p.action === "narrow") return `Keep it only for ${p.party_name}${p.value ? ` with ${p.value}` : ""}.`;
  return `Change the value to ${p.value}${p.party_name ? ` (for ${p.party_name})` : ""}.`;
}

export function ProposalBox({ p, busy, canDecide, onUse, onDismiss }: {
  p: SkillProposal; busy: boolean; canDecide: boolean; onUse: () => void; onDismiss: () => void;
}) {
  return (
    <div className="mt-3 rounded-lg border border-cyan-200 bg-cyan-50/70 p-3 text-sm dark:border-cyan-500/30 dark:bg-cyan-500/10">
      <p className="flex flex-wrap items-center gap-2">
        <span className="rounded-full bg-cyan-100 px-2 py-0.5 text-[11px] font-semibold text-cyan-800 dark:bg-cyan-500/20 dark:text-cyan-200">
          Cargora suggests a fix · {p.by === "ai" ? "by AI" : "from the ERP data"}</span>
        <b className="text-slate-800 dark:text-slate-100">{what(p)}</b>
      </p>
      {p.plain && <p className="mt-1 text-slate-700 dark:text-slate-200">New wording: “{p.plain}”</p>}
      <p className="mt-1 text-xs text-slate-600 dark:text-slate-300">{p.reason} The skill was right on {p.right} of its last {p.checked} checked jobs
        {p.at ? ` · worked out ${formatDateTime(p.at)}` : ""}.</p>
      {p.examples && p.examples.length > 0 && (
        <details className="mt-1 text-xs text-slate-600 dark:text-slate-300">
          <summary className="cursor-pointer font-semibold text-cyan-700 dark:text-cyan-300">Jobs it looked at</summary>
          <table className="mt-1 w-full text-left">
            <thead><tr className="text-slate-400"><th className="pr-3">Job</th><th className="pr-3">Importer</th><th className="pr-3">Skill said</th><th className="pr-3">ERP final</th></tr></thead>
            <tbody>{p.examples.map((e) => (
              <tr key={e.job}><td className="pr-3 font-mono">{e.job}</td><td className="pr-3">{e.importer || "—"}</td><td className="pr-3 font-mono">{e.skill}</td>
                <td className={`pr-3 font-mono ${e.verdict === "right" ? "text-emerald-700" : "text-rose-700"}`}>{e.final || "empty"}</td></tr>
            ))}</tbody>
          </table>
        </details>
      )}
      {canDecide && (
        <div className="mt-2 flex justify-end gap-2">
          <button type="button" className={btn} disabled={busy} onClick={onDismiss}>Dismiss</button>
          <button type="button" className={btnPrimary} disabled={busy} onClick={onUse}
            title={p.action === "retire" ? "The skill is retired" : "The skill changes and goes back to draft: test it and approve it again"}>
            {p.action === "retire" ? "Retire it" : "Use it"}</button>
        </div>
      )}
    </div>
  );
}
