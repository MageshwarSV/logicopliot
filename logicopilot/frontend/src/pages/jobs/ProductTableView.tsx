import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Button } from "../../components/ui/Button";
import type { JobFieldValue } from "../../types/jobs";

/** Product Table (job screen, Required Details Review; opened from the header next to Print
 *  pages): a full-screen popup with the open document's products ONLY, laid out like the ERP's
 *  own product grid - a list of every product with its key columns, and under it the product
 *  being edited.
 *
 *  The list is for reading and picking: Sr No, then the template's own Combined Description,
 *  Quantity, Unit, Unit Price, Amount, CTH, Dump CTH and Document CTH fields (each found by the
 *  field's own name, headed by its display name; a column the template has no field for is
 *  left out). A click on a row opens that product's own card underneath - the very same card
 *  as on the job screen (renderCard), with every field and everything it can do there: the
 *  CTH picker, tariff search, dropdowns, Delete, Insert below. Its boxes save when left, as on
 *  the job screen; Update / Update & Next confirm the box being typed in and move on. */
export function ProductTableView({
  title,
  onClose,
  rows,
  lookedUpByRow,
  columns,
  readOnly,
  isFlagged,
  renderCard,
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
            {title} · {readOnly ? "view only" : "click a product to edit it"}
          </p>
        </div>
        <Button variant="secondary" onClick={onClose}>
          Close
        </Button>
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
            {rows.map(([n, cells]) => {
              const on = n === selected;
              return (
                <tr
                  key={n}
                  data-pt-row={n}
                  onClick={() => {
                    confirmTyping();
                    setSelected(n);
                  }}
                  className={`cursor-pointer ${on ? "bg-brand-50" : "hover:bg-slate-50"}`}
                >
                  <td className={`border-b border-slate-100 px-3 py-2 font-semibold ${on ? "text-brand-700" : "text-slate-500"}`}>{n}</td>
                  {listColumns.map((c) => {
                    const fv = valueOf(n, cells, c.label);
                    const v = (fv?.value ?? "").trim();
                    const red = fv ? isFlagged(fv) : false;
                    return (
                      <td
                        key={c.label}
                        className={`max-w-xs truncate border-b border-slate-100 px-3 py-2 ${numeric(c.label) ? "text-right tabular-nums" : ""} ${red ? "bg-rose-50 text-rose-700" : on ? "text-brand-700" : "text-slate-700"}`}
                        title={v || undefined}
                      >
                        {v || <span className="text-slate-300">—</span>}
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
