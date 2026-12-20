import { useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import * as jobsApi from "../../api/jobs";
import { Button } from "../../components/ui/Button";
import type { JobFieldValue } from "../../types/jobs";

/** Product Table (job screen, Required Details Review; opened from the header next to Print
 *  pages): a full-screen popup with the open document's products ONLY, laid out like the ERP's
 *  own product grid - a list of every product with its key columns, and under it the product
 *  being edited.
 *
 *  The list: Sr No, then the template's own Combined Description, Quantity, Unit, Unit Price,
 *  Amount, CTH, Dump CTH and Document CTH fields (each found by the field's own name, headed by
 *  its display name; a column the template has no field for is left out). Its cells are edited
 *  in place - saved when the cell is left, Enter saves and moves down the column - except Dump
 *  CTH and Document CTH, the two sources the CTH picker chooses between (picked on the card).
 *  The top bar carries the job screen's Bulk Update PQU, Combined Description and Apply CTH.
 *
 *  A click on a Sr No opens that product's own card underneath - the very same card as on the
 *  job screen (renderCard), with every field and everything it can do there: the CTH picker,
 *  tariff search, dropdowns, Delete, Insert below. Update / Update & Next confirm the box being
 *  typed in and move on. */
export function ProductTableView({
  title,
  onClose,
  rows,
  lookedUpByRow,
  columns,
  readOnly,
  isFlagged,
  renderCard,
  tools,
  reload,
}: {
  /** Job No and document, for the popup's top bar. */
  title: string;
  onClose: () => void;
  /** The document's product lines, [product number, the values read for it]. */
  rows: [number, JobFieldValue[]][];
  /** The reference-sheet / picker values of each line (CTH, Dump CTH ...), by product number. */
  lookedUpByRow: Map<number, JobFieldValue[]>;
  /** The product card's fields: label_name and the name shown for it. */
  columns: { label: string; name: string }[];
  readOnly: boolean;
  /** Mandatory and blank, or named by an ERP failure - red, as on a card. */
  isFlagged: (fv: JobFieldValue) => boolean;
  /** The job screen's own product card for one line. */
  renderCard: (row: [number, JobFieldValue[]]) => ReactNode;
  /** Bulk Update PQU / Combined Description / Apply CTH - the job screen's own buttons. */
  tools?: ReactNode;
  reload: () => Promise<void>;
}) {
  const [selected, setSelected] = useState<number | null>(null);
  const selectedIdx = selected == null ? -1 : rows.findIndex(([n]) => n === selected);
  // A product deleted from its card (lines renumber) closes the editor rather than show another.
  useEffect(() => {
    if (selected != null && selectedIdx === -1) setSelected(null);
  }, [selected, selectedIdx]);
  const listRef = useRef<HTMLDivElement>(null);

  // Esc closes the editor first, then the popup - never while a box is being typed in, and
  // never while one of the card's own dialogs (Insert below) is open on top.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === "INPUT" || t.tagName === "SELECT" || t.tagName === "TEXTAREA")) return;
      // Another popup (a Modal is drawn at the body's top level too) opened over this one.
      const popups = Array.from(document.body.children).filter((el) => el.classList.contains("fixed") && el.classList.contains("inset-0"));
      if (popups.length > 1) return;
      if (selected != null) setSelected(null);
      else onClose();
    };
    window.addEventListener("keydown", onKey);
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = overflow;
    };
  }, [onClose, selected]);

  // The list's columns, in the ERP's order, each found by the template field's own name.
  const norm = (x: string) => x.toLowerCase().replace(/[_\s]+/g, " ").trim();
  const columnFor = (names: string[]) => {
    for (const want of names) {
      const hit = columns.find((c) => norm(c.label) === want);
      if (hit) return hit;
    }
    return undefined;
  };
  const listColumns = [
    columnFor(["combined description", "combined product description", "product description", "description"]),
    columnFor(["item quantity", "quantity", "product quantity"]),
    columnFor(["product quantity unit", "product quantity type", "quantity unit", "unit"]),
    columnFor(["unit price", "item unit price", "rate"]),
    columnFor(["product amount", "amount", "item amount"]),
    columnFor(["cth"]),
    columnFor(["dump cth number", "dump cth"]),
    columnFor(["document cth"]),
  ].filter((c): c is { label: string; name: string } => !!c);
  // The CTH picker's two sources: shown, but chosen on the product card, not typed over.
  const pickerSource = (label: string) => /^(dump cth( number)?|document cth)$/.test(norm(label));
  const isCth = (label: string) => norm(label) === "cth";
  const numeric = (label: string) => {
    const l = norm(label);
    return /quantity|price|amount|rate/.test(l) && !/(unit|type)$/.test(l);
  };

  const valueOf = (n: number, cells: JobFieldValue[], label: string) =>
    cells.find((fv) => fv.label_name === label) ??
    (lookedUpByRow.get(n) ?? []).find((fv) => fv.label_name === label && !fv.standalone_multi_value);

  // Update: the box being typed in saves when it is left - leave it, then move on.
  const confirmTyping = () => (document.activeElement as HTMLElement | null)?.blur?.();
  const go = (idx: number) => {
    confirmTyping();
    const row = rows[idx];
    if (!row) return;
    setSelected(row[0]);
    listRef.current?.querySelector(`[data-pt-row="${row[0]}"]`)?.scrollIntoView({ block: "nearest" });
  };

  return createPortal(
    <div className="fixed inset-0 z-50 flex flex-col bg-white" role="dialog" aria-modal="true" aria-label="Product Table">
      <div className="flex items-center justify-between gap-4 border-b border-slate-200 px-5 py-3">
        <div className="min-w-0">
          <p className="text-sm font-semibold text-ink">Product Table · {rows.length} products</p>
          <p className="truncate text-xs text-slate-500">
            {title} · {readOnly
              ? "view only"
              : "type in a cell; it saves when you leave it · Enter = next product · click a Sr No for the full product"}
          </p>
        </div>
        <div className="flex items-center gap-3">
          {tools}
          <Button variant="secondary" onClick={onClose}>
            Close
          </Button>
        </div>
      </div>

      <div
        ref={listRef}
        className={`min-h-0 overflow-auto border-b border-slate-200 ${selected == null ? "flex-1" : ""}`}
        style={selected == null ? undefined : { maxHeight: "38vh" }}
      >
        <table className="min-w-full border-separate border-spacing-0 text-left text-sm">
          <thead>
            <tr>
              <th className="sticky top-0 z-10 border-b border-slate-200 bg-slate-50 px-3 py-2 text-xs font-semibold text-slate-500">
                Sr No
              </th>
              {listColumns.map((c) => (
                <th
                  key={c.label}
                  className={`sticky top-0 z-10 whitespace-nowrap border-b border-slate-200 bg-slate-50 px-3 py-2 text-xs font-semibold text-slate-500 ${numeric(c.label) ? "text-right" : ""}`}
                >
                  {c.name}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map(([n, cells], rowIdx) => {
              const on = n === selected;
              return (
                <tr key={n} data-pt-row={n} className={on ? "bg-brand-50" : "hover:bg-slate-50"}>
                  <td className="border-b border-slate-100 px-2 py-1">
                    <button
                      type="button"
                      onClick={() => {
                        confirmTyping();
                        setSelected(n);
                      }}
                      title={`Open product ${n} - every field`}
                      className={`rounded px-2 py-1 font-semibold hover:bg-brand-100 ${on ? "text-brand-700" : "text-brand-600"}`}
                    >
                      {n} ›
                    </button>
                  </td>
                  {listColumns.map((c, colIdx) => {
                    const fv = valueOf(n, cells, c.label);
                    return (
                      <td key={c.label} className="border-b border-slate-100 px-1.5 py-1">
                        {fv ? (
                          <TableCell
                            key={fv.id}
                            fv={fv}
                            editable={!readOnly && !pickerSource(c.label)}
                            flagged={isFlagged(fv)}
                            numeric={numeric(c.label)}
                            digitsOnly={isCth(c.label)}
                            wide={colIdx === 0}
                            cellId={`${rowIdx}:${colIdx}`}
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

      {selected != null && selectedIdx !== -1 && (
        <div className="flex min-h-0 flex-1 flex-col bg-slate-50">
          <div className="flex items-center justify-between gap-3 border-b border-slate-200 bg-white px-5 py-2">
            <p className="text-sm font-semibold text-ink">
              Product {selected} <span className="font-normal text-slate-500">of {rows.length}</span>
            </p>
            <div className="flex items-center gap-2">
              <Button size="sm" variant="secondary" disabled={selectedIdx === 0} onClick={() => go(selectedIdx - 1)}>
                Previous
              </Button>
              <Button size="sm" variant="secondary" disabled={selectedIdx === rows.length - 1} onClick={() => go(selectedIdx + 1)}>
                Next
              </Button>
              {!readOnly && (
                <>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => {
                      confirmTyping();
                      setSelected(null);
                    }}
                  >
                    Update
                  </Button>
                  <Button size="sm" disabled={selectedIdx === rows.length - 1} onClick={() => go(selectedIdx + 1)}>
                    Update &amp; Next
                  </Button>
                </>
              )}
            </div>
          </div>
          <div className="min-h-0 flex-1 overflow-auto p-4">
            <div className="mx-auto max-w-5xl rounded-lg bg-white">{renderCard(rows[selectedIdx])}</div>
          </div>
        </div>
      )}
    </div>,
    document.body,
  );
}

/** Enter: on to the same column of the next product that has an editable cell there. */
function focusBelow(cellId: string): boolean {
  const [row, col] = cellId.split(":").map(Number);
  const next = Array.from(document.querySelectorAll<HTMLElement>(`[data-pt-col="${col}"]`))
    .map((el) => ({ el, row: Number(el.dataset.ptRow) }))
    .filter((x) => x.row > row)
    .sort((a, b) => a.row - b.row)[0];
  if (!next) return false;
  next.el.focus();
  if (next.el instanceof HTMLInputElement) next.el.select();
  return true;
}

/** One list cell: the value, typed over in place and saved when the cell is left - the same
 *  save as a card box (corrected_value). A fixed list stays a dropdown. */
function TableCell({
  fv,
  editable,
  flagged,
  numeric,
  digitsOnly,
  wide,
  cellId,
  reload,
}: {
  fv: JobFieldValue;
  editable: boolean;
  flagged: boolean;
  numeric: boolean;
  /** CTH: digits only, at most 8, as on the card. */
  digitsOnly: boolean;
  /** The description column - room for a long line. */
  wide: boolean;
  /** "row:column" in the list, for Enter's move down. */
  cellId: string;
  reload: () => Promise<void>;
}) {
  const saved = fv.value ?? "";
  const [draft, setDraft] = useState(saved);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(false);
  // Esc puts the saved value back: the blur that follows must not save what was typed.
  const discard = useRef(false);
  // A reload (this cell's own save, the card, Apply CTH ...) brings the new value in.
  useEffect(() => setDraft(saved), [saved]);

  const tone = flagged
    ? "border-rose-300 bg-rose-50 text-rose-800"
    : error
      ? "border-amber-300 bg-amber-50 text-amber-900"
      : "border-transparent text-slate-700";
  const align = numeric ? "text-right tabular-nums" : "";
  const size = wide ? "min-w-[28rem]" : numeric ? "min-w-[7rem]" : "min-w-[6rem]";

  if (!editable) {
    return (
      <div className={`truncate rounded border px-2 py-1 ${tone} ${align} ${size}`} title={saved || "Picked on the product card"}>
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
  const [ptRow, ptCol] = cellId.split(":");
  const nav = { "data-pt-row": ptRow, "data-pt-col": ptCol };
  const box = `w-full rounded border px-2 py-1 outline-none hover:border-slate-300 focus:border-brand-500 focus:bg-white ${tone} ${align} ${size} ${saving ? "opacity-60" : ""}`;

  if (fv.fixed_options?.length) {
    const parsed = fv.fixed_options.map((o) => {
      const i = o.indexOf(":");
      return i === -1 ? { value: o, label: o } : { value: o.slice(0, i).trim(), label: o.slice(i + 1).trim() };
    });
    return (
      <select
        {...nav}
        className={box}
        value={draft}
        disabled={saving}
        title={error ? "Could not save - try again" : undefined}
        onChange={(e) => {
          setDraft(e.target.value);
          void commit(e.target.value);
        }}
        onKeyDown={(e: ReactKeyboardEvent<HTMLSelectElement>) => {
          if (e.key === "Enter") {
            e.preventDefault();
            focusBelow(cellId);
          }
        }}
      >
        <option value="" />
        {draft && !parsed.some((o) => o.value === draft) && <option value={draft}>{draft} (not in the list)</option>}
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
      value={draft}
      disabled={saving}
      inputMode={digitsOnly ? "numeric" : undefined}
      title={error ? "Could not save - try again" : flagged ? "Mandatory - needs a value" : draft || undefined}
      onChange={(e) => setDraft(digitsOnly ? e.target.value.replace(/\D/g, "").slice(0, 8) : e.target.value)}
      onBlur={() => {
        if (discard.current) {
          discard.current = false;
          return;
        }
        void commit(draft.trim() === saved.trim() ? saved : draft);
      }}
      onKeyDown={(e: ReactKeyboardEvent<HTMLInputElement>) => {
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
