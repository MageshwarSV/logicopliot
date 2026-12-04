import { useEffect, useState } from "react";

import { getSkillMarks, type SkillMark } from "../api/skills";

/** "Set by skill" (2026-12-05): the fields approved skills set in this job's ERP Excel, the skill that
 *  set each one and why, and - once the ERP's final data is in - whether the ERP kept it. The job
 *  itself keeps what was read; a value corrected by hand wins over a skill. Shows nothing when no
 *  skill set anything. Standalone: drop <SkillMarks jobId={job.id} /> on any job screen. */

export function useSkillMarks(jobId: string | undefined): SkillMark[] {
  const [marks, setMarks] = useState<SkillMark[]>([]);
  useEffect(() => {
    if (!jobId) return;
    let live = true;
    getSkillMarks(jobId).then((m) => { if (live) setMarks(m); }).catch(() => undefined);   // a help only - never blocks the screen
    return () => { live = false; };
  }, [jobId]);
  return marks;
}

/** A small badge for one field: put it next to the field's label. */
export function SetBySkillBadge({ mark }: { mark: SkillMark | undefined }) {
  if (!mark) return null;
  return (
    <span title={`Set by skill: ${mark.plain || mark.title}\nRead: ${mark.before || "empty"} -> ERP Excel: ${mark.value}`}
      className="ml-1 rounded-full bg-violet-100 px-1.5 py-0.5 text-[10px] font-semibold text-violet-800 dark:bg-violet-500/15 dark:text-violet-200">
      Set by skill</span>
  );
}

export function SkillMarks({ jobId }: { jobId: string }) {
  const marks = useSkillMarks(jobId);
  const [open, setOpen] = useState(false);
  if (marks.length === 0) return null;
  return (
    <div className="rounded-xl border border-violet-200 bg-violet-50/60 p-3 text-sm dark:border-violet-500/30 dark:bg-violet-500/10">
      <button type="button" className="flex w-full items-center gap-2 text-left" onClick={() => setOpen(!open)}>
        <span className="rounded-full bg-violet-600 px-2 py-0.5 text-[11px] font-semibold text-white">Set by skill</span>
        <span className="font-semibold text-slate-800 dark:text-slate-100">
          {marks.length} field{marks.length === 1 ? "" : "s"} set by skills in the ERP Excel</span>
        <span className="ml-auto text-xs text-violet-700 dark:text-violet-300">{open ? "Hide" : "Show"}</span>
      </button>
      {open && (
        <table className="mt-2 w-full text-left text-xs">
          <thead><tr className="text-slate-500"><th className="py-1 pr-3">Field</th><th className="pr-3">Read</th><th className="pr-3">ERP Excel</th>
            <th className="pr-3">Why</th><th>ERP kept it?</th></tr></thead>
          <tbody>{marks.map((m) => (
            <tr key={`${m.rule_id}:${m.field}`} className="border-t border-violet-100 dark:border-violet-500/20">
              <td className="py-1 pr-3 font-semibold text-slate-800 dark:text-slate-100">{m.field_display}</td>
              <td className="pr-3 font-mono text-slate-500 line-through">{m.before || "empty"}</td>
              <td className="pr-3 font-mono font-semibold text-violet-800 dark:text-violet-200">{m.value}</td>
              <td className="pr-3 text-slate-600 dark:text-slate-300">{m.plain || m.title}{m.party_name ? ` (${m.party_name})` : ""}</td>
              <td>{m.verdict === "right" ? <span className="text-emerald-700">Yes</span>
                : m.verdict === "wrong" ? <span className="text-rose-700">No - ERP has {m.final || "empty"}</span>
                : <span className="text-slate-400">Not checked yet</span>}</td>
            </tr>
          ))}</tbody>
        </table>
      )}
      <p className="mt-1 text-[11px] text-slate-500">The job keeps what was read; only the ERP Excel gets the skill's value. Correct a field by hand and your value wins.</p>
    </div>
  );
}
