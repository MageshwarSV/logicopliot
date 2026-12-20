import { useEffect, useState } from "react";
import * as jobsApi from "../../api/jobs";
import type { JobFieldValue } from "../../types/jobs";

/** Table View of a document's products (job screen, Data Extraction): every product line as
 *  one row and every product field as one column, full width, with the document preview
 *  hidden. The same values as the product cards of Document View - nothing is read or saved
 *  differently - for checking and correcting a long invoice line by line.
 *
 *  A plain value is corrected in its cell (saved when the cell is left, exactly like a card
 *  box). A field filled through the Document / Dump picker is shown here but changed only in
 *  Document View, where the picker keeps its synced fields (RITC No.) in step. */
export function ProductTableView({
  rows,
  lookedUpByRow,
  columns,
  readOnly,
  reload,
  isShown,
  isFlagged,
}: {
  /** The document's product lines, [product number, the values read for it]. */
  rows: [number, JobFieldValue[]][];
  /** The reference-sheet / picker values of each line (CTH, RITC ...), by product number. */
  lookedUpByRow: Map<number, JobFieldValue[]>;
  /** Columns in the product card's own order: label_name and the name shown for it. */
  columns: { label: string; name: string }[];
  readOnly: boolean;
  reload: () => Promise<void>;
  isShown: (fv: JobFieldValue) => boolean;
  /** Mandatory and blank, or named by an ERP failure - painted like a red box on a card. */
  isFlagged: (fv: JobFieldValue) => boolean;
}) {
  const lineOf = (n: number, cells: JobFieldValue[]) => {
    const looked = (lookedUpByRow.get(n) ?? []).filter((fv) => !fv.standalone_multi_value);
    const byLabel = new Map<string, JobFieldValue>();
    for (const fv of [...cells, ...looked]) {
      if (fv.label_name === "Product Description Language" || !isShown(fv)) continue;
      if (!byLabel.has(fv.label_name)) byLabel.set(fv.label_name, fv);
    }
    // Either half of a Document / Dump pairing is the picker's, not a box to type into.
    const picker = new Set<string>();
    const byId = new Map(looked.map((fv) => [fv.custom_field_id, fv]));
    for (const fv of looked) {
      if (!fv.paired_custom_field_id) continue;
      const other = byId.get(fv.paired_custom_field_id);
      if (other) {
        picker.add(fv.id);
        picker.add(other.id);
      }
    }
    return { byLabel, picker };
  };

  // A line can carry a field the first product does not (an optional box filled on one
  // line only): it still gets a column, after the card's own ones.
  const known = new Set(columns.map((c) => c.label));
  const extra: { label: string; name: string }[] = [];
  for (const [n, cells] of rows) {
    for (const fv of lineOf(n, cells).byLabel.values()) {
      if (known.has(fv.label_name)) continue;
      known.add(fv.label_name);
      extra.push({ label: fv.label_name, name: fv.display_label || fv.label_name });
    }
  }
  const allColumns = [...columns, ...extra];

  return (
    <div className="overflow-auto rounded-lg border border-slate-200" style={{ maxHeight: "calc(100vh - 220px)" }}>
      <table className="min-w-full border-separate border-spacing-0 text-left text-xs">
        <thead>
          <tr>
            <th className="sticky left-0 top-0 z-20 border-b border-r border-slate-200 bg-slate-50 px-3 py-2 font-semibold text-slate-500">
              #
            </th>
            {allColumns.map((c) => (
              <th
                key={c.label}
                className="sticky top-0 z-10 whitespace-nowrap border-b border-slate-200 bg-slate-50 px-3 py-2 font-semibold text-slate-500"
              >
                {c.name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map(([n, cells]) => {
            const { byLabel, picker } = lineOf(n, cells);
            return (
              <tr key={n} className="hover:bg-slate-50">
                <td className="sticky left-0 z-10 border-b border-r border-slate-200 bg-white px-3 py-1.5 font-semibold text-slate-500">
                  {n}
                </td>
                {allColumns.map((c) => {
                  const fv = byLabel.get(c.label);
                  return (
                    <td key={c.label} className="border-b border-slate-100 px-1.5 py-1 align-top">
                      {fv ? (
                        <TableCell
                          fv={fv}
                          editable={!readOnly && !picker.has(fv.id)}
                          flagged={isFlagged(fv)}
                          reload={reload}
                        />
                      ) : (
                        <span className="px-1.5 text-slate-300">—</span>
                      )}
                    </td>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function TableCell({
  fv,
  editable,
  flagged,
  reload,
}: {
  fv: JobFieldValue;
  editable: boolean;
  flagged: boolean;
  reload: () => Promise<void>;
}) {
  const saved = fv.value ?? "";
  const [draft, setDraft] = useState(saved);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(false);
  // A reload (this cell's own save, or any other change on the job) brings the new value in.
  useEffect(() => setDraft(saved), [saved]);

  const tone = flagged
    ? "border-rose-300 bg-rose-50 text-rose-900"
    : error
      ? "border-amber-300 bg-amber-50 text-amber-900"
      : "border-transparent text-slate-800";
  const width = { minWidth: `${Math.min(Math.max(saved.length, 6), 40)}ch` };

  if (!editable) {
    return (
      <div
        className={`whitespace-pre-wrap rounded border px-1.5 py-1 ${tone}`}
        style={width}
        title={flagged ? "Needs a value - change it in Document View" : "Changed in Document View"}
      >
        {saved || <span className="text-slate-300">—</span>}
      </div>
    );
  }

  const commit = async (next: string) => {
    if (next === saved) return;
    setSaving(true);
    setError(false);
    try {
      await jobsApi.correctFieldValue(fv.id, next);
      await reload();
    } catch {
      setError(true);
    } finally {
      setSaving(false);
    }
  };

  const options = fv.fixed_options?.length ? fv.fixed_options : null;
  const box = `w-full rounded border px-1.5 py-1 outline-none hover:border-slate-300 focus:border-brand-500 focus:bg-white ${tone} ${saving ? "opacity-60" : ""}`;
  if (options && (!fv.dropdown_style || fv.dropdown_style === "plain")) {
    // "VALUE: label" or just "VALUE", as everywhere else fixed_options are drawn.
    const parsed = options.map((o) => {
      const i = o.indexOf(":");
      return i === -1 ? { value: o, label: o } : { value: o.slice(0, i).trim(), label: o.slice(i + 1).trim() };
    });
    const values = parsed.map((o) => o.value);
    return (
      <select
        className={box}
        style={width}
        value={draft}
        disabled={saving}
        title={error ? "Could not save - try again" : undefined}
        onChange={(e) => {
          setDraft(e.target.value);
          void commit(e.target.value);
        }}
      >
        <option value="" />
        {draft && !values.includes(draft) && <option value={draft}>{draft} (not in the list)</option>}
        {parsed.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    );
  }
  return (
    <input
      className={box}
      style={width}
      value={draft}
      disabled={saving}
      title={error ? "Could not save - try again" : flagged ? "Mandatory - needs a value" : undefined}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={() => void commit(draft)}
      onKeyDown={(e) => {
        if (e.key === "Enter") (e.target as HTMLInputElement).blur();
        if (e.key === "Escape") setDraft(saved);
      }}
    />
  );
}
