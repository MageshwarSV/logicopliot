import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import * as jobsApi from "../../api/jobs";
import { Button } from "../../components/ui/Button";
import type { JobFieldValue } from "../../types/jobs";

/** Product Table (job screen, Required Details Review; opened from the header next to Print
 *  pages): a full-screen popup with the open document's products ONLY - every product line a
 *  row, every product field a column - for correcting product data quickly. Nothing else of
 *  the job is shown, not even the menu. The same values as the product cards - nothing is read
 *  or saved differently - and closing it shows the cards already holding what was typed.
 *
 *  A plain value is corrected in its cell and saved when the cell is left, exactly like a card
 *  box; Enter saves and moves down to the same column of the next product. A field filled
 *  through the Document / Dump picker is shown but changed on the product card, where the
 *  picker keeps its synced fields (RITC No.) in step. Esc (outside a cell being edited) or
 *  Close shuts the popup. */
export function ProductTableView({
  title,
  onClose,
  rows,
  lookedUpByRow,
  columns,
  readOnly,
  reload,
  isShown,
  isFlagged,
}: {
  /** Job No and document, for the popup's top bar. */
  title: string;
  onClose: () => void;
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

  // Esc closes - unless a cell is being typed in, where Esc puts the cell's value back first.
  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (e.key === "Escape" && !(t && (t.tagName === "INPUT" || t.tagName === "SELECT"))) onClose();
    };
    window.addEventListener("keydown", onKey);
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = overflow;
    };
  }, [onClose]);

  return createPortal(
    <div className="fixed inset-0 z-50 flex flex-col bg-white" role="dialog" aria-modal="true" aria-label="Product Table">
      <div className="flex items-center justify-between gap-4 border-b border-slate-200 px-5 py-3">
        <div className="min-w-0">
          <p className="text-sm font-semibold text-ink">Product Table · {rows.length} products</p>
          <p className="truncate text-xs text-slate-500">
            {title}
            {readOnly
              ? " · view only"
              : " · type in a cell; it saves when you leave it · Enter = next product, same column · Esc = close"}
          </p>
        </div>
        <Button variant="secondary" onClick={onClose}>
          Close
        </Button>
      </div>
      <div className="min-h-0 flex-1 p-3">
    <div className="h-full overflow-auto rounded-lg border border-slate-200">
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
          {rows.map(([n, cells], rowIdx) => {
            const { byLabel, picker } = lineOf(n, cells);
            return (
              <tr key={n} className="hover:bg-slate-50">
                <td className="sticky left-0 z-10 border-b border-r border-slate-200 bg-white px-3 py-1.5 font-semibold text-slate-500">
                  {n}
                </td>
                {allColumns.map((c, colIdx) => {
                  const fv = byLabel.get(c.label);
                  return (
                    <td key={c.label} className="border-b border-slate-100 px-1.5 py-1 align-top">
                      {fv ? (
                        <TableCell
                          fv={fv}
                          editable={!readOnly && !picker.has(fv.id)}
                          flagged={isFlagged(fv)}
                          reload={reload}
                          cellId={`${rowIdx}:${colIdx}`}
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
      </div>
    </div>,
    document.body,
  );
}

/** Enter: on to the same column of the next product that has an editable cell there. */
function focusBelow(cellId: string): boolean {
  const [row, col] = cellId.split(":").map(Number);
  const cells = Array.from(document.querySelectorAll<HTMLElement>(`[data-pt-col="${col}"]`));
  const next = cells
    .map((el) => ({ el, row: Number(el.dataset.ptRow) }))
    .filter((x) => x.row > row)
    .sort((a, b) => a.row - b.row)[0];
  if (!next) return false;
  next.el.focus();
  if (next.el instanceof HTMLInputElement) next.el.select();
  return true;
}

function TableCell({
  fv,
  editable,
  flagged,
  reload,
  cellId,
}: {
  fv: JobFieldValue;
  editable: boolean;
  flagged: boolean;
  reload: () => Promise<void>;
  /** "row:column" in the table, for Enter's move down. */
  cellId: string;
}) {
  const [ptRow, ptCol] = cellId.split(":");
  const nav = { "data-pt-row": ptRow, "data-pt-col": ptCol };
  const saved = fv.value ?? "";
  const [draft, setDraft] = useState(saved);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(false);
  // Esc puts the saved value back: the blur that follows must not save what was typed.
  const discard = useRef(false);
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
        {...nav}
        className={box}
        style={width}
        value={draft}
        disabled={saving}
        title={error ? "Could not save - try again" : undefined}
        onChange={(e) => {
          setDraft(e.target.value);
          void commit(e.target.value);
        }}
        onKeyDown={(e: KeyboardEvent<HTMLSelectElement>) => {
          if (e.key === "Enter") {
            e.preventDefault();
            focusBelow(cellId);
          }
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
      {...nav}
      className={box}
      style={width}
      value={draft}
      disabled={saving}
      title={error ? "Could not save - try again" : flagged ? "Mandatory - needs a value" : undefined}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={() => {
        if (discard.current) {
          discard.current = false;
          return;
        }
        void commit(draft);
      }}
      onKeyDown={(e: KeyboardEvent<HTMLInputElement>) => {
        if (e.key === "Enter") {
          e.preventDefault();
          // Leaving the cell saves it (onBlur); the next product's cell takes the focus.
          if (!focusBelow(cellId)) (e.target as HTMLInputElement).blur();
        }
        if (e.key === "Escape") {
          discard.current = true;
          setDraft(saved);
          (e.target as HTMLInputElement).blur();
        }
      }}
    />
  );
}
