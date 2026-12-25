/** Cargora Brain - Team: which sheets and columns to fix first, and how far each takes the correct % towards 100. */
import { Fragment, useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import type { BrainAfterField, BrainTeam } from "../../api/brain";
import { FilterSelect } from "../../components/ui/FilterBar";
import { ExcludeButton, count, pct } from "./brainUi";
import { EmptyRow, Pager, SectionCard, T, usePaged } from "./supportUi";

const GOALS = [80, 85, 90, 95, 100];
type Exclude = (key: string, on: boolean) => void;

function suggestion(x: BrainAfterField): string {
  const same = `"${x.common}" in ${pct(x.common_pct)}`;
  switch (x.advice) {
    case "same_filled": return `Left empty by Cargora. Final value ${same}: can it be the default?`;
    case "filled": return "Left empty by Cargora: fill it, or Exclude it if the ERP fills it.";
    case "cleared": return "Mostly emptied in the ERP: should Cargora leave it empty?";
    case "same_value": return `Corrected to ${same}: check Cargora's default.`;
    default: return "Corrected to different values: check where Cargora takes it from.";
  }
}

/** The biggest gain first. gain = the points it adds; reaches = the correct % once it and all above it are right. */
function ranked<X extends { values: number; name: string }>(rows: X[], data: BrainTeam | null): (X & { gain: number; reaches: number })[] {
  const values = data?.after.total.values ?? 0;
  let left = data?.after.total.changed ?? 0;
  return [...rows].sort((a, b) => b.values - a.values || a.name.localeCompare(b.name)).map((x) => {
    left -= x.values;
    // Never "100%" before the last one: 99.96 is not there yet.
    const reaches = left > 0 ? Math.min(99.9, Math.round(1000 * (1 - left / values)) / 10) : 100;
    return { ...x, gain: values ? (100 * x.values) / values : 0, reaches };
  });
}
const columnsOf = (data: BrainTeam | null) =>
  ranked((data?.after.fields ?? []).filter((x) => !x.excluded).map((x) => ({ ...x, name: x.key })), data);
const plus = (v: number) => `+${v.toFixed(v < 1 ? 2 : 1)}%`;

/** Overview: the five columns that bring the most. */
export function FixFirst({ data, loading, onAll }: { data: BrainTeam | null; loading: boolean; onAll: () => void }) {
  const top = columnsOf(data).slice(0, 5);
  return (
    <SectionCard padded={false} title="Fix these first" extra={<button type="button" onClick={onAll} className={`${T.link} text-sm`}>See all</button>}>
      <div className={T.wrap}><table className={T.table}>
        <thead className={T.thead}><tr><th className={T.th}>Column</th><th className={T.thRight}>Adds</th><th className={T.thRight}>Reaches</th></tr></thead>
        <tbody>
          {!top.length && <EmptyRow cols={3} loading={loading} text="Nothing to fix in this period." />}
          {top.map((x) => (
            <tr key={x.key} className="border-b border-slate-100 last:border-0"><td className={T.td}><span className="font-medium">{x.column}</span> <span className="text-xs text-slate-500">{x.sheet}</span></td>
              <td className={`${T.tdRight} font-semibold`}>{plus(x.gain)}</td><td className={T.tdRight}>{x.reaches.toFixed(1)}%</td></tr>
          ))}
        </tbody></table></div>
    </SectionCard>
  );
}

export function BrainSuggestions({ data, loading, exclude }: { data: BrainTeam | null; loading: boolean; exclude: Exclude }) {
  const [view, setView] = useState("sheet");
  const [open, setOpen] = useState("");
  const columns = columnsOf(data);
  const names = [...new Set(columns.map((x) => x.sheet))];
  const sheets = ranked(names.map((name) => {
    const own = columns.filter((x) => x.sheet === name);
    return { name, own, values: own.reduce((n, x) => n + x.values, 0) };
  }), data);
  const now = data?.after.total.kept_pct;
  const goals = GOALS.filter((g) => now != null && g > now).map((g) => ({ goal: g, n: columns.findIndex((x) => x.reaches >= g) + 1 })).filter((g) => g.n > 0);
  const paged = usePaged(columns, view);
  return (
    <>
      {goals.length > 0 && (
        <section className="flex flex-wrap items-center gap-x-8 gap-y-3 rounded-xl border border-slate-200 bg-white px-5 py-4 shadow-sm">
          <p className="text-sm font-medium text-slate-600">Columns to fix to reach</p>
          {goals.map((g) => (
            <p key={g.goal} className="text-sm text-slate-600"><b className="text-lg text-ink">{g.goal}%</b> <span className="ml-1 tabular-nums">{g.n} {g.n === 1 ? "column" : "columns"}</span></p>
          ))}
        </section>
      )}
      <SectionCard padded={false} title="What to fix first, the biggest gain on top" extra={
        <span className="block w-36"><FilterSelect aria-label="View" value={view} onChange={(e) => setView(e.target.value)}>
          <option value="sheet">By sheet</option><option value="column">By column</option>
        </FilterSelect></span>}>
        <div className={T.wrap}><table className={T.table}>
          <thead className={T.thead}><tr><th className={T.thSno}>S.No</th><th className={T.th}>{view === "sheet" ? "Sheet" : "Column"}</th><th className={T.thRight}>Modified</th><th className={T.thRight}>Adds</th>
            <th className={T.thRight} title="The correct % when this one and all above it are right">Reaches</th><th className={T.th}>Suggestion</th><th className={T.th}>In the %</th></tr></thead>
          <tbody>
            {!columns.length && <EmptyRow cols={7} loading={loading} text="Nothing to fix in this period." />}
            {view === "sheet" && sheets.map((s, i) => {
              const on = open === s.name;
              const Mark = on ? ChevronDown : ChevronRight;
              return (
                <Fragment key={s.name}>
                  <tr className={`border-b border-slate-100 ${on ? "bg-slate-50" : ""}`}><td className={T.tdSno}>{i + 1}</td>
                    <td className={T.td}><button type="button" aria-expanded={on} onClick={() => setOpen(on ? "" : s.name)} className={`${T.link} inline-flex items-center gap-1.5`}><Mark className="h-4 w-4" />{s.name}</button></td>
                    <td className={T.tdRight}>{count(s.values)}</td><td className={`${T.tdRight} font-semibold`}>{plus(s.gain)}</td><td className={T.tdRight}>{s.reaches.toFixed(1)}%</td>
                    <td className={`${T.td} text-slate-600`}>{s.own.length} {s.own.length === 1 ? "column" : "columns"}</td>
                    <td className={T.td}><ExcludeButton on={false} name={`the whole sheet ${s.name}`} onClick={() => exclude(`${s.name}|*`, true)} /></td></tr>
                  {on && s.own.map((x) => <ColumnRow key={x.key} x={x} exclude={exclude} />)}
                </Fragment>
              );
            })}
            {view === "column" && paged.shown.map((x, i) => <ColumnRow key={x.key} x={x} sno={(paged.page - 1) * paged.size + i + 1} exclude={exclude} />)}
          </tbody></table></div>
        {view === "column" && <Pager {...paged} />}
      </SectionCard>
    </>
  );
}

/** sno = its place in the full list; without it, a line inside its sheet. */
function ColumnRow({ x, sno, exclude }: { x: BrainAfterField & { gain: number; reaches: number }; sno?: number; exclude: Exclude }) {
  return (
    <tr className="border-b border-slate-100"><td className={T.tdSno}>{sno}</td>
      <td className={`${T.td} ${sno ? "" : "pl-10"}`}><span className="font-medium">{x.column}</span>{sno && <span className="block text-xs text-slate-500">{x.sheet}</span>}</td>
      <td className={T.tdRight}>{count(x.values)}</td><td className={`${T.tdRight} font-semibold`}>{plus(x.gain)}</td><td className={T.tdRight}>{sno ? `${x.reaches.toFixed(1)}%` : ""}</td>
      <td className={`${T.td} min-w-72`}>{suggestion(x)}</td>
      <td className={T.td}><ExcludeButton on={false} name={`${x.sheet} ${x.column}`} onClick={() => exclude(x.key, true)} /></td></tr>
  );
}
