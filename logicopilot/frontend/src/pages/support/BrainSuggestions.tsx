/** Cargora Brain - Team, Suggestions tab: which columns to fix first, and how far each takes the correct % towards 100. */
import { useState } from "react";
import { Target } from "lucide-react";
import type { BrainAfterField, BrainTeam } from "../../api/brain";
import { InfoNote } from "../../components/ui/Alert";
import { FilterSelect } from "../../components/ui/FilterBar";
import { ExcludeButton, count, pct } from "./brainUi";
import { EmptyRow, Pager, SectionCard, StatTile, T, usePaged } from "./supportUi";

const GOALS = [80, 85, 90, 95, 100];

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

export function BrainSuggestions({ data, loading, exclude }: {
  data: BrainTeam | null; loading: boolean; exclude: (key: string, on: boolean) => void;
}) {
  const [sheet, setSheet] = useState("");
  const total = data?.after.total;
  const values = total?.values ?? 0;
  let left = total?.changed ?? 0;
  const all = (data?.after.fields ?? []).filter((x) => !x.excluded).sort((a, b) => b.values - a.values || a.key.localeCompare(b.key))
    .map((x) => {
      left -= x.values;
      const share = values ? 100 * (1 - left / values) : 0;
      // Never "100%" before the last column: 99.96 is not there yet.
      return { ...x, gain: values ? (100 * x.values) / values : 0, reaches: left > 0 ? Math.min(99.9, Math.round(share * 10) / 10) : 100 };
    });
  const goals = GOALS.filter((g) => total?.kept_pct != null && g > total.kept_pct).slice(0, 3)
    .map((g) => ({ goal: g, columns: all.findIndex((x) => x.reaches >= g) + 1 })).filter((g) => g.columns > 0);
  const sheets = [...new Set(all.map((x) => x.sheet))].sort();
  const paged = usePaged(all.filter((x) => !sheet || x.sheet === sheet), `${sheet}${values}`);
  return (
    <>
      <InfoNote>
        The columns to fix first, the biggest gain on top. "Reaches" is the correct % when this column and every column above it in the full list are
        right. Excluded columns are not here.
      </InfoNote>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <StatTile tone="green" icon={<Target className="h-5 w-5" />} label="Correct now" value={pct(total?.kept_pct)} sub={total && `${count(total.jobs)} jobs compared`} />
        {goals.map((g) => (
          <StatTile key={g.goal} tone="blue" icon={<Target className="h-5 w-5" />} label={`To reach ${g.goal}%`}
            value={g.columns === 1 ? "1 column" : `${g.columns} columns`} sub="to fix, from the top of the list" />
        ))}
      </div>
      <SectionCard padded={false} title="What to fix first" extra={
        <FilterSelect aria-label="Sheet" value={sheet} onChange={(e) => setSheet(e.target.value)}>
          <option value="">All sheets</option>
          {sheets.map((x) => <option key={x} value={x}>{x}</option>)}
        </FilterSelect>}>
        <div className={T.wrap}><table className={T.table}>
          <thead className={T.thead}><tr><th className={T.thSno}>S.No</th><th className={T.th}>Sheet</th><th className={T.th}>Column</th><th className={T.thRight}>Jobs</th><th className={T.thRight}>Modified</th><th className={T.thRight}>Adds</th><th className={T.thRight}>Reaches</th><th className={T.th}>Suggestion</th><th className={T.th}>In the %</th></tr></thead>
          <tbody>
            {!paged.shown.length && <EmptyRow cols={9} loading={loading} text="Nothing to fix in this period." />}
            {paged.shown.map((x, i) => (
              <tr key={x.key} className="border-b border-slate-100"><td className={T.tdSno}>{(paged.page - 1) * paged.size + i + 1}</td>
                <td className={T.td}>{x.sheet}</td><td className={`${T.td} font-medium`}>{x.column}</td>
                <td className={T.tdRight}>{count(x.jobs)}</td><td className={T.tdRight}>{count(x.values)}</td>
                <td className={`${T.tdRight} font-semibold`}>+{x.gain.toFixed(2)}%</td><td className={T.tdRight}>{x.reaches.toFixed(1)}%</td>
                <td className={`${T.td} min-w-72 break-words`}>{suggestion(x)}</td>
                <td className={T.td}><ExcludeButton on={false} name={`${x.sheet} ${x.column}`} onClick={() => exclude(x.key, true)} /></td></tr>
            ))}
          </tbody></table></div>
        <Pager {...paged} />
      </SectionCard>
    </>
  );
}
